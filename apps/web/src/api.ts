import { useQuery } from '@tanstack/react-query'

export type Ref = { id: string; name: string }
export type Person = Ref & { title: string }
export type Step = Ref & { type: 'Team' | 'Person'; title: string | null; level: number; after_min: number }

export type Snapshot = {
  failure: Ref
  source: Ref & { type: 'Dependency' | 'Agent' }
  outcomes: (Ref & { criticality: string; sla_min: number | null; owner: Person | null; decisions: Ref[] })[]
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

export type Gap = { rule: string; name: string; severity: string; fix: string; node: Ref & { type: string } }

export type Decision = {
  id: number
  type: Ref
  summary: string
  status: 'pending' | 'approved' | 'rejected'
  paused_by_incident: number | null
}

export type GraphNode = Ref & { type: string; title?: string; criticality?: string; sla_min?: number }
export type Graph = { nodes: GraphNode[]; edges: { source: string; target: string; type: string }[] }

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init)
  if (!res.ok) {
    const detail = await res.json().then((b) => b.detail, () => null)
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${res.status})`)
  }
  return res.json()
}

export const post = <T>(path: string, body?: unknown, actAs?: string) =>
  request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(actAs && { 'X-Act-As': actAs }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })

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

export const useDecisions = () =>
  useQuery({ queryKey: ['decisions'], queryFn: () => request<Decision[]>('/decisions'), refetchInterval: 5000 })
