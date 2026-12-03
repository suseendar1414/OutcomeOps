// name: Decision has no policy, or its policy has no approver
// severity: high
// fix: Link a policy and give it an approver
MATCH (n:Decision)
RETURN n, EXISTS { (n)-[:BASED_ON]->(:Policy)-[:APPROVER]->(:Person) } AS ok
