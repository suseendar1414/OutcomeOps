import os

from neo4j import GraphDatabase
from sqlalchemy import create_engine

graph = GraphDatabase.driver(
    os.environ["NEO4J_URI"],
    auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
    # Optional links (e.g. AT_RISK_TRIGGERS) may not exist yet; don't warn on every query.
    notifications_disabled_categories=["UNRECOGNIZED"],
)
engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
