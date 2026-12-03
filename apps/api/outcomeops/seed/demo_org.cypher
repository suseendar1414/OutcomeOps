// Sample org from the approved mockup. One statement, so it loads fully or not at all.
// Five gaps are deliberate; each is marked GAP. outcomeops/check.py asserts them.
CREATE
// Teams
(revops:Team {id: 'team-revops', name: 'RevOps'}),
(privacy:Team {id: 'team-privacy', name: 'Privacy'}),
(platform:Team {id: 'team-platform', name: 'Platform Eng'}),
(data:Team {id: 'team-data', name: 'Data'}),
(it:Team {id: 'team-it', name: 'IT Operations'}),
(people:Team {id: 'team-people', name: 'People Ops'}),

// People
(alex:Person {id: 'person-alex', name: 'Alex Morgan', title: 'AI Platform Lead'})-[:MEMBER_OF]->(platform),
(maya:Person {id: 'person-maya', name: 'Maya Chen', title: 'VP Sales'})-[:MEMBER_OF]->(revops),
(nina:Person {id: 'person-nina', name: 'Nina Patel', title: 'Deal Desk Lead'})-[:MEMBER_OF]->(revops),
(arjun:Person {id: 'person-arjun', name: 'Arjun Rao', title: 'Privacy Officer'})-[:MEMBER_OF]->(privacy),
(lena:Person {id: 'person-lena', name: 'Lena Fischer', title: 'Checkout Product Owner'})-[:MEMBER_OF]->(platform),
(ravi:Person {id: 'person-ravi', name: 'Ravi Shah', title: 'Engineering Manager'})-[:MEMBER_OF]->(platform),
(tom:Person {id: 'person-tom', name: 'Tom Weber', title: 'Data Platform Lead'})-[:MEMBER_OF]->(data),
(priya:Person {id: 'person-priya', name: 'Priya Nair', title: 'IT Duty Manager'})-[:MEMBER_OF]->(it),
(daniel:Person {id: 'person-daniel', name: 'Daniel Kim', title: 'Head of IT'})-[:MEMBER_OF]->(it),
(sam:Person {id: 'person-sam', name: 'Sam Okafor', title: 'Head of People Ops'})-[:MEMBER_OF]->(people),

// Dependencies
(crm:Dependency {id: 'dep-crm', name: 'CRM'})-[:OWNED_BY]->(revops),
(contract:Dependency {id: 'dep-contract', name: 'Contract API'})-[:OWNED_BY]->(revops),
(dw:Dependency {id: 'dep-dw', name: 'Data Warehouse'})-[:OWNED_BY]->(data),
(idp:Dependency {id: 'dep-idp', name: 'Identity Provider'})-[:OWNED_BY]->(it),
(deploy:Dependency {id: 'dep-deploy', name: 'Deploy Pipeline'})-[:OWNED_BY]->(platform),
(payapi:Dependency {id: 'dep-payapi', name: 'Payment API'})-[:OWNED_BY]->(platform),

// Outcomes
(deal:Outcome {id: 'outcome-deal', name: 'Enterprise deal closes on time', criticality: 'P2', sla_min: 240})-[:ACCOUNTABLE_TO]->(maya),
(gdpr:Outcome {id: 'outcome-gdpr', name: 'Customer data deleted within 30 days', criticality: 'P1', sla_min: 120})-[:ACCOUNTABLE_TO]->(arjun),
(checkout:Outcome {id: 'outcome-checkout', name: 'Checkout stays available', criticality: 'P1', sla_min: 30})-[:ACCOUNTABLE_TO]->(lena),
(access:Outcome {id: 'outcome-access', name: 'New hires get access on day 1', criticality: 'P2', sla_min: 60})-[:ACCOUNTABLE_TO]->(sam),
(deal)-[:DEPENDS_ON]->(crm),
(deal)-[:DEPENDS_ON]->(contract),
(deal)-[:DEPENDS_ON]->(dw),
(gdpr)-[:DEPENDS_ON]->(dw),
(gdpr)-[:DEPENDS_ON]->(idp),
(checkout)-[:DEPENDS_ON]->(deploy),
(checkout)-[:DEPENDS_ON]->(payapi),
(access)-[:DEPENDS_ON]->(idp),

// Agents
(pricingAgent:Agent {id: 'agent-pricing', name: 'Pricing Agent'})-[:OWNED_BY]->(revops),
(privacyAgent:Agent {id: 'agent-privacy', name: 'Privacy Agent'})-[:OWNED_BY]->(privacy),
(sreAgent:Agent {id: 'agent-sre', name: 'SRE Agent'})-[:OWNED_BY]->(platform),
(accessAgent:Agent {id: 'agent-access', name: 'Access Agent'}), // GAP: no owning team

// Policies
(discountPolicy:Policy {id: 'policy-discount', name: 'Discount Policy'})-[:APPROVER]->(nina),
(retentionPolicy:Policy {id: 'policy-retention', name: 'Retention Policy'})-[:APPROVER]->(arjun),
(changePolicy:Policy {id: 'policy-change', name: 'Change Policy'})-[:APPROVER]->(ravi),
(privilegePolicy:Policy {id: 'policy-least-privilege', name: 'Least-Privilege Policy'}), // GAP: no approver

// Decision types (individual decisions live in Postgres)
(pricingAgent)-[:PROPOSES]->(discount:Decision {id: 'decision-discount', name: 'Discount approval'})-[:BASED_ON]->(discountPolicy),
(discount)-[:AFFECTS]->(deal),
(discount)-[:REQUIRES_EVIDENCE]->(:EvidenceType {id: 'evidence-win-loss', name: 'Win/loss history'}),
(discount)-[:REQUIRES_EVIDENCE]->(:EvidenceType {id: 'evidence-competitor-quote', name: 'Competitor quote'}),
(discount)-[:ENABLES]->(:Action {id: 'action-update-quote', name: 'Update quote'})-[:USES]->(crm),

(privacyAgent)-[:PROPOSES]->(deletion:Decision {id: 'decision-deletion', name: 'Data deletion'})-[:BASED_ON]->(retentionPolicy),
(deletion)-[:AFFECTS]->(gdpr),
(deletion)-[:REQUIRES_EVIDENCE]->(:EvidenceType {id: 'evidence-verified-identity', name: 'Verified identity'}),
(deletion)-[:REQUIRES_EVIDENCE]->(:EvidenceType {id: 'evidence-request-record', name: 'Request record'}),
(deletion)-[:ENABLES]->(:Action {id: 'action-delete-records', name: 'Delete customer records'})-[:USES]->(dw),

(sreAgent)-[:PROPOSES]->(rollback:Decision {id: 'decision-rollback', name: 'Rollback'})-[:BASED_ON]->(changePolicy),
(rollback)-[:AFFECTS]->(checkout),
(rollback)-[:REQUIRES_EVIDENCE]->(:EvidenceType {id: 'evidence-error-rate', name: 'Error-rate graph'}),
(rollback)-[:REQUIRES_EVIDENCE]->(:EvidenceType {id: 'evidence-deploy-diff', name: 'Deploy diff'}),
(rollback)-[:ENABLES]->(:Action {id: 'action-rollback-release', name: 'Roll back release'})-[:USES]->(deploy),

(accessAgent)-[:PROPOSES]->(grant:Decision {id: 'decision-grant', name: 'Role grant'})-[:BASED_ON]->(privilegePolicy),
(grant)-[:AFFECTS]->(access),
(grant)-[:REQUIRES_EVIDENCE]->(:EvidenceType {id: 'evidence-manager-request', name: 'Manager request'}),
(grant)-[:REQUIRES_EVIDENCE]->(:EvidenceType {id: 'evidence-role-match', name: 'Role catalogue match'}),
(grant)-[:ENABLES]->(:Action {id: 'action-grant-role', name: 'Grant role'})-[:USES]->(idp),

// Failure modes, escalation paths and playbooks
(idp)-[:CAN_FAIL_AS]->(fIdp:FailureMode {id: 'fm-idp', name: 'Identity Provider outage'}),
(fIdp)-[:TRIGGERS]->(eIdp:EscalationPath {id: 'path-idp', name: 'Identity Provider outage route'}),
(eIdp)-[:ROUTES_TO {level: 1, after_min: 0}]->(it),
(eIdp)-[:ROUTES_TO {level: 2, after_min: 15}]->(priya),
(eIdp)-[:ROUTES_TO {level: 3, after_min: 30}]->(daniel),
(fIdp)-[:RECOVERED_BY]->(:Playbook {id: 'playbook-idp', name: 'Fail over to secondary IdP region', duration_min: 20})-[:APPROVER]->(daniel),

(dw)-[:CAN_FAIL_AS]->(fDw:FailureMode {id: 'fm-dw', name: 'Data Warehouse stale (over 6h)'}),
(fDw)-[:TRIGGERS]->(eDw:EscalationPath {id: 'path-dw', name: 'Data Warehouse stale route'}),
(eDw)-[:ROUTES_TO {level: 1, after_min: 0}]->(data),
(eDw)-[:ROUTES_TO {level: 2, after_min: 20}]->(tom),
(fDw)-[:RECOVERED_BY]->(:Playbook {id: 'playbook-dw', name: 'Re-run ingestion, freeze downstream jobs', duration_min: 45})-[:APPROVER]->(tom),

(payapi)-[:CAN_FAIL_AS]->(fPay:FailureMode {id: 'fm-pay', name: 'Payment API 5xx spike'}),
(fPay)-[:TRIGGERS]->(ePay:EscalationPath {id: 'path-pay', name: 'Payment API 5xx route'}),
(ePay)-[:ROUTES_TO {level: 1, after_min: 0}]->(platform),
(ePay)-[:ROUTES_TO {level: 2, after_min: 10}]->(ravi),
(ePay)-[:ROUTES_TO {level: 3, after_min: 20}]->(lena),
(fPay)-[:RECOVERED_BY]->(:Playbook {id: 'playbook-pay', name: 'Roll back last deploy', duration_min: 12})-[:APPROVER]->(ravi),

(contract)-[:CAN_FAIL_AS]->(:FailureMode {id: 'fm-contract', name: 'Contract API timeout'}), // GAP x2: no escalation path, no playbook

(pricingAgent)-[:CAN_FAIL_AS]->(fPricing:FailureMode {id: 'fm-pricing', name: 'Pricing Agent exceeds discount policy'}),
(fPricing)-[:TRIGGERS]->(ePricing:EscalationPath {id: 'path-pricing', name: 'Pricing Agent route'}),
(ePricing)-[:ROUTES_TO {level: 1, after_min: 0}]->(revops), // GAP: ends at a team, not a person
(fPricing)-[:RECOVERED_BY]->(:Playbook {id: 'playbook-pricing', name: 'Freeze agent, route deals to Deal Desk', duration_min: 15})-[:APPROVER]->(nina)
