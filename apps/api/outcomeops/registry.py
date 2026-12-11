"""Changes to the accountability graph. Each returns (before, after) for the audit log."""
import json
from uuid import uuid4

import yaml
from pydantic import ValidationError

from .schemas import OrgFile

# url kind -> (label, {link field: (relationship, target labels, points at target?)}).
# Every other field is a plain property.
KINDS = {
    "people": ("Person", {}),
    "teams": ("Team", {"lead": ("LEADS_TEAM", "Person", False)}),
    "dependencies": ("Dependency", {"team": ("OWNS_DEPENDENCY", "Team", False)}),
    "outcomes": ("Outcome", {
        "owner": ("OWNS_OUTCOME", "Person", False),
        "dependencies": ("DEPENDS_ON", "Dependency", True),
    }),
    "agents": ("Agent", {"team": ("OWNS_AGENT", "Team", False)}),
    "decision-types": ("DecisionType", {
        "agents": ("MAY_PROPOSE", "Agent", False),
        "outcomes": ("AFFECTS", "Outcome", True),
    }),
    "policies": ("Policy", {"governs": ("GOVERNS", "DecisionType", True)}),
    "failure-modes": ("FailureMode", {"source": ("CAN_FAIL_AS", "Dependency|Agent", False)}),
}
PLAYBOOK = ("Playbook", {"approver": ("APPROVER", "Person", True)})
# Links that can be set on their own, which is how the Gaps screen fixes them.
LINKS = {("outcomes", "owner"), ("agents", "team"), ("dependencies", "team"), ("teams", "lead"), ("playbooks", "approver")}
ROUTES = {"failure-modes": ("FailureMode", "TRIGGERS"), "outcomes": ("Outcome", "AT_RISK_TRIGGERS")}
# Configuration. Decisions, subjects and evidence are records of what happened, so they are not in here.
LABELS = [label for label, _ in KINDS.values()] + ["PolicyVersion", "EscalationPath", "Playbook"]


class NotFound(Exception):
    pass


class Invalid(Exception):
    """The change doesn't make sense. Carries one message per problem."""

    def __init__(self, *problems):
        super().__init__("; ".join(problems))
        self.problems = problems


def create_constraints(session):
    for label in [*LABELS, "Decision", "Subject", "Evidence"]:
        session.run(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE").consume()
    session.run("CREATE CONSTRAINT IF NOT EXISTS FOR (n:Decision) REQUIRE n.request_key IS UNIQUE").consume()


def new_id(kind):
    return f"{KINDS[kind][0].lower()}-{uuid4().hex[:8]}"


def _lock(tx, label, node_id):
    """Write-lock the node, so two edits at once can't both add a link."""
    if tx.run(f"MATCH (n:{label} {{id: $id}}) SET n.id = n.id RETURN n.id", id=node_id).single() is None:
        raise NotFound(f"Unknown {label}: {node_id}")


def _relink(tx, label, node_id, field, link, targets):
    """Point one link field at exactly these targets."""
    rel, target_labels, outward = link
    left, right = ("-", "->") if outward else ("<-", "-")
    tx.run(f"MATCH (:{label} {{id: $id}}){left}[r:{rel}]{right}() DELETE r", id=node_id).consume()
    targets = sorted(set(targets))
    made = tx.run(
        f"MATCH (n:{label} {{id: $id}}), (t:{target_labels}) WHERE t.id IN $targets "
        f"CREATE (n){left}[:{rel}]{right}(t) RETURN t.id",
        id=node_id, targets=targets,
    ).value()
    if len(made) != len(targets):
        raise NotFound(f"Unknown {field}: {', '.join(sorted(set(targets) - set(made)))}")


def _linked(tx, label, node_id, link):
    rel, _, outward = link
    left, right = ("-", "->") if outward else ("<-", "-")
    return tx.run(
        f"MATCH (:{label} {{id: $id}}){left}[:{rel}]{right}(t) RETURN t {{.id, .name}} AS target ORDER BY t.id", id=node_id
    ).value()


def set_link(tx, kind, field, node_id, target_id):
    label, links = PLAYBOOK if kind == "playbooks" else KINDS[kind]
    _lock(tx, label, node_id)
    before = _linked(tx, label, node_id, links[field])
    _relink(tx, label, node_id, field, links[field], [target_id])
    return before, _linked(tx, label, node_id, links[field])


def save(tx, kind, node_id, values, create=False):
    """Create or edit one registry entry. Links it doesn't list, such as routes, are left alone."""
    label, links = KINDS[kind]

    def read():
        node = tx.run(f"MATCH (n:{label} {{id: $id}}) RETURN properties(n) AS props", id=node_id).single()["props"]
        return [{**node, **{f: [t["id"] for t in _linked(tx, label, node_id, link)] for f, link in links.items()}}]

    if create:
        tx.run(f"CREATE (:{label} {{id: $id}})", id=node_id).consume()
        before = []
    else:
        _lock(tx, label, node_id)
        before = read()
    props = {k: v for k, v in values.items() if k not in links}
    tx.run(f"MATCH (n:{label} {{id: $id}}) SET n += $props", id=node_id, props=props).consume()
    for field, link in links.items():
        value = values[field]
        _relink(tx, label, node_id, field, link, value if isinstance(value, list) else [value] if value else [])
    return before, read()


def _current_version(tx, policy_id):
    row = tx.run(
        "MATCH (:Policy {id: $id})-[:CURRENT]->(v) RETURN v {.version, .gated, .rules, .approver} AS v", id=policy_id
    ).single()
    return row and {**row["v"], "rules": json.loads(row["v"]["rules"])}


def save_policy(tx, node_id, values, create=False, version=None):
    """Save a policy. Changed rules become a new version; old versions stay for the decisions they judged."""
    old = None if create else _current_version(tx, node_id)
    content = {k: values[k] for k in ("gated", "rules", "approver")}
    changed = old is None or content != {k: old[k] for k in content}
    if old and version is not None and (version < old["version"] or changed and version == old["version"]):
        raise Invalid(f"Policy {node_id}: version {old['version']} exists with different rules, so use a higher version")
    before, after = save(tx, "policies", node_id, {k: values[k] for k in ("name", "governs")}, create)

    if changed or (version is not None and version > old["version"]):
        number = version or (old["version"] + 1 if old else 1)
        tx.run(
            "MATCH (p:Policy {id: $id}) OPTIONAL MATCH (p)-[r:CURRENT]->() DELETE r WITH DISTINCT p "
            "CREATE (v:PolicyVersion {id: $id + '@' + $version, name: p.name + ' v' + $version, version: $version, "
            "gated: $gated, rules: $rules, approver: $approver}) "
            "CREATE (p)-[:CURRENT]->(v), (p)-[:HAS_VERSION]->(v)",
            id=node_id, version=number, gated=content["gated"], approver=content["approver"],
            rules=json.dumps(content["rules"], sort_keys=True),
        ).consume()
        if (content["approver"] or "").startswith("person:"):
            person = content["approver"].removeprefix("person:")
            _relink(tx, "PolicyVersion", f"{node_id}@{number}", "approver", PLAYBOOK[1]["approver"], [person])
    return [{**b, **(old or {})} for b in before], [{**a, **_current_version(tx, node_id)} for a in after]


def set_policy_approver(tx, policy_id, approver):
    _lock(tx, "Policy", policy_id)
    row = tx.run(
        "MATCH (p:Policy {id: $id})-[:GOVERNS]->(d) RETURN p.name AS name, d.id AS governs", id=policy_id
    ).single()
    return save_policy(tx, policy_id, {**row.data(), **_current_version(tx, policy_id), "approver": approver})


def set_policy_gated(tx, policy_id, gated):
    """Turn blocking on or off, as a new policy version. Past decisions keep the version that judged them."""
    _lock(tx, "Policy", policy_id)
    row = tx.run(
        "MATCH (p:Policy {id: $id})-[:GOVERNS]->(d) RETURN p.name AS name, d.id AS governs", id=policy_id
    ).single()
    return save_policy(tx, policy_id, {**row.data(), **_current_version(tx, policy_id), "gated": gated})


def problems(tx):
    """Contradictions between policies and the decision types they govern."""
    found = []
    for row in tx.run(
        "MATCH (d:DecisionType)<-[:GOVERNS]-(p:Policy)-[:CURRENT]->(v) "
        "RETURN d.name AS name, d.value_field AS value_field, coalesce(d.evidence_kinds, []) AS kinds, "
        "collect({name: p.name, rules: v.rules}) AS policies ORDER BY name"
    ):
        if len(row["policies"]) > 1:
            names = " and ".join(sorted(p["name"] for p in row["policies"]))
            found.append(f"{row['name']} is governed by {names}; it can have only one policy")
        for policy in row["policies"]:
            rules = json.loads(policy["rules"])
            unknown = sorted(set(rules["required_evidence"]) - set(row["kinds"]))
            if unknown:
                found.append(f"{policy['name']} requires evidence that {row['name']} doesn't have: {', '.join(unknown)}")
            if row["value_field"] is None and ("max_value" in rules or "cumulative" in rules):
                found.append(f"{policy['name']} limits a value, but {row['name']} has no value field")
    return found


def _unlink(tx, label, rel, node_id):
    """Drop the node's link, and the path or playbook behind it if nothing else uses it."""
    old = tx.run(
        f"MATCH (:{label} {{id: $id}})-[r:{rel}]->(old) WITH r, old.id AS old_id DELETE r RETURN old_id", id=node_id
    ).value()
    tx.run("MATCH (n) WHERE n.id IN $old AND NOT EXISTS { (n)<--() } DETACH DELETE n", old=old).consume()


def _route(tx, kind, node_id):
    label, rel = ROUTES[kind]
    return tx.run(
        f"MATCH (:{label} {{id: $id}})-[:{rel}]->(:EscalationPath)-[r:ROUTES_TO]->(t) "
        "RETURN {to: t.id, after_min: r.after_min} AS step ORDER BY r.level", id=node_id,
    ).value()


def set_route(tx, kind, node_id, steps):
    """Replace the escalation route. Steps are {to, after_min}, first level first."""
    label, rel = ROUTES[kind]
    _lock(tx, label, node_id)
    before = _route(tx, kind, node_id)
    _unlink(tx, label, rel, node_id)
    path = f"path-{uuid4().hex[:8]}"
    tx.run(
        f"MATCH (n:{label} {{id: $id}}) CREATE (n)-[:{rel}]->(:EscalationPath {{id: $path, name: n.name + ' route'}})",
        id=node_id, path=path,
    ).consume()
    for level, step in enumerate(steps, 1):
        made = tx.run(
            "MATCH (e:EscalationPath {id: $path}), (t:Team|Person {id: $to}) "
            "CREATE (e)-[:ROUTES_TO {level: $level, after_min: $after}]->(t) RETURN t.id",
            path=path, to=step["to"], level=level, after=step["after_min"],
        ).single()
        if made is None:
            raise NotFound(f"Unknown team or person: {step['to']}")
    return before, _route(tx, kind, node_id)


def _playbook(tx, failure_mode_id):
    return tx.run(
        "MATCH (:FailureMode {id: $id})-[:RECOVERED_BY]->(p:Playbook) "
        "RETURN {name: p.name, duration_min: p.duration_min, approver: head([(p)-[:APPROVER]->(a) | a.id])} AS playbook",
        id=failure_mode_id,
    ).value()


def set_playbook(tx, failure_mode_id, values):
    _lock(tx, "FailureMode", failure_mode_id)
    before = _playbook(tx, failure_mode_id)
    _unlink(tx, "FailureMode", "RECOVERED_BY", failure_mode_id)
    playbook_id = f"playbook-{uuid4().hex[:8]}"
    tx.run(
        "MATCH (f:FailureMode {id: $id}) "
        "CREATE (f)-[:RECOVERED_BY]->(:Playbook {id: $playbook, name: $name, duration_min: $minutes})",
        id=failure_mode_id, playbook=playbook_id, name=values["name"], minutes=values["duration_min"],
    ).consume()
    if values["approver"]:
        _relink(tx, "Playbook", playbook_id, "approver", PLAYBOOK[1]["approver"], [values["approver"]])
    return before, _playbook(tx, failure_mode_id)


def parse_org(source):
    try:
        # Nested aliases can blow a tiny file up to gigabytes, and an org file has no need for them.
        if any(isinstance(token, yaml.AliasToken) for token in yaml.scan(source, Loader=yaml.SafeLoader)):
            raise Invalid("YAML aliases (*name) are not supported")
        data = yaml.safe_load(source)
    except (yaml.YAMLError, UnicodeDecodeError, RecursionError, ValueError) as e:
        raise Invalid(f"Not valid YAML: {e}") from None
    try:
        return OrgFile.model_validate({} if data is None else data)
    except ValidationError as e:
        raise Invalid(*(f"{_where(err['loc'], data)}: {err['msg'].removeprefix('Value error, ')}" for err in e.errors())) from None


def _where(loc, data):
    """('outcomes', 0, 'owner') -> 'outcomes deal, owner', using the item's id if it has one."""
    parts = [str(p) for p in loc]
    if len(loc) > 1 and isinstance(loc[1], int):
        item = data[loc[0]][loc[1]]
        name = item.get("id") if isinstance(item, dict) else None
        parts[0:2] = [f"{loc[0]} {name or f'#{loc[1] + 1}'}"]
    return ", ".join(parts) or "file"


def _section(kind):
    return kind.replace("-", "_")  # as written in the file


def import_org(tx, org):
    """Add or update everything in the file, all or nothing. Entries not in it are left alone.

    Returns [(id, field, before, after)] for what actually changed.
    """
    items = [(section.replace("_", "-"), item) for section in OrgFile.model_fields for item in getattr(org, section)]
    existing = dict(tx.run("MATCH (n) WHERE labels(n)[0] IN $labels RETURN n.id, labels(n)[0]", labels=LABELS).values())
    known, seen, wrong = dict(existing), set(), []
    for kind, item in items:
        label = KINDS[kind][0]
        if item.id in seen:
            wrong.append(f"{_section(kind)} {item.id}: this id is used more than once")
        elif existing.get(item.id, label) != label:
            wrong.append(f"{_section(kind)} {item.id}: this id already belongs to a {existing[item.id]}")
        seen.add(item.id)
        known[item.id] = label

    def need(where, ids, labels):
        wrong.extend(f"{where}: no {labels.replace('|', ' or ')} with id {i}" for i in ids if known.get(i) not in labels.split("|"))

    for kind, item in items:
        for field, (_, labels, _) in KINDS[kind][1].items():
            value = getattr(item, field)
            need(f"{_section(kind)} {item.id}, {field}", value if isinstance(value, list) else [value] if value else [], labels)
        need(f"{_section(kind)} {item.id}, route", [s.to for s in getattr(item, "route", None) or []], "Team|Person")
        playbook = getattr(item, "playbook", None)
        need(f"{_section(kind)} {item.id}, playbook approver", [playbook.approver] if playbook and playbook.approver else [], "Person")
        if kind == "policies" and (item.approver or "").startswith("person:"):
            need(f"{_section(kind)} {item.id}, approver", [item.approver.removeprefix("person:")], "Person")
    if wrong:
        raise Invalid(*wrong)

    for kind, item in items:  # first, so that links can point at anything in the file
        if item.id not in existing:
            tx.run(f"CREATE (:{KINDS[kind][0]} {{id: $id}})", id=item.id).consume()

    changes = []
    for kind, item in items:
        values = item.model_dump(exclude={"id", "route", "playbook", "version"})
        if kind == "policies":
            values["rules"] = item.rules.model_dump(exclude_none=True)
            before, after = save_policy(tx, item.id, values, version=item.version)
        else:
            before, after = save(tx, kind, item.id, values)
        if item.id not in existing:
            changes.append((item.id, "created", [], after))
        elif before != after:
            changes.append((item.id, "edited", before, after))

        route = getattr(item, "route", None)
        if route and [s.model_dump() for s in route] != _route(tx, kind, item.id):
            changes.append((item.id, "route", *set_route(tx, kind, item.id, [s.model_dump() for s in route])))
        playbook = getattr(item, "playbook", None)
        if playbook and [playbook.model_dump()] != _playbook(tx, item.id):
            changes.append((item.id, "playbook", *set_playbook(tx, item.id, playbook.model_dump())))
    return changes
