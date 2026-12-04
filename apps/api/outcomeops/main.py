import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import decisions, registry
from .db import engine, graph
from .gaps import order, scan
from .incidents import (
    DEMO_CLOCK, Conflict, NotApprover, approve, open_incident, resolve, resolve_manually, summary, tick, to_dict,
)
from .models import Decision, GraphChange, Incident
from .seed import init_graph
from .seed.decisions import seed_decisions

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
    init_graph()
    with Session(engine) as session, session.begin():
        seed_decisions(session, _decision_types())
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
    for name, ping in {"neo4j": graph.verify_connectivity, "postgres": _ping_postgres}.items():
        try:
            ping()
            status[name] = "ok"
        except Exception:
            log.exception("%s health check failed", name)
            status[name] = "down"
            response.status_code = 503
    return status


def _read_graph(tx):
    nodes = tx.run("MATCH (n) RETURN properties(n) AS props, labels(n)[0] AS type ORDER BY n.id")
    nodes = [{**r["props"], "type": r["type"]} for r in nodes]
    edges = tx.run(
        "MATCH (a)-[r]->(b) "
        "RETURN properties(r) AS props, a.id AS source, b.id AS target, type(r) AS type "
        "ORDER BY source, type, target"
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


def _decision_types():
    with graph.session() as session:
        return session.execute_read(decisions.load_types)


@app.get("/gaps")
def get_gaps():
    with graph.session() as session:
        result = session.execute_read(scan)
    # Risky approvals are listed but don't count towards coverage: they are history, not
    # structure, and a growing pile of good approvals would otherwise inflate the score.
    with Session(engine) as session:
        result["gaps"] += decisions.risky_approvals(session, _decision_types(), datetime.now(timezone.utc))
    result["gaps"].sort(key=order)
    return result


class FailureEvent(BaseModel):
    type: Literal["failure"]
    failure_mode_id: str


class DecisionEvent(BaseModel):
    type: Literal["decision"]
    decision_type_id: str
    agent_id: str
    summary: str = Field(min_length=1, max_length=500)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    evidence: list[str] = []


@app.post("/events", status_code=201)
def post_event(event: Annotated[FailureEvent | DecisionEvent, Field(discriminator="type")], response: Response):
    if event.type == "decision":
        types = _decision_types()
        with Session(engine) as session, session.begin():
            decision = decisions.propose(
                session, types, event.decision_type_id, event.agent_id, event.summary,
                event.confidence, event.evidence, datetime.now(timezone.utc),
            )
            return decisions.to_dict(decision, types, decisions.paused_types(session))

    with graph.session() as session:
        answers = session.execute_read(resolve, event.failure_mode_id)
    if answers is None:
        raise HTTPException(404, "Unknown failure mode")
    with Session(engine) as session, session.begin():
        incident, created = open_incident(session, answers)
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
    types = _decision_types()
    with Session(engine) as session:
        paused = decisions.paused_types(session)
        rows = session.scalars(select(Decision).order_by(Decision.id.desc()))
        return [decisions.to_dict(d, types, paused) for d in rows]


@app.post("/decisions/{decision_id}/{action}")
def decide(decision_id: int, action: Literal["approve", "reject"], act_as: ActAs, body: ReasonBody | None = None):
    types = _decision_types()
    with Session(engine) as session, session.begin():
        decision = session.get(Decision, decision_id, with_for_update=True)
        if decision is None:
            raise HTTPException(404, "Unknown decision")
        verdict = {"approve": "approved", "reject": "rejected"}[action]
        decisions.decide(
            session, types, decision, verdict, act_as, body and body.reason, datetime.now(timezone.utc)
        )
        return decisions.to_dict(decision, types, decisions.paused_types(session))


def _change_graph(act_as, node_id, field, change, *args):
    """Apply a registry change and log who made it. If logging fails, the change is undone."""
    _person_name(act_as)
    with Session(engine) as session, session.begin():
        with graph.session() as graph_session, graph_session.begin_transaction() as tx:
            before, after = change(tx, *args)
            session.add(GraphChange(
                at=datetime.now(timezone.utc), changed_by=act_as, node_id=node_id,
                field=field, before=before, after=after,
            ))
            session.flush()
            tx.commit()
    return {"before": before, "after": after}


class RouteStep(BaseModel):
    target_id: str
    after_min: int = Field(ge=0, le=100_000)


class RouteBody(BaseModel):
    steps: list[RouteStep] = Field(min_length=1, max_length=10)

    @field_validator("steps")
    @classmethod
    def in_time_order(cls, steps):
        times = [s.after_min for s in steps]
        if times != sorted(times):
            raise ValueError("each level must come no earlier than the one before")
        return steps


class PlaybookBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    duration_min: int = Field(ge=1, le=100_000)
    approver_id: str


class LinkBody(BaseModel):
    target_id: str


@app.put("/{kind}/{node_id}/route")
def put_route(kind: Literal["failure-modes", "outcomes"], node_id: str, body: RouteBody, act_as: ActAs):
    steps = [s.model_dump() for s in body.steps]
    return _change_graph(act_as, node_id, "route", registry.set_route, kind, node_id, steps)


@app.put("/failure-modes/{node_id}/playbook")
def put_playbook(node_id: str, body: PlaybookBody, act_as: ActAs):
    return _change_graph(
        act_as, node_id, "playbook", registry.set_playbook, node_id, body.name, body.duration_min, body.approver_id
    )


@app.put("/{kind}/{node_id}/{link}")
def put_link(kind: str, node_id: str, link: str, body: LinkBody, act_as: ActAs):
    """Set an owner, team, approver or policy. registry.LINKS lists the valid combinations."""
    if (kind, link) not in registry.LINKS:
        raise HTTPException(404, "Not Found")
    return _change_graph(act_as, node_id, link, registry.set_link, kind, link, node_id, body.target_id)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class NamedBody(BaseModel):
    name: Name


class PersonBody(NamedBody):
    title: Name
    team: str


class OutcomeBody(NamedBody):
    criticality: Literal["P1", "P2", "P3", "P4"]
    sla_min: int = Field(ge=1, le=100_000)
    owner: str
    dependencies: list[str] = []


class OwnedBody(NamedBody):
    team: str | None = None


class PolicyBody(NamedBody):
    approver: str | None = None


class DecisionTypeBody(NamedBody):
    agent: str
    policy: str | None = None
    outcomes: list[str] = []
    evidence: list[str] = []


class FailureModeBody(NamedBody):
    source: str


def _add_registry_routes(kind, body_type):
    @app.post(f"/{kind}", status_code=201, name=f"Add to {kind}")
    def create(body: body_type, act_as: ActAs):
        node_id = registry.new_id(kind)
        _change_graph(act_as, node_id, "created", registry.save, kind, node_id, body.model_dump(), True)
        return {"id": node_id}

    @app.put(f"/{kind}/{{node_id}}", name=f"Edit {kind}")
    def edit(node_id: str, body: body_type, act_as: ActAs):
        _change_graph(act_as, node_id, "edited", registry.save, kind, node_id, body.model_dump())
        return {"id": node_id}


for _kind, _body in {
    "teams": NamedBody,
    "people": PersonBody,
    "outcomes": OutcomeBody,
    "dependencies": OwnedBody,
    "agents": OwnedBody,
    "policies": PolicyBody,
    "evidence-types": NamedBody,
    "decision-types": DecisionTypeBody,
    "failure-modes": FailureModeBody,
}.items():
    _add_registry_routes(_kind, _body)
