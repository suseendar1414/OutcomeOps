# Demo script

Two versions: a two-minute video, and a full walkthrough of about five minutes. Both use the same four screens: **Decisions**, **Incident**, **Gaps** and **Graph**. One real second is one minute on the demo clock, so once you simulate a failure, the timings matter.

## Before you start

Start the stack. Everything is built from this repo:

```sh
docker compose -f deploy/docker-compose.yml up -d --build
```

Check it is up: `curl localhost:8000/health` should return `{"graph":"ok","postgres":"ok"}`. Open <http://localhost:8080> and set **View as** to Alex Morgan, AI Platform Lead.

For a clean start, run `docker compose -f deploy/docker-compose.yml down -v` first. **This deletes the graph and the Postgres logs.** Then start the stack again and click **Load the example org**.

## Two-minute video

**0:00 · Hook (dashboard, Overview)**
> "Five AI agents across four teams, and this org scores 87% on accountability. Here are the gaps."

**0:10 · The cap (Decisions)**
- Open the held Acme decision and point at the bar: 18 from one decision, 15 from the next.
- Say: "Each is fine alone. Together they break the limit of 30. It stopped, and it found Nina Patel."

**0:35 · Docker and the terminal**
- Run `docker compose -f deploy/docker-compose.yml ps`. Three services are running: web, API and Postgres. Say: "Everything is pre-built. One command starts it."
- Run `curl localhost:8000/health`.

**1:00 · Something fails (Incident, Graph)**
- Click **Simulate failure**, then **Data Warehouse stale**.
- Show the six answers. Then open **Graph**: the failure is red, from the dependency through to both outcomes.
- Say: "Nobody approved, so it escalated to Tom Weber on its own."

**1:25 · Relate in the terminal**
```sh
python -c "import relate; c = relate.connect('examples/outcomeops-demo.rl', read_only=True); print(c.execute('MATCH (d:Decision)-[:ON_SUBJECT]->(s) RETURN d.id AS id, s.external_id AS customer, d.status AS status').fetchall())"
```
> "The whole graph is one Relate file. This is the same data the dashboard reads, queried directly with Cypher."

**1:45 · Close**
> "Teams, agents, policies and decisions are one connected graph. The install is five steps, on the slides."

If you're short on time, cut **Graph** first.

## Full walkthrough

### 1. Two agents, one customer (60 s)

**Decisions → the Acme decision.** "The Pricing Agent gave Acme Corp 18%. Then the Renewals Agent, from a different team, offered Acme another 15%. Each is fine alone. Together they reach 33%, over the limit of 30."

- Point at the bar: 18 before, 15 from this decision.
- "It stopped, and it found the right person: Nina Patel."
- Leave it pending. You need it in the next steps.

### 2. Something fails (2 min)

**Simulate failure → Data Warehouse stale.** The clock is running.

| Real time | What happens | Say |
| --- | --- | --- |
| 0 s | The six answers appear | "One failure, two outcomes, two different owners. We know who responds, who approves and how long we have." |
| | Scroll to Blast radius | "Decisions on those outcomes are on hold, including the Acme decision." |
| 20 s | Escalates to Tom Weber | "Nobody approved, so it went up a level by itself." |
| By 60 s | Set **View as** to Tom Weber, click **Approve playbook** | "Only Tom can do this." |
| 45 s after approving | Resolves itself, SLA met | "And there is the record, which nobody can edit." |

The SLA runs out at 120 s and recovery takes 45 s, so **approve before 75 s** or the SLA is missed.

Fill the 45 seconds with **Graph**: the failure is red from the dependency through to both outcomes. Then go back to **Incident**.

### 3. A person decides (30 s)

Set **View as** to Nina Patel. **Decisions** → the Acme decision. It is no longer on hold. Add a note, click **Approve**, and show it in the history.

### 4. The failure nobody planned for (90 s)

**Simulate failure → Contract API timeout.** Four of the six answers are red. "No route, no approver, no playbook. This is what happens today in most companies."

**Gaps.** "We knew before it failed." Fix both Contract API gaps:

1. **Failure has no escalation path → Fix.** Choose RevOps, click **Add level**, choose Nina Patel, then **Save route**.
2. **Failure has no recovery playbook → Fix.** Type "Switch to manual contracts", choose Nina Patel, then **Save**.

Coverage goes from 87% to 92%. The open incident keeps its original answers, because it records what was true when it happened.

### 5. Close (15 s)

"This is a decision check across teams, with a record of who decided and why. It is not a general governance dashboard. The cap is the part that needs the graph: no single team's tool can see the other team's agent."

### If you have time

**Registry → Import from a YAML file.** "None of this was about sales. Your teams, agents and policies go in one file."

## If something goes wrong

- **You missed the SLA.** Say so: "and the record shows we missed it." Then carry on.
- **An incident is stuck open.** Click **Mark as resolved** on it. Each failure can only have one open incident.
- **Start again.** Run `down -v`, then the start command at the top.
- **Decision numbers differ.** They come from the database, so read them from the screen. Search for the Acme decision by customer, not by number.
