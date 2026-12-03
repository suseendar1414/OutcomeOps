import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { put, useGaps, useGraph, type Gap, type Graph } from '../api'
import { Button, ErrorNote, Pill } from '../ui'

const TONE = { high: 'bad', medium: 'warn', low: 'neutral' } as const

export function Gaps({ actAs }: { actAs: string }) {
  const { data, error } = useGaps()
  const { data: graph } = useGraph()
  const [open, setOpen] = useState<string | null>(null)
  if (!data || !graph) return <ErrorNote error={error} />
  const { gaps, checks, coverage } = data

  return (
    <>
      <h1>
        {gaps.length === 0
          ? 'No accountability gaps'
          : `${gaps.length} accountability gap${gaps.length === 1 ? '' : 's'} could leave outcomes orphaned`}
      </h1>
      <p className="mt-1.5 mb-6 text-muted" aria-live="polite">
        {checks} checks run against the graph.{coverage !== null && <> Coverage is {coverage}%.</>}
      </p>
      {gaps.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line px-4">
          {gaps.map((gap) => {
            const key = `${gap.rule} ${gap.node.id} ${gap.node.name}`
            return (
              <li key={key} className="py-3.5">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-bad">{gap.name}</div>
                    <b>{gap.node.name}</b> <Pill tone={TONE[gap.severity]}>{gap.severity}</Pill>
                    <div className="text-sm text-muted">{gap.fix}</div>
                  </div>
                  {gap.rule === 'risky_approval' ? (
                    <a href="#decisions" className="py-2 font-semibold underline">
                      Review
                    </a>
                  ) : (
                    <Button aria-expanded={open === key} onClick={() => setOpen(open === key ? null : key)}>
                      {open === key ? 'Cancel' : 'Fix'}
                    </Button>
                  )}
                </div>
                {open === key && <FixForm gap={gap} graph={graph} actAs={actAs} onDone={() => setOpen(null)} />}
              </li>
            )
          })}
        </ul>
      )}
    </>
  )
}

const KIND: Record<string, string> = {
  Outcome: 'outcomes',
  Agent: 'agents',
  Dependency: 'dependencies',
  FailureMode: 'failure-modes',
  Playbook: 'playbooks',
}

const field = 'min-h-10 rounded-lg border border-line bg-white px-2.5'

function FixForm({ gap, graph, actAs, onDone }: { gap: Gap; graph: Graph; actAs: string; onDone: () => void }) {
  const client = useQueryClient()
  const save = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) => put(path, body, actAs),
    onSuccess: async () => {
      await Promise.all(['gaps', 'graph', 'decisions'].map((key) => client.invalidateQueries({ queryKey: [key] })))
      onDone()
    },
  })
  const path = `/${KIND[gap.node.type]}/${gap.node.id}`
  const submit = (path: string, body: unknown) => save.mutate({ path, body })

  let form
  switch (gap.rule) {
    case 'no_outcome_owner':
      form = <LinkForm label="Accountable person" type="Person" graph={graph} onSave={(b) => submit(`${path}/owner`, b)} />
      break
    case 'no_owning_team':
      form = <LinkForm label="Owning team" type="Team" graph={graph} onSave={(b) => submit(`${path}/team`, b)} />
      break
    case 'no_playbook_approver':
      form = <LinkForm label="Approver" type="Person" graph={graph} onSave={(b) => submit(`${path}/approver`, b)} />
      break
    case 'no_policy_approver': {
      const policyId = graph.edges.find((e) => e.type === 'BASED_ON' && e.source === gap.node.id)?.target
      const policy = graph.nodes.find((n) => n.id === policyId)
      form = policy ? (
        <LinkForm
          key="approver"
          label={`Approver for ${policy.name}`}
          type="Person"
          graph={graph}
          onSave={(b) => submit(`/policies/${policy.id}/approver`, b)}
        />
      ) : (
        <LinkForm
          key="policy"
          label="Policy"
          type="Policy"
          graph={graph}
          onSave={(b) => submit(`/decision-types/${gap.node.id}/policy`, b)}
        />
      )
      break
    }
    case 'no_playbook':
      form = <PlaybookForm graph={graph} onSave={(b) => submit(`${path}/playbook`, b)} />
      break
    case 'no_escalation_path':
    case 'escalation_ends_at_team':
      form = <RouteForm nodeId={gap.node.id} graph={graph} onSave={(b) => submit(`${path}/route`, b)} />
      break
    default:
      form = <p className="text-muted">This rule has no form yet. {gap.fix}.</p>
  }
  return (
    <fieldset disabled={save.isPending} className="mt-3 rounded-lg bg-panel p-3">
      {form}
      <ErrorNote error={save.error} />
    </fieldset>
  )
}

const Options = ({ graph, type }: { graph: Graph; type: string }) =>
  graph.nodes
    .filter((n) => n.type === type)
    .map((n) => (
      <option key={n.id} value={n.id}>
        {n.title ? `${n.name} · ${n.title}` : n.name}
      </option>
    ))

/** Submit handler that hands over the form's fields. */
const onSubmit = (save: (form: FormData) => void) => (e: FormEvent<HTMLFormElement>) => {
  e.preventDefault()
  save(new FormData(e.currentTarget))
}

type LinkProps = { label: string; type: string; graph: Graph; onSave: (body: unknown) => void }

const LinkForm = ({ label, type, graph, onSave }: LinkProps) => (
  <form onSubmit={onSubmit((f) => onSave({ target_id: f.get('target') }))} className="flex flex-wrap items-end gap-2.5">
    <label className="grid gap-1 text-sm font-semibold">
      {label}
      <select name="target" required defaultValue="" className={field}>
        <option value="" disabled>
          Choose…
        </option>
        <Options graph={graph} type={type} />
      </select>
    </label>
    <Button look="primary">Save</Button>
  </form>
)

const PlaybookForm = ({ graph, onSave }: Pick<LinkProps, 'graph' | 'onSave'>) => (
  <form
    onSubmit={onSubmit((f) =>
      onSave({ name: f.get('name'), duration_min: Number(f.get('minutes')), approver_id: f.get('approver') }),
    )}
    className="flex flex-wrap items-end gap-2.5"
  >
    <label className="grid grow gap-1 text-sm font-semibold">
      Recovery action
      <input name="name" required maxLength={200} placeholder="Switch to manual contract flow" className={field} />
    </label>
    <label className="grid gap-1 text-sm font-semibold">
      Minutes to run
      <input name="minutes" type="number" required min={1} max={100000} defaultValue={30} className={`${field} w-28`} />
    </label>
    <label className="grid gap-1 text-sm font-semibold">
      Approver
      <select name="approver" required defaultValue="" className={field}>
        <option value="" disabled>
          Choose…
        </option>
        <Options graph={graph} type="Person" />
      </select>
    </label>
    <Button look="primary">Save</Button>
  </form>
)

type Step = { key: number; target_id: string; after_min: number }

function RouteForm({ nodeId, graph, onSave }: { nodeId: string } & Pick<LinkProps, 'graph' | 'onSave'>) {
  // Start from the current route plus one empty level for the missing person.
  const [steps, setSteps] = useState<Step[]>(() => {
    const paths = graph.edges
      .filter((e) => ['TRIGGERS', 'AT_RISK_TRIGGERS'].includes(e.type) && e.source === nodeId)
      .map((e) => e.target)
    const current = graph.edges
      .filter((e) => e.type === 'ROUTES_TO' && paths.includes(e.source))
      .sort((a, b) => a.level! - b.level!)
      .map((e, key) => ({ key, target_id: e.target, after_min: e.after_min! }))
    return [...current, next(current)]
  })
  const update = (key: number, change: Partial<Step>) =>
    setSteps(steps.map((s) => (s.key === key ? { ...s, ...change } : s)))
  const last = graph.nodes.find((n) => n.id === steps.at(-1)?.target_id)

  return (
    <form
      onSubmit={onSubmit(() => onSave({ steps: steps.map(({ target_id, after_min }) => ({ target_id, after_min })) }))}
      className="grid gap-2.5"
    >
      {steps.map((step, i) => (
        <div key={step.key} className="flex flex-wrap items-center gap-2.5">
          <b className="w-7">L{i + 1}</b>
          <select
            aria-label={`Level ${i + 1}: who to page`}
            required
            value={step.target_id}
            onChange={(e) => update(step.key, { target_id: e.target.value })}
            className={field}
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
              className={`${field} w-24`}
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
  target_id: '',
  after_min: steps.length ? steps.at(-1)!.after_min + 15 : 0,
})
