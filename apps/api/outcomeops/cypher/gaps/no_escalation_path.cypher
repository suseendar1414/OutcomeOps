// name: Failure has no escalation path
// severity: high
// fix: Add a route that ends at a named person
MATCH (n:FailureMode)
RETURN n, EXISTS { (n)-[:TRIGGERS]->(:EscalationPath)-[:ROUTES_TO]->() } AS ok
