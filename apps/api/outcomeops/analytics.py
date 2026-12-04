"""Questions asked of the whole graph: what did this touch, and where do decisions get stuck?"""
from collections import Counter
from datetime import timedelta

from . import decisions
from .incidents import DEMO_CLOCK

WINDOW = timedelta(days=30)

# label -> (pattern from the node n to the decisions x it touched, pattern to outcomes o that rely on it anyway)
REACH = {
    "Dependency": ("(n)<-[:INVOKES]-(x:Decision)", "(n)<-[:DEPENDS_ON]-(o:Outcome)"),
    "Agent": ("(n)-[:PROPOSES]->(x:Decision)", "(n)-[:MAY_PROPOSE]->(:DecisionType)-[:AFFECTS]->(o:Outcome)"),
    "Policy": ("(n)-[:HAS_VERSION]->(:PolicyVersion)<-[:EVALUATED_BY]-(x:Decision)", None),
    "PolicyVersion": ("(n)<-[:EVALUATED_BY]-(x:Decision)", None),
    "Outcome": ("(n)<-[:TARGETS_OUTCOME]-(x:Decision)", None),
    "Team": (
        "(n)-[:OWNS_AGENT|OWNS_DEPENDENCY]->(:Agent|Dependency)-[:PROPOSES|INVOKES]-(x:Decision)",
        "(n)-[:OWNS_DEPENDENCY]->(:Dependency)<-[:DEPENDS_ON]-(o:Outcome)",
    ),
    "Person": ("(n)<-[:APPROVED_BY]-(x:Decision)", "(n)-[:OWNS_OUTCOME]->(o:Outcome)"),
}
OWNER = "head([(o)<-[:OWNS_OUTCOME]-(p:Person) | p {.id, .name, .title}])"


def blast_radius(tx, paused, node_id):
    """Every decision, outcome, subject and team a node touched, and who to tell. None if it doesn't exist."""
    row = tx.run(
        f"MATCH (n:{'|'.join(REACH)} {{id: $id}}) RETURN n {{.id, .name, type: labels(n)[0]}} AS node", id=node_id
    ).single()
    if row is None:
        return None
    node = row["node"]
    to_decisions, to_outcomes = REACH[node["type"]]
    start = f"MATCH (n:{node['type']} {{id: $id}}) "

    # ponytail: counts in Python over every decision touched; aggregate in Cypher if that reaches 100k
    rows = tx.run(
        start + f"MATCH {to_decisions} WITH DISTINCT x MATCH (a:Agent)-[:PROPOSES]->(x)-[:TARGETS_OUTCOME]->(o) "
        f"RETURN x.id AS id, x.status AS status, o {{.id, .name, owner: {OWNER}}} AS outcome, "
        "head([(x)-[:ON_SUBJECT]->(s) | s {.id, .kind, .external_id}]) AS subject, "
        "head([(a)<-[:OWNS_AGENT]-(t) | t {.id, .name, "
        "lead: head([(t)<-[:LEADS_TEAM]-(l) | l {.id, .name, .title}])}]) AS team",
        id=node_id,
    ).data()
    effective = [r for r in rows if r["status"] in decisions.TOOK_EFFECT]

    def count(field, also=()):
        items = {i["id"]: i for i in also}
        items.update({r[field]["id"]: r[field] for r in effective if r[field]})
        n = Counter(r[field]["id"] for r in effective if r[field])
        return sorted(({**i, "decisions": n[key]} for key, i in items.items()), key=lambda i: (-i["decisions"], i["id"]))

    relying = [] if to_outcomes is None else tx.run(
        start + f"MATCH {to_outcomes} WITH DISTINCT o RETURN o {{.id, .name, owner: {OWNER}}} AS outcome", id=node_id
    ).value()
    outcomes, teams = count("outcome", relying), count("team")
    people = [o["owner"] for o in outcomes] + [t["lead"] for t in teams]

    versions = tx.run(
        start + "MATCH (p:Policy)-[:HAS_VERSION]->(v:PolicyVersion) WHERE p = n OR v = n "
        "WITH DISTINCT p MATCH (p)-[:HAS_VERSION]->(v) "
        "RETURN v {.id, .version, current: EXISTS { (p)-[:CURRENT]->(v) }, "
        "decisions: COUNT { (v)<-[:EVALUATED_BY]-() }} AS version ORDER BY v.version DESC", id=node_id,
    ).value()
    return {
        "node": node,
        "statuses": Counter(r["status"] for r in rows),
        "decisions": decisions.read(tx, paused, ids=[r["id"] for r in effective]),
        "outcomes": outcomes,
        "subjects": count("subject"),
        "teams": teams,
        "tell": list({p["id"]: p for p in people if p}.values()),
        "policy_versions": versions,
    }


def bottlenecks(tx, now):
    """Where decisions got stuck in the last 30 days. Waiting times follow the demo clock."""
    since = now - WINDOW

    def minutes(delta):
        return delta.total_seconds() / 60 * DEMO_CLOCK

    policies = tx.run(
        # An escalated decision has reasons but wasn't blocked, whatever became of it since.
        "MATCH (x:Decision)-[:EVALUATED_BY]->(:PolicyVersion)<-[:HAS_VERSION]-(p:Policy) WHERE x.proposed_at > $since "
        "WITH p, count(x) AS total, sum(CASE WHEN x.status <> 'blocked' AND size(x.reasons) > 0 THEN 1 ELSE 0 END) AS escalated "
        "WHERE escalated > 0 RETURN p {.id, .name, escalated: escalated, total: total} AS policy "
        "ORDER BY escalated DESC, total, p.id LIMIT 5", since=since,
    ).value()

    approvers = {}

    def approver(person):
        return approvers.setdefault(person["id"], {**person, "decided": [], "waiting": []})

    for row in tx.run(
        "MATCH (x:Decision) WHERE x.decided_at > $since AND x.status IN ['approved', 'rejected'] AND x.decided_by <> 'policy' "
        "MATCH (p:Person {id: x.decided_by}) RETURN p {.id, .name, .title} AS person, x.proposed_at AS asked, x.decided_at AS decided",
        since=since,
    ):
        approver(row["person"])["decided"].append(minutes(row["decided"].to_native() - row["asked"].to_native()))
    for d in decisions.read(tx, {}, status="pending"):
        if d["approver"]:
            approver(d["approver"])["waiting"].append(minutes(now - d["proposed_at"]))
    ranked = [
        {
            "id": a["id"], "name": a["name"], "title": a["title"],
            "decided": len(a["decided"]), "average_min": sum(a["decided"]) / len(a["decided"]) if a["decided"] else None,
            "waiting": len(a["waiting"]), "longest_wait_min": max(a["waiting"], default=None),
        }
        for a in approvers.values()
    ]
    ranked.sort(key=lambda a: -max(a["average_min"] or 0, a["longest_wait_min"] or 0))

    collisions = tx.run(
        "MATCH (x:Decision)-[:COLLIDES_WITH]->(y:Decision) WHERE x.proposed_at > $since "
        "MATCH (x)<-[:PROPOSES]-(:Agent)<-[:OWNS_AGENT]-(a:Team), (y)<-[:PROPOSES]-(:Agent)<-[:OWNS_AGENT]-(b:Team) WHERE a <> b "
        "WITH CASE WHEN a.id < b.id THEN [a, b] ELSE [b, a] END AS pair, count(DISTINCT x) AS n "
        "RETURN {teams: [t IN pair | t {.id, .name}], count: n} AS collision ORDER BY n DESC LIMIT 5", since=since,
    ).value()
    return {"window_days": WINDOW.days, "policies": policies, "approvers": ranked[:5], "collisions": collisions}
