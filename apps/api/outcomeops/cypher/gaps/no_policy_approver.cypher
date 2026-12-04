// name: Decision type has no policy, or nobody can approve under it
// severity: high
// fix: Add a policy, or choose an approver it can always find
// An approver rule must work for every agent and outcome the type covers.
MATCH (n:DecisionType)
OPTIONAL MATCH (n)<-[:GOVERNS]-(:Policy)-[:CURRENT]->(v:PolicyVersion)
RETURN n, CASE v.approver
  WHEN 'outcome_owner' THEN
    EXISTS { (n)-[:AFFECTS]->(:Outcome) }
    AND NOT EXISTS { MATCH (n)-[:AFFECTS]->(o:Outcome) WHERE NOT EXISTS { (o)<-[:OWNS_OUTCOME]-(:Person) } }
  WHEN 'team_lead' THEN
    EXISTS { (n)<-[:MAY_PROPOSE]-(:Agent) }
    AND NOT EXISTS {
      MATCH (n)<-[:MAY_PROPOSE]-(a:Agent)
      WHERE NOT EXISTS { (a)<-[:OWNS_AGENT]-(:Team)<-[:LEADS_TEAM]-(:Person) }
    }
  ELSE EXISTS { (v)-[:APPROVER]->(:Person) }
END AS ok
