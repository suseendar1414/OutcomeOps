"""Changes to the accountability graph. Each returns (before, after) for the audit log."""
from uuid import uuid4

# (url kind, link) -> (node label, relationship, target label). Each node has one target.
LINKS = {
    ("outcomes", "owner"): ("Outcome", "ACCOUNTABLE_TO", "Person"),
    ("agents", "team"): ("Agent", "OWNED_BY", "Team"),
    ("dependencies", "team"): ("Dependency", "OWNED_BY", "Team"),
    ("playbooks", "approver"): ("Playbook", "APPROVER", "Person"),
    ("policies", "approver"): ("Policy", "APPROVER", "Person"),
    ("decision-types", "policy"): ("Decision", "BASED_ON", "Policy"),
}
ROUTES = {"failure-modes": ("FailureMode", "TRIGGERS"), "outcomes": ("Outcome", "AT_RISK_TRIGGERS")}


class NotFound(Exception):
    pass


def _lock(tx, label, node_id):
    """Write-lock the node, so two edits at once can't both add a link."""
    if tx.run(f"MATCH (n:{label} {{id: $id}}) SET n.id = n.id RETURN n.id", id=node_id).single() is None:
        raise NotFound(f"Unknown {label}: {node_id}")


def _unlink(tx, label, rel, node_id):
    """Drop the node's link, and the path or playbook behind it if nothing else uses it."""
    old = tx.run(
        f"MATCH (:{label} {{id: $id}})-[r:{rel}]->(old) WITH r, old, old.id AS old_id DELETE r RETURN old_id",
        id=node_id,
    ).value()
    tx.run("MATCH (n) WHERE n.id IN $old AND NOT EXISTS { (n)<--() } DETACH DELETE n", old=old).consume()


def set_link(tx, kind, link, node_id, target_id):
    label, rel, target_label = LINKS[kind, link]
    _lock(tx, label, node_id)
    before = tx.run(
        f"MATCH (:{label} {{id: $id}})-[r:{rel}]->(t) WITH r, t {{.id, .name}} AS target DELETE r RETURN target",
        id=node_id,
    ).value()
    after = tx.run(
        f"MATCH (n:{label} {{id: $id}}), (t:{target_label} {{id: $target}}) "
        f"CREATE (n)-[:{rel}]->(t) RETURN t {{.id, .name}} AS target",
        id=node_id, target=target_id,
    ).value()
    if not after:
        raise NotFound(f"Unknown {target_label}: {target_id}")
    return before, after


def set_route(tx, kind, node_id, steps):
    """Replace the escalation route. Steps are {target_id, after_min}, first level first."""
    label, rel = ROUTES[kind]
    read = (
        f"MATCH (:{label} {{id: $id}})-[:{rel}]->(:EscalationPath)-[r:ROUTES_TO]->(t) "
        "RETURN t {.id, .name, level: r.level, after_min: r.after_min} AS step ORDER BY r.level"
    )
    _lock(tx, label, node_id)
    before = tx.run(read, id=node_id).value()
    _unlink(tx, label, rel, node_id)
    tx.run(
        f"MATCH (n:{label} {{id: $id}}) "
        f"CREATE (n)-[:{rel}]->(:EscalationPath {{id: $path, name: n.name + ' route'}})",
        id=node_id, path=f"path-{uuid4().hex[:8]}",
    ).consume()
    for level, step in enumerate(steps, 1):
        made = tx.run(
            f"MATCH (:{label} {{id: $id}})-[:{rel}]->(e:EscalationPath), (t:Team|Person {{id: $target}}) "
            "CREATE (e)-[:ROUTES_TO {level: $level, after_min: $after}]->(t) RETURN t.id",
            id=node_id, target=step["target_id"], level=level, after=step["after_min"],
        ).single()
        if made is None:
            raise NotFound(f"Unknown team or person: {step['target_id']}")
    return before, tx.run(read, id=node_id).value()


def set_playbook(tx, failure_mode_id, name, duration_min, approver_id):
    read = (
        "MATCH (:FailureMode {id: $id})-[:RECOVERED_BY]->(p:Playbook) RETURN p {.id, .name, .duration_min, "
        "approver: head([(p)-[:APPROVER]->(a) | a.id])} AS playbook"
    )
    _lock(tx, "FailureMode", failure_mode_id)
    before = tx.run(read, id=failure_mode_id).value()
    _unlink(tx, "FailureMode", "RECOVERED_BY", failure_mode_id)
    tx.run(
        "MATCH (f:FailureMode {id: $id}), (a:Person {id: $approver}) "
        "CREATE (f)-[:RECOVERED_BY]->(:Playbook {id: $playbook, name: $name, duration_min: $minutes})-[:APPROVER]->(a)",
        id=failure_mode_id, approver=approver_id, playbook=f"playbook-{uuid4().hex[:8]}",
        name=name, minutes=duration_min,
    ).consume()
    after = tx.run(read, id=failure_mode_id).value()
    if not after:
        raise NotFound(f"Unknown Person: {approver_id}")
    return before, after
