"""Check the seed file, gap rules and incidents. Everything is rolled back, so live data is untouched.

docker compose -f deploy/docker-compose.yml exec api python -m outcomeops.check
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from . import decisions, registry
from .db import engine, graph
from .gaps import scan
from .incidents import (
    DEMO_CLOCK, Conflict, NotApprover, advance, approve, open_incident, resolve, resolve_manually, to_dict,
)
from .models import Decision
from .seed import DEMO_ORG, LABELS
from .seed.decisions import seed_decisions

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
    routed, unrouted = resolve(tx, "fm-dw"), resolve(tx, "fm-contract")
    types = decisions.load_types(tx)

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

    # Fixing every seeded gap through the registry reaches 100%.
    tx.run("MATCH (n) DETACH DELETE n").consume()
    tx.run(DEMO_ORG).consume()
    registry.set_link(tx, "agents", "team", "agent-access", "team-people")
    registry.set_link(tx, "policies", "approver", "policy-least-privilege", "person-daniel")
    registry.set_route(tx, "failure-modes", "fm-contract", [
        {"target_id": "team-revops", "after_min": 0}, {"target_id": "person-nina", "after_min": 15},
    ])
    before, after = registry.set_route(tx, "failure-modes", "fm-pricing", [
        {"target_id": "team-revops", "after_min": 0}, {"target_id": "person-maya", "after_min": 30},
    ])
    assert ([s["id"] for s in before], [s["id"] for s in after]) == (["team-revops"], ["team-revops", "person-maya"])
    registry.set_playbook(tx, "fm-contract", "Manual contract flow", 30, "person-nina")
    assert (scan(tx)["coverage"], found(tx)) == (100, set())
    assert answers(tx, "fm-contract") == (["maya"], "team-revops", ["team-revops", "person-nina"], "nina", 240)

    # Links are replaced, not added to, and replaced routes and playbooks leave nothing behind.
    before, after = registry.set_link(tx, "outcomes", "owner", "outcome-deal", "person-sam")
    assert (before[0]["id"], after[0]["id"]) == ("person-maya", "person-sam") and found(tx) == set()
    registry.set_playbook(tx, "fm-contract", "Second version", 20, "person-nina")
    orphans = tx.run("MATCH (n:EscalationPath|Playbook) WHERE NOT EXISTS { (n)<--() } RETURN count(n) AS n").single()["n"]
    assert orphans == 0, orphans
    for args in [("agents", "team", "agent-nope", "team-it"), ("agents", "team", "agent-sre", "person-sam")]:
        try:
            registry.set_link(tx, *args)
        except registry.NotFound:
            continue
        raise AssertionError(f"accepted {args}")

    # A new branch built from scratch resolves like the seeded ones.
    def add(kind, **values):
        node_id = registry.new_id(kind)
        registry.save(tx, kind, node_id, {"name": kind, **values}, create=True)
        return node_id

    team = add("teams")
    person = add("people", title="Lead", team=team)
    dependency = add("dependencies", team=team)
    outcome = add("outcomes", criticality="P3", sla_min=90, owner=person, dependencies=[dependency, "dep-crm"])
    agent = add("agents", team=team)
    add("decision-types", agent=agent, policy=add("policies", approver=person), outcomes=[outcome], evidence=[])
    for source in (dependency, agent):
        r = resolve(tx, add("failure-modes", source=source))
        assert ([o["id"] for o in r["outcomes"]], r["responder"]["id"], r["sla_min"]) == ([outcome], team, 90), r

    # Editing replaces the listed links and keeps the rest.
    registry.save(tx, "failure-modes", "fm-dw", {"name": "Renamed", "source": "dep-crm"})
    r = resolve(tx, "fm-dw")
    assert (r["failure"]["name"], r["source"]["id"], r["playbook"]["id"]) == ("Renamed", "dep-crm", "playbook-dw"), r
    assert [s["id"] for s in r["route"]] == ["team-data", "person-tom"]
    try:
        registry.save(tx, "people", "person-sam", {"name": "Sam", "title": "x", "team": "person-tom"})
    except registry.NotFound:
        pass
    else:
        raise AssertionError("accepted a person as a team")

    tx.rollback()
# Incidents. Made-up failure ids avoid clashing with real open incidents.
routed["failure"]["id"], unrouted["failure"]["id"] = "check-routed", "check-unrouted"
with Session(engine) as session:
    # Hide real decisions and incidents inside this transaction.
    session.execute(text("DELETE FROM decisions"))
    session.execute(text("UPDATE incidents SET status = 'resolved'"))

    incident, created = open_incident(session, routed)
    assert created and (incident.status, incident.severity) == ("open", "P1")
    assert incident.sla_deadline - incident.opened_at == timedelta(minutes=120 / DEMO_CLOCK)
    assert [e["message"] for e in to_dict(incident)["timeline"]] == [
        "Incident opened: Data Warehouse stale (over 6h)", "Paged L1: Data",
        "Asked Tom Weber to approve: Re-run ingestion, freeze downstream jobs",
    ]

    again, created = open_incident(session, routed)
    assert not created and again.id == incident.id and len(again.events) == 3

    def at(incident, minutes):
        return incident.opened_at + timedelta(minutes=minutes / DEMO_CLOCK)

    def kinds(incident):
        return [e.kind for e in incident.events[3:]]

    def refused(error, action, *args):
        try:
            action(*args)
        except error:
            return True
        return False

    # Escalates once at 20 min, then stops. Only the approver can approve, once.
    advance(incident, at(incident, 19))
    assert kinds(incident) == []
    advance(incident, at(incident, 20))
    advance(incident, at(incident, 21))
    assert kinds(incident) == ["escalated"]
    assert refused(NotApprover, approve, incident, "person-maya", None, at(incident, 30))
    approve(incident, "person-tom", None, at(incident, 30))
    assert refused(Conflict, approve, incident, "person-tom", None, at(incident, 31))

    # The 45 min playbook ends at 75. A very late tick still counts that as inside the 120 min SLA.
    advance(incident, at(incident, 74))
    assert incident.status == "recovering"
    advance(incident, at(incident, 500))
    assert (incident.status, incident.sla_met) == ("resolved", True)
    assert kinds(incident) == ["escalated", "approved", "recovering", "resolved", "sla_met"]
    assert incident.events[-1].message == "SLA met: recovered in 75 min, limit 120 min"
    assert refused(Conflict, resolve_manually, incident, "Tom Weber", at(incident, 501))
    session.flush()

    # Once resolved, the same failure opens a new incident. Approval stops escalation; late recovery misses.
    after, created = open_incident(session, routed)
    assert created and after.id != incident.id
    approve(after, "person-tom", "go", at(after, 10))
    advance(after, at(after, 30))
    assert kinds(after) == ["approved", "recovering"]
    resolve_manually(after, "Tom Weber", at(after, 121))
    assert after.sla_met is False and after.events[-1].kind == "sla_missed"

    fallback, _ = open_incident(session, unrouted)
    assert fallback.events[-1].message == "No escalation path. Paged owning team RevOps as fallback"
    assert refused(Conflict, approve, fallback, "person-maya", None, at(fallback, 1))

    for change in ("UPDATE incident_events SET message = 'x'", "DELETE FROM incident_events"):
        try:
            with session.begin_nested():
                session.execute(text(change))
        except DBAPIError as e:
            assert "append-only" in str(e), e
        else:
            raise AssertionError(f"timeline allowed: {change}")
    # Decisions. Start again with only the sample ones and no active incident.
    session.execute(text("UPDATE incidents SET status = 'resolved'"))
    session.expire_all()
    seed_decisions(session, types)
    seed_decisions(session, types)  # must not add them twice
    now = datetime.now(timezone.utc)
    by_id = {d.id: d for d in session.query(Decision)}
    assert sorted(by_id) == [1035, 1036, 1037, 1039, 1041, 1042]
    assert decisions.risky_approvals(session, types, now) == []

    def decide(id_, verdict, person):
        decisions.decide(session, types, by_id[id_], verdict, person, None, now)

    def proposal(type_id, agent_id, evidence):
        return decisions.propose(session, types, type_id, agent_id, "x", 0.9, evidence, now)

    assert refused(NotApprover, decide, 1042, "approved", "person-maya")
    assert refused(Conflict, decide, 1037, "approved", "person-daniel")  # policy has no approver

    # An incident on the same outcome pauses approval, not rejection, until it is resolved.
    incident, _ = open_incident(session, routed)
    assert [e.message for e in incident.events if e.kind == "paused"] == [
        "Paused decision D-1041 (Data deletion)", "Paused decision D-1042 (Discount approval)",
    ]
    assert refused(Conflict, decide, 1042, "approved", "person-nina")
    decide(1041, "rejected", "person-arjun")
    resolve_manually(incident, "Tom Weber", now)
    session.flush()
    decide(1042, "approved", "person-nina")
    assert refused(Conflict, decide, 1042, "rejected", "person-nina")
    session.flush()

    # 0.58 confidence and no competitor quote: allowed, but flagged for 30 days.
    risky = decisions.risky_approvals(session, types, now)
    assert [g["node"]["name"][:6] for g in risky] == ["D-1042"], risky
    assert decisions.risky_approvals(session, types, now + timedelta(days=31)) == []

    assert proposal("decision-rollback", "agent-sre", ["evidence-error-rate"]).id > 1042
    assert refused(decisions.InvalidDecision, proposal, "decision-nope", "agent-sre", [])
    assert refused(decisions.InvalidDecision, proposal, "decision-rollback", "agent-pricing", [])
    assert refused(decisions.InvalidDecision, proposal, "decision-rollback", "agent-sre", ["evidence-win-loss"])
    session.rollback()

print("seed, gap rules, registry, incidents and decisions ok")
