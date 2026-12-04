// Each decision type with who may propose it, its policy, and everyone an approver
// rule could resolve to. decisions.py picks the approver.
MATCH (d:DecisionType)
OPTIONAL MATCH (d)<-[:GOVERNS]-(p:Policy)-[:CURRENT]->(v:PolicyVersion)
RETURN
  d.id AS id,
  d.name AS name,
  coalesce(d.evidence_kinds, []) AS evidence_kinds,
  CASE WHEN p IS NOT NULL THEN {
    id: p.id, name: p.name, version: v.version, rules: v.rules, approver: v.approver,
    person: head([(v)-[:APPROVER]->(a:Person) | a {.id, .name, .title}])
  } END AS policy,
  COLLECT {
    MATCH (a:Agent)-[:MAY_PROPOSE]->(d)
    RETURN a {.id, .name,
      lead: head([(a)<-[:OWNS_AGENT]-(:Team)<-[:LEADS_TEAM]-(l:Person) | l {.id, .name, .title}])} AS item
    ORDER BY a.id
  } AS agents,
  COLLECT {
    MATCH (d)-[:AFFECTS]->(o:Outcome)
    RETURN o {.id, .name,
      owner: head([(o)<-[:OWNS_OUTCOME]-(w:Person) | w {.id, .name, .title}])} AS item
    ORDER BY o.id
  } AS outcomes
