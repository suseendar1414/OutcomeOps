import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from .models import Incident, IncidentEvent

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
            sla_deadline=None if sla is None else now + timedelta(minutes=sla / DEMO_CLOCK),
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

    def log(kind, message):
        session.add(IncidentEvent(incident_id=incident_id, at=now, kind=kind, message=message))
        session.flush()  # keeps timeline ids in this order

    log("opened", f"Incident opened: {answers['failure']['name']}")
    for step in answers["route"]:
        if step["after_min"] <= 0:
            log("notified", f"Paged L{step['level']}: {step['name']}")
    if answers["route_from"] == "owning_team":
        log("notified", f"No escalation path. Paged owning team {answers['responder']['name']} as fallback")
    elif answers["route_from"] is None:
        log("orphaned", "No escalation path and no owning team. Nobody was paged")
    return session.get_one(Incident, incident_id), True


def to_dict(incident):
    fields = [
        "id", "failure_mode_id", "severity", "status",
        "opened_at", "resolved_at", "sla_deadline", "sla_met", "snapshot",
    ]
    return {
        **{f: getattr(incident, f) for f in fields},
        "demo_clock": DEMO_CLOCK,
        "timeline": [{"at": e.at, "kind": e.kind, "message": e.message} for e in incident.events],
    }
