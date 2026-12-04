import type { ReactNode } from 'react'
import { useGaps, useGraph, useIncidents, type Gap, type GraphNode, type IncidentSummary } from '../api'
import { gapsByNode, index, type Index } from '../graph'
import { Card, ErrorNote, Pill, formatMinutes } from '../ui'
import { IncidentRow } from './Overview'

export function Outcomes({ id }: { id: string | undefined }) {
  const { data: graph } = useGraph()
  const { data: gapData, error } = useGaps()
  const { data: incidentData } = useIncidents()
  if (!graph || !gapData || !incidentData) return <ErrorNote error={error} />

  const g = index(graph)
  const gaps = gapsByNode(gapData.gaps, g)
  const outcomes = graph.nodes.filter((n) => n.type === 'Outcome')
  const incidentsOf = (o: GraphNode) =>
    incidentData.incidents.filter((i) => i.snapshot.outcomes.some((hit) => hit.id === o.id))
  const selected = outcomes.find((o) => o.id === id)
  if (selected)
    return <Detail o={selected} g={g} gaps={gaps} incidents={incidentsOf(selected)} demoClock={incidentData.demo_clock} />

  return (
    <>
      <h1>Outcomes</h1>
      <p className="mt-1.5 mb-6 text-muted">
        Every business outcome has one accountable person. Select one to see what it relies on and what could break it.
      </p>
      <div className="overflow-x-auto rounded-xl border border-line p-2">
        <table className="w-full min-w-[820px] text-left text-sm">
          <thead className="text-xs text-muted">
            <tr>
              {['Outcome', 'Owner', 'Crit.', 'SLA', 'Agents', 'Depends on', 'Status'].map((h) => (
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
                  <a href={`#outcomes/${o.id}`} className="underline">
                    {o.name}
                  </a>
                </td>
                <td className="p-2">{g.out(o.id, 'ACCOUNTABLE_TO')[0]?.name ?? <Pill tone="bad">No owner</Pill>}</td>
                <td className="p-2">{o.criticality ?? '—'}</td>
                <td className="p-2 whitespace-nowrap">{o.sla_min == null ? '—' : formatMinutes(o.sla_min)}</td>
                <td className="p-2">{names(agentsOf(o, g))}</td>
                <td className="p-2">{names(g.out(o.id, 'DEPENDS_ON'))}</td>
                <td className="p-2">
                  <Status incidents={incidentsOf(o)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

const names = (nodes: GraphNode[]) => nodes.map((n) => n.name).join(', ') || '—'

const agentsOf = (o: GraphNode, g: Index) => [
  ...new Set(g.into(o.id, 'AFFECTS').flatMap((d) => g.into(d.id, 'PROPOSES'))),
]

const Status = ({ incidents }: { incidents: IncidentSummary[] }) =>
  incidents.some((i) => i.status !== 'resolved') ? <Pill tone="bad">At risk</Pill> : <Pill tone="good">Healthy</Pill>

type DetailProps = {
  o: GraphNode
  g: Index
  gaps: Map<string, Gap[]>
  incidents: IncidentSummary[]
  demoClock: number
}

function Detail({ o, g, gaps, incidents, demoClock }: DetailProps) {
  const owner = g.out(o.id, 'ACCOUNTABLE_TO')[0]
  const dependencies = g.out(o.id, 'DEPENDS_ON')
  const agents = agentsOf(o, g)
  const failures = [...dependencies, ...agents].flatMap((source) =>
    g.out(source.id, 'CAN_FAIL_AS').map((failure) => ({ source, failure })),
  )
  const related = [o, ...dependencies, ...agents, ...failures.map((f) => f.failure)]
  const found = related.flatMap((n) => (gaps.get(n.id) ?? []).map((gap) => ({ n, gap })))

  return (
    <>
      <p className="mb-2 text-sm">
        <a href="#outcomes" className="underline">
          All outcomes
        </a>
      </p>
      <h1>{o.name}</h1>
      <p className="mt-1.5 mb-6 flex flex-wrap items-center gap-2 text-muted">
        <Status incidents={incidents} />
        <span>
          {owner ? `${owner.name}, ${owner.title}, is accountable` : 'Nobody is accountable'} · {o.criticality}
          {o.sla_min != null && ` · Recovery SLA ${formatMinutes(o.sla_min)}`}
        </span>
        <a href={`#registry/outcomes/${o.id}`} className="font-semibold text-ink underline">
          Edit
        </a>
        <a href={`#graph/${o.id}`} className="font-semibold text-ink underline">
          Show in graph
        </a>
      </p>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Card title="Depends on">
          <List empty="No dependencies recorded.">
            {dependencies.map((d) => (
              <Row key={d.id} name={d.name} detail={g.out(d.id, 'OWNED_BY')[0]?.name ?? 'No owning team'} />
            ))}
          </List>
        </Card>
        <Card title="AI decisions that affect it">
          <List empty="No agent decisions affect this outcome.">
            {g.into(o.id, 'AFFECTS').map((d) => {
              const policy = g.out(d.id, 'BASED_ON')[0]
              const approver = policy && g.out(policy.id, 'APPROVER')[0]
              return (
                <Row
                  key={d.id}
                  name={d.name}
                  detail={`${names(g.into(d.id, 'PROPOSES'))} · ${policy?.name ?? 'No policy'} · ${approver ? `approved by ${approver.name}` : 'no approver'}`}
                />
              )
            })}
          </List>
        </Card>
        <Card title="What could break it">
          <List empty="No failure modes recorded.">
            {failures.map(({ source, failure }) => (
              <Row
                key={failure.id}
                name={failure.name}
                detail={`${source.name} · ${names(g.route(failure.id)) === '—' ? 'no route' : `pages ${g
                  .route(failure.id)
                  .map((n) => n.name)
                  .join(' → ')}`} · ${g.out(failure.id, 'RECOVERED_BY')[0]?.name ?? 'no playbook'}`}
              />
            ))}
          </List>
        </Card>
        <Card title="Gaps that put it at risk">
          <List empty="No gaps. Everything it relies on has an owner and a plan.">
            {found.map(({ n, gap }) => (
              <Row key={gap.rule + gap.node.id + gap.node.name + n.id} name={n.name} detail={gap.name} bad />
            ))}
          </List>
          {found.length > 0 && (
            <a href="#gaps" className="mt-2 inline-block font-semibold underline">
              Fix in Gaps
            </a>
          )}
        </Card>
        <Card title="Incidents">
          {incidents.length === 0 && <p className="text-muted">No incidents have hit this outcome.</p>}
          <div className="grid gap-2">
            {incidents.map((i) => (
              <IncidentRow key={i.id} incident={i} demoClock={demoClock} />
            ))}
          </div>
        </Card>
      </div>
    </>
  )
}

const List = ({ empty, children }: { empty: string; children: ReactNode[] }) =>
  children.length ? <ul className="divide-y divide-line">{children}</ul> : <p className="text-muted">{empty}</p>

const Row = ({ name, detail, bad }: { name: string; detail: string; bad?: boolean }) => (
  <li className="py-2">
    <b>{name}</b>
    <div className={`text-sm ${bad ? 'font-semibold text-bad' : 'text-muted'}`}>{detail}</div>
  </li>
)
