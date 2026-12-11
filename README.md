# OutcomeOps

**Know who is accountable when AI agents from different teams affect the same business.**

When Sales, Support, Ops and Engineering each deploy their own agents, things fall between teams: two agents discount the same customer, a dependency fails and nobody owns the outcome it broke, a risky decision has no approver. OutcomeOps keeps one graph of who owns what, and uses it to:

- **Find gaps before failure.** Outcomes with no owner, failures with no escalation route, decisions nobody can approve.
- **Judge every decision.** Agents ask before acting and get *allow*, *escalate* or *block*, with the reason. Limits are shared across teams.
- **Answer six questions the moment something fails.** Who owns the outcome, who responds, who approves, where it escalates, what recovery runs, and whether it met the SLA.
- **Trace the damage.** Pick a failed dependency, a misbehaving agent or a policy that was too loose, and see every decision it touched and who to tell.

Nothing about your business is built in. Teams, agents, outcomes, decision types and policies all come from one YAML file.

![An incident, with the six answers, recovery, escalation and timeline](docs/images/incident.png)

<details>
<summary>More screenshots</summary>

A decision that was stopped because another team's agent had already used up most of the limit:

![A decision over a shared limit](docs/images/decision.png)

The accountability graph during an incident. Dashed red boxes have a gap:

![The accountability graph](docs/images/graph.png)

Everything one version of a policy let through, and who to tell:

![The blast radius of a policy version](docs/images/blast-radius.png)

</details>

## Quick start

You need Docker with Compose v2, and ports 8080, 8000, 7474 and 7687 free.

```sh
git clone https://github.com/suseendar1414/OutcomeOps.git
cd OutcomeOps
docker compose -f deploy/docker-compose.yml up -d --build
```

Open <http://localhost:8080> and click **Load the example org**. The first start takes a few minutes while images download. For a guided tour, follow the [demo script](docs/demo.md).

To stop it, run `docker compose -f deploy/docker-compose.yml down`. Adding `-v` also deletes all data.

> **v1 is for trying out, not for production.** It has no login: anyone who can reach it can act as anyone through "View as", and can read all evidence. For that reason every port listens on your own machine only. Don't expose it, and don't attach real customer data.

## Connect an agent

These examples use the example org. The full API reference is at <http://localhost:8000/docs>.

**Ask before acting.** Preflight records nothing. It returns the verdict, the reasons, who to notify and the subject's recent decisions.

```sh
curl -s -X POST localhost:8000/decisions/preflight -H 'content-type: application/json' -d '{
  "decision_type_id": "discount",
  "agent_id": "agent-renewals",
  "summary": "10% discount, Globex renewal",
  "subject": {"kind": "customer", "external_id": "Globex"},
  "value": 10,
  "confidence": 0.9,
  "evidence": ["win_loss_history", "competitor_quote"]
}'
```

**Submit the decision.** It is judged again, because another agent may have acted in the meantime. Only go ahead if `status` is `approved` or `logged`.

```sh
curl -s -X POST localhost:8000/events -H 'content-type: application/json' -d '{
  "type": "decision",
  "request_id": "renewal-globex-1",
  "decision_type_id": "discount",
  "agent_id": "agent-renewals",
  "summary": "10% discount, Globex renewal",
  "subject": {"kind": "customer", "external_id": "Globex"},
  "value": 10,
  "confidence": 0.9,
  "evidence": [
    {"kind": "win_loss_history", "summary": "Similar customers renew at 10 percent"},
    {"kind": "competitor_quote", "payload": {"vendor": "Initech", "price": 90}}
  ]
}'
```

Send the same `request_id` when retrying, so the decision counts once. If the `status` is `pending`, poll `GET /decisions/{id}` until a person decides.

**Report a failure.** This opens an incident, or returns the one already open.

```sh
curl -s -X POST localhost:8000/events -H 'content-type: application/json' \
  -d '{"type": "failure", "failure_mode_id": "fm-dw"}'
```

## Bring your own org

Describe your org in one YAML file and import it on the Overview or Registry screen, or from a script:

```sh
curl -s -X POST localhost:8000/import -H 'X-Act-As: person-alex' \
  --data-binary @apps/api/outcomeops/example_org.yaml
```

`X-Act-As` is the id of the person making the change. Leave it out on an empty install.

Start from the [example file](apps/api/outcomeops/example_org.yaml), which has a comment on every section. Importing again updates entries with the same id and never deletes any. If anything is wrong, nothing changes and you get a list of every mistake.

A policy looks like this:

```yaml
policies:
  - id: policy-discount
    name: Discount Policy
    version: 1
    governs: discount               # the decision type it judges
    gated: true                     # false: only log decisions, don't check them
    rules:
      max_value: 20                 # per decision
      cumulative: { window_days: 30, scope: subject, max_total: 30 } # across all agents
      min_confidence: 0.7
      required_evidence: [win_loss_history, competitor_quote]
    approver: outcome_owner         # or team_lead, or person:<id>
```

| The decision | Verdict |
| --- | --- |
| Is within every rule | **Allow**: approved at once, by the policy |
| Is over a limit, under the minimum confidence, or affects an outcome with an open incident | **Escalate**: waits for the approver |
| Lacks required evidence, a value or a subject, or needs an approver and has none | **Block** |

Changing a rule creates a new version. Past decisions keep the version that judged them.

**Shadow mode.** Set a policy to *Logged only* and its decisions are recorded but not checked. Open the policy in Registry and its **Shadow run** shows what the current rules would have blocked or held from those decisions, judged in the order they came in. Nothing is stopped. Then **Turn on blocking** saves a new version with checks on. Paused outcomes are not replayed, because past incidents don't count.

## How it works

| Part | Holds or does |
| --- | --- |
| **Relate** | Who owns what, plus decisions, subjects and evidence references. Embedded in the API, stored as one `.rl` file in the `graph` volume |
| **Postgres** | What happened: incidents, timers and raw evidence, plus append-only logs of incidents, decisions and ownership changes |
| **API** (`apps/api`) | Python and FastAPI. All logic, and the worker that runs escalation timers |
| **Web** (`apps/web`) | React, TypeScript, Tailwind and React Flow |

Incidents freeze their six answers when they open, so the record shows who was accountable then, even if ownership changes later.

**The demo clock.** `DEMO_CLOCK` in `deploy/docker-compose.yml` is `60`, so one real second counts as one minute in incidents and approval waits. Set it to `1` for real time. Policy windows, such as 30 days, always use real time.

## Contributing

Gap rules are one small file each and make a good first contribution. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[GNU AGPL v3](LICENSE). If you run a modified version for others over a network, you must offer them its source.
