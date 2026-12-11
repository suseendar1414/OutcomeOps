"""Check the example org, gap rules, registry, incidents and decisions. Everything is rolled back, so live data is untouched.

docker compose -f deploy/docker-compose.yml exec api python -m outcomeops.check
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from . import analytics, decisions, registry
from .db import engine, graph
from .gaps import scan
from .incidents import (
    DEMO_CLOCK, Conflict, NotApprover, advance, approve, open_incident, resolve, resolve_manually, to_dict,
)
from .schemas import Proposal

EXAMPLE = Path(__file__).with_name("example_org.yaml").read_text()

COUNTS = {"Team": 7, "Person": 11, "Agent": 5, "Outcome": 4, "Dependency": 6, "FailureMode": 5}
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
    assert (result["checks"], result["coverage"]) == (38, 87), result

    for failure, want in ANSWERS.items():
        assert answers(tx, failure) == want, f"{failure}: got {answers(tx, failure)}"
    assert resolve(tx, "fm-nope") is None
    routed, unrouted = resolve(tx, "fm-dw"), resolve(tx, "fm-contract")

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

    # Decisions, judged against the example org's policies. Postgres is rolled back too.
    tx.run("MATCH (n) DETACH DELETE n").consume()
    load(tx)
    now = datetime.now(timezone.utc)
    BOTH = {
        "discount": ["win_loss_history", "competitor_quote"], "deletion": ["verified_identity", "request_record"],
        "rollback": ["error_rate_graph", "deploy_diff"], "grant": ["manager_request", "role_catalogue_match"],
    }
    AGENTS = {"discount": "agent-pricing", "deletion": "agent-privacy", "rollback": "agent-sre", "grant": "agent-access"}

    with Session(engine) as pg:
        # Sequences don't roll back. This one shadows the real one, so the check uses up no decision numbers.
        pg.execute(text("CREATE TEMP SEQUENCE decision_numbers"))
        pg.execute(text("UPDATE incidents SET status = 'resolved'"))

        def proposal(kind="discount", value=None, subject="acme", **changes):
            return Proposal.model_validate({
                "decision_type_id": kind, "agent_id": AGENTS[kind], "summary": "x", "confidence": 0.9, "value": value,
                "subject": subject and {"kind": "customer", "external_id": subject}, "evidence": BOTH[kind], **changes,
            })

        def propose(*args, at=now, **changes):
            return decisions.propose(pg, tx, proposal(*args, **changes), at)[0]

        def decide(decision, verdict, person):
            return decisions.decide(pg, tx, decision["id"], verdict, person, None, now)

        # Two teams' agents share one limit of 30 per customer. Preflight agrees and records nothing.
        first = propose(value=18)
        assert (first["status"], first["decided_by"], first["approver"]["id"]) == ("approved", "policy", "person-nina")
        ahead = decisions.preflight(tx, proposal(value=15, agent_id="agent-renewals"), {}, now)
        second = propose(value=15, agent_id="agent-renewals")
        assert (ahead["verdict"], second["status"]) == ("escalate", "pending")
        assert ahead["reasons"] == second["reasons"] == [
            "acme would reach 33 percent in 30 days, over the limit of 30. Already proposed by Pricing Agent (RevOps)"
        ], second["reasons"]
        assert [n["id"] for n in ahead["notify"]] == ["person-nina", "person-maya"]  # approver, then the other team's lead
        assert ahead["context"]["exposure"]["decisions"] == [first["id"]]

        # What one agent touched, who to tell, and where things are stuck.
        radius = analytics.blast_radius(tx, {}, "agent-renewals")
        assert [d["id"] for d in radius["decisions"]] == [second["id"]] and [t["id"] for t in radius["teams"]] == ["team-success"]
        assert [(s["id"], s["decisions"]) for s in radius["subjects"]] == [("customer:acme", 1)]
        assert [p["id"] for p in radius["tell"]] == ["person-maya", "person-omar"]  # outcome owner, team lead
        stuck = analytics.bottlenecks(tx, now + timedelta(minutes=10 / DEMO_CLOCK))
        assert [(p["id"], p["escalated"], p["total"]) for p in stuck["policies"]] == [("policy-discount", 1, 2)]
        assert [[t["id"] for t in c["teams"]] + [c["count"]] for c in stuck["collisions"]] == [["team-revops", "team-success", 1]]
        [nina] = stuck["approvers"]
        assert (nina["id"], nina["waiting"], round(nina["longest_wait_min"]), nina["decided"]) == ("person-nina", 1, 10, 0)

        # Pending counts towards the limit, rejected doesn't; other customers and old decisions don't either.
        assert propose(value=1)["status"] == "pending"
        assert propose(value=12, subject="other")["status"] == "approved"
        assert propose(value=18, subject="other")["status"] == "approved"  # exactly 30
        assert propose(value=0.1, subject="other")["status"] == "pending"
        assert propose(value=20, subject="old", at=now - timedelta(days=31))["status"] == "approved"
        assert propose(value=20, subject="old")["status"] == "approved"
        third = propose(value=21, subject="third")
        assert third["reasons"] == ["21 percent is over the limit of 20 per decision"], third["reasons"]
        refused(NotApprover, decide, third, "approved", "person-maya")
        assert decide(third, "rejected", "person-nina")["status"] == "rejected"
        assert analytics.bottlenecks(tx, now)["approvers"][0]["decided"] == 1
        refused(Conflict, decide, third, "approved", "person-nina")
        assert propose(value=20, subject="third")["status"] == "approved"

        # Blocked: the agent can fix these, or nobody could approve.
        for kwargs, reason in [
            ({"value": 5, "evidence": ["win_loss_history"]}, "Missing evidence: competitor_quote"),
            ({}, "The policy limits percent, so the decision must state its value"),
            ({"value": 5, "subject": None}, "must name its subject"),
            ({"kind": "grant", "confidence": 0.5}, "the policy finds nobody who can approve it"),
        ]:
            blocked = propose(**kwargs)
            assert blocked["status"] == "blocked" and any(reason in x for x in blocked["reasons"]), blocked["reasons"]
        assert propose("grant")["status"] == "approved"  # within the rules, so it needs no approver
        refused(Conflict, decide, blocked, "approved", "person-daniel")

        # Invalid proposals record nothing.
        for kwargs in [{"agent_id": "agent-sre"}, {"outcome_id": "outcome-gdpr"}, {"evidence": ["tea_leaves"]}, {"invokes": ["nope"]}]:
            refused(decisions.InvalidDecision, lambda: propose(value=5, subject="invalid", **kwargs))
            refused(decisions.InvalidDecision, lambda: decisions.preflight(tx, proposal(value=5, **kwargs), {}, now))
        refused(decisions.InvalidDecision, propose, "deletion", 5)  # has no value field
        refused(ValueError, proposal, "discount", -20)

        # An approver rule follows the owner links as they are now.
        low = propose("deletion", confidence=0.5, subject="a1")
        assert (low["status"], low["approver"]["id"]) == ("pending", "person-arjun")
        registry.set_link(tx, "outcomes", "owner", "outcome-gdpr", "person-sam")
        refused(NotApprover, decide, low, "approved", "person-arjun")

        # An incident on the outcome holds approvals, not rejections, and stops automatic ones.
        pending = decisions.pending_on(tx, ["outcome-gdpr"])
        assert pending == [(low["id"], "Data deletion")], pending
        incident, _ = open_incident(pg, {**routed, "failure": {"id": "check-decisions", "name": "x"}}, pending)
        assert incident.events[-1].message == f"Paused decision {low['id']} (Data deletion)"
        assert "Paused" in refused(Conflict, decide, low, "approved", "person-sam")
        held = propose("deletion", subject="a2")
        assert (held["status"], held["paused_by_incident"]) == ("pending", incident.id)
        assert decide(held, "rejected", "person-sam")["status"] == "rejected"
        resolve_manually(incident, "x", now)
        pg.flush()
        assert decide(low, "approved", "person-sam")["status"] == "approved"

        # Policies that aren't gated only log. Going ahead on weak grounds is flagged for 30 days.
        logged = propose("rollback", evidence=[], confidence=0.2)
        assert (logged["status"], logged["reasons"]) == ("logged", [])
        assert [g["node"]["name"].split(":")[0] for g in decisions.risky_approvals(tx, now)] == [low["id"], logged["id"]]
        assert decisions.risky_approvals(tx, now + timedelta(days=31)) == []

        # Shadow mode: the logged rollback would have been blocked. Turning blocking on makes that happen for real.
        report = decisions.shadow(tx, pg, "policy-change")
        assert (report["checked"], report["block"], report["escalate"], report["allow"]) == (1, 1, 0, 0), report
        assert [(i["id"], i["reasons"]) for i in report["items"]] == [
            (logged["id"], ["Missing evidence: error_rate_graph, deploy_diff", "Confidence 0.2 is below the minimum of 0.7"]),
        ], report
        registry.set_policy_gated(tx, "policy-change", True)
        assert propose("rollback", evidence=[], confidence=0.2)["status"] == "blocked"
        assert decisions.shadow(tx, pg, "policy-change")["checked"] == 1  # only logged decisions are replayed

        # A subject's page shows its running total against today's policy.
        acme = decisions.subject(tx, {}, "customer:acme", now)
        [total] = acme["totals"]
        assert (total["total"], total["limit"], len(total["decisions"])) == (34, 30, 3), total
        assert len(acme["decisions"]) > 3 and decisions.subject(tx, {}, "customer:nope", now) is None

        # A retried request counts once. Old decisions keep the policy version that judged them.
        a, created = decisions.propose(pg, tx, proposal(value=2, subject="retry", request_id="r1"), now)
        b, again = decisions.propose(pg, tx, proposal(value=2, subject="retry", request_id="r1"), now)
        assert (created, again, a["id"]) == (True, False, b["id"])
        registry.set_policy_approver(tx, "policy-discount", "outcome_owner")
        listed = {d["id"]: d for d in decisions.read(tx, {})}
        assert (listed[a["id"]]["policy"]["version"], propose(value=1, subject="v2")["policy"]["version"]) == (1, 2)
        assert listed[second["id"]]["approver"]["id"] == "person-maya"  # rerouted by the new rule

        # Each policy version answers for its own decisions. Rejected and blocked ones touched nothing.
        v1, v2 = (analytics.blast_radius(tx, {}, f"policy-discount@{n}") for n in (1, 2))
        assert [len(v["decisions"]) for v in (v1, v2)] == [10, 1], [len(v["decisions"]) for v in (v1, v2)]
        assert v1["statuses"]["rejected"] == 1 and v1["statuses"]["blocked"] == 3 and third["id"] not in str(v1["decisions"])
        assert [(v["version"], v["current"]) for v in v1["policy_versions"]] == [(2, True), (1, False)]
        assert len(analytics.blast_radius(tx, {}, "policy-discount")["decisions"]) == 11
        for node_id, relies in [("dep-idp", 2), ("team-data", 2), ("person-sam", 2), ("outcome-deal", 1)]:
            assert len(analytics.blast_radius(tx, {}, node_id)["outcomes"]) == relies, node_id
        assert analytics.blast_radius(tx, {}, "nope") is None

        # Raw payloads stay out of the graph and the log.
        secret = propose(value=1, subject="blob", invokes=["dep-crm"], evidence=[{"kind": "win_loss_history", "payload": {"t": "SECRET"}}, "competitor_quote"])
        pg.flush()
        shown = decisions.detail(tx, {}, secret["id"])
        assert [bool(e["blob_ref"]) for e in shown["evidence_items"]] == [False, True] and "SECRET" not in str(shown)
        assert (shown["invokes"][0]["id"], shown["rules"]["max_value"]) == ("dep-crm", 20), shown
        assert pg.scalar(text("SELECT payload->>'t' FROM evidence_blobs ORDER BY created_at DESC, blob_ref LIMIT 1")) == "SECRET"
        assert not pg.scalar(text("SELECT count(*) FROM decision_events WHERE detail::text LIKE '%SECRET%'"))
        pg.rollback()

    tx.rollback()
# Incidents. Made-up failure ids avoid clashing with real open incidents.
routed["failure"]["id"], unrouted["failure"]["id"] = "check-routed", "check-unrouted"
with Session(engine) as session:
    # Hide real incidents inside this transaction.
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

    for change in ("UPDATE incident_events SET message = 'x'", "DELETE FROM incident_events", "DELETE FROM decision_events"):
        try:
            with session.begin_nested():
                session.execute(text(change))
        except DBAPIError as e:
            assert "append-only" in str(e), e
        else:
            raise AssertionError(f"timeline allowed: {change}")
    session.rollback()

print("example org, gap rules, registry, incidents and decisions ok")
