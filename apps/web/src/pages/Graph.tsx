import {
  BaseEdge, Controls, Handle, Position, ReactFlow, type Edge, type EdgeProps, type Node, type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useMemo, type ReactNode } from 'react'
import { useGaps, useGraph, useIncidents, type Gap, type Graph, type GraphNode } from '../api'
import { gapsByNode, index, type Index } from '../graph'
import { useSimulate } from '../simulate'
import { Button, ErrorNote, Pill, formatMinutes } from '../ui'

const COLUMNS = [
  ['Agent', 'Agents'],
  ['Outcome', 'Outcomes'],
  ['Dependency', 'Dependencies'],
  ['FailureMode', 'Failure modes'],
] as const
const WIDTH = 205
const HEIGHT = 72
const COLUMN_GAP = 258
const ROW_GAP = 96

// Fixed sizes and link points. Without them React Flow hides every box until it has measured
// it, on each update: boxes flicker when selected and drop keyboard focus.
const FIXED = {
  width: WIDTH,
  height: HEIGHT,
  handles: [
    { type: 'target' as const, position: Position.Left, x: 0, y: HEIGHT / 2, width: 1, height: 1 },
    { type: 'source' as const, position: Position.Right, x: WIDTH, y: HEIGHT / 2, width: 1, height: 1 },
  ],
}

function subtitle(n: GraphNode, g: Index) {
  if (n.type === 'Outcome') return g.ownerOf(n.id)?.name ?? 'No owner'
  if (n.type === 'FailureMode') {
    const playbook = g.out(n.id, 'RECOVERED_BY').length > 0
    if (g.route(n.id).length === 0) return playbook ? 'No route' : 'No route, no playbook'
    return playbook ? 'Route and playbook' : 'No playbook'
  }
  return g.teamOf(n.id)?.name ?? 'No team'
}

type BoxData = { name: string; sub: string; bar: string; gap: boolean; hot: boolean; selected: boolean }

function Box({ id, data: d }: NodeProps<Node<BoxData>>) {
  return (
    <a
      href={`#graph/${id}`}
      draggable={false}
      aria-current={d.selected || undefined}
      style={{ width: WIDTH, height: HEIGHT, borderLeftColor: d.bar }}
      className={`flex flex-col justify-center rounded-lg border border-l-4 px-3 ${d.hot ? 'bg-bad-soft' : 'bg-white'} ${
        d.gap ? 'border-dashed border-y-bad border-r-bad' : 'border-line'
      } ${d.selected ? 'ring-2 ring-ink' : 'hover:ring-2 hover:ring-line'}`}
    >
      <Handle type="target" position={Position.Left} className="invisible" />
      <b className="line-clamp-2 text-[15px] leading-tight" title={d.name}>
        {d.name}
      </b>
      <span className={`truncate text-[13px] ${d.sub.startsWith('No ') ? 'text-bad' : 'text-muted'}`}>{d.sub}</span>
      {d.gap && <span className="sr-only">Has a gap.</span>}
      {d.hot && <span className="sr-only">In an open incident.</span>}
      <Handle type="source" position={Position.Right} className="invisible" />
    </a>
  )
}

const Heading = ({ data }: NodeProps<Node<{ name: string }>>) => (
  <div style={{ width: WIDTH }} className="text-center text-base font-bold text-muted">
    {data.name}
  </div>
)
const nodeTypes = { box: Box, heading: Heading }

/** A link that skips columns runs between the rows, so it doesn't look like it starts at a box on the way. */
function Bypass({ sourceX: x1, sourceY: y1, targetX: x2, targetY: y2, style, data }: EdgeProps<Edge<{ lane: number }>>) {
  const bend = COLUMN_GAP - WIDTH
  const y = data!.lane
  const path =
    `M${x1} ${y1} C${x1 + bend / 2} ${y1} ${x1 + bend / 2} ${y} ${x1 + bend} ${y} ` +
    `L${x2 - bend} ${y} C${x2 - bend / 2} ${y} ${x2 - bend / 2} ${y2} ${x2} ${y2}`
  return <BaseEdge path={path} style={style} />
}
const edgeTypes = { bypass: Bypass }

function layout(graph: Graph, g: Index, gaps: Map<string, Gap[]>, hot: Set<string>, selected: string | undefined) {
  const row = new Map<string, number>()
  const nodes: Node[] = []
  const tallest = Math.max(...COLUMNS.map(([type]) => graph.nodes.filter((n) => n.type === type).length))
  COLUMNS.forEach(([type, title], column) => {
    // Place each node near whatever links to it, so fewer lines cross.
    const weight = (id: string) => {
      const rows = g.links.filter((l) => l.to === id && row.has(l.from)).map((l) => row.get(l.from)!)
      return rows.length ? rows.reduce((a, b) => a + b) / rows.length : Infinity
    }
    const items = graph.nodes
      .filter((n) => n.type === type)
      .map((n) => ({ n, w: weight(n.id) }))
      .sort((a, b) => (a.w === b.w ? 0 : a.w - b.w))
    const x = column * COLUMN_GAP
    nodes.push({ id: `heading-${type}`, type: 'heading', position: { x, y: -44 }, data: { name: title }, width: WIDTH, height: 24 })
    items.forEach(({ n }, i) => {
      const y = (i + (tallest - items.length) / 2) * ROW_GAP
      row.set(n.id, y)
      const bar =
        type === 'Outcome'
          ? 'var(--color-brand)'
          : type === 'FailureMode'
            ? 'var(--color-bad)'
            : (g.colour(g.teamOf(n.id)) ?? 'var(--color-line)')
      const data: BoxData = {
        name: n.name, sub: subtitle(n, g), bar, gap: gaps.has(n.id), hot: hot.has(n.id), selected: n.id === selected,
      }
      nodes.push({ id: n.id, type: 'box', position: { x, y }, data, style: { pointerEvents: 'all' }, ...FIXED })
    })
  })
  // The nearest height to a box's middle where a line crosses the two middle columns without
  // touching a box. Below the lowest box is always clear.
  const middle = graph.nodes.filter((n) => n.type === 'Outcome' || n.type === 'Dependency').map((n) => row.get(n.id)!)
  const lanes = Array.from({ length: 2 * tallest + 1 }, (_, i) => (i * ROW_GAP) / 2 - (ROW_GAP - HEIGHT) / 2).filter(
    (y) => middle.every((top) => y < top - 4 || y > top + HEIGHT + 4),
  )
  const laneFor = (id: string) => {
    const centre = row.get(id)! + HEIGHT / 2
    return lanes.reduce((best, y) => (Math.abs(y - centre) < Math.abs(best - centre) ? y : best))
  }
  const edges: Edge[] = g.links.map(({ from, to }) => {
    const strong = hot.has(from) && hot.has(to)
    const picked = from === selected || to === selected
    const stroke = strong ? 'var(--color-bad)' : picked ? 'var(--color-ink)' : '#c5cbd2'
    const skips = g.byId.get(from)!.type === 'Agent' && g.byId.get(to)!.type === 'FailureMode'
    return {
      id: `${from} ${to}`, source: from, target: to, type: skips ? 'bypass' : 'default',
      data: skips ? { lane: laneFor(from) } : undefined,
      style: { stroke, strokeWidth: strong || picked ? 2.5 : 1.5 },
    }
  })
  return { nodes, edges }
}

export function GraphPage({ selected }: { selected: string | undefined }) {
  const { data: graph } = useGraph()
  const { data: gapData, error } = useGaps()
  const { data: incidents } = useIncidents()

  // A string, so polling incidents doesn't redraw the graph unless something changed.
  const hotKey = (incidents?.incidents ?? [])
    .filter((i) => i.status !== 'resolved')
    .flatMap(({ snapshot: s }) => [s.failure.id, s.source.id, ...s.outcomes.map((o) => o.id)])
    .join(' ')
  const view = useMemo(() => {
    if (!graph || !gapData) return null
    const g = index(graph)
    const gaps = gapsByNode(gapData.gaps, g)
    return { g, gaps, ...layout(graph, g, gaps, new Set(hotKey.split(' ')), selected) }
  }, [graph, gapData, hotKey, selected])
  if (!view) return <ErrorNote error={error} />
  const node = view.g.byId.get(selected ?? '')

  return (
    <>
      <h1>Accountability graph</h1>
      <p className="mt-1.5 mb-4 text-muted">
        Agents propose decisions that affect outcomes. Outcomes depend on dependencies. Each failure has its own route.
        Select any box for details.
      </p>
      <ul className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
        {view.g.teams.map((t) => (
          <li key={t.id} className="flex items-center gap-1.5">
            <span className="size-2.5 rounded-full" style={{ background: view.g.colour(t) }} />
            {t.name}
          </li>
        ))}
        <li className="flex items-center gap-1.5">
          <span className="size-3 rounded border border-dashed border-bad" />
          Has a gap
        </li>
        <li className="flex items-center gap-1.5">
          <span className="size-3 rounded bg-bad-soft ring-1 ring-bad" />
          In an open incident
        </li>
      </ul>
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_280px]">
        <div className="h-[600px] rounded-xl border border-line">
          <ReactFlow
            nodes={view.nodes}
            edges={view.edges}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            fitView
            fitViewOptions={{ padding: '20px', minZoom: 0.6, maxZoom: 1 }}
            minZoom={0.3}
            nodesDraggable={false}
            nodesConnectable={false}
            nodesFocusable={false}
            edgesFocusable={false}
            elementsSelectable={false}
            zoomOnScroll={false}
            preventScrolling={false}
          >
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
        <section aria-live="polite" className="rounded-xl border border-line p-4">
          {node && COLUMNS.some(([type]) => type === node.type) ? (
            <Details node={node} g={view.g} gaps={view.gaps.get(node.id) ?? []} />
          ) : (
            <>
              <h2>Select a box</h2>
              <p className="text-muted">
                See who is accountable for an agent, outcome, dependency or failure mode, and what it connects to.
              </p>
            </>
          )}
        </section>
      </div>
    </>
  )
}

const Fact = ({ label, children }: { label: string; children: ReactNode }) => (
  <div>
    <dt className="text-xs font-semibold text-muted">{label}</dt>
    <dd>{children || <Pill tone="bad">None</Pill>}</dd>
  </div>
)

function Details({ node, g, gaps }: { node: GraphNode; g: Index; gaps: Gap[] }) {
  const simulate = useSimulate()
  const owner = g.ownerOf(node.id)
  const playbook = g.out(node.id, 'RECOVERED_BY')[0]
  const related = [
    ...g.links.filter((l) => l.to === node.id).map((l) => ({ label: l.inverse, id: l.from })),
    ...g.links.filter((l) => l.from === node.id).map((l) => ({ label: l.label, id: l.to })),
  ]

  return (
    <>
      <h2>{node.name}</h2>
      <dl className="grid gap-2.5 text-sm">
        {node.type === 'Outcome' && (
          <>
            <Fact label="Accountable">{owner && `${owner.name}, ${owner.title}`}</Fact>
            <Fact label="Recovery SLA">
              {node.sla_min != null && `${formatMinutes(node.sla_min)} · ${node.criticality}`}
            </Fact>
          </>
        )}
        {(node.type === 'Agent' || node.type === 'Dependency') && (
          <Fact label="Owning team">{g.teamOf(node.id)?.name}</Fact>
        )}
        {g.out(node.id, 'MAY_PROPOSE').map((d) => {
          const rule = g.policyOf(d.id)
          return (
            <div key={d.id} className="grid gap-2.5">
              <Fact label="May propose">{d.name}</Fact>
              <Fact label="Policy">{rule && `${rule.policy.name} v${rule.version.version}`}</Fact>
              <Fact label="Approver">{rule && g.approverOf(rule.version)}</Fact>
            </div>
          )
        })}
        {node.type === 'FailureMode' && (
          <>
            <Fact label="Route">
              {g
                .route(node.id)
                .map((n) => n.name)
                .join(' → ')}
            </Fact>
            <Fact label="Playbook">{playbook?.name}</Fact>
            {playbook && <Fact label="Playbook approver">{g.out(playbook.id, 'APPROVER')[0]?.name}</Fact>}
          </>
        )}
      </dl>
      {node.type !== 'FailureMode' && (
        <a href={`#blast-radius/${node.id}`} className="mt-3 inline-block text-sm font-semibold underline">
          See everything it touched
        </a>
      )}
      <ul className="mt-3 grid gap-1 border-t border-line pt-3 text-sm">
        {related.map((r) => (
          <li key={r.label + r.id}>
            <span className="text-muted">{r.label}</span>{' '}
            <a href={`#graph/${r.id}`} className="font-bold hover:underline">
              {g.byId.get(r.id)!.name}
            </a>
          </li>
        ))}
      </ul>
      {gaps.length > 0 && (
        <div className="mt-3 rounded-lg bg-bad-soft p-3 text-sm text-bad">
          <ul className="grid gap-1 font-semibold">
            {gaps.map((gap) => (
              <li key={gap.rule + gap.node.name}>{gap.name}</li>
            ))}
          </ul>
          <a href="#gaps" className="mt-1 inline-block underline">
            Fix in Gaps
          </a>
        </div>
      )}
      {node.type === 'FailureMode' && (
        <div className="mt-3">
          <Button look="danger" disabled={simulate.isPending} onClick={() => simulate.mutate(node.id)}>
            Simulate this failure
          </Button>
          <ErrorNote error={simulate.error} />
        </div>
      )}
    </>
  )
}
