// name: Dependency or agent has no owning team
// severity: medium
// fix: Assign an owning team
MATCH (n:Dependency|Agent)
RETURN n, EXISTS { (n)-[:OWNED_BY]->(:Team) } AS ok
