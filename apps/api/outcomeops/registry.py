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


# url kind -> (label, {link field: (relationship, target labels, points at target?)}).
# Everything else in the request body is a plain property.
KINDS = {
    "teams": ("Team", {}),
    "people": ("Person", {"team": ("MEMBER_OF", "Team", True)}),
    "outcomes": ("Outcome", {
        "owner": ("ACCOUNTABLE_TO", "Person", True),
        "dependencies": ("DEPENDS_ON", "Dependency", True),
    }),
    "dependencies": ("Dependency", {"team": ("OWNED_BY", "Team", True)}),
    "agents": ("Agent", {"team": ("OWNED_BY", "Team", True)}),
    "policies": ("Policy", {"approver": ("APPROVER", "Person", True)}),
    "evidence-types": ("EvidenceType", {}),
    "decision-types": ("Decision", {
        "agent": ("PROPOSES", "Agent", False),
        "policy": ("BASED_ON", "Policy", True),
        "outcomes": ("AFFECTS", "Outcome", True),
        "evidence": ("REQUIRES_EVIDENCE", "EvidenceType", True),
    }),
    "failure-modes": ("FailureMode", {"source": ("CAN_FAIL_AS", "Dependency|Agent", False)}),
}


def new_id(kind):
    return f"{KINDS[kind][0].lower()}-{uuid4().hex[:8]}"


def save(tx, kind, node_id, values, create=False):
    """Create or edit one registry entry. Links it doesn't list, such as routes, are left alone."""
    label, links = KINDS[kind]

    def read():
        node = tx.run(f"MATCH (n:{label} {{id: $id}}) RETURN properties(n) AS props", id=node_id).single()["props"]
        for field, (rel, _, outward) in links.items():
            arrow = f"-[:{rel}]->" if outward else f"<-[:{rel}]-"
            node[field] = tx.run(
                f"MATCH (:{label} {{id: $id}}){arrow}(t) RETURN t.id AS id ORDER BY id", id=node_id
            ).value()
        return [node]

    if create:
        tx.run(f"CREATE (:{label} {{id: $id}})", id=node_id).consume()
        before = []
    else:
        _lock(tx, label, node_id)
        before = read()

    props = {k: v for k, v in values.items() if k not in links}
    tx.run(f"MATCH (n:{label} {{id: $id}}) SET n += $props", id=node_id, props=props).consume()
    for field, (rel, target_labels, outward) in links.items():
        value = values[field]
        targets = sorted(set(value if isinstance(value, list) else [value] if value else []))
        left, right = ("-", "->") if outward else ("<-", "-")
        tx.run(f"MATCH (:{label} {{id: $id}}){left}[r:{rel}]{right}() DELETE r", id=node_id).consume()
        made = tx.run(
            f"MATCH (n:{label} {{id: $id}}), (t:{target_labels}) WHERE t.id IN $targets "
            f"CREATE (n){left}[:{rel}]{right}(t) RETURN t.id",
            id=node_id, targets=targets,
        ).value()
        if len(made) != len(targets):
            raise NotFound(f"Unknown {field}: {', '.join(sorted(set(targets) - set(made)))}")
    return before, read()
