// name: Failure has no recovery playbook
// severity: medium
// fix: Add a recovery playbook with an approver
MATCH (n:FailureMode)
RETURN n, EXISTS { (n)-[:RECOVERED_BY]->(:Playbook) } AS ok
