// Each decision type with who proposes it, its policy and approver, the evidence
// it needs and the outcomes it affects.
MATCH (d:Decision)
RETURN
  d.id AS id,
  d.name AS name,
  [(a:Agent)-[:PROPOSES]->(d) | a {.id, .name}] AS agents,
  head([(d)-[:BASED_ON]->(p:Policy) | p {.id, .name}]) AS policy,
  head([(d)-[:BASED_ON]->(:Policy)-[:APPROVER]->(p:Person) | p {.id, .name, .title}]) AS approver,
  COLLECT { MATCH (d)-[:REQUIRES_EVIDENCE]->(e) RETURN e {.id, .name} AS item ORDER BY e.id } AS evidence,
  COLLECT { MATCH (d)-[:AFFECTS]->(o:Outcome) RETURN o {.id, .name} AS item ORDER BY o.id } AS outcomes
