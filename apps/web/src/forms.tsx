import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { send, type Graph, type GraphNode } from './api'
import { Button } from './ui'

export const inputClass = 'min-h-10 rounded-lg border border-line bg-white px-2.5'

/** Save a registry change, then refresh everything that depends on the graph. */
export function useSave(actAs: string, onDone: () => void) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ method, path, body }: { method: 'POST' | 'PUT'; path: string; body: unknown }) =>
      send(method, path, body, actAs),
    onSuccess: async () => {
      await Promise.all(['gaps', 'graph', 'decisions'].map((key) => client.invalidateQueries({ queryKey: [key] })))
      onDone()
    },
  })
}

export const ApproverSelect = ({ graph, value, optional }: { graph: Graph; value?: string; optional?: boolean }) => (
  <select name="approver" required={!optional} defaultValue={value ?? ''} className={inputClass}>
    <option value="" disabled={!optional}>
      {optional ? 'Nobody (shows as a gap)' : 'Choose…'}
    </option>
    <option value="outcome_owner">The outcome's owner</option>
    <option value="team_lead">The agent's team lead</option>
    <optgroup label="A named person">
      {graph.nodes
        .filter((n) => n.type === 'Person')
        .map((n) => (
          <option key={n.id} value={`person:${n.id}`}>
            {n.name} · {n.title}
          </option>
        ))}
    </optgroup>
  </select>
)

export const Options = ({ graph, type }: { graph: Graph; type: string }) =>
  graph.nodes
    .filter((n) => n.type === type)
    .map((n) => (
      <option key={n.id} value={n.id}>
        {n.title ? `${n.name} · ${n.title}` : n.name}
      </option>
    ))

/** Submit handler that hands over the form's fields. */
export const onSubmit = (save: (form: FormData) => void) => (e: FormEvent<HTMLFormElement>) => {
  e.preventDefault()
  save(new FormData(e.currentTarget))
}

type FormProps = { graph: Graph; onSave: (body: unknown) => void }
type PlaybookProps = FormProps & { playbook?: GraphNode; approverId?: string }

export const PlaybookForm = ({ graph, onSave, playbook, approverId }: PlaybookProps) => (
  <form
    onSubmit={onSubmit((f) =>
      onSave({ name: f.get('name'), duration_min: Number(f.get('minutes')), approver: f.get('approver') }),
    )}
    className="flex flex-wrap items-end gap-2.5"
  >
    <label className="grid grow gap-1 text-sm font-semibold">
      Recovery action
      <input name="name" defaultValue={playbook?.name} required maxLength={200} placeholder="Fail over to the standby region" className={inputClass} />
    </label>
    <label className="grid gap-1 text-sm font-semibold">
      Minutes to run
      <input name="minutes" type="number" required min={1} max={100000} defaultValue={playbook?.duration_min ?? 30} className={`${inputClass} w-28`} />
    </label>
    <label className="grid gap-1 text-sm font-semibold">
      Approver
      <select name="approver" required defaultValue={approverId ?? ''} className={inputClass}>
        <option value="" disabled>
          Choose…
        </option>
        <Options graph={graph} type="Person" />
      </select>
    </label>
    <Button look="primary">Save</Button>
  </form>
)

type Step = { key: number; to: string; after_min: number }

type RouteProps = FormProps & { nodeId: string; addLevel?: boolean }

/** Starts from the current route, plus an empty level if asked or if there is no route. */
export function RouteForm({ nodeId, graph, onSave, addLevel }: RouteProps) {
  const [steps, setSteps] = useState<Step[]>(() => {
    const paths = graph.edges
      .filter((e) => ['TRIGGERS', 'AT_RISK_TRIGGERS'].includes(e.type) && e.source === nodeId)
      .map((e) => e.target)
    const current = graph.edges
      .filter((e) => e.type === 'ROUTES_TO' && paths.includes(e.source))
      .sort((a, b) => a.level! - b.level!)
      .map((e, key) => ({ key, to: e.target, after_min: e.after_min! }))
    return addLevel || current.length === 0 ? [...current, next(current)] : current
  })
  const update = (key: number, change: Partial<Step>) =>
    setSteps(steps.map((s) => (s.key === key ? { ...s, ...change } : s)))
  const last = graph.nodes.find((n) => n.id === steps.at(-1)?.to)

  return (
    <form
      onSubmit={onSubmit(() => onSave({ steps: steps.map(({ to, after_min }) => ({ to, after_min })) }))}
      className="grid gap-2.5"
    >
      {steps.map((step, i) => (
        <div key={step.key} className="flex flex-wrap items-center gap-2.5">
          <b className="w-7">L{i + 1}</b>
          <select
            aria-label={`Level ${i + 1}: who to page`}
            required
            value={step.to}
            onChange={(e) => update(step.key, { to: e.target.value })}
            className={inputClass}
          >
            <option value="" disabled>
              Choose…
            </option>
            <optgroup label="Teams">
              <Options graph={graph} type="Team" />
            </optgroup>
            <optgroup label="People">
              <Options graph={graph} type="Person" />
            </optgroup>
          </select>
          <label className="flex items-center gap-2 text-sm">
            after
            <input
              type="number"
              required
              min={i === 0 ? 0 : steps[i - 1].after_min}
              max={100000}
              value={step.after_min}
              onChange={(e) => update(step.key, { after_min: e.target.valueAsNumber || 0 })}
              className={`${inputClass} w-24`}
            />
            min
          </label>
          {steps.length > 1 && (
            <Button type="button" aria-label={`Remove level ${i + 1}`} onClick={() => setSteps(steps.filter((s) => s !== step))}>
              Remove
            </Button>
          )}
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-2.5">
        <Button type="button" disabled={steps.length >= 10} onClick={() => setSteps([...steps, next(steps)])}>
          Add level
        </Button>
        <Button look="primary" disabled={last?.type === 'Team'}>
          Save route
        </Button>
        {last?.type === 'Team' && <span className="text-sm text-muted">The last level must be a person.</span>}
      </div>
    </form>
  )
}

const next = (steps: Step[]): Step => ({
  key: Math.max(-1, ...steps.map((s) => s.key)) + 1,
  to: '',
  after_min: steps.length ? steps.at(-1)!.after_min + 15 : 0,
})
