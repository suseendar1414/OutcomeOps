import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from sqlalchemy import text

from .db import engine, graph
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
