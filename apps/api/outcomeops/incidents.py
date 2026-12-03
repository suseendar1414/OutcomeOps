from pathlib import Path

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
