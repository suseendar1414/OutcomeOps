import os

from neo4j import GraphDatabase
from sqlalchemy import create_engine

graph = GraphDatabase.driver(
    os.environ["NEO4J_URI"],
    auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
)
engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
