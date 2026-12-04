import os
import random
import time

from neo4j import GraphDatabase
from neo4j.exceptions import ConstraintError, TransientError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

graph = GraphDatabase.driver(
    os.environ["NEO4J_URI"],
    auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
    # Optional links (e.g. AT_RISK_TRIGGERS) may not exist yet; don't warn on every query.
    notifications_disabled_categories=["UNRECOGNIZED"],
)
engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)


def write_both(change):
    """Run change(session, tx) and commit Neo4j, then Postgres. If either write fails, neither is kept.

    ponytail: losing Postgres between the two commits leaves a graph change without its log
    entry; use an outbox if that gap ever matters.
    """
    for attempt in range(6):
        try:
            with Session(engine) as session, session.begin():
                with graph.session() as graph_session, graph_session.begin_transaction() as tx:
                    result = change(session, tx)
                    session.flush()
                    tx.commit()
            return result
        except (TransientError, ConstraintError):  # a deadlock, or two requests creating the same node
            if attempt == 5:
                raise
            time.sleep(random.uniform(0.02, 0.1) * 2**attempt)
