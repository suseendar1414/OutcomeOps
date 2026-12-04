import type { Gap, Graph, GraphNode } from './api'

const TEAM_COLOURS = ['#d9822b', '#c2407a', '#6b7d8f', '#0f8f7e', '#8a4fd8', '#2f6fde']

/** Lookups over the raw graph, plus the simplified links this screen draws. */
export function index({ nodes, edges }: Graph) {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const out = (id: string, type: string) =>
    edges
      .filter((e) => e.type === type && e.source === id)
      .sort((a, b) => (a.level ?? 0) - (b.level ?? 0))
      .map((e) => byId.get(e.target)!)
  const into = (id: string, type: string) =>
    edges.filter((e) => e.type === type && e.target === id).map((e) => byId.get(e.source)!)

  // An agent reaches outcomes through its decisions; draw that as one link.
  const links = nodes.flatMap((n) => [
    ...[...new Set(out(n.id, 'PROPOSES').flatMap((d) => out(d.id, 'AFFECTS')))].map((o) => ({
      from: n.id, to: o.id, label: 'proposes decisions for', inverse: 'affected by decisions from',
    })),
    ...out(n.id, 'DEPENDS_ON').map((d) => ({ from: n.id, to: d.id, label: 'depends on', inverse: 'needed by' })),
    ...out(n.id, 'CAN_FAIL_AS').map((f) => ({ from: n.id, to: f.id, label: 'can fail as', inverse: 'failure of' })),
  ])
  const route = (id: string) =>
    [...out(id, 'TRIGGERS'), ...out(id, 'AT_RISK_TRIGGERS')].flatMap((path) => out(path.id, 'ROUTES_TO'))
  const teams = nodes.filter((n) => n.type === 'Team')
  const colour = (team?: GraphNode) => team && TEAM_COLOURS[teams.indexOf(team) % TEAM_COLOURS.length]
  return { byId, out, into, links, route, teams, colour }
}
export type Index = ReturnType<typeof index>

/** Gaps on decisions show on the proposing agent, gaps on playbooks on the failure mode. */
export function gapsByNode(gaps: Gap[], g: Index) {
  const map = new Map<string, Gap[]>()
  for (const gap of gaps) {
    const shown =
      gap.node.type === 'Decision'
        ? g.into(gap.node.id, 'PROPOSES').map((n) => n.id)
        : gap.node.type === 'Playbook'
          ? g.into(gap.node.id, 'RECOVERED_BY').map((n) => n.id)
          : [gap.node.id]
    for (const id of shown) map.set(id, [...(map.get(id) ?? []), gap])
  }
  return map
}
