// Decisions on one subject, newest first. Blocked and rejected ones never took effect,
// so evaluate() leaves them out of the running total.
MATCH (:Subject {id: $subject})<-[:ON_SUBJECT]-(x:Decision)-[:OF_TYPE]->(d:DecisionType)
MATCH (a:Agent)-[:PROPOSES]->(x)
RETURN x {.id, .summary, .value, .status, .proposed_at} AS decision, d.id AS type_id, d.name AS type_name,
  a.id AS agent_id, a.name AS agent_name,
  head([(a)<-[:OWNS_AGENT]-(t:Team) | t.name]) AS team,
  head([(a)<-[:OWNS_AGENT]-(:Team)<-[:LEADS_TEAM]-(l:Person) | l {.id, .name, .title}]) AS lead
ORDER BY x.number DESC
