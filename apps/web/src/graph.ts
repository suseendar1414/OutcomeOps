import type { Gap, Graph, GraphNode, Rules } from './api'

const TEAM_COLOURS = ['#d9822b', '#c2407a', '#6b7d8f', '#0f8f7e', '#8a4fd8', '#2f6fde', '#4d7c0f']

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
    ...[...new Set(out(n.id, 'MAY_PROPOSE').flatMap((d) => out(d.id, 'AFFECTS')))].map((o) => ({
      from: n.id, to: o.id, label: 'may propose decisions for', inverse: 'affected by decisions from',
    })),
    ...out(n.id, 'DEPENDS_ON').map((d) => ({ from: n.id, to: d.id, label: 'depends on', inverse: 'needed by' })),
    ...out(n.id, 'CAN_FAIL_AS').map((f) => ({ from: n.id, to: f.id, label: 'can fail as', inverse: 'failure of' })),
  ])
  const route = (id: string) =>
    [...out(id, 'TRIGGERS'), ...out(id, 'AT_RISK_TRIGGERS')].flatMap((path) => out(path.id, 'ROUTES_TO'))
  const teams = nodes.filter((n) => n.type === 'Team')
  const colour = (team?: GraphNode) => team && TEAM_COLOURS[teams.indexOf(team) % TEAM_COLOURS.length]
  const teamOf = (id: string) => [...into(id, 'OWNS_AGENT'), ...into(id, 'OWNS_DEPENDENCY')][0]
  const ownerOf = (outcomeId: string) => into(outcomeId, 'OWNS_OUTCOME')[0]
  const policyOf = (decisionTypeId: string) => {
    const policy = into(decisionTypeId, 'GOVERNS')[0]
    return policy && { policy, version: out(policy.id, 'CURRENT')[0] }
  }
  /** A policy version's approver rule in words, or undefined if it has none. */
  const approverOf = (version: GraphNode) =>
    version.approver === 'outcome_owner'
      ? "The outcome's owner"
      : version.approver === 'team_lead'
        ? "The agent's team lead"
        : out(version.id, 'APPROVER')[0]?.name
  return { byId, out, into, links, route, teams, colour, teamOf, ownerOf, policyOf, approverOf }
}
export type Index = ReturnType<typeof index>

/** Gaps on decision types show on the agents that may propose them, gaps on playbooks on the failure mode. */
export function gapsByNode(gaps: Gap[], g: Index) {
  const map = new Map<string, Gap[]>()
  for (const gap of gaps) {
    const shown =
      gap.node.type === 'DecisionType'
        ? g.into(gap.node.id, 'MAY_PROPOSE').map((n) => n.id)
        : gap.node.type === 'Playbook'
          ? g.into(gap.node.id, 'RECOVERED_BY').map((n) => n.id)
          : [gap.node.id]
    for (const id of shown) map.set(id, [...(map.get(id) ?? []), gap])
  }
  return map
}

/** win_loss_history -> win loss history */
export const words = (kind: string) => kind.replaceAll('_', ' ')

export const describeRules = ({ max_value, cumulative, min_confidence, required_evidence }: Rules) =>
  [
    max_value != null && `At most ${max_value} each`,
    cumulative && `At most ${cumulative.max_total} per subject in ${cumulative.window_days} days`,
    min_confidence != null && `Confidence at least ${min_confidence}`,
    required_evidence.length > 0 && `Needs ${required_evidence.map(words).join(', ')}`,
  ].filter((part) => typeof part === 'string')
