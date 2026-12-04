// Decisions for display: all, or only those matching the parameters that are set. The rules that judged a decision are frozen;
// who may approve it follows the policy and owner links as they are now.
MATCH (a:Agent)-[:PROPOSES]->(x:Decision)-[:OF_TYPE]->(d:DecisionType)
WHERE ($ids IS NULL OR x.id IN $ids)
  AND ($status IS NULL OR x.status = $status)
  AND ($subject IS NULL OR EXISTS { (x)-[:ON_SUBJECT]->(:Subject {id: $subject}) })
WITH a, x, d ORDER BY x.status = 'pending' DESC, x.number DESC LIMIT 200
MATCH (x)-[:TARGETS_OUTCOME]->(o:Outcome)
OPTIONAL MATCH (x)-[:EVALUATED_BY]->(judged:PolicyVersion)<-[:HAS_VERSION]-(p:Policy)
OPTIONAL MATCH (d)<-[:GOVERNS]-(:Policy)-[:CURRENT]->(v:PolicyVersion)
RETURN x AS decision,
  d {.id, .name, .value_field} AS type,
  a {.id, .name, lead: head([(a)<-[:OWNS_AGENT]-(:Team)<-[:LEADS_TEAM]-(l:Person) | l {.id, .name, .title}])} AS agent,
  o {.id, .name, owner: head([(o)<-[:OWNS_OUTCOME]-(w:Person) | w {.id, .name, .title}])} AS outcome,
  head([(x)-[:ON_SUBJECT]->(s:Subject) | s {.id, .kind, .external_id}]) AS subject,
  CASE WHEN p IS NOT NULL THEN {id: p.id, name: p.name, version: judged.version} END AS policy,
  v.approver AS approver_rule,
  head([(v)-[:APPROVER]->(n:Person) | n {.id, .name, .title}]) AS approver_person
ORDER BY x.number DESC
