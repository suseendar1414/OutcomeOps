# OutcomeOps MVP spec

Dec 2, 2026 · @Someone

## Summary

OutcomeOps prevents AI-driven business outcomes from becoming orphaned when workflows cross teams or dependencies fail. The MVP is an open-source (AGPL v3), self-hostable SaaS demo, due around Dec 12, 2026.

When an agent, service or dependency fails, OutcomeOps answers six questions at once:

1. Who owns the business outcome?
2. Which team must respond?
3. Who can approve the next action?
4. Where does it escalate?
5. What recovery action runs?
6. Did recovery happen within the SLA?

**Primary user:** AI Platform / Ops Lead. **Secondary:** Security & Governance Lead.

**Stack:** Neo4j for the accountability graph (structure), Postgres for what happens over time (incidents, decisions, audit), FastAPI, React.

## MVP scope

**Revised Dec 4: OutcomeOps is domain-agnostic.** No scenario is built into the code. Every team, agent, outcome, decision type and policy is configuration, so the same product works for sales discounts, data deletion, access grants, deployments or anything else. The MVP proves two things for any org: it finds accountability gaps before failure, and it resolves the six questions the moment a failure happens.

**In scope**

- **Bring your own org:** import teams, people, agents, outcomes, dependencies, decision types, policies, failure modes, routes and playbooks from one YAML file, or edit them in Registry
- Generic policy engine: thresholds, cumulative limits over a time window, required evidence, minimum confidence, approver rules
- Gap detection (about 7 rules) and an accountability coverage score
- Incidents: six-answer card, blast radius, escalation timers, playbook approval, append-only audit timeline
- Decisions: preflight check, log, approval by whoever the policy's approver rule resolves to
- Generic `POST /events` webhook plus a "Simulate failure" button
- "View as" role switcher instead of login; demo clock (1 s = 1 min)
- An example org file ships for testing only; the product starts empty

**Out of scope for v1**

- Real agent integrations, real login/SSO, multi-tenancy
- Slack or email notifications (in-app only)
- AI features; an LLM incident summary is a day-9 stretch goal
- Workflow nodes (outcomes do the grouping)

**Configured, not coded**

| Concept | The org defines | Examples |
| --- | --- | --- |
| Outcome | Name, one named owner, criticality, recovery SLA | Deal closes on time, checkout stays up, data deleted in 30 days |
| Subject | Kinds of things decisions act on | Customer account, employee, order, service, repository |
| Decision type | Name, numeric field (if any), required evidence kinds | Discount, credit, deletion, role grant, rollback |
| Policy | Rules on a decision type, versioned | Max per decision, max total per subject in 30 days, min confidence 0.7 |
| Dependency | Kind and owning team | API, database, vendor, pipeline |
| Failure mode | What can break, its route and playbook | Timeout, stale data, agent exceeds policy |

## Data model

Neo4j holds who owns what and how things connect; Postgres holds what happened and when. Postgres refers to graph nodes by string `id`, with no cross-database foreign keys.

**Decisions locked**

- Every outcome has exactly one named owner (`OWNS_OUTCOME`); teams own agents and dependencies; team leads are linked by `LEADS_TEAM`.
- Decision is its own node: proposed by an agent, evaluated by a policy, citing evidence, targeting an outcome and a subject (whatever it acts on: an account, a user, an order, a service).
- **Changed Dec 4:** individual decisions and evidence references now live in Neo4j, so collision, blast-radius and bottleneck queries run on the graph. Postgres keeps raw payloads (LLM transcripts, large JSON), the incident audit trail and timers, linked by the Evidence `blob_ref`.
- Every Decision stores an immutable snapshot: `policy_version`, `amount`, timestamps. Later edits to a policy or team never rewrite history.
- Failures escalate along their failure mode's route. Policy breaches escalate by traversing owner edges, never a hardcoded list.
- Agents can fail too, not just dependencies.

**Neo4j graph**

```
// Ownership
(Person {role: builder | team_lead | outcome_owner})
(Person)-[:LEADS_TEAM]->(Team)
(Team)-[:OWNS_AGENT]->(Agent)
(Team)-[:OWNS_DEPENDENCY]->(Dependency)        // API, DB, vendor, pipeline
(Person)-[:OWNS_OUTCOME]->(Outcome)
(Outcome)-[:AFFECTS]->(Subject {kind, external_id})
(Outcome)-[:DEPENDS_ON]->(Dependency)

// Decision types and policies (configuration)
(DecisionType {name, value_field, evidence_kinds})
(Policy {name, version, gated, rules})-[:GOVERNS]->(DecisionType)

// Decisions: instances with immutable snapshot properties
(Agent)-[:PROPOSES]->(Decision {id, value, policy_version, status, proposed_at, decided_at})
(Decision)-[:OF_TYPE]->(DecisionType)
(Decision)-[:EVALUATED_BY]->(Policy)
(Decision)-[:CITES_EVIDENCE]->(Evidence {id, kind, summary, blob_ref})
(Decision)-[:TARGETS_OUTCOME]->(Outcome)
(Decision)-[:ON_SUBJECT]->(Subject)
(Decision)-[:INVOKES]->(Dependency)
(Decision)-[:APPROVED_BY]->(Person)

// Failure and recovery
(Dependency|Agent)-[:CAN_FAIL_AS]->(FailureMode)
(FailureMode)-[:TRIGGERS]->(EscalationPath)-[:ROUTES_TO {level, after_min}]->(Team|Person)
(FailureMode)-[:RECOVERED_BY]->(Playbook)-[:APPROVER]->(Person)
```

Your schema, made generic: `CustomerAccount` becomes `Subject` with a `kind`, and `DecisionType` is a node, so no domain is hardcoded. Additions: `OWNS_DEPENDENCY`, `ON_SUBJECT` and the failure and recovery nodes.

**How the six questions resolve** (from the failed FailureMode)

| Question | Graph walk |
| --- | --- |
| Outcome owner | Source ← DEPENDS\_ON ← Outcome ← OWNS\_OUTCOME; also gives blast radius |
| Responding team | Level 1 of the failure's route; fallback: outcome route, then owning team |
| Approver | Playbook APPROVER; Policy APPROVER for paused decisions |
| Escalation | The failure's ROUTES\_TO ladder with timings |
| Recovery | RECOVERED\_BY Playbook |
| SLA | Strictest recovery SLA among affected outcomes |

**Gap rules** (one `.cypher` file each)

- Outcome with no named owner
- Dependency or agent with no owning team
- Failure mode with no escalation path
- Escalation path that ends at a team, not a person
- Decision with no policy, or policy with no approver
- Failure mode with no playbook
- Decision approved with low confidence or missing evidence

**Postgres tables**

| Table | Holds |
| --- | --- |
| incidents | failure\_mode\_id, severity, status, opened/resolved, sla\_deadline, sla\_met, snapshot (jsonb) |
| incident\_events | Append-only audit trail: opened, notified, escalated, approved, resolved |
| approvals | Who was asked, who decided, decision, reason, time |
| escalation\_timers | incident, level, due\_at, fired\_at |
| evidence\_blobs | Raw evidence payloads (LLM transcripts, large JSON) keyed by Evidence blob\_ref |
| gap\_scans | ran\_at, coverage %, findings |
| graph\_changes | Who changed ownership, before and after |

The incident `snapshot` freezes the six answers at open time, so the audit shows who was accountable then, even if ownership changes mid-incident.

## Core capabilities

Your five graph use cases become five generic capabilities that work for any decision type. Collision checks and scoped context ship as one endpoint, `POST /decisions/preflight`: an agent sends any proposed decision and gets back allow, escalate or block, the reason, the scoped context and who to notify.

| Capability | In MVP | How it works for any domain |
| --- | --- | --- |
| Collision and cumulative exposure | Yes | Sums `value` of approved and pending decisions of the same type on the same subject within the policy's window, across all teams |
| Escalation via owner edges | Yes | Approver rules resolve by traversal: `outcome_owner`, `team_lead`, or a named person; one `LEADS_TEAM` change reroutes every agent that team owns |
| Blast radius and root cause | Yes | Walk out from any node: failed dependency, rogue agent, or a policy version, to every decision, team, outcome and subject it touched |
| Bottleneck analytics | Light | One Overview panel: policies that escalate most, slowest approvers, team pairs that collide most |
| Scoped context before execution | Yes, API only | Preflight returns only the policies, prior decisions and owners linked to that outcome and subject |

A policy is data, so one rule format covers every domain:

```yaml
policy: Discount Policy        # or Deletion Policy, Access Policy, Change Policy...
version: 3
governs: discount
gated: true
rules:
  max_value: 20                # per decision
  cumulative: { window_days: 30, scope: subject, max_total: 30 }
  min_confidence: 0.7
  required_evidence: [win_loss_history, competitor_quote]
approver: outcome_owner         # outcome_owner | team_lead | person:<id>
```

**Build tips adopted**

1. Deep traversals run only for decisions whose policy is `gated: true`; other decisions are logged without preflight.
2. Decisions carry immutable snapshots (policy version, amount, timestamps); incidents keep their frozen six-answer snapshot.
3. The graph holds relationships and lineage; raw payloads stay in Postgres, linked through the Evidence node.

## UI

The approved [clickable mockup](https://claude.ai/artifact/UMnrQ1yujvddkrwy6uhihd) is the reference: light style, left sidebar, and a top bar with "View as" and "Simulate failure".

| Screen | What it shows |
| --- | --- |
| Overview | Coverage score, open incidents with SLA countdowns, outcomes at risk, decisions awaiting approval, top gaps |
| Incident | Six-answer card, recovery and approve button, escalation ladder, blast radius, live timeline |
| Graph | Agents → outcomes → dependencies → failure modes, coloured by team, gaps outlined red; click for details |
| Gaps | Findings by rule, each with a Fix action; coverage updates live |
| Decisions | AI decisions with policy, confidence, evidence; approve only as the policy's approver |
| Outcomes | List and detail per outcome (not in mockup) |
| Registry | Forms for teams, people, agents, dependencies, failure modes, routes, playbooks, policies (not in mockup) |

**Main click path**

1. Simulate failure and pick a failure mode.
2. The incident opens with six answers and the blast radius.
3. Switch "View as" to the approver and approve the playbook.
4. Timers run; escalation fires if they lapse.
5. Resolve; the timeline records whether the SLA was met.

## Architecture

One FastAPI service owns all logic; `docker compose up` starts Neo4j, Postgres, the API and the web app with the sample org seeded.

&#91;embedded content: MVP architecture · docker compose up starts all four services\]

- **Backend:** Python + FastAPI, official `neo4j` driver, SQLAlchemy + Alembic. Python matches the agent ecosystem and a future agent SDK.
- **Frontend:** React + Vite + TypeScript, React Flow, TanStack Query, Tailwind.
- **No Redis or queue in v1.** Escalation timers run in-process; live updates go over Server-Sent Events.
- **No auth in v1.** "View as" sends an `X-Act-As` header; `DEMO_CLOCK=60` speeds up time.
- **License:** AGPL v3, with room for a commercial `ee/` folder later (SSO, audit export, multi-tenant admin).

**API endpoints**

| Endpoint | Purpose |
| --- | --- |
| `GET /graph` | Nodes and edges for the graph screen |
| CRUD `/outcomes /agents /dependencies /failure-modes /playbooks /policies /people /teams` | Registry |
| `GET /gaps`, `GET /overview` | Gap rules, dashboard |
| `POST /events` | Webhook: failure or proposed decision. Plus POST /decisions/preflight: allow, escalate or block before a gated decision runs |
| `GET /incidents/{id}`, `POST .../approve`, `POST .../resolve`, `GET .../stream` | Incident flow, SSE |
| `GET /decisions`, `POST /decisions/{id}/approve or reject` | Decisions |

