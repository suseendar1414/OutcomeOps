from pathlib import Path

from ..db import graph

LABELS = [
    "Team", "Person", "Outcome", "Dependency", "Agent", "Decision", "Policy",
    "EvidenceType", "Action", "FailureMode", "EscalationPath", "Playbook",
]
DEMO_ORG = Path(__file__).with_name("demo_org.cypher").read_text()


def _seed_if_empty(tx):
    if tx.run("MATCH (n) RETURN count(n) AS n").single()["n"] == 0:
        tx.run(DEMO_ORG).consume()


def init_graph():
    """Create id constraints, then load the sample org unless the graph has data."""
    with graph.session() as session:
        for label in LABELS:
            session.run(
                f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE"
            ).consume()
        session.execute_write(_seed_if_empty)
