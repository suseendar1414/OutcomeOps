import type { ReactNode } from 'react'
import { ImportOrg } from '../ImportOrg'
import { useBottlenecks, useDecisions, useGaps, useGraph, useIncidents, type IncidentSummary } from '../api'
import { Card, Empty, ErrorNote, Pill, formatMinutes, minutesBetween, useNow } from '../ui'

export function Overview({ actAs }: { actAs: string }) {
  const graph = useGraph()
  const gaps = useGaps()
  const decisions = useDecisions()
  const incidents = useIncidents()
  if (!graph.data || !gaps.data || !decisions.data || !incidents.data)
    return <ErrorNote error={gaps.error ?? decisions.error} />

  const { nodes, edges } = graph.data
  if (nodes.length === 0)
    return (
      <>
        <h1>Bring your own org</h1>
        <p className="mt-1.5 mb-6 max-w-2xl text-muted">
          OutcomeOps needs to know who owns what. Import your teams, people, agents, outcomes, dependencies and policies
          from one YAML file, or add them by hand in the{' '}
          <a href="#registry" className="font-semibold text-ink underline">
            Registry
          </a>
          .
        </p>
        <ImportOrg actAs={actAs} offerExample />
      </>
    )
  const count = (type: string) => nodes.filter((n) => n.type === type).length
  const outcomes = nodes.filter((n) => n.type === 'Outcome')
  const ownerOf = (id: string) => {
    const edge = edges.find((e) => e.type === 'OWNS_OUTCOME' && e.target === id)
    return nodes.find((n) => n.id === edge?.source)
  }
  const active = incidents.data.incidents.filter((i) => i.status !== 'resolved')
  const resolved = incidents.data.incidents.filter((i) => i.status === 'resolved').slice(0, 3)
  const atRisk = new Set(active.flatMap((i) => i.snapshot.outcomes.map((o) => o.id)))
  const { coverage, gaps: found } = gaps.data
  const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

  return (
    <>
      <h1>
        {active.length === 0
          ? coverage === null
            ? 'Nothing to check yet'
            : `${coverage}% of your agent workflows have clear accountability`
          : active.length === 1
            ? `${active[0].snapshot.failure.name} has ${plural(atRisk.size, 'outcome')} at risk`
            : `${active.length} incidents have ${plural(atRisk.size, 'outcome')} at risk`}
      </h1>
      <p className="mt-1.5 mb-6 text-muted">
        {plural(outcomes.length, 'business outcome')}, {plural(count('Agent'), 'agent')}, {count('Dependency')}{' '}
        dependencies across {plural(count('Team'), 'team')}.
      </p>

      <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi label="Accountability coverage" highlight>
          {coverage === null ? '—' : `${coverage}%`}
        </Kpi>
        <Kpi label="Open gaps">{found.length}</Kpi>
        <Kpi label="Open incidents">
          <span className={active.length ? 'text-bad' : ''}>{active.length}</span>
        </Kpi>
        <Kpi label="Decisions awaiting approval">{decisions.data.filter((d) => d.status === 'pending').length}</Kpi>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Card title="Business outcomes">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-muted">
                <tr>
                  {['Outcome', 'Owner', 'Crit.', 'SLA', 'Status'].map((h) => (
                    <th key={h} className="border-b border-line p-2 font-semibold">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {outcomes.map((o) => (
                  <tr key={o.id}>
                    <td className="p-2 font-bold">
                      <a href={`#outcomes/${o.id}`} className="hover:underline">
                        {o.name}
                      </a>
                    </td>
                    <td className="p-2">{ownerOf(o.id)?.name ?? <Pill tone="bad">No owner</Pill>}</td>
                    <td className="p-2">{o.criticality ?? '—'}</td>
                    <td className="p-2 whitespace-nowrap">{o.sla_min == null ? '—' : formatMinutes(o.sla_min)}</td>
                    <td className="p-2">
                      {atRisk.has(o.id) ? <Pill tone="bad">At risk</Pill> : <Pill tone="good">Healthy</Pill>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <div className="grid gap-5">
          <Card title="Incidents">
            {active.length === 0 && (
              <Empty>
                No open incidents.
                <br />
                Use <b>Simulate failure</b> to see how OutcomeOps routes one.
              </Empty>
            )}
            <div className="grid gap-2">
              {[...active, ...resolved].map((i) => (
                <IncidentRow key={i.id} incident={i} demoClock={incidents.data.demo_clock} />
              ))}
            </div>
          </Card>
          <Card title="Top gaps">
            {found.length === 0 && <p className="text-muted">No gaps found.</p>}
            <ul className="divide-y divide-line">
              {found.slice(0, 3).map((g) => (
                <li key={g.rule + g.node.name} className="py-2.5">
                  <div className="text-xs font-bold text-bad">{g.name}</div>
                  {g.node.name}
                </li>
              ))}
            </ul>
            {found.length > 0 && (
              <a href="#gaps" className="mt-2.5 inline-block font-semibold underline">
                See all {plural(found.length, 'gap')}
              </a>
            )}
          </Card>
        </div>
      </div>
      <Bottlenecks />
    </>
  )
}

const ago = (minutes: number) => (minutes < 1 ? 'under a minute' : formatMinutes(minutes))

function Bottlenecks() {
  const { data, error } = useBottlenecks()
  if (!data) return <ErrorNote error={error} />
  const { policies, approvers, collisions } = data
  const column = (title: string, empty: string, rows: { key: string; name: ReactNode; detail: string }[]) => (
    <div>
      <h3 className="mb-1 text-sm font-semibold text-muted">{title}</h3>
      {rows.length === 0 && <p className="py-2 text-sm text-muted">{empty}</p>}
      <ul className="divide-y divide-line">
        {rows.map((r) => (
          <li key={r.key} className="py-2">
            <b>{r.name}</b>
            <div className="text-sm text-muted">{r.detail}</div>
          </li>
        ))}
      </ul>
    </div>
  )
  return (
    <div className="mt-5">
      <Card title={`Where decisions get stuck, last ${data.window_days} days`}>
        <div className="grid gap-6 md:grid-cols-3">
          {column(
            'Policies that escalate most',
            'Nothing escalated.',
            policies.map((p) => ({
              key: p.id,
              name: (
                <a href={`#blast-radius/${p.id}`} className="hover:underline">
                  {p.name}
                </a>
              ),
              detail: `${p.escalated} of ${p.total} decisions needed a person`,
            })),
          )}
          {column(
            'Slowest approvers',
            'Nobody has been asked.',
            approvers.map((a) => ({
              key: a.id,
              name: a.name,
              detail: [
                a.waiting > 0 && `${a.waiting} waiting, longest ${ago(a.longest_wait_min!)}`,
                a.decided > 0 && `${a.decided} decided, average ${ago(a.average_min!)}`,
              ]
                .filter(Boolean)
                .join(' · '),
            })),
          )}
          {column(
            'Teams whose agents collide',
            'No two teams hit the same limit.',
            collisions.map((c) => ({
              key: c.teams.map((t) => t.id).join(),
              name: c.teams.map((t) => t.name).join(' and '),
              detail: `${c.count} time${c.count === 1 ? '' : 's'} over a shared limit`,
            })),
          )}
        </div>
      </Card>
    </div>
  )
}

const Kpi = ({ label, highlight, children }: { label: string; highlight?: boolean; children: ReactNode }) => (
  <div className={`rounded-xl border px-4 py-3.5 ${highlight ? 'border-brand bg-brand' : 'border-line'}`}>
    <b className="block text-4xl leading-tight font-extrabold tracking-tight">{children}</b>
    <span className={`text-sm ${highlight ? 'text-[#3d3a2a]' : 'text-muted'}`}>{label}</span>
  </div>
)

export function IncidentRow({ incident: i, demoClock }: { incident: IncidentSummary; demoClock: number }) {
  const now = useNow()
  const left = i.sla_deadline && minutesBetween(now, i.sla_deadline, demoClock)
  return (
    <a
      href={`#incident/${i.id}`}
      className="flex items-center justify-between gap-2.5 rounded-xl border border-line px-3 py-2.5 hover:border-ink"
    >
      <span>
        <b>{i.snapshot.failure.name}</b>
        <br />
        <span className="text-sm text-muted">
          {i.status === 'resolved'
            ? `Recovered in ${formatMinutes(minutesBetween(i.opened_at, i.resolved_at!, demoClock))}`
            : left === null || left === ''
              ? 'No SLA'
              : left < 0
                ? `${formatMinutes(-left)} past SLA`
                : `${formatMinutes(left)} left on SLA`}
        </span>
      </span>
      {i.status === 'resolved' ? (
        i.sla_met === null ? (
          <Pill tone="neutral">Resolved</Pill>
        ) : (
          <Pill tone={i.sla_met ? 'good' : 'bad'}>SLA {i.sla_met ? 'met' : 'missed'}</Pill>
        )
      ) : (
        <Pill tone={i.status === 'open' ? 'bad' : 'warn'}>{i.status === 'open' ? 'Open' : 'Recovering'}</Pill>
      )}
    </a>
  )
}
