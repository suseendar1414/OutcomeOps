"""Check the seed file, gap rules and incident resolution. Runs in a rolled-back transaction, so live data is untouched.

docker compose -f deploy/docker-compose.yml exec api python -m outcomeops.seed.check
"""
from . import DEMO_ORG, LABELS
from ..db import graph
from ..gaps import scan
from ..incidents import resolve

COUNTS = {"Team": 6, "Person": 10, "Agent": 4, "Outcome": 4, "Dependency": 6, "FailureMode": 5}
SEED_GAPS = {
    ("no_owning_team", "agent-access"),
    ("no_escalation_path", "fm-contract"),
    ("no_playbook", "fm-contract"),
    ("escalation_ends_at_team", "fm-pricing"),
    ("no_policy_approver", "decision-grant"),
}

# failure: (outcome owners, responder, route, playbook approver, SLA)
ANSWERS = {
    "fm-idp": (["sam", "arjun"], "team-it", ["team-it", "person-priya", "person-daniel"], "daniel", 60),
    "fm-dw": (["arjun", "maya"], "team-data", ["team-data", "person-tom"], "tom", 120),
    "fm-pay": (["lena"], "team-platform", ["team-platform", "person-ravi", "person-lena"], "ravi", 30),
    "fm-contract": (["maya"], "team-revops", [], None, 240),
    "fm-pricing": (["maya"], "team-revops", ["team-revops"], "nina", 240),
}


def answers(tx, failure):
    r = resolve(tx, failure)
    return (
        [o["owner"]["id"].removeprefix("person-") for o in r["outcomes"]],
        r["responder"]["id"],
        [step["id"] for step in r["route"]],
        r["playbook"] and r["playbook"]["approver"]["id"].removeprefix("person-"),
        r["sla_min"],
    )


def found(tx):
    return {(g["rule"], g["node"]["id"]) for g in scan(tx)["gaps"]}


with graph, graph.session() as session, session.begin_transaction() as tx:
    tx.run("MATCH (n) DETACH DELETE n").consume()
    assert scan(tx) == {"coverage": None, "checks": 0, "gaps": []}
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

    result = scan(tx)
    assert found(tx) == SEED_GAPS, found(tx)
    assert (result["checks"], result["coverage"]) == (37, 86), result

    for failure, want in ANSWERS.items():
        assert answers(tx, failure) == want, f"{failure}: got {answers(tx, failure)}"
    assert resolve(tx, "fm-nope") is None

    # Fallbacks for a failure with no route: outcome route, then owning team, then nobody.
    assert resolve(tx, "fm-contract")["route_from"] == "owning_team"
    tx.run("MATCH (:Dependency {id: 'dep-contract'})-[r:OWNED_BY]->() DELETE r").consume()
    r = resolve(tx, "fm-contract")
    assert (r["responder"], r["route_from"]) == (None, None), r
    tx.run(
        "MATCH (o:Outcome {id: 'outcome-deal'}), (p:Person {id: 'person-nina'}) "
        "CREATE (o)-[:AT_RISK_TRIGGERS]->(:EscalationPath {id: 'y', name: 'y'})-[:ROUTES_TO {level: 1, after_min: 0}]->(p)"
    ).consume()
    r = resolve(tx, "fm-contract")
    assert (r["responder"]["id"], r["route_from"]) == ("person-nina", "outcome"), r

    # A failure that hits no outcome still resolves, without an SLA.
    tx.run("MATCH (:Outcome)-[r:DEPENDS_ON]->(:Dependency {id: 'dep-payapi'}) DELETE r").consume()
    r = resolve(tx, "fm-pay")
    assert (r["outcomes"], r["sla_min"], r["responder"]["id"]) == ([], None, "team-platform"), r

    # Cases the seed doesn't contain: each edit must add exactly one gap.
    for edit, gap in [
        ("MATCH (:Outcome {id: 'outcome-deal'})-[r:ACCOUNTABLE_TO]->() DELETE r",
         ("no_outcome_owner", "outcome-deal")),
        ("MATCH (o:Outcome {id: 'outcome-gdpr'}), (p:Person {id: 'person-sam'}) CREATE (o)-[:ACCOUNTABLE_TO]->(p)",
         ("no_outcome_owner", "outcome-gdpr")),
        ("MATCH (:Decision {id: 'decision-discount'})-[r:BASED_ON]->() DELETE r",
         ("no_policy_approver", "decision-discount")),
        ("MATCH (:Playbook {id: 'playbook-dw'})-[r:APPROVER]->() DELETE r",
         ("no_playbook_approver", "playbook-dw")),
        ("MATCH (o:Outcome {id: 'outcome-access'}), (t:Team {id: 'team-it'}) "
         "CREATE (o)-[:AT_RISK_TRIGGERS]->(:EscalationPath {id: 'x', name: 'x'})-[:ROUTES_TO {level: 1, after_min: 0}]->(t)",
         ("escalation_ends_at_team", "outcome-access")),
    ]:
        before = found(tx)
        tx.run(edit).consume()
        assert found(tx) - before == {gap}, f"{gap}: got {found(tx) - before}"

    # Fixing a gap clears it.
    tx.run(
        "MATCH (e:EscalationPath {id: 'path-pricing'}), (p:Person {id: 'person-nina'}) "
        "CREATE (e)-[:ROUTES_TO {level: 2, after_min: 15}]->(p)"
    ).consume()
    assert ("escalation_ends_at_team", "fm-pricing") not in found(tx)

    tx.rollback()
print("seed, gap rules and incident resolution ok")
