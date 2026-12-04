// What a proposed decision is judged against: its type, agent, possible outcomes and policy.
MATCH (d:DecisionType {id: $type})
OPTIONAL MATCH (d)<-[:GOVERNS]-(p:Policy)-[:CURRENT]->(v:PolicyVersion)
RETURN
  d {.id, .name, .value_field, evidence_kinds: coalesce(d.evidence_kinds, [])} AS type,
  head([(a:Agent {id: $agent})-[:MAY_PROPOSE]->(d) | a {.id, .name,
    lead: head([(a)<-[:OWNS_AGENT]-(:Team)<-[:LEADS_TEAM]-(l:Person) | l {.id, .name, .title}])}]) AS agent,
  COLLECT {
    MATCH (d)-[:AFFECTS]->(o:Outcome)
    RETURN o {.id, .name, owner: head([(o)<-[:OWNS_OUTCOME]-(w:Person) | w {.id, .name, .title}])} AS item
    ORDER BY o.id
  } AS outcomes,
  CASE WHEN v IS NOT NULL THEN {
    id: p.id, name: p.name, version: v.version, version_id: v.id, gated: v.gated, rules: v.rules,
    approver: v.approver, person: head([(v)-[:APPROVER]->(x:Person) | x {.id, .name, .title}])
  } END AS policy
