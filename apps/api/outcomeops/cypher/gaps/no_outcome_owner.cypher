// name: Outcome does not have exactly one owner
// severity: high
// fix: Assign one accountable person
MATCH (n:Outcome)
RETURN n, COUNT { (n)-[:ACCOUNTABLE_TO]->(:Person) } = 1 AS ok
