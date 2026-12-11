"""Decisions proposed by agents: judged by their policy, recorded in the graph, logged in Postgres."""
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, text

from .incidents import Conflict, NotApprover
from .models import DecisionEvent, EvidenceBlob, Incident
from .schemas import Proposal

CYPHER = Path(__file__).parent / "cypher"
CONTEXT = (CYPHER / "proposal_context.cypher").read_text()
HISTORY = (CYPHER / "subject_history.cypher").read_text()
DECISIONS = (CYPHER / "decisions.cypher").read_text()

STATUS = {"allow": "approved", "escalate": "pending", "block": "blocked"}
TOOK_EFFECT = ("approved", "pending", "logged")  # pending counts too, or two could slip through together
RISKY_WINDOW = timedelta(days=30)


class InvalidDecision(Exception):
    """The proposal doesn't match what the graph allows."""


def paused_outcomes(session):
    """Outcomes hit by an active incident, mapped to the oldest such incident."""
    active = session.scalars(select(Incident).where(Incident.status != "resolved").order_by(Incident.id.desc()))
    return {o["id"]: i.id for i in active for o in i.snapshot["outcomes"]}


def _approver(rule, person, lead, owner):
    return {"team_lead": lead, "outcome_owner": owner}.get(rule, person)


def _running_total(history, type_id, window_days, now):
    """(total, the decisions in it) for one decision type on one subject."""
    since = now - timedelta(days=window_days)
    counted = [
        h for h in history
        if h["type_id"] == type_id and h["decision"]["status"] in TOOK_EFFECT
        and h["decision"]["value"] is not None and h["decision"]["proposed_at"] > since
    ]
    return round(sum(h["decision"]["value"] for h in counted), 6), counted


def _number(value):
    return f"{value:.10g}"


def evaluate(tx, p, paused, now, before=None, enforce=False):
    """Judge a proposal. Returns (answer for the agent, details for recording it).

    before: only count subject decisions proposed earlier (used when replaying). enforce: check even if the policy only logs.
    """
    row = tx.run(CONTEXT, type=p.decision_type_id, agent=p.agent_id).single()
    if row is None:
        raise InvalidDecision("Unknown decision type")
    kind, agent, policy = row["type"], row["agent"], row["policy"]
    if agent is None:
        raise InvalidDecision(f"This agent may not propose: {kind['name']}")
    outcome = next((o for o in row["outcomes"] if o["id"] == p.outcome_id), None)
    if p.outcome_id is None and len(row["outcomes"]) == 1:
        outcome = row["outcomes"][0]
    if outcome is None:
        choices = ", ".join(o["id"] for o in row["outcomes"]) or "none configured"
        raise InvalidDecision(f"Set outcome_id to an outcome that {kind['name']} affects: {choices}")
    given = {e.kind for e in p.evidence}
    unknown = given - set(kind["evidence_kinds"])
    if unknown:
        raise InvalidDecision(f"Unknown evidence for {kind['name']}: {', '.join(sorted(unknown))}")
    if p.value is not None and kind["value_field"] is None:
        raise InvalidDecision(f"{kind['name']} does not take a value")
    known = tx.run("MATCH (d:Dependency) WHERE d.id IN $ids RETURN d.id", ids=p.invokes).value()
    if set(p.invokes) - set(known):
        raise InvalidDecision(f"Unknown dependencies: {', '.join(sorted(set(p.invokes) - set(known)))}")

    rules = json.loads(policy["rules"]) if policy else {}
    gated = enforce or policy is None or policy["gated"]
    unit = kind["value_field"]
    missing = [e for e in rules.get("required_evidence", []) if e not in given]
    low = p.confidence < rules.get("min_confidence", 0)
    cumulative, history, exposure = rules.get("cumulative"), [], None
    block, escalate, notify, collides_with = [], [], [], []

    if policy is None:
        block.append(f"No policy governs {kind['name']}")
    if gated:  # decisions under other policies are only logged, so skip the traversal
        if p.subject:
            history = tx.run(HISTORY, subject=p.subject.id).data()
            if before is not None:
                history = [h for h in history if h["decision"]["proposed_at"] < before]
        if missing:
            block.append(f"Missing evidence: {', '.join(missing)}")
        if p.value is None and ("max_value" in rules or cumulative):
            block.append(f"The policy limits {unit}, so the decision must state its value")
        if cumulative and p.subject is None:
            block.append("The policy limits the total per subject, so the decision must name its subject")
        if low:
            escalate.append(f"Confidence {_number(p.confidence)} is below the minimum of {_number(rules['min_confidence'])}")
        if p.value is not None and p.value > rules.get("max_value", p.value):
            escalate.append(f"{_number(p.value)} {unit} is over the limit of {_number(rules['max_value'])} per decision")
        if cumulative and p.value is not None and p.subject:
            before, counted = _running_total(history, kind["id"], cumulative["window_days"], now)
            total = round(before + p.value, 6)
            exposure = {
                "before": before, "after": total, "limit": cumulative["max_total"],
                "window_days": cumulative["window_days"], "decisions": [h["decision"]["id"] for h in counted],
            }
            if total > cumulative["max_total"]:
                collides_with = exposure["decisions"]
                who = ", ".join(sorted({f"{h['agent_name']} ({h['team'] or 'no team'})" for h in counted}))
                escalate.append(
                    f"{p.subject.external_id} would reach {_number(total)} {unit} in {cumulative['window_days']} days, "
                    f"over the limit of {_number(cumulative['max_total'])}" + (f". Already proposed by {who}" if who else "")
                )
                notify += [h["lead"] for h in counted if h["lead"] and h["agent_id"] != agent["id"]]
        if outcome["id"] in paused:
            escalate.append(f"On hold: incident {paused[outcome['id']]} affects {outcome['name']}")

    approver = policy and _approver(policy["approver"], policy["person"], agent["lead"], outcome["owner"])
    if escalate and not approver:
        block.append("It needs approval, and the policy finds nobody who can approve it")
    verdict = "block" if block else "escalate" if escalate else "allow"
    if verdict == "escalate":
        notify.insert(0, approver)
    elif verdict == "block" and outcome["owner"]:
        notify.append(outcome["owner"])

    answer = {
        "verdict": verdict,
        "reasons": block + escalate,
        "gated": gated,
        "policy": policy and {k: policy[k] for k in ("id", "name", "version")},
        "approver": approver if verdict == "escalate" else None,
        "notify": list({n["id"]: n for n in notify}.values()),
        "context": {
            "outcome": outcome,
            "exposure": exposure,
            "prior_decisions": [
                {
                    **h["decision"], "proposed_at": h["decision"]["proposed_at"],
                    "type": h["type_name"], "agent": h["agent_name"],
                }
                for h in history[:10]
            ],
        },
    }
    return answer, {
        "status": STATUS[verdict] if gated else "logged",
        "missing_evidence": missing,
        "low_confidence": low,
        "version_id": policy and policy["version_id"],
        "policy_version": policy and policy["version"],
        "outcome_id": outcome["id"],
        "collides_with": collides_with,
    }


def preflight(tx, proposal, paused, now):
    return evaluate(tx, proposal, paused, now)[0]


def shadow(tx, pg, policy_id):
    """Run what a logged-only policy recorded through its current rules, as if blocking were on. Writes nothing.

    Each decision is judged with only the decisions before it counted, as it would have been then. Paused
    outcomes are ignored, because past incidents are not replayed. Returns the ones it would have stopped or held.
    """
    logged = pg.scalars(
        select(DecisionEvent).where(
            DecisionEvent.kind == "logged", DecisionEvent.detail["policy"]["id"].astext == policy_id
        ).order_by(DecisionEvent.id)
    ).all()
    items = []
    for event in logged:
        proposal = Proposal.model_validate(event.detail["proposal"])
        try:
            answer = evaluate(tx, proposal, {}, event.at, before=event.at, enforce=True)[0]
            verdict, reasons = answer["verdict"], answer["reasons"]
        except InvalidDecision as exc:  # the type, agent or outcome has changed since it was logged
            verdict, reasons = "unchecked", [str(exc)]
        items.append({
            "id": event.decision_id, "at": event.at, "summary": proposal.summary, "agent": proposal.agent_id,
            "type": proposal.decision_type_id, "verdict": verdict, "reasons": reasons,
        })
    counts = Counter(i["verdict"] for i in items)
    return {
        "policy_id": policy_id,
        "checked": len(items),
        **{v: counts[v] for v in ("block", "escalate", "allow", "unchecked")},
        "items": [i for i in items if i["verdict"] != "allow"],
    }


def propose(session, tx, p, now):
    """Judge and record a decision. Returns (decision, created); a retried request_id creates nothing."""
    request_key = p.request_id and f"{p.agent_id}:{p.request_id}"
    if p.subject:
        # Write-lock the subject, so its decisions are judged one at a time and can't jointly pass a limit.
        tx.run(
            "MERGE (s:Subject {id: $id}) ON CREATE SET s.kind = $kind, s.external_id = $external SET s.id = s.id",
            id=p.subject.id, kind=p.subject.kind.lower(), external=p.subject.external_id,
        ).consume()
    if request_key:
        earlier = tx.run("MATCH (x:Decision {request_key: $key}) RETURN x.id AS id", key=request_key).single()
        if earlier:
            return read(tx, paused_outcomes(session), [earlier["id"]])[0], False

    paused = paused_outcomes(session)
    answer, record = evaluate(tx, p, paused, now)
    number = session.scalar(text("SELECT nextval('decision_numbers')"))
    decision_id, status = f"D-{number}", record["status"]
    decided = status != "pending"
    tx.run(
        "MATCH (a:Agent {id: $agent}), (d:DecisionType {id: $type}), (o:Outcome {id: $outcome}) "
        "CREATE (a)-[:PROPOSES]->(x:Decision)-[:OF_TYPE]->(d), (x)-[:TARGETS_OUTCOME]->(o) SET x = $props",
        agent=p.agent_id, type=p.decision_type_id, outcome=record["outcome_id"],
        props={
            "id": decision_id, "number": number, "request_key": request_key, "summary": p.summary, "value": p.value,
            "confidence": p.confidence, "status": status, "reasons": answer["reasons"],
            "policy_version": record["policy_version"], "evidence": sorted({e.kind for e in p.evidence}),
            "missing_evidence": record["missing_evidence"], "low_confidence": record["low_confidence"],
            "proposed_at": now, "decided_at": now if decided else None, "decided_by": "policy" if decided else None,
        },
    ).consume()

    def link(rel, label, ids):
        tx.run(
            f"MATCH (x:Decision {{id: $id}}), (t:{label}) WHERE t.id IN $ids CREATE (x)-[:{rel}]->(t)",
            id=decision_id, ids=ids,
        ).consume()

    link("EVALUATED_BY", "PolicyVersion", [record["version_id"]] if record["version_id"] else [])
    link("ON_SUBJECT", "Subject", [p.subject.id] if p.subject else [])
    link("INVOKES", "Dependency", p.invokes)
    link("COLLIDES_WITH", "Decision", record["collides_with"])
    for e in p.evidence:
        blob_ref = None
        if e.payload is not None:
            blob_ref = uuid4().hex
            session.add(EvidenceBlob(blob_ref=blob_ref, created_at=now, payload=e.payload))
        tx.run(
            "MATCH (x:Decision {id: $id}) CREATE (x)-[:CITES_EVIDENCE]->"
            "(:Evidence {id: $evidence, kind: $kind, summary: $summary, blob_ref: $blob})",
            id=decision_id, evidence=uuid4().hex, kind=e.kind, summary=e.summary, blob=blob_ref,
        ).consume()

    proposal = p.model_dump(mode="json", exclude={"type": True, "evidence": {"__all__": {"payload"}}})
    _log(session, decision_id, now, status, p.agent_id, {
        "proposal": proposal, "verdict": answer["verdict"], "reasons": answer["reasons"], "policy": answer["policy"],
        "exposure": answer["context"]["exposure"],
    })
    return {**read(tx, paused, [decision_id])[0], "verdict": answer["verdict"], "notify": answer["notify"]}, True


def _log(session, decision_id, at, kind, actor, detail):
    session.add(DecisionEvent(decision_id=decision_id, at=at, kind=kind, actor=actor, detail=detail))


def decide(session, tx, decision_id, verdict, person_id, reason, now):
    """Approve or reject a pending decision. None if it doesn't exist."""
    tx.run("MATCH (x:Decision {id: $id}) SET x.id = x.id", id=decision_id).consume()  # lock it
    paused = paused_outcomes(session)
    found = read(tx, paused, [decision_id])
    if not found:
        return None
    [decision] = found
    if decision["status"] != "pending":
        raise Conflict(f"Decision is already {decision['status']}")
    if decision["approver"] is None:
        raise Conflict("The policy finds nobody who can approve this")
    if person_id != decision["approver"]["id"]:
        raise NotApprover(f"Only {decision['approver']['name']} can decide this")
    # Rejecting is always safe; approving waits until the incident is over.
    if verdict == "approved" and decision["paused_by_incident"]:
        raise Conflict(f"Paused by incident {decision['paused_by_incident']}")
    tx.run(
        "MATCH (x:Decision {id: $id}), (p:Person {id: $person}) "
        "SET x.status = $status, x.decided_by = $person, x.decided_at = $now, x.reason = $reason "
        "FOREACH (_ IN CASE $status WHEN 'approved' THEN [1] ELSE [] END | CREATE (x)-[:APPROVED_BY]->(p))",
        id=decision_id, person=person_id, status=verdict, now=now, reason=reason,
    ).consume()
    _log(session, decision_id, now, verdict, person_id, {"reason": reason})
    return read(tx, paused, [decision_id])[0]


def read(tx, paused, ids=None, subject_id=None, status=None):
    """Decisions as the API shows them, filtered by whatever is given. At most 200, pending first in line."""
    result = []
    for row in tx.run(DECISIONS, ids=ids, subject=subject_id, status=status):
        x, agent, outcome = dict(row["decision"]), row["agent"], row["outcome"]
        pending = x["status"] == "pending"
        result.append({
            **{k: x.get(k) for k in (
                "id", "summary", "value", "confidence", "low_confidence", "evidence", "missing_evidence",
                "status", "reasons", "decided_by", "reason",
            )},
            "proposed_at": x["proposed_at"],
            "decided_at": x["decided_at"] if x.get("decided_at") else None,
            "type": row["type"],
            "agent_id": agent["id"],
            "agent_name": agent["name"],
            "outcome": {"id": outcome["id"], "name": outcome["name"]},
            "subject": row["subject"],
            "policy": row["policy"],
            "approver": _approver(row["approver_rule"], row["approver_person"], agent["lead"], outcome["owner"]),
            "paused_by_incident": paused.get(outcome["id"]) if pending else None,
        })
    return result


def detail(tx, paused, decision_id):
    """One decision with its evidence and the rules that judged it. None if it doesn't exist."""
    found = read(tx, paused, [decision_id])
    if not found:
        return None
    extra = tx.run(
        "MATCH (x:Decision {id: $id}) RETURN "
        "COLLECT { MATCH (x)-[:CITES_EVIDENCE]->(e) RETURN e {.kind, .summary, .blob_ref} AS item ORDER BY e.kind } AS evidence, "
        "COLLECT { MATCH (x)-[:INVOKES]->(d) RETURN d {.id, .name} AS item ORDER BY d.name } AS invokes, "
        "head([(x)-[:EVALUATED_BY]->(v) | v.rules]) AS rules", id=decision_id,
    ).single()
    return {
        **found[0],
        "evidence_items": [{k: e.get(k) for k in ("kind", "summary", "blob_ref")} for e in extra["evidence"]],
        "invokes": extra["invokes"],
        "rules": extra["rules"] and json.loads(extra["rules"]),
    }


def subject(tx, paused, subject_id, now):
    """A subject, every decision on it and where it stands against today's limits. None if unknown."""
    row = tx.run("MATCH (s:Subject {id: $id}) RETURN s {.id, .kind, .external_id} AS subject", id=subject_id).single()
    if row is None:
        return None
    history = tx.run(HISTORY, subject=subject_id).data()
    totals = []
    for kind in tx.run(
        "MATCH (d:DecisionType)<-[:GOVERNS]-(p:Policy)-[:CURRENT]->(v) WHERE d.id IN $types AND v.gated "
        "RETURN d.id AS id, d.name AS name, d.value_field AS unit, v.name AS policy, v.rules AS rules ORDER BY name",
        types=list({h["type_id"] for h in history}),
    ):
        cumulative = json.loads(kind["rules"]).get("cumulative")
        if cumulative:
            total, counted = _running_total(history, kind["id"], cumulative["window_days"], now)
            totals.append({
                "type": {"id": kind["id"], "name": kind["name"]}, "unit": kind["unit"], "policy": kind["policy"],
                "total": total, "limit": cumulative["max_total"], "window_days": cumulative["window_days"],
                "decisions": [h["decision"]["id"] for h in counted],
            })
    return {**row["subject"], "totals": totals, "decisions": read(tx, paused, subject_id=subject_id)}


def pending_on(tx, outcome_ids):
    """[(id, type name)] of pending decisions that target any of these outcomes."""
    return [tuple(row) for row in tx.run(
        "MATCH (o:Outcome)<-[:TARGETS_OUTCOME]-(x:Decision {status: 'pending'})-[:OF_TYPE]->(d) WHERE o.id IN $ids "
        "RETURN x.id, d.name ORDER BY x.number", ids=outcome_ids,
    ).values()]


def risky_approvals(tx, now):
    """Recent decisions that went ahead on low confidence or missing evidence, in the shape of graph gaps."""
    rows = tx.run(
        "MATCH (x:Decision)-[:OF_TYPE]->(d) WHERE x.status IN ['approved', 'logged'] AND x.decided_at > $since "
        "AND (x.low_confidence OR size(x.missing_evidence) > 0) "
        "RETURN d.id AS type_id, x.id + ': ' + x.summary AS name ORDER BY x.number", since=now - RISKY_WINDOW,
    )
    return [{
        "rule": "risky_approval",
        "name": "Decision went ahead with low confidence or missing evidence",
        "severity": "medium",
        "fix": "Review this decision with the policy's approver",
        "node": {"id": row["type_id"], "type": "DecisionType", "name": row["name"]},
    } for row in rows]
