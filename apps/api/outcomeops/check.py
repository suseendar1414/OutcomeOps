"""Check the example org, gap rules, registry, incidents and decisions. Everything is rolled back, so live data is untouched.

docker compose -f deploy/docker-compose.yml exec api python -m outcomeops.check
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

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

EXAMPLE = Path(__file__).with_name("example_org.yaml").read_text()

COUNTS = {"Team": 6, "Person": 10, "Agent": 4, "Outcome": 4, "Dependency": 6, "FailureMode": 5}
SEED_GAPS = {
    ("no_owning_team", "agent-access"),
    ("no_escalation_path", "fm-contract"),
    ("no_playbook", "fm-contract"),
    ("escalation_ends_at_team", "fm-pricing"),
    ("no_policy_approver", "grant"),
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


def load(tx, source=EXAMPLE):
    return registry.import_org(tx, registry.parse_org(source))


def refused(error, action, *args):
    try:
        action(*args)
    except error as e:
        return str(e)
    raise AssertionError(f"accepted {args}")


def found(tx):
    return {(g["rule"], g["node"]["id"]) for g in scan(tx)["gaps"]}


with graph, graph.session() as session, session.begin_transaction() as tx:
    tx.run("MATCH (n) DETACH DELETE n").consume()
    assert scan(tx) == {"coverage": None, "checks": 0, "gaps": []}
    load(tx)

    for label, want in COUNTS.items():
        got = tx.run(f"MATCH (n:{label}) RETURN count(n) AS n").single()["n"]
        assert got == want, f"{label}: expected {want}, got {got}"

    # Importing again changes nothing; one edit changes one thing.
    assert load(tx) == []
    assert [c[:2] for c in load(tx, EXAMPLE.replace("title: VP Sales", "title: CRO"))] == [("person-maya", "edited")]
    load(tx)

    # Changed rules need a higher version. The old version stays.
    looser = EXAMPLE.replace("max_value: 20", "max_value: 25")
    assert "higher version" in refused(registry.Invalid, load, tx, looser)
    v2 = looser.replace("name: Discount Policy\n    version: 1", "name: Discount Policy\n    version: 2")
    assert [c[:2] for c in load(tx, v2)] == [("policy-discount", "edited")]
    versions = tx.run("MATCH (:Policy {id: 'policy-discount'})-[:HAS_VERSION]->(v) RETURN v.version, v.rules ORDER BY v.version").values()
    assert [v for v, _ in versions] == [1, 2] and '"max_value": 20' in versions[0][1], versions
    assert "higher version" in refused(registry.Invalid, load, tx)
    assert registry.problems(tx) == []

    # Every mistake in a file is reported at once, by name.
    for source, want in [
        ("people: [{id: a, name: A, title: T}]\nteams: [{id: a, name: A}, {id: b, name: B, lead: nope}]",
         ["teams a: this id is used more than once", "teams b, lead: no Person with id nope"]),
        ("failure_modes: [{id: f, name: F, source: nope}]", ["failure_modes f, source: no Dependency or Agent with id nope"]),
        ("teams: [{id: person-maya, name: A}]", ["teams person-maya: this id already belongs to a Person"]),
    ]:
        message = refused(registry.Invalid, load, tx, source)
        assert message == "; ".join(want), message
    for source, want in [
        ("teams: [{id: t, name: T, leed: x}]", "teams t, leed: Extra inputs are not permitted"),
        ("teams: [{name: T}]", "teams #1, id: Field required"),
        ("- a\n- b", "file: "), ("a: &x [1]\nb: *x", "aliases"), ("a: [", "Not valid YAML"), (b"\xff\xfe\xff", "Not valid YAML"),
    ]:
        message = refused(registry.Invalid, registry.parse_org, source)
        assert want in message, message
    load(tx, "decision_types: [{id: rollback, name: Rollback}]\npolicies: [{id: p2, name: P2, governs: rollback, rules: {max_value: 1}}]")
    assert len(registry.problems(tx)) == 3, registry.problems(tx)  # two policies, unknown evidence, no value field

    tx.run("MATCH (n) DETACH DELETE n").consume()
    load(tx)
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
    tx.run("MATCH (:Dependency {id: 'dep-contract'})<-[r:OWNS_DEPENDENCY]-() DELETE r").consume()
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
        ("MATCH (:Outcome {id: 'outcome-deal'})<-[r:OWNS_OUTCOME]-() DELETE r",
         ("no_outcome_owner", "outcome-deal")),
        ("MATCH (o:Outcome {id: 'outcome-gdpr'}), (p:Person {id: 'person-sam'}) CREATE (o)<-[:OWNS_OUTCOME]-(p)",
         ("no_outcome_owner", "outcome-gdpr")),
        ("MATCH (:DecisionType {id: 'discount'})<-[r:GOVERNS]-() DELETE r",
         ("no_policy_approver", "discount")),
        ("MATCH (:Team {id: 'team-platform'})<-[r:LEADS_TEAM]-() DELETE r",  # its policy says team_lead
         ("no_policy_approver", "rollback")),
        ("MATCH (:FailureMode {id: 'fm-dw'})-[:RECOVERED_BY]->(p)-[r:APPROVER]->() SET p.id = 'playbook-dw' DELETE r",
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
        "MATCH (:FailureMode {id: 'fm-pricing'})-[:TRIGGERS]->(e), (p:Person {id: 'person-nina'}) "
        "CREATE (e)-[:ROUTES_TO {level: 2, after_min: 15}]->(p)"
    ).consume()
    assert ("escalation_ends_at_team", "fm-pricing") not in found(tx)

    # Fixing every seeded gap through the registry reaches 100%.
    tx.run("MATCH (n) DETACH DELETE n").consume()
    load(tx)
    registry.set_link(tx, "agents", "team", "agent-access", "team-people")
    registry.set_policy_approver(tx, "policy-least-privilege", "team_lead")
    registry.set_route(tx, "failure-modes", "fm-contract", [
        {"to": "team-revops", "after_min": 0}, {"to": "person-nina", "after_min": 15},
    ])
    before, after = registry.set_route(tx, "failure-modes", "fm-pricing", [
        {"to": "team-revops", "after_min": 0}, {"to": "person-maya", "after_min": 30},
    ])
    assert ([s["to"] for s in before], [s["to"] for s in after]) == (["team-revops"], ["team-revops", "person-maya"])
    registry.set_playbook(tx, "fm-contract", {"name": "Manual flow", "duration_min": 30, "approver": "person-nina"})
    assert (scan(tx)["coverage"], found(tx)) == (100, set())
    assert answers(tx, "fm-contract") == (["maya"], "team-revops", ["team-revops", "person-nina"], "nina", 240)

    # Links are replaced, not added to, and replaced routes and playbooks leave nothing behind.
    before, after = registry.set_link(tx, "outcomes", "owner", "outcome-deal", "person-sam")
    assert (before[0]["id"], after[0]["id"]) == ("person-maya", "person-sam") and found(tx) == set()
    registry.set_playbook(tx, "fm-contract", {"name": "Second", "duration_min": 20, "approver": "person-nina"})
    orphans = tx.run("MATCH (n:EscalationPath|Playbook) WHERE NOT EXISTS { (n)<--() } RETURN count(n) AS n").single()["n"]
    assert orphans == 0, orphans
    for args in [("agents", "team", "agent-nope", "team-it"), ("agents", "team", "agent-sre", "person-sam")]:
        refused(registry.NotFound, registry.set_link, tx, *args)

    # A new branch built from scratch resolves like the seeded ones.
    def add(kind, **values):
        node_id = registry.new_id(kind)
        registry.save(tx, kind, node_id, {"name": kind, **values}, create=True)
        return node_id

    team = add("teams", lead=None)
    person = add("people", title="Lead")
    dependency = add("dependencies", team=team)
    outcome = add("outcomes", criticality="P3", sla_min=90, owner=person, dependencies=[dependency, "dep-crm"])
    agent = add("agents", team=team)
    add("decision-types", agents=[agent], outcomes=[outcome], evidence_kinds=[], value_field=None)
    for source in (dependency, agent):
        r = resolve(tx, add("failure-modes", source=source))
        assert ([o["id"] for o in r["outcomes"]], r["responder"]["id"], r["sla_min"]) == ([outcome], team, 90), r

    # Editing replaces the listed links and keeps the rest.
    registry.save(tx, "failure-modes", "fm-dw", {"name": "Renamed", "source": "dep-crm"})
    r = resolve(tx, "fm-dw")
    assert (r["failure"]["name"], r["source"]["id"], r["playbook"]["duration_min"]) == ("Renamed", "dep-crm", 45), r
    assert [s["id"] for s in r["route"]] == ["team-data", "person-tom"]
    refused(registry.NotFound, registry.save, tx, "teams", "team-it", {"name": "IT", "lead": "team-data"})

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
    now = datetime.now(timezone.utc)
    for id_, type_id, agent_id, confidence, evidence, approved_by in [
        (1035, "discount", "agent-pricing", 0.81, ["win_loss_history", "competitor_quote"], "person-nina"),
        (1037, "grant", "agent-access", 0.64, ["role_catalogue_match"], None),
        (1039, "rollback", "agent-sre", 0.91, ["error_rate_graph", "deploy_diff"], None),
        (1041, "deletion", "agent-privacy", 0.97, ["verified_identity", "request_record"], None),
        (1042, "discount", "agent-pricing", 0.58, ["win_loss_history"], None),
    ]:
        session.add(Decision(
            id=id_, type_id=type_id, agent_id=agent_id, summary="x", confidence=confidence, evidence=evidence,
            status="approved" if approved_by else "pending", proposed_at=now,
            decided_by=approved_by, decided_at=now if approved_by else None,
        ))
    session.flush()
    by_id = {d.id: d for d in session.query(Decision)}
    assert decisions.risky_approvals(session, types, now) == []

    def decide(id_, verdict, person):
        decisions.decide(session, types, by_id[id_], verdict, person, None, now)

    def proposal(type_id, agent_id, evidence):
        return decisions.propose(session, types, type_id, agent_id, "x", 0.9, evidence, now)

    assert refused(NotApprover, decide, 1042, "approved", "person-maya")
    assert refused(Conflict, decide, 1037, "approved", "person-daniel")  # policy has no approver
    assert "Ravi Shah" in refused(NotApprover, decide, 1039, "approved", "person-lena")  # lead of the agent's team
    decide(1039, "approved", "person-ravi")

    # An incident on the same outcome pauses approval, not rejection, until it is resolved.
    incident, _ = open_incident(session, routed)
    assert [e.message for e in incident.events if e.kind == "paused"] == [
        "Paused decision D-1041 (Data deletion)", "Paused decision D-1042 (Discount approval)",
    ]
    assert refused(Conflict, decide, 1042, "approved", "person-nina")
    decide(1041, "rejected", "person-arjun")  # owner of the outcome
    resolve_manually(incident, "Tom Weber", now)
    session.flush()
    decide(1042, "approved", "person-nina")
    assert refused(Conflict, decide, 1042, "rejected", "person-nina")
    session.flush()

    # 0.58 confidence and no competitor quote: allowed, but flagged for 30 days.
    risky = decisions.risky_approvals(session, types, now)
    assert [g["node"]["name"][:6] for g in risky] == ["D-1042"], risky
    assert decisions.risky_approvals(session, types, now + timedelta(days=31)) == []

    assert proposal("rollback", "agent-sre", ["error_rate_graph"]).status == "pending"
    refused(decisions.InvalidDecision, proposal, "nope", "agent-sre", [])
    refused(decisions.InvalidDecision, proposal, "rollback", "agent-pricing", [])
    refused(decisions.InvalidDecision, proposal, "rollback", "agent-sre", ["win_loss_history"])
    session.rollback()

print("example org, gap rules, registry, incidents and decisions ok")
