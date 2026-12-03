"""Check the seed file. Runs in a rolled-back transaction, so live data is untouched.

docker compose -f deploy/docker-compose.yml exec api python -m outcomeops.seed.check
"""
from . import DEMO_ORG, LABELS
from ..db import graph

COUNTS = {"Team": 6, "Person": 10, "Agent": 4, "Outcome": 4, "Dependency": 6, "FailureMode": 5}
GAPS = {
    "no owning team": (
        "MATCH (n:Agent|Dependency) WHERE NOT (n)-[:OWNED_BY]->(:Team) RETURN n.id AS id",
        ["agent-access"],
    ),
    "outcome without exactly one owner": (
        "MATCH (n:Outcome) WHERE COUNT { (n)-[:ACCOUNTABLE_TO]->(:Person) } <> 1 RETURN n.id AS id",
        [],
    ),
    "no escalation path": (
        "MATCH (n:FailureMode) WHERE NOT (n)-[:TRIGGERS]->(:EscalationPath) RETURN n.id AS id",
        ["fm-contract"],
    ),
    "path ends at a team": (
        """MATCH (n:EscalationPath)-[r:ROUTES_TO]->(t)
           WITH n, t ORDER BY r.level DESC
           WITH n, head(collect(t)) AS last WHERE last:Team RETURN n.id AS id""",
        ["path-pricing"],
    ),
    "no playbook": (
        "MATCH (n:FailureMode) WHERE NOT (n)-[:RECOVERED_BY]->(:Playbook) RETURN n.id AS id",
        ["fm-contract"],
    ),
    "policy without approver": (
        "MATCH (n:Policy) WHERE NOT (n)-[:APPROVER]->(:Person) RETURN n.id AS id",
        ["policy-least-privilege"],
    ),
}

with graph, graph.session() as session, session.begin_transaction() as tx:
    tx.run("MATCH (n) DETACH DELETE n").consume()
    tx.run(DEMO_ORG).consume()

    for label, want in COUNTS.items():
        got = tx.run(f"MATCH (n:{label}) RETURN count(n) AS n").single()["n"]
        assert got == want, f"{label}: expected {want}, got {got}"

    # A typo'd variable in CREATE silently makes a blank node; this catches it.
    blank = tx.run(
        "MATCH (n) WHERE n.id IS NULL OR n.name IS NULL OR NOT labels(n)[0] IN $labels "
        "RETURN count(n) AS n", labels=LABELS,
    ).single()["n"]
    assert blank == 0, f"{blank} nodes lack an id, name or known label"

    for name, (query, want) in GAPS.items():
        got = sorted(r["id"] for r in tx.run(query))
        assert got == want, f"{name}: expected {want}, got {got}"

    tx.rollback()
print("seed ok")
