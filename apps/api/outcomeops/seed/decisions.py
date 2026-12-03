from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text

from ..models import Decision

# id, type, agent, summary, confidence, evidence, approved by (None = pending), hours ago
DEMO_DECISIONS = [
    (1035, "decision-discount", "agent-pricing", "12% discount, Northwind expansion", 0.81,
     ["evidence-win-loss", "evidence-competitor-quote"], "person-nina", 50),
    (1036, "decision-deletion", "agent-privacy", "Delete account #87110", 0.88,
     ["evidence-verified-identity", "evidence-request-record"], "person-arjun", 44),
    (1037, "decision-grant", "agent-access", "Grant Finance-Admin to new hire J. Silva", 0.64,
     ["evidence-role-match"], None, 30),
    (1039, "decision-rollback", "agent-sre", "Roll back checkout v2.41 to v2.40", 0.91,
     ["evidence-error-rate", "evidence-deploy-diff"], "person-ravi", 22),
    (1041, "decision-deletion", "agent-privacy", "Delete account #88231 (request is 14 days old)", 0.97,
     ["evidence-verified-identity", "evidence-request-record"], None, 5),
    (1042, "decision-discount", "agent-pricing", "32% discount, Acme Corp renewal ($410k ARR)", 0.58,
     ["evidence-win-loss"], None, 2),
]


def seed_decisions(session, types):
    """Add the sample decisions if there are none and the graph still has the sample org's types."""
    if session.scalar(select(func.count(Decision.id))) or not {d[1] for d in DEMO_DECISIONS} <= types.keys():
        return
    now = datetime.now(timezone.utc)
    for id_, type_id, agent_id, summary, confidence, evidence, approved_by, hours in DEMO_DECISIONS:
        proposed_at = now - timedelta(hours=hours)
        session.add(Decision(
            id=id_, type_id=type_id, agent_id=agent_id, summary=summary, confidence=confidence, evidence=evidence,
            status="approved" if approved_by else "pending", proposed_at=proposed_at,
            decided_by=approved_by, decided_at=proposed_at + timedelta(hours=1) if approved_by else None,
        ))
    session.flush()
    session.execute(text("SELECT setval(pg_get_serial_sequence('decisions', 'id'), (SELECT max(id) FROM decisions))"))
