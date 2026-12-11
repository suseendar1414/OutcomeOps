# Contributing

## Set up

Start everything as described in the [README](README.md), then after changing code:

```sh
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml exec api python -m outcomeops.check
```

The second command checks the example org, gap rules, registry, incidents and decisions. It rolls everything back, so it is safe to run on an install with data. Run it before opening a pull request.

For quick work on the web app, run it outside Docker. It uses the API on port 8000:

```sh
cd apps/web
npm install
npm run dev
```

`npm run build` also type-checks.

## Where things are

```
apps/api/outcomeops/
  main.py          endpoints and the background worker
  registry.py      editing the graph, YAML import
  decisions.py     judging, recording and approving decisions
  incidents.py     the six answers, escalation, recovery, SLA
  analytics.py     blast radius and bottlenecks
  gaps.py          runs the gap rules
  cypher/          graph queries; cypher/gaps/ has one file per gap rule
  migrations/      Postgres tables
  check.py         the checks
apps/web/src/
  pages/           one file per screen
deploy/            docker-compose.yml
```

## Add a gap rule

A rule is one `.cypher` file in `apps/api/outcomeops/cypher/gaps/`. No other code is needed. For example, `no_team_lead.cypher`:

```cypher
// name: Team has no lead
// severity: low
// fix: Choose a lead for the team
MATCH (n:Team)
RETURN n, EXISTS { (n)<-[:LEADS_TEAM]-(:Person) } AS ok
```

1. Start with the three comment lines. Severity is `high`, `medium` or `low`.
2. Return **one row for every node you check**, not just the bad ones: the node as `n` and whether it passed as `ok`. Coverage is the share of all rows that pass.
3. Rebuild, and your rule appears on the Gaps screen.
4. Update `check.py`. A new rule changes the expected number of checks, so that assertion fails until you do. Add a case that makes your rule fire.

Without a form, the Gaps screen shows your `fix` text. To add a form, add a case to `FixForm` in `apps/web/src/pages/Gaps.tsx`.

## Pull requests

- Keep each one to a single change, and say how you tested it.
- If you change a table, add a migration. `docker compose -f deploy/docker-compose.yml exec api alembic check` tells you if one is missing.
- By contributing, you agree that your work is licensed under the [AGPL v3](LICENSE).
