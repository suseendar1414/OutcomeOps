// name: Escalation ends at a team, not a person
// severity: medium
// fix: Add a named person as the last level
// Covers failure routes and outcome fallback routes. No route at all passes here:
// no_escalation_path reports that.
MATCH (n:FailureMode|Outcome)
WHERE n:FailureMode OR EXISTS { (n)-[:AT_RISK_TRIGGERS]->() }
OPTIONAL MATCH (n)-[:TRIGGERS|AT_RISK_TRIGGERS]->(:EscalationPath)-[r:ROUTES_TO]->(target)
WITH n, target ORDER BY r.level DESC, target:Person DESC
WITH n, head(collect(target)) AS last
RETURN n, last IS NULL OR last:Person AS ok
