import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import engine, graph
from .gaps import scan
from .incidents import open_incident, resolve, to_dict
from .models import Incident
from .seed import init_graph

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app):
    init_graph()
    yield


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
