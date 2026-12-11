// name: Outcome does not have exactly one owner
// severity: high
// fix: Assign one accountable person
MATCH (n:Outcome)
RETURN n, COUNT { (n)<-[:OWNS_OUTCOME]-(:Person) } = 1 AS ok
