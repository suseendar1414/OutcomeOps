import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from sqlalchemy import text

from .db import engine, graph
from .gaps import scan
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
