// name: Recovery playbook has no approver
// severity: high
// fix: Assign a person who can approve this playbook
MATCH (n:Playbook)
RETURN n, EXISTS { (n)-[:APPROVER]->(:Person) } AS ok
