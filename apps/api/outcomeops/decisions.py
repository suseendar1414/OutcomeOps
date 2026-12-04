import json
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from .incidents import Conflict, NotApprover
from .models import Decision, Incident

TYPES = (Path(__file__).parent / "cypher/decision_types.cypher").read_text()
RISKY_WINDOW = timedelta(days=30)


class InvalidDecision(Exception):
    """The proposal doesn't match what the graph allows."""


def load_types(tx):
    types = {row["id"]: row for row in tx.run(TYPES).data()}
    for kind in types.values():
        kind["rules"] = json.loads(kind["policy"].pop("rules")) if kind["policy"] else {}
    return types


def _type_of(decision, types):
    return types.get(decision.type_id) or {  # type since removed from the graph
        "id": decision.type_id, "name": decision.type_id,
        "agents": [], "policy": None, "rules": {}, "evidence_kinds": [], "outcomes": [],
    }


def _agent(decision, kind):
    return next((a for a in kind["agents"] if a["id"] == decision.agent_id), None)


def _approver(decision, kind):
    """Follow the policy's approver rule along the owner edges as they are now."""
    rule = kind["policy"] and kind["policy"]["approver"]
    if rule == "team_lead":
        agent = _agent(decision, kind)
        return agent and agent["lead"]
    if rule == "outcome_owner":
        # ponytail: first affected outcome, until decisions name the one they target
        return kind["outcomes"][0]["owner"] if kind["outcomes"] else None
    return kind["policy"] and kind["policy"]["person"]


def _missing(decision, kind):
    return [e for e in kind["rules"].get("required_evidence", []) if e not in decision.evidence]


def _low_confidence(decision, kind):
    return decision.confidence < kind["rules"].get("min_confidence", 0)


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
    unknown = set(evidence) - set(kind["evidence_kinds"])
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
    approver = _approver(decision, _type_of(decision, types))
    if decision.status != "pending":
        raise Conflict(f"Decision is already {decision.status}")
    if approver is None:
        raise Conflict("Nobody can approve this: its policy has no approver")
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
        kind = _type_of(d, types)
        if _low_confidence(d, kind) or _missing(d, kind):
            gaps.append({
                "rule": "risky_approval",
                "name": "Decision approved with low confidence or missing evidence",
                "severity": "medium",
                "fix": "Review this approval with the policy's approver",
                "node": {"id": d.type_id, "type": "DecisionType", "name": f"D-{d.id}: {d.summary}"},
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
        "agent_name": (_agent(decision, kind) or {"name": decision.agent_id})["name"],
        "policy": kind["policy"] and {k: kind["policy"][k] for k in ("id", "name", "version")},
        "approver": _approver(decision, kind),
        "low_confidence": _low_confidence(decision, kind),
        "evidence": decision.evidence,
        "missing_evidence": _missing(decision, kind),
        "paused_by_incident": paused.get(decision.type_id) if decision.status == "pending" else None,
    }
