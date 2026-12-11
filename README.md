# OutcomeOps

**Accountability for multi-team agents: know who owns, approves and answers for every agent that acts on your business.**

When Sales, Support, Ops and Engineering each deploy their own agents, things fall between teams: two agents discount the same customer, a dependency fails and nobody owns the outcome it broke, a risky decision has no approver. OutcomeOps keeps one graph of who owns what, and uses it to:

- **Find gaps before failure.** Outcomes with no owner, failures with no escalation route, decisions nobody can approve.
- **Judge every decision.** Agents ask before acting and get *allow*, *escalate* or *block*, with the reason. Limits are shared across teams.
- **Answer six questions the moment something fails.** Who owns the outcome, who responds, who approves, where it escalates, what recovery runs, and whether it met the SLA.
- **Trace the damage.** Pick a failed dependency, a misbehaving agent or a policy that was too loose, and see every decision it touched and who to tell.

Nothing about your business is built in. Teams, agents, outcomes, decision types and policies all come from one YAML file.

## Use case

Everyone is building tools for multi-agent orchestration: getting two bots to talk to each other. We solved the actual enterprise problem: Multi-Team Agents. When Sales, Support, Ops, and Engineering all deploy their own agents across the same company, you don't have a coding problem. You have an organizational accountability crisis.

Agents from different teams act on the same customers, outcomes and dependencies. The graph answers the questions that cross team lines: who owns an outcome, who must approve a decision, which decisions share a limit, and what a failed dependency touches. The relationships that matter are ownership (`OWNS_OUTCOME`, `OWNS_AGENT`), dependency (`DEPENDS_ON`, `AFFECTS`), governance (`GOVERNS`, `APPROVER`) and response (`TRIGGERS`, `ROUTES_TO`).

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

## Setup and run

You need Docker with Compose v2, and ports 8080 and 8000 free. Nothing else is installed on the host.

```sh
git clone https://github.com/suseendar1414/OutcomeOps.git
cd OutcomeOps
docker compose -f deploy/docker-compose.yml up -d --build
```

Open <http://localhost:8080> and click **Load the example org**. The first start takes a few minutes while images download. For a guided tour, follow the [demo script](docs/demo.md).

To stop it, run `docker compose -f deploy/docker-compose.yml down`. Adding `-v` also deletes all data: the graph and the Postgres logs.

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

## How it uses Relate

- **Mode: single file.** The whole graph is one `.rl` file, opened in-process by the API. Relate is embedded, so there is no database server to run.
- **Why this mode:**
  - The graph has to survive restarts, and the demo needs the same org every time. One file gives durable storage without a second service. The Neo4j container this replaced is gone.
  - It is easy to mount and copy. The file sits in one Docker volume, so backing it up is one file.
  - Relate allows one writer per file, and a connection can only be used on the thread that opened it. The API opens the file for each graph session and serializes sessions with a lock, so the file is only held while a request or the escalation worker is using it. Run one API process.
  - Directory mode would also work. A single file was simpler to mount, and the file is what Relate's docs describe as the single-file store.
  - In-memory is used only by the self-check (`GRAPH_PATH=:memory:`), which runs without touching stored data.
- **What the graph models:** teams, people, agents, outcomes, dependencies, failure modes, decision types, policies and their versions, playbooks, escalation routes, subjects (customers) and each decision. The relationships that matter are ownership (`OWNS_OUTCOME`, `OWNS_AGENT`, `OWNS_DEPENDENCY`), dependency and effect (`DEPENDS_ON`, `AFFECTS`, `MAY_PROPOSE`), governance (`GOVERNS`, `APPROVER`, `EVALUATED_BY`), and response (`TRIGGERS`, `ROUTES_TO`, `RECOVERED_BY`). Postgres keeps the logs and the timers.
- **Caveats:** Relate is marked Alpha in its package metadata. The API uses a thin adapter in `apps/api/outcomeops/db.py` that gives it the Neo4j driver's session and transaction interface. The adapter is the only code that talks to Relate.

## How it works

| Part | Holds or does |
| --- | --- |
| **Relate** | Who owns what, plus decisions, subjects and evidence references. Embedded in the API, stored as one `.rl` file in the `graph` volume |
| **Postgres** | What happened: incidents, timers and raw evidence, plus append-only logs of incidents, decisions and ownership changes |
| **API** (`apps/api`) | Python and FastAPI. All logic, and the worker that runs escalation timers |
| **Web** (`apps/web`) | React, TypeScript, Tailwind and React Flow |

Incidents freeze their six answers when they open, so the record shows who was accountable then, even if ownership changes later.

**The demo clock.** `DEMO_CLOCK` in `deploy/docker-compose.yml` is `60`, so one real second counts as one minute in incidents and approval waits. Set it to `1` for real time. Policy windows, such as 30 days, always use real time.

## Where the data lives

- **The graph, running:** the file `/data/outcomeops.rl` inside the API container, on the Docker volume `outcomeops_graph`. Set by `GRAPH_PATH` in `deploy/docker-compose.yml`.
- **The logs and timers:** the Postgres volume `outcomeops_postgres`.
- **In this repo:** [`examples/outcomeops-demo.rl`](examples/outcomeops-demo.rl), a sample Relate store. It holds the example org (7 teams, 11 people, 5 agents, 4 outcomes) and the 7 example decisions. Incidents and timers are in Postgres, not in the graph file. It is the only `.rl` file tracked. Any other graph file is ignored.

**Inspect the sample without Docker.** It is a single Relate file, so you can open it read-only with the Python library:

```sh
pip install relate-db
python -c "import relate; c = relate.connect('examples/outcomeops-demo.rl', read_only=True); print(c.execute('MATCH (d:Decision)-[:ON_SUBJECT]->(s) RETURN d.id AS id, s.external_id AS customer, d.status AS status').fetchall())"
```

**Start from the sample.** After the first `up`, copy it into the running store's volume, then restart the API:

```sh
docker run --rm -v outcomeops_graph:/data -v "$PWD/examples:/src" alpine cp /src/outcomeops-demo.rl /data/outcomeops.rl
docker compose -f deploy/docker-compose.yml restart api
```

To copy the live store out instead, run `docker cp outcomeops-api-1:/data/outcomeops.rl .` while the API is idle.

## Contributing

Gap rules are one small file each and make a good first contribution. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[GNU AGPL v3](LICENSE). If you run a modified version for others over a network, you must offer them its source.
