import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import analytics, decisions, registry, schemas
from .db import engine, graph, write_both
from .gaps import order, scan
from .incidents import (
    DEMO_CLOCK, Conflict, NotApprover, approve, open_incident, resolve, resolve_manually, summary, tick, to_dict,
)
from .models import DecisionEvent, EvidenceBlob, GraphChange, Incident

log = logging.getLogger("uvicorn.error")


async def _run_worker():
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            log.exception("escalation worker tick failed")
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app):
    with graph.session() as session:
        registry.create_constraints(session)
    worker = asyncio.create_task(_run_worker())
    yield
    worker.cancel()


app = FastAPI(title="OutcomeOps", lifespan=lifespan)


def _ping_postgres():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))


@app.get("/health")
def health(response: Response):
    status = {}
    for name, ping in {"graph": graph.verify_connectivity, "postgres": _ping_postgres}.items():
        try:
            ping()
            status[name] = "ok"
        except Exception:
            log.exception("%s health check failed", name)
            status[name] = "down"
            response.status_code = 503
    return status


def _read_graph(tx):
    # Configuration only, with each policy's current version.
    shown = "labels({0})[0] IN $labels AND (NOT {0}:PolicyVersion OR EXISTS {{ ({0})<-[:CURRENT]-() }})".format
    nodes = tx.run(
        f"MATCH (n) WHERE {shown('n')} RETURN properties(n) AS props, labels(n)[0] AS type ORDER BY n.id",
        labels=registry.LABELS,
    )
    nodes = [{**r["props"], "type": r["type"]} for r in nodes]
    for node in nodes:
        if node["type"] == "PolicyVersion":
            node["rules"] = json.loads(node["rules"])
    edges = tx.run(
        f"MATCH (a)-[r]->(b) WHERE {shown('a')} AND {shown('b')} "
        "RETURN properties(r) AS props, a.id AS source, b.id AS target, type(r) AS type "
        "ORDER BY source, type, target",
        labels=registry.LABELS,
    )
    edges = [
        {**r["props"], "source": r["source"], "target": r["target"], "type": r["type"]}
        for r in edges
    ]
    return {"nodes": nodes, "edges": edges}


@app.get("/graph")
def get_graph():
    with graph.session() as session:
        return session.execute_read(_read_graph)


@app.get("/gaps")
def get_gaps():
    with graph.session() as session:
        result = session.execute_read(scan)
        risky = session.execute_read(decisions.risky_approvals, datetime.now(timezone.utc))
    # Risky approvals are listed but don't count towards coverage: they are history, not
    # structure, and a growing pile of good approvals would otherwise inflate the score.
    result["gaps"] = sorted(result["gaps"] + risky, key=order)
    return result


class FailureEvent(BaseModel):
    type: Literal["failure"]
    failure_mode_id: str


class DecisionProposed(schemas.Proposal):
    type: Literal["decision"]


@app.post("/decisions/preflight")
def preflight(proposal: schemas.Proposal):
    """May this agent do this? Says allow, escalate or block, why, and who to notify. Records nothing.

    It reserves nothing either: POST /events judges the decision again when it is submitted.
    """
    with Session(engine) as session:
        paused = decisions.paused_outcomes(session)
    with graph.session() as session:
        return session.execute_read(decisions.preflight, proposal, paused, datetime.now(timezone.utc))


@app.post("/events", status_code=201)
def post_event(event: Annotated[FailureEvent | DecisionProposed, Field(discriminator="type")], response: Response):
    if event.type == "decision":
        decision, created = write_both(
            lambda session, tx: decisions.propose(session, tx, event, datetime.now(timezone.utc))
        )
        if not created:
            response.status_code = 200
        return decision

    with graph.session() as session:
        answers = session.execute_read(resolve, event.failure_mode_id)
        if answers is None:
            raise HTTPException(404, "Unknown failure mode")
        pending = session.execute_read(decisions.pending_on, [o["id"] for o in answers["outcomes"]])
    with Session(engine) as session, session.begin():
        incident, created = open_incident(session, answers, pending)
        if not created:
            response.status_code = 200
        return to_dict(incident)


@app.get("/incidents")
def list_incidents():
    """Active incidents first, then the newest resolved ones."""
    with Session(engine) as session:
        rows = session.scalars(
            select(Incident).order_by(Incident.status == "resolved", Incident.id.desc()).limit(50)
        )
        return {
            "now": datetime.now(timezone.utc),  # lets the browser correct for clock drift
            "demo_clock": DEMO_CLOCK,
            "incidents": [summary(i) for i in rows],
        }


@app.get("/incidents/{incident_id}")
def get_incident(incident_id: int):
    with Session(engine) as session:
        incident = session.get(Incident, incident_id)
        if incident is None:
            raise HTTPException(404, "Unknown incident")
        return to_dict(incident)


@app.get("/incidents/{incident_id}/stream")
async def stream_incident(incident_id: int):
    """Server-Sent Events: the incident now, again on every change, until it is resolved."""
    incident = await asyncio.to_thread(get_incident, incident_id)  # 404s before streaming starts

    async def events():
        # ponytail: one query a second per viewer; use LISTEN/NOTIFY if many people watch
        current, last = incident, None
        while True:
            data = json.dumps(jsonable_encoder(current))
            if data != last:
                yield f"data: {data}\n\n"
                last = data
            if current["status"] == "resolved":
                return
            await asyncio.sleep(1)
            current = await asyncio.to_thread(get_incident, incident_id)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# v1 has no login: "View as" sends the person's id, and the API trusts it.
ActAs = Annotated[str, Header(alias="X-Act-As")]


@app.exception_handler(Conflict)
def _conflict(request: Request, exc: Conflict):
    return JSONResponse({"detail": str(exc)}, 409)


@app.exception_handler(NotApprover)
def _not_approver(request: Request, exc: NotApprover):
    return JSONResponse({"detail": str(exc)}, 403)


@app.exception_handler(decisions.InvalidDecision)
def _invalid_decision(request: Request, exc: decisions.InvalidDecision):
    return JSONResponse({"detail": str(exc)}, 422)


@app.exception_handler(registry.NotFound)
def _not_found(request: Request, exc: registry.NotFound):
    return JSONResponse({"detail": str(exc)}, 404)


@app.exception_handler(registry.Invalid)
def _invalid(request: Request, exc: registry.Invalid):
    return JSONResponse({"detail": [{"msg": p} for p in exc.problems]}, 422)


def _locked_incident(session, incident_id):
    incident = session.get(Incident, incident_id, with_for_update=True)
    if incident is None:
        raise HTTPException(404, "Unknown incident")
    return incident


class ReasonBody(BaseModel):
    reason: str | None = None


@app.post("/incidents/{incident_id}/approve")
def approve_incident(incident_id: int, act_as: ActAs, body: ReasonBody | None = None):
    with Session(engine) as session, session.begin():
        incident = _locked_incident(session, incident_id)
        approve(incident, act_as, body and body.reason, datetime.now(timezone.utc))
        return to_dict(incident)


def _person_name(person_id):
    with graph.session() as session:
        person = session.run("MATCH (p:Person {id: $id}) RETURN p.name AS name", id=person_id).single()
    if person is None:
        raise HTTPException(403, "Unknown person")
    return person["name"]


@app.post("/incidents/{incident_id}/resolve")
def resolve_incident(incident_id: int, act_as: ActAs):
    name = _person_name(act_as)
    with Session(engine) as session, session.begin():
        incident = _locked_incident(session, incident_id)
        resolve_manually(incident, name, datetime.now(timezone.utc))
        return to_dict(incident)


@app.get("/decisions")
def list_decisions():
    """Pending decisions and the newest others, 200 at most."""
    with Session(engine) as session:
        paused = decisions.paused_outcomes(session)
    with graph.session() as session:
        return session.execute_read(decisions.read, paused)


@app.get("/decisions/{decision_id}")
def get_decision(decision_id: str):
    with Session(engine) as session:
        with graph.session() as graph_session:
            decision = graph_session.execute_read(decisions.detail, decisions.paused_outcomes(session), decision_id)
        if decision is None:
            raise HTTPException(404, "Unknown decision")
        events = session.scalars(
            select(DecisionEvent).where(DecisionEvent.decision_id == decision_id).order_by(DecisionEvent.id)
        )
        log = [{"at": e.at, "kind": e.kind, "actor": e.actor, "detail": e.detail} for e in events]
        return {**decision, "history": log}


@app.get("/blast-radius")
def get_blast_radius(id: str):
    """What a dependency, agent, policy, policy version, outcome, team or person touched, and who to tell."""
    with Session(engine) as session:
        paused = decisions.paused_outcomes(session)
    with graph.session() as session:
        found = session.execute_read(analytics.blast_radius, paused, id)
    if found is None:
        raise HTTPException(404, "Unknown id")
    return found


@app.get("/bottlenecks")
def get_bottlenecks():
    with graph.session() as session:
        return session.execute_read(analytics.bottlenecks, datetime.now(timezone.utc))


@app.get("/evidence/{blob_ref}")
def get_evidence(blob_ref: str):
    """The raw payload an agent attached to a piece of evidence."""
    with Session(engine) as session:
        blob = session.get(EvidenceBlob, blob_ref)
        if blob is None:
            raise HTTPException(404, "Unknown evidence")
        return JSONResponse(blob.payload)


@app.get("/policies/{policy_id}/shadow")
def get_shadow(policy_id: str):
    """What the decisions this policy logged would have been stopped or held, had blocking been on."""
    with Session(engine) as pg, graph.session() as session:
        return session.execute_read(decisions.shadow, pg, policy_id)


@app.get("/subjects")
def get_subject(id: str):
    """One subject by id, such as ?id=customer:Acme. A query parameter because ids can contain slashes."""
    with Session(engine) as session:
        paused = decisions.paused_outcomes(session)
    with graph.session() as session:
        found = session.execute_read(decisions.subject, paused, id, datetime.now(timezone.utc))
    if found is None:
        raise HTTPException(404, "Unknown subject")
    return found


@app.post("/decisions/{decision_id}/{action}")
def decide(decision_id: str, action: Literal["approve", "reject"], act_as: ActAs, body: ReasonBody | None = None):
    verdict = {"approve": "approved", "reject": "rejected"}[action]
    decision = write_both(lambda session, tx: decisions.decide(
        session, tx, decision_id, verdict, act_as, body and body.reason, datetime.now(timezone.utc)
    ))
    if decision is None:
        raise HTTPException(404, "Unknown decision")
    return decision


def _actor(act_as):
    """Who to log a registry change under. Before anyone is registered, that is the setup itself."""
    with graph.session() as session:
        if session.run("RETURN EXISTS { (:Person) } AS any").single()["any"]:
            _person_name(act_as)
            return act_as
    return "setup"


def _change_graph(act_as, change):
    """Run change(tx), which returns [(id, field, before, after)], and log it. All or nothing."""
    actor = _actor(act_as)

    def run(session, tx):
        changes = change(tx)
        problems = registry.problems(tx)
        if problems:
            raise registry.Invalid(*problems)
        now = datetime.now(timezone.utc)
        session.add_all(
            GraphChange(at=now, changed_by=actor, node_id=node_id, field=field, before=before, after=after)
            for node_id, field, before, after in changes
        )
        return changes

    return write_both(run)


# Registry edits work without X-Act-As until the first person exists.
ActAsOrSetup = Annotated[str, Header(alias="X-Act-As")]
EXAMPLE_ORG = Path(__file__).with_name("example_org.yaml")


@app.get("/import/example")
def example_org():
    return FileResponse(EXAMPLE_ORG, media_type="application/yaml")


@app.get("/import/example-decisions")
def example_decisions():
    """Decisions for the example org. Send each one to POST /events."""
    return FileResponse(EXAMPLE_ORG.with_name("example_decisions.json"), media_type="application/json")


@app.post("/import")
async def import_org(request: Request, act_as: ActAsOrSetup = ""):
    """Import an org from a YAML request body. Adds and updates, never deletes; all or nothing."""
    source = b""
    async for chunk in request.stream():
        source += chunk
        if len(source) > 1_000_000:
            raise HTTPException(413, "The file is larger than 1 MB")

    def run():
        org = registry.parse_org(source)
        return _change_graph(act_as, lambda tx: registry.import_org(tx, org))

    changes = await asyncio.to_thread(run)
    created = sum(field == "created" for _, field, _, _ in changes)
    return {"created": created, "updated": len({c[0] for c in changes}) - created}


@app.put("/{kind}/{node_id}/route")
def put_route(kind: Literal["failure-modes", "outcomes"], node_id: str, body: schemas.RouteBody, act_as: ActAsOrSetup = ""):
    steps = [s.model_dump() for s in body.steps]
    _change_graph(act_as, lambda tx: [(node_id, "route", *registry.set_route(tx, kind, node_id, steps))])
    return {"id": node_id}


@app.put("/failure-modes/{node_id}/playbook")
def put_playbook(node_id: str, body: schemas.PlaybookBody, act_as: ActAsOrSetup = ""):
    _change_graph(act_as, lambda tx: [(node_id, "playbook", *registry.set_playbook(tx, node_id, body.model_dump()))])
    return {"id": node_id}


@app.put("/policies/{node_id}/approver")
def put_policy_approver(node_id: str, body: schemas.ApproverBody, act_as: ActAsOrSetup = ""):
    """Change only the approver rule, as a new policy version."""
    _change_graph(act_as, lambda tx: [(node_id, "approver", *registry.set_policy_approver(tx, node_id, body.approver))])
    return {"id": node_id}


@app.put("/policies/{node_id}/gated")
def put_policy_gated(node_id: str, body: schemas.GatedBody, act_as: ActAsOrSetup = ""):
    """Turn blocking on or off. Switching it on after a shadow run is the usual change."""
    _change_graph(act_as, lambda tx: [(node_id, "gated", *registry.set_policy_gated(tx, node_id, body.gated))])
    return {"id": node_id}


@app.put("/{kind}/{node_id}/{link}")
def put_link(kind: str, node_id: str, link: str, body: schemas.LinkBody, act_as: ActAsOrSetup = ""):
    """Set one owner, team, lead or approver. registry.LINKS lists the valid combinations."""
    if (kind, link) not in registry.LINKS:
        raise HTTPException(404, "Not Found")
    _change_graph(act_as, lambda tx: [(node_id, link, *registry.set_link(tx, kind, link, node_id, body.target_id))])
    return {"id": node_id}


def _add_registry_routes(kind, body_type):
    def save(act_as, node_id, body, create):
        values = body.model_dump()
        if kind == "policies":
            values["rules"] = body.rules.model_dump(exclude_none=True)
            change = lambda tx: registry.save_policy(tx, node_id, values, create)  # noqa: E731
        else:
            change = lambda tx: registry.save(tx, kind, node_id, values, create)  # noqa: E731
        _change_graph(act_as, lambda tx: [(node_id, "created" if create else "edited", *change(tx))])
        return {"id": node_id}

    @app.post(f"/{kind}", status_code=201, name=f"Add to {kind}")
    def create(body: body_type, act_as: ActAsOrSetup = ""):
        return save(act_as, registry.new_id(kind), body, True)

    @app.put(f"/{kind}/{{node_id}}", name=f"Edit {kind}")
    def edit(node_id: str, body: body_type, act_as: ActAsOrSetup = ""):
        return save(act_as, node_id, body, False)


for _kind, _body in {
    "people": schemas.PersonBody,
    "teams": schemas.TeamBody,
    "dependencies": schemas.DependencyBody,
    "outcomes": schemas.OutcomeBody,
    "agents": schemas.AgentBody,
    "decision-types": schemas.DecisionTypeBody,
    "policies": schemas.PolicyBody,
    "failure-modes": schemas.FailureModeBody,
}.items():
    _add_registry_routes(_kind, _body)
