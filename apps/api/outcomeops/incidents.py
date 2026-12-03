import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .db import engine
from .models import Approval, Decision, EscalationTimer, Incident, IncidentEvent

log = logging.getLogger("uvicorn.error")

# Demo speed-up: at 60, one real second counts as one minute.
DEMO_CLOCK = float(os.environ.get("DEMO_CLOCK", "1"))
RESOLVE = (Path(__file__).parent / "cypher/resolve_incident.cypher").read_text()


def resolve(tx, failure_mode_id):
    """Answer the six questions for a failure. None if the failure mode is unknown.

    Returns plain JSON-safe data, so an incident can store it as its snapshot.
    """
    rows = tx.run(RESOLVE, id=failure_mode_id).data()
    if not rows:
        return None
    [row] = rows  # a failure mode belongs to one source; fail loudly if not

    # Route: the failure's own, else the strictest affected outcome's, else just the owning team.
    outcome_routes = [route for o in row["outcomes"] if (route := o.pop("route"))]
    owning_team = row.pop("owning_team")
    route = row.pop("route")
    if route:
        route_from = "failure"
    elif outcome_routes:
        route, route_from = outcome_routes[0], "outcome"
    else:
        route_from = "owning_team" if owning_team else None

    return {
        **row,  # failure, source, outcomes (with owners), playbook (with approver)
        "responder": route[0] if route else owning_team,
        "route": route,
        "route_from": route_from,
        "sla_min": min((o["sla_min"] for o in row["outcomes"] if o["sla_min"] is not None), default=None),
    }


class Conflict(Exception):
    """The incident is not in a state that allows this action."""


class NotApprover(Exception):
    pass


def _after(start, minutes):
    return start + timedelta(minutes=minutes / DEMO_CLOCK)


def _record(incident, at, kind, message):
    incident.events.append(IncidentEvent(at=at, kind=kind, message=message))


def open_incident(session, answers):
    """Open an incident with its answers frozen. Returns (incident, created).

    A failure reported again while its incident is active returns that incident.
    """
    now = datetime.now(timezone.utc)
    sla = answers["sla_min"]
    incident_id = session.scalar(
        insert(Incident)
        .values(
            failure_mode_id=answers["failure"]["id"],
            severity=min((o["criticality"] for o in answers["outcomes"] if o["criticality"]), default=None),
            status="open",
            opened_at=now,
            sla_deadline=None if sla is None else _after(now, sla),
            snapshot=answers,
        )
        .on_conflict_do_nothing()
        .returning(Incident.id)
    )
    if incident_id is None:
        active = select(Incident).where(
            Incident.failure_mode_id == answers["failure"]["id"], Incident.status != "resolved"
        )
        return session.scalars(active).one(), False

    incident = session.get_one(Incident, incident_id)
    _record(incident, now, "opened", f"Incident opened: {answers['failure']['name']}")

    if answers["route_from"] == "owning_team":
        _record(incident, now, "notified",
                f"No escalation path. Paged owning team {answers['responder']['name']} as fallback")
    elif answers["route_from"] is None:
        _record(incident, now, "orphaned", "No escalation path and no owning team. Nobody was paged")
    due = {}
    for step in answers["route"]:
        due[step["level"]] = min(step["after_min"], due.get(step["level"], step["after_min"]))
    incident.timers = [EscalationTimer(level=lv, due_at=_after(now, m)) for lv, m in sorted(due.items())]
    advance(incident, now)

    playbook = answers["playbook"]
    if playbook and playbook["approver"]:
        incident.approval = Approval(asked_id=playbook["approver"]["id"], asked_at=now)
        _record(incident, now, "approval_requested",
                f"Asked {playbook['approver']['name']} to approve: {playbook['name']}")

    # decisions.paused_types() does the actual pausing; this puts it on the record.
    names = {d["id"]: d["name"] for o in answers["outcomes"] for d in o["decisions"]}
    pending = select(Decision).where(Decision.status == "pending", Decision.type_id.in_(names))
    for d in session.scalars(pending.order_by(Decision.id)):
        _record(incident, now, "paused", f"Paused decision D-{d.id} ({names[d.type_id]})")
    session.flush()
    return incident, True


def advance(incident, now):
    """Do whatever is due: page the next levels, or finish a running playbook."""
    if incident.status == "open":
        for timer in incident.timers:
            if timer.fired_at is None and timer.due_at <= now:
                timer.fired_at = now
                names = ", ".join(s["name"] for s in incident.snapshot["route"] if s["level"] == timer.level)
                if timer is incident.timers[0]:
                    _record(incident, now, "notified", f"Paged L{timer.level}: {names}")
                else:
                    _record(incident, now, "escalated", f"Escalated to L{timer.level}: {names}")
    elif incident.status == "recovering" and incident.recovery_due_at <= now:
        # Use the due time, so a late tick or a restart can't turn a met SLA into a miss.
        _finish(incident, incident.recovery_due_at, "Playbook complete. Outcomes recovered")


def _finish(incident, at, message):
    incident.status = "resolved"
    incident.resolved_at = at
    _record(incident, at, "resolved", message)
    if incident.sla_deadline is not None:
        incident.sla_met = at <= incident.sla_deadline
        took = round((at - incident.opened_at).total_seconds() / 60 * DEMO_CLOCK)
        sla = incident.snapshot["sla_min"]
        _record(incident, at, "sla_met" if incident.sla_met else "sla_missed",
                f"SLA {'met' if incident.sla_met else 'missed'}: recovered in {took} min, limit {sla} min")


def approve(incident, person_id, reason, now):
    """Approve the playbook. Only the approver frozen at open time may."""
    playbook = incident.snapshot["playbook"]
    if incident.approval is None:
        raise Conflict("This incident has no playbook with an approver")
    if person_id != incident.approval.asked_id:
        raise NotApprover(f"Only {playbook['approver']['name']} can approve this playbook")
    if incident.status != "open":
        raise Conflict(f"Incident is already {incident.status}")
    incident.approval.approved_by = person_id
    incident.approval.approved_at = now
    incident.approval.reason = reason
    incident.status = "recovering"
    incident.recovery_due_at = _after(now, playbook["duration_min"])
    _record(incident, now, "approved",
            f"Playbook approved by {playbook['approver']['name']}" + (f": {reason}" if reason else ""))
    _record(incident, now, "recovering", f"Running: {playbook['name']}")


def resolve_manually(incident, person_name, now):
    if incident.status == "resolved":
        raise Conflict("Incident is already resolved")
    _finish(incident, now, f"Resolved by {person_name}")


def tick():
    """Advance every incident with something due. Each gets its own transaction."""
    now = datetime.now(timezone.utc)
    due = or_(
        and_(Incident.status == "open",
             Incident.timers.any(and_(EscalationTimer.fired_at.is_(None), EscalationTimer.due_at <= now))),
        and_(Incident.status == "recovering", Incident.recovery_due_at <= now),
    )
    with Session(engine) as session:
        ids = session.scalars(select(Incident.id).where(due)).all()
    for incident_id in ids:
        try:
            with Session(engine) as session, session.begin():
                # The lock stops this racing an approval; advance() re-checks the status.
                advance(session.get_one(Incident, incident_id, with_for_update=True), now)
        except Exception:
            log.exception("could not advance incident %s", incident_id)


def summary(incident):
    fields = [
        "id", "failure_mode_id", "severity", "status", "opened_at", "resolved_at",
        "sla_deadline", "sla_met", "recovery_due_at", "snapshot",
    ]
    return {f: getattr(incident, f) for f in fields}


def to_dict(incident):
    approval = incident.approval
    return {
        **summary(incident),
        "approval": approval and {
            f: getattr(approval, f) for f in ["asked_id", "asked_at", "approved_by", "approved_at", "reason"]
        },
        "escalations": [{"level": t.level, "due_at": t.due_at, "fired_at": t.fired_at} for t in incident.timers],
        "timeline": [{"at": e.at, "kind": e.kind, "message": e.message} for e in incident.events],
    }
