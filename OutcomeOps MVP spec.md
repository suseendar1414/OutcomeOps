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

Product first, story later. The MVP proves two things: OutcomeOps finds accountability gaps before failure, and resolves the six questions the moment a failure happens.

**In scope**

- Seeded sample org: 6 teams, 4 agents, 4 business outcomes, 6 dependencies, 5 failure modes
- Gap detection (about 6 rules) and an accountability coverage score
- Incidents: six-answer card, blast radius, escalation timers, playbook approval, append-only audit timeline
- AI decisions log with policy, confidence and evidence, approved only by the policy's approver
- `POST /events` webhook plus a "Simulate failure" button
- "View as" role switcher instead of login; demo clock (1 s = 1 min)
- Registry forms to add and edit teams, people, agents, dependencies, failure modes, routes, playbooks, policies

**Out of scope for v1**

- Real agent integrations, real login/SSO, multi-tenancy
- Slack or email notifications (in-app only)
- AI features; an LLM incident summary is a day-9 stretch goal
- Workflow nodes (outcomes do the grouping)

**Seed outcomes** (shared dependencies make one failure hit several owners)

| Outcome | Owner | Agent | Depends on |
| --- | --- | --- | --- |
| Enterprise deal closes on time | VP Sales | Pricing Agent | CRM, Contract API, Data Warehouse |
| Customer data deleted within 30 days | Privacy Officer | Privacy Agent | Data Warehouse, Identity Provider |
| Checkout stays available | Checkout Product Owner | SRE Agent | Deploy Pipeline, Payment API |
| New hires get access on day 1 | Head of People Ops | Access Agent | Identity Provider |

## Data model

Neo4j holds who owns what and how things connect; Postgres holds what happened and when. Postgres refers to graph nodes by string `id`, with no cross-database foreign keys.

**Decisions locked**

- Every outcome has exactly one named accountable person; teams may own dependencies and agents.
- Decision is its own node: proposed by an agent, based on a policy, approved by the policy's approver, affects an outcome.
- Escalation is per failure mode (with an outcome-level fallback), not per team.
- Agents can fail too, not just dependencies.
- Decision types live in Neo4j; individual decisions (with confidence and evidence) live in Postgres.

**Neo4j graph**

```
(Outcome)-[:ACCOUNTABLE_TO]->(Person)
(Outcome)-[:DEPENDS_ON]->(Dependency)-[:OWNED_BY]->(Team)
(Agent)-[:OWNED_BY]->(Team)
(Agent)-[:PROPOSES]->(Decision)
(Decision)-[:BASED_ON]->(Policy)-[:APPROVER]->(Person)
(Decision)-[:REQUIRES_EVIDENCE]->(EvidenceType)
(Decision)-[:ENABLES]->(Action)-[:USES]->(Dependency)
(Decision)-[:AFFECTS]->(Outcome)
(Dependency|Agent)-[:CAN_FAIL_AS]->(FailureMode)
(FailureMode)-[:TRIGGERS]->(EscalationPath)
(Outcome)-[:AT_RISK_TRIGGERS]->(EscalationPath)
(EscalationPath)-[:ROUTES_TO {level, after_min}]->(Team|Person)
(FailureMode)-[:RECOVERED_BY]->(Playbook)-[:APPROVER]->(Person)
(Person)-[:MEMBER_OF]->(Team)
(Agent)-[:MAY_USE {budget}]->(Dependency)   // optional
```

**How the six questions resolve** (from the failed FailureMode)

| Question | Graph walk |
| --- | --- |
| Outcome owner | Source ← DEPENDS\_ON ← Outcome → ACCOUNTABLE\_TO; also gives blast radius |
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
| decisions | type, agent, outcome, payload, confidence, evidence, status, approver |
| gap\_scans | ran\_at, coverage %, findings |
| graph\_changes | Who changed ownership, before and after |

The incident `snapshot` freezes the six answers at open time, so the audit shows who was accountable then, even if ownership changes mid-incident.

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
| `POST /events` | Webhook: failure or proposed decision |
| `GET /incidents/{id}`, `POST .../approve`, `POST .../resolve`, `GET .../stream` | Incident flow, SSE |
| `GET /decisions`, `POST /decisions/{id}/approve or reject` | Decisions |

**Repo layout**

```
outcomeops/
  apps/api/outcomeops/
    routers/  services/ (incidents, escalation, gaps)  db/ (models, migrations)
    cypher/ resolve_incident.cypher  blast_radius.cypher
      gaps/ no_outcome_owner.cypher  no_escalation_path.cypher  ...
    seed/ demo_org.cypher
  apps/web/src/ pages/ components/ api/
  deploy/docker-compose.yml
  docs/  README.md  CONTRIBUTING.md  LICENSE
```

Each gap rule is its own `.cypher` file with a header (name, severity, fix hint), so writing a rule is an easy first contribution.

## Build plan and open items

The build runs Dec 3 to 12, backend first, so the screens are wired to real data from day 6.

1. **Day 2 (Dec 3):** repo, docker-compose, seed data, `GET /graph`
2. **Days 3 to 4:** gap rules, incident resolution queries, incidents and escalation worker
3. **Day 5:** decisions and the `/events` webhook
4. **Days 6 to 8:** web app screens matching the mockup
5. **Day 9:** README, demo script, polish; LLM incident summary if time allows
6. **Day 10:** buffer and rehearsal

**Open items**

- [ ] Create the GitHub repo: new private `outcomeops` in your account, or an existing one?
- [ ] Confirm the stack picks (FastAPI + React) before day 2
