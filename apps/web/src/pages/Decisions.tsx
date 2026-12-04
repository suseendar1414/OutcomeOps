import { useMutation, useQueryClient } from '@tanstack/react-query'
import { post, useDecisions, type Decision } from '../api'
import { Button, ErrorNote, Pill } from '../ui'

export function Decisions({ actAs }: { actAs: string }) {
  const client = useQueryClient()
  const { data, error } = useDecisions()
  const decide = useMutation({
    mutationFn: ({ id, action }: { id: string; action: 'approve' | 'reject' }) =>
      post(`/decisions/${id}/${action}`, undefined, actAs),
    onSettled: () => {
      client.invalidateQueries({ queryKey: ['decisions'] })
      client.invalidateQueries({ queryKey: ['gaps'] })
    },
  })
  if (!data) return <ErrorNote error={error} />
  const pending = data.filter((d) => d.status === 'pending').length

  const approve = (d: Decision) => {
    const concerns = [
      d.low_confidence && `confidence is only ${d.confidence.toFixed(2)}`,
      d.missing_evidence.length > 0 && `missing evidence: ${d.missing_evidence.map(words).join(', ')}`,
    ].filter(Boolean)
    if (concerns.length && !confirm(`${d.id}: ${concerns.join('; ')}. Approve anyway? It will be listed as a gap.`)) return
    decide.mutate({ id: d.id, action: 'approve' })
  }

  return (
    <>
      <h1>
        {pending === 0
          ? 'No AI decisions are waiting'
          : `${pending} AI decision${pending === 1 ? ' is' : 's are'} waiting on a human`}
      </h1>
      <p className="mt-1.5 mb-6 text-muted">
        Decisions within their policy go ahead on their own. The rest wait for an approver, or are blocked until the agent fixes them.
      </p>
      <ErrorNote error={decide.error} />
      <div className="mt-2 overflow-x-auto rounded-xl border border-line p-2">
        <table className="w-full min-w-[960px] text-left text-sm">
          <thead className="text-xs text-muted">
            <tr>
              {['ID', 'Decision', 'Agent', 'Policy', 'Confidence', 'Evidence', 'Approver', 'Status'].map((h) => (
                <th key={h} className="border-b border-line p-2 font-semibold">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {data.map((d) => (
              <tr key={d.id} className="align-top">
                <td className="p-2 whitespace-nowrap">{d.id}</td>
                <td className="p-2">
                  <b>{d.type.name}</b>
                  <br />
                  <span className="text-muted">{d.summary}</span>
                  {d.subject && (
                    <div className="text-muted">
                      {d.subject.kind}: {d.subject.external_id}
                      {d.value !== null && ` · ${d.value} ${d.type.value_field ?? ''}`}
                    </div>
                  )}
                  {d.reasons.length > 0 && (
                    <ul className={`mt-1 font-semibold ${d.status === 'blocked' ? 'text-bad' : 'text-warn'}`}>
                      {d.reasons.map((r) => (
                        <li key={r}>{r}</li>
                      ))}
                    </ul>
                  )}
                </td>
                <td className="p-2">{d.agent_name}</td>
                <td className="p-2">{d.policy ? `${d.policy.name} v${d.policy.version}` : <Pill tone="bad">None</Pill>}</td>
                <td className="p-2">
                  <Pill tone={d.low_confidence ? 'bad' : 'neutral'}>{d.confidence.toFixed(2)}</Pill>
                </td>
                <td className="p-2">
                  <ul className="flex flex-wrap gap-1">
                    {d.missing_evidence.map((e) => (
                      <li key={e}>
                        <Pill tone="bad">Missing: {words(e)}</Pill>
                      </li>
                    ))}
                    {d.evidence.map((e) => (
                      <li key={e}>
                        <Pill tone="neutral">{words(e)}</Pill>
                      </li>
                    ))}
                  </ul>
                </td>
                <td className="p-2">{d.approver?.name ?? <Pill tone="bad">None</Pill>}</td>
                <td className="p-2">
                  <Status decision={d} />
                  {d.status === 'pending' && d.approver?.id === actAs && (
                    <div className="mt-2 flex gap-1.5">
                      {!d.paused_by_incident && (
                        <Button look="primary" disabled={decide.isPending} onClick={() => approve(d)}>
                          Approve
                        </Button>
                      )}
                      <Button
                        disabled={decide.isPending}
                        onClick={() =>
                          confirm(`Reject ${d.id}? This can't be undone.`) && decide.mutate({ id: d.id, action: 'reject' })
                        }
                      >
                        Reject
                      </Button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-4 text-sm text-muted">
        Confidence below the policy's minimum and missing evidence are shown in red. Approve and Reject appear only for
        the approver: switch “View as” to them.
      </p>
    </>
  )
}

/** win_loss_history -> win loss history */
const words = (kind: string) => kind.replaceAll('_', ' ')

const Status = ({ decision: d }: { decision: Decision }) =>
  d.paused_by_incident ? (
    <a href={`#incident/${d.paused_by_incident}`} className="underline">
      <Pill tone="warn">Paused by incident {d.paused_by_incident}</Pill>
    </a>
  ) : d.status === 'pending' ? (
    <Pill tone="warn">Pending</Pill>
  ) : d.status === 'approved' ? (
    <Pill tone="good">{d.decided_by === 'policy' ? 'Approved by policy' : 'Approved'}</Pill>
  ) : d.status === 'blocked' ? (
    <Pill tone="bad">Blocked</Pill>
  ) : d.status === 'logged' ? (
    <Pill tone="neutral">Logged only</Pill>
  ) : (
    <Pill tone="neutral">Rejected</Pill>
  )
