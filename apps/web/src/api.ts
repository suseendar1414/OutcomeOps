import { useQuery } from '@tanstack/react-query'

export type Ref = { id: string; name: string }
export type Person = Ref & { title: string }
export type Step = Ref & { type: 'Team' | 'Person'; title: string | null; level: number; after_min: number }

export type Snapshot = {
  failure: Ref
  source: Ref & { type: 'Dependency' | 'Agent' }
  outcomes: (Ref & { criticality: string; sla_min: number | null; owner: Person | null })[]
  responder: (Ref & { type: 'Team' | 'Person' }) | null
  route: Step[]
  route_from: 'failure' | 'outcome' | 'owning_team' | null
  playbook: (Ref & { duration_min: number; approver: Person | null }) | null
  sla_min: number | null
}

export type IncidentSummary = {
  id: number
  severity: string | null
  status: 'open' | 'recovering' | 'resolved'
  opened_at: string
  resolved_at: string | null
  sla_deadline: string | null
  sla_met: boolean | null
  snapshot: Snapshot
}

export type Incident = IncidentSummary & {
  approval: { asked_id: string; approved_by: string | null } | null
  escalations: { level: number; fired_at: string | null }[]
  timeline: { at: string; kind: string; message: string }[]
}

export type Gap = { rule: string; name: string; severity: 'high' | 'medium' | 'low'; fix: string; node: Ref & { type: string } }

export type Decision = {
  id: string
  type: Ref & { value_field: string | null }
  agent_name: string
  outcome: Ref
  subject: { id: string; kind: string; external_id: string } | null
  value: number | null
  policy: (Ref & { version: number }) | null
  approver: Person | null
  summary: string
  confidence: number
  low_confidence: boolean
  evidence: string[]
  missing_evidence: string[]
  status: 'pending' | 'approved' | 'rejected' | 'blocked' | 'logged'
  reasons: string[]
  decided_by: string | null
  paused_by_incident: number | null
}

export type DecisionDetail = Decision & {
  evidence_items: { kind: string; summary: string | null; blob_ref: string | null }[]
  invokes: Ref[]
  rules: Rules | null
  history: {
    at: string
    kind: Decision['status']
    actor: string
    detail: {
      reasons?: string[]
      reason?: string | null
      exposure?: { before: number; after: number; limit: number; window_days: number; decisions: string[] } | null
    }
  }[]
}

export type Subject = {
  id: string
  kind: string
  external_id: string
  decisions: Decision[]
  totals: {
    type: Ref
    unit: string
    policy: string
    total: number
    limit: number
    window_days: number
    decisions: string[]
  }[]
}

export type BlastRadius = {
  node: Ref & { type: string }
  statuses: Partial<Record<Decision['status'], number>>
  decisions: Decision[]
  outcomes: (Ref & { owner: Person | null; decisions: number })[]
  subjects: { id: string; kind: string; external_id: string; decisions: number }[]
  teams: (Ref & { lead: Person | null; decisions: number })[]
  tell: Person[]
  policy_versions: { id: string; version: number; current: boolean; decisions: number }[]
}

export type Bottlenecks = {
  window_days: number
  policies: (Ref & { escalated: number; total: number })[]
  approvers: (Person & {
    decided: number
    average_min: number | null
    waiting: number
    longest_wait_min: number | null
  })[]
  collisions: { teams: Ref[]; count: number }[]
}

export type Rules = {
  max_value?: number
  cumulative?: { window_days: number; max_total: number }
  min_confidence?: number
  required_evidence: string[]
}
export type GraphNode = Ref & {
  type: string
  title?: string
  kind?: string
  criticality?: string
  sla_min?: number
  duration_min?: number
  value_field?: string
  evidence_kinds?: string[]
  // PolicyVersion
  version?: number
  gated?: boolean
  rules?: Rules
  approver?: string
}
export type GraphEdge = { source: string; target: string; type: string; level?: number; after_min?: number }
export type Graph = { nodes: GraphNode[]; edges: GraphEdge[] }

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init)
  if (!res.ok) {
    const detail = await res.json().then((b) => b.detail, () => null)
    const message = Array.isArray(detail) ? detail.map((d) => d.msg).join('\n') : detail // validation errors come as a list
    throw new Error(message ?? `Request failed (${res.status})`)
  }
  return res.json()
}

export const send = <T>(method: string, path: string, body?: unknown, actAs?: string) =>
  request<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json', ...(actAs && { 'X-Act-As': actAs }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })

export const post = <T>(path: string, body?: unknown, actAs?: string) => send<T>('POST', path, body, actAs)

export const importOrg = (yaml: string, actAs: string) =>
  request<{ created: number; updated: number }>('/import', {
    method: 'POST',
    headers: { 'Content-Type': 'application/yaml', ...(actAs && { 'X-Act-As': actAs }) },
    body: yaml,
  })

/** Load the bundled example the way any org would: one import, then one event per decision. */
export async function loadExample(actAs: string) {
  const example = await fetch('/api/import/example')
  if (!example.ok) throw new Error('Could not read the example org')
  const result = await importOrg(await example.text(), actAs)
  for (const decision of await request<unknown[]>('/import/example-decisions')) await post('/events', decision)
  return result
}

// Server time minus browser time. On the demo clock, one second of drift is a whole minute.
export let clockOffset = 0

export const useIncidents = () =>
  useQuery({
    queryKey: ['incidents'],
    queryFn: async () => {
      const data = await request<{ now: string; demo_clock: number; incidents: IncidentSummary[] }>('/incidents')
      clockOffset = Date.parse(data.now) - Date.now()
      return data
    },
    refetchInterval: 2000,
  })

export const useIncident = (id: number) =>
  useQuery({ queryKey: ['incident', id], queryFn: () => request<Incident>(`/incidents/${id}`) })

export const useGraph = () => useQuery({ queryKey: ['graph'], queryFn: () => request<Graph>('/graph') })

export const useGaps = () =>
  useQuery({
    queryKey: ['gaps'],
    queryFn: () => request<{ coverage: number | null; checks: number; gaps: Gap[] }>('/gaps'),
  })

export const useDecision = (id: string) =>
  useQuery({ queryKey: ['decisions', id], queryFn: () => request<DecisionDetail>(`/decisions/${id}`), refetchInterval: 5000 })

export const useSubject = (id: string) =>
  useQuery({
    queryKey: ['decisions', 'subject', id],
    queryFn: () => request<Subject>(`/subjects?id=${encodeURIComponent(id)}`),
    refetchInterval: 5000,
  })

export type Shadow = {
  checked: number
  block: number
  escalate: number
  allow: number
  unchecked: number
  items: { id: string; at: string; summary: string; agent: string; type: string; verdict: string; reasons: string[] }[]
}

export const useShadow = (policyId: string) =>
  useQuery({
    queryKey: ['shadow', policyId],
    queryFn: () => request<Shadow>(`/policies/${encodeURIComponent(policyId)}/shadow`),
  })

export const useBlastRadius = (id: string) =>
  useQuery({
    queryKey: ['decisions', 'blast', id],
    queryFn: () => request<BlastRadius>(`/blast-radius?id=${encodeURIComponent(id)}`),
  })

export const useBottlenecks = () =>
  useQuery({
    queryKey: ['decisions', 'bottlenecks'],
    queryFn: () => request<Bottlenecks>('/bottlenecks'),
    refetchInterval: 5000,
  })

export const useDecisions = () =>
  useQuery({ queryKey: ['decisions'], queryFn: () => request<Decision[]>('/decisions'), refetchInterval: 5000 })
