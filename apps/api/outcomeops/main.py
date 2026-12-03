import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import engine, graph
from .gaps import scan
from .incidents import (
    Conflict, NotApprover, approve, open_incident, resolve, resolve_manually, tick, to_dict,
)
from .models import Incident
from .seed import init_graph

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


@app.get("/gaps")
def get_gaps():
    with graph.session() as session:
        return session.execute_read(scan)


class FailureEvent(BaseModel):
    type: Literal["failure"]
    failure_mode_id: str


@app.post("/events", status_code=201)
def post_event(event: FailureEvent, response: Response):
    with graph.session() as session:
        answers = session.execute_read(resolve, event.failure_mode_id)
    if answers is None:
        raise HTTPException(404, "Unknown failure mode")
    with Session(engine) as session, session.begin():
        incident, created = open_incident(session, answers)
        if not created:
            response.status_code = 200
        return to_dict(incident)


@app.get("/incidents/{incident_id}")
def get_incident(incident_id: int):
    with Session(engine) as session:
        incident = session.get(Incident, incident_id)
        if incident is None:
            raise HTTPException(404, "Unknown incident")
        return to_dict(incident)


# v1 has no login: "View as" sends the person's id, and the API trusts it.
ActAs = Annotated[str, Header(alias="X-Act-As")]


@app.exception_handler(Conflict)
def _conflict(request: Request, exc: Conflict):
    return JSONResponse({"detail": str(exc)}, 409)


@app.exception_handler(NotApprover)
def _not_approver(request: Request, exc: NotApprover):
    return JSONResponse({"detail": str(exc)}, 403)


def _locked_incident(session, incident_id):
    incident = session.get(Incident, incident_id, with_for_update=True)
    if incident is None:
        raise HTTPException(404, "Unknown incident")
    return incident


class ApproveBody(BaseModel):
    reason: str | None = None


@app.post("/incidents/{incident_id}/approve")
def approve_incident(incident_id: int, act_as: ActAs, body: ApproveBody | None = None):
    with Session(engine) as session, session.begin():
        incident = _locked_incident(session, incident_id)
        approve(incident, act_as, body and body.reason, datetime.now(timezone.utc))
        return to_dict(incident)


@app.post("/incidents/{incident_id}/resolve")
def resolve_incident(incident_id: int, act_as: ActAs):
    with graph.session() as session:
        person = session.run("MATCH (p:Person {id: $id}) RETURN p.name AS name", id=act_as).single()
    if person is None:
        raise HTTPException(403, "Unknown person")
    with Session(engine) as session, session.begin():
        incident = _locked_incident(session, incident_id)
        resolve_manually(incident, person["name"], datetime.now(timezone.utc))
        return to_dict(incident)
