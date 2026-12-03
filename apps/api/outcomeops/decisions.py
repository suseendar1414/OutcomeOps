from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from .incidents import Conflict, NotApprover
from .models import Decision, Incident

TYPES = (Path(__file__).parent / "cypher/decision_types.cypher").read_text()
LOW_CONFIDENCE = 0.7
RISKY_WINDOW = timedelta(days=30)


class InvalidDecision(Exception):
    """The proposal doesn't match what the graph allows."""


def load_types(tx):
    return {row["id"]: row for row in tx.run(TYPES).data()}


def _type_of(decision, types):
    return types.get(decision.type_id) or {  # type since removed from the graph
        "id": decision.type_id, "name": decision.type_id,
        "agents": [], "policy": None, "approver": None, "evidence": [], "outcomes": [],
    }


def _missing(decision, kind):
    return [e["name"] for e in kind["evidence"] if e["id"] not in decision.evidence]


def paused_types(session):
    """Decision types on hold, mapped to the active incident that affects their outcome."""
    active = session.scalars(select(Incident).where(Incident.status != "resolved").order_by(Incident.id.desc()))
    return {d["id"]: i.id for i in active for o in i.snapshot["outcomes"] for d in o["decisions"]}


def propose(session, types, type_id, agent_id, summary, confidence, evidence, now):
    kind = types.get(type_id)
    if kind is None:
        raise InvalidDecision("Unknown decision type")
    if agent_id not in [a["id"] for a in kind["agents"]]:
        raise InvalidDecision(f"This agent does not propose: {kind['name']}")
    unknown = set(evidence) - {e["id"] for e in kind["evidence"]}
    if unknown:
        raise InvalidDecision(f"Unknown evidence for {kind['name']}: {', '.join(sorted(unknown))}")
    decision = Decision(
        type_id=type_id, agent_id=agent_id, summary=summary, confidence=confidence,
        evidence=sorted(set(evidence)), status="pending", proposed_at=now,
    )
    session.add(decision)
    session.flush()
    return decision


def decide(session, types, decision, verdict, person_id, reason, now):
    """Approve or reject. Only the policy's current approver may."""
    approver = _type_of(decision, types)["approver"]
    if decision.status != "pending":
        raise Conflict(f"Decision is already {decision.status}")
    if approver is None:
        raise Conflict("This decision's policy has no approver")
    if person_id != approver["id"]:
        raise NotApprover(f"Only {approver['name']} can decide this")
    # Rejecting is always safe; approving waits until the incident is over.
    incident_id = paused_types(session).get(decision.type_id)
    if verdict == "approved" and incident_id:
        raise Conflict(f"Paused by incident {incident_id}")
    decision.status = verdict
    decision.decided_by = person_id
    decision.decided_at = now
    decision.reason = reason


def risky_approvals(session, types, now):
    """Recent approvals with low confidence or missing evidence, in the same shape as graph gaps."""
    recent = select(Decision).where(Decision.status == "approved", Decision.decided_at > now - RISKY_WINDOW)
    gaps = []
    for d in session.scalars(recent.order_by(Decision.id)):
        if d.confidence < LOW_CONFIDENCE or _missing(d, _type_of(d, types)):
            gaps.append({
                "rule": "risky_approval",
                "name": "Decision approved with low confidence or missing evidence",
                "severity": "medium",
                "fix": "Review this approval with the policy's approver",
                "node": {"id": d.type_id, "type": "Decision", "name": f"D-{d.id}: {d.summary}"},
            })
    return gaps


def to_dict(decision, types, paused):
    kind = _type_of(decision, types)
    fields = [
        "id", "agent_id", "summary", "confidence", "status", "proposed_at", "decided_by", "decided_at", "reason",
    ]
    return {
        **{f: getattr(decision, f) for f in fields},
        "type": {"id": kind["id"], "name": kind["name"]},
        "agent_name": next((a["name"] for a in kind["agents"] if a["id"] == decision.agent_id), decision.agent_id),
        "policy": kind["policy"],
        "approver": kind["approver"],
        "outcomes": kind["outcomes"],
        "low_confidence": decision.confidence < LOW_CONFIDENCE,
        "evidence": [{**e, "provided": e["id"] in decision.evidence} for e in kind["evidence"]],
        "paused_by_incident": paused.get(decision.type_id) if decision.status == "pending" else None,
    }
