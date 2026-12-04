// name: Dependency or agent has no owning team
// severity: medium
// fix: Assign an owning team
MATCH (n:Dependency|Agent)
RETURN n, EXISTS { (n)<-[:OWNS_AGENT|OWNS_DEPENDENCY]-(:Team) } AS ok
