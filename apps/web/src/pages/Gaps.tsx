import { useState } from 'react'
import { useGaps, useGraph, type Gap, type Graph } from '../api'
import { ApproverSelect, Options, PlaybookForm, RouteForm, inputClass, onSubmit, useSave } from '../forms'
import { index } from '../graph'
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
        {checks === 0
          ? 'Nothing to check yet'
          : gaps.length === 0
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

function FixForm({ gap, graph, actAs, onDone }: { gap: Gap; graph: Graph; actAs: string; onDone: () => void }) {
  const save = useSave(actAs, onDone)
  const path = `/${KIND[gap.node.type]}/${gap.node.id}`
  const submit = (path: string, body: unknown) => save.mutate({ method: 'PUT', path, body })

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
      const policy = index(graph).policyOf(gap.node.id)?.policy
      form = policy ? (
        <form
          onSubmit={onSubmit((f) => submit(`/policies/${policy.id}/approver`, { approver: f.get('approver') }))}
          className="flex flex-wrap items-end gap-2.5"
        >
          <label className="grid gap-1 text-sm font-semibold">
            Approver for {policy.name}
            <ApproverSelect graph={graph} />
          </label>
          <Button look="primary">Save</Button>
        </form>
      ) : (
        <a href="#registry/policies/new" className="font-semibold underline">
          Add a policy for {gap.node.name}
        </a>
      )
      break
    }
    case 'no_playbook':
      form = <PlaybookForm graph={graph} onSave={(b) => submit(`${path}/playbook`, b)} />
      break
    case 'no_escalation_path':
    case 'escalation_ends_at_team':
      form = <RouteForm addLevel nodeId={gap.node.id} graph={graph} onSave={(b) => submit(`${path}/route`, b)} />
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

type LinkProps = { label: string; type: string; graph: Graph; onSave: (body: unknown) => void }

const LinkForm = ({ label, type, graph, onSave }: LinkProps) => (
  <form onSubmit={onSubmit((f) => onSave({ target_id: f.get('target') }))} className="flex flex-wrap items-end gap-2.5">
    <label className="grid gap-1 text-sm font-semibold">
      {label}
      <select name="target" required defaultValue="" className={inputClass}>
        <option value="" disabled>
          Choose…
        </option>
        <Options graph={graph} type={type} />
      </select>
    </label>
    <Button look="primary">Save</Button>
  </form>
)
