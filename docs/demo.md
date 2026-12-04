# Demo script

About six minutes. One real second is one minute on the demo clock, so once you simulate a failure, the timings below matter.

## Before you start

Start from an empty install. **This deletes everything in it:**

```sh
docker compose -f deploy/docker-compose.yml down -v
docker compose -f deploy/docker-compose.yml up -d --build
```

Open <http://localhost:8080>, click **Load the example org**, and set **View as** to Alex Morgan, AI Platform Lead.

## 1. The problem (30 s)

**Overview.** "Five AI agents: four run by four different teams, and one with no team at all. This org scores 87% on accountability, and these five gaps are where things would fall through."

## 2. Two agents, one customer (60 s)

**Decisions → D-7.** "The Pricing Agent gave Acme Corp 18%. Then the Renewals Agent, from a different team, offered Acme another 15%. Each is fine alone. Together they reach 33%, over the limit of 30."

- Point at the bar: 18 before, 15 from this decision.
- "It stopped, and it found the right person: Nina Patel."
- Leave it pending. You need it in the next step.

## 3. Something fails (2 min)

**Simulate failure → Data Warehouse stale.** The clock is running.

| Real time | What happens | Say |
| --- | --- | --- |
| 0 s | The six answers appear | "One failure, two outcomes, two different owners. We know who responds, who approves and how long we have." |
| | Scroll to Blast radius | "Decisions on those outcomes are on hold, including D-7." |
| 20 s | Escalates to Tom Weber | "Nobody approved, so it went up a level by itself." |
| By 60 s | Set **View as** to Tom Weber, click **Approve playbook** | "Only Tom can do this." |
| 45 s after approving | Resolves itself, SLA met | "And there is the record, which nobody can edit." |

The SLA runs out at 120 s and recovery takes 45 s, so **approve before 75 s** or the SLA is missed.

Fill the 45 seconds with **Graph**: the failure is red from the dependency through to both outcomes. Then go back to **Incident**.

## 4. A person decides (30 s)

Set **View as** to Nina Patel. **Decisions → D-7.** It is no longer on hold. Add a note, click **Approve**, and show it in the history.

## 5. What did that policy let through? (45 s)

On D-7, click **Discount Policy v1**. "Say we decide this policy was too loose. Here is every decision it judged, every customer, and who to tell."

## 6. The failure nobody planned for (75 s)

**Simulate failure → Contract API timeout.** Four of the six answers are red. "No route, no approver, no playbook. This is what happens today in most companies."

**Gaps.** "We knew before it failed." Fix both Contract API gaps:

1. **Failure has no escalation path → Fix.** Choose RevOps, click **Add level**, choose Nina Patel, then **Save route**.
2. **Failure has no recovery playbook → Fix.** Type "Switch to manual contracts", choose Nina Patel, then **Save**.

Coverage goes from 87% to 92%. The open incident keeps its original answers, because it records what was true when it happened.

## 7. Close (15 s)

**Registry → Import from a YAML file.** "None of this was about sales. Your teams, agents and policies go in one file."

## If something goes wrong

- **You missed the SLA.** Say so: "and the record shows we missed it." Then carry on.
- **An incident is stuck open.** Click **Mark as resolved** on it. Each failure can only have one open incident.
- **Start again.** Run the two commands at the top.
