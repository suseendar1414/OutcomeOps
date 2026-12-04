import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { post, useDecision, useDecisions, useGraph, useSubject, type Decision, type DecisionDetail } from '../api'
import { inputClass } from '../forms'
import { describeRules, words } from '../graph'
import { Button, Card, ErrorNote, Pill } from '../ui'

export function Decisions({ actAs }: { actAs: string }) {
  const { data, error } = useDecisions()
  if (!data) return <ErrorNote error={error} />
  const pending = data.filter((d) => d.status === 'pending').length

  return (
    <>
      <h1>
        {pending === 0
          ? 'No AI decisions are waiting'
          : `${pending} AI decision${pending === 1 ? ' is' : 's are'} waiting on a human`}
      </h1>
      <p className="mt-1.5 mb-6 text-muted">
        Decisions within their policy go ahead on their own. The rest wait for an approver, or are blocked until the agent
        fixes them.
      </p>
      <DecisionTable decisions={data} actAs={actAs} />
      <p className="mt-4 text-sm text-muted">
        Confidence below the policy's minimum and missing evidence are shown in red. Approve and Reject appear only for the
        approver: switch “View as” to them.
      </p>
    </>
  )
}

export function DecisionTable({ decisions, actAs }: { decisions: Decision[]; actAs?: string }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-line p-2">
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
          {decisions.map((d) => (
            <tr key={d.id} className="align-top">
              <td className="p-2 whitespace-nowrap">
                <a href={`#decisions/${d.id}`} className="font-bold underline">
                  {d.id}
                </a>
              </td>
              <td className="p-2">
                <b>{d.type.name}</b>
                <br />
                <span className="text-muted">{d.summary}</span>
                {d.subject && (
                  <div className="text-muted">
                    <SubjectLink decision={d} />
                    {d.value !== null && ` · ${d.value} ${d.type.value_field ?? ''}`}
                  </div>
                )}
                <Reasons decision={d} />
              </td>
              <td className="p-2">{d.agent_name}</td>
              <td className="p-2">{d.policy ? `${d.policy.name} v${d.policy.version}` : <Pill tone="bad">None</Pill>}</td>
              <td className="p-2">
                <Confidence decision={d} />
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
                {actAs && <Actions decision={d} actAs={actAs} />}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const SubjectLink = ({ decision: { subject } }: { decision: Decision }) =>
  subject && (
    <a href={`#subjects/${encodeURIComponent(subject.id)}`} className="underline">
      {subject.kind}: {subject.external_id}
    </a>
  )

const Confidence = ({ decision: d }: { decision: Decision }) => (
  <Pill tone={d.low_confidence ? 'bad' : 'neutral'}>{d.confidence.toFixed(2)}</Pill>
)

const Reasons = ({ decision: d }: { decision: Decision }) =>
  d.reasons.length > 0 && (
    <ul className={`mt-1 font-semibold ${d.status === 'blocked' ? 'text-bad' : 'text-warn'}`}>
      {d.reasons.map((r) => (
        <li key={r}>{r}</li>
      ))}
    </ul>
  )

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

/** Approve and Reject, for the approver of a pending decision. */
function Actions({ decision: d, actAs, withNote }: { decision: Decision; actAs: string; withNote?: boolean }) {
  const client = useQueryClient()
  const [note, setNote] = useState('')
  const decide = useMutation({
    mutationFn: (action: 'approve' | 'reject') =>
      post(`/decisions/${d.id}/${action}`, { reason: note.trim() || null }, actAs),
    onSettled: () => {
      client.invalidateQueries({ queryKey: ['decisions'] })
      client.invalidateQueries({ queryKey: ['gaps'] })
    },
  })
  if (d.status !== 'pending' || d.approver?.id !== actAs) return null

  const approve = () => {
    const concerns = [
      d.low_confidence && `confidence is only ${d.confidence.toFixed(2)}`,
      d.missing_evidence.length > 0 && `missing evidence: ${d.missing_evidence.map(words).join(', ')}`,
    ].filter(Boolean)
    if (concerns.length && !confirm(`${d.id}: ${concerns.join('; ')}. Approve anyway? It will be listed as a gap.`)) return
    decide.mutate('approve')
  }

  return (
    <div className="mt-2">
      {withNote && (
        <label className="mb-2 grid gap-1 text-sm font-semibold">
          Note for the record (optional)
          <input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} className={inputClass} />
        </label>
      )}
      <div className="flex gap-1.5">
        {!d.paused_by_incident && (
          <Button look="primary" disabled={decide.isPending} onClick={approve}>
            Approve
          </Button>
        )}
        <Button
          disabled={decide.isPending}
          onClick={() => confirm(`Reject ${d.id}? This can't be undone.`) && decide.mutate('reject')}
        >
          Reject
        </Button>
      </div>
      <ErrorNote error={decide.error} />
    </div>
  )
}

const Back = () => (
  <p className="mb-2 text-sm">
    <a href="#decisions" className="underline">
      All decisions
    </a>
  </p>
)

export function DecisionPage({ id, actAs }: { id: string; actAs: string }) {
  const { data: d, error } = useDecision(id)
  if (!d)
    return (
      <>
        <Back />
        <ErrorNote error={error} />
      </>
    )
  const exposure = d.history[0]?.detail.exposure

  return (
    <>
      <Back />
      <h1>{d.summary}</h1>
      <div className="mt-1.5 mb-6 flex flex-wrap items-center gap-2 text-muted">
        <Status decision={d} />
        <span>
          {d.id} · {d.type.name} proposed by {d.agent_name}
        </span>
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="grid gap-5">
          <Card title="What the policy said">
            {d.reasons.length ? (
              <Reasons decision={d} />
            ) : (
              <p>{d.status === 'logged' ? 'This policy only logs decisions, so nothing was checked.' : 'Within every rule.'}</p>
            )}
            {exposure && (
              <div className="mt-4">
                <Meter
                  label={`Total for ${d.subject?.external_id} when it was proposed`}
                  before={exposure.before}
                  added={d.value ?? 0}
                  limit={exposure.limit}
                  unit={d.type.value_field ?? ''}
                  windowDays={exposure.window_days}
                />
                {exposure.decisions.length > 0 && (
                  <p className="mt-1 text-sm text-muted">
                    Counted before it:{' '}
                    {exposure.decisions.map((other, i) => (
                      <span key={other}>
                        {i > 0 && ', '}
                        <a href={`#decisions/${other}`} className="underline">
                          {other}
                        </a>
                      </span>
                    ))}
                  </p>
                )}
              </div>
            )}
            {d.rules && d.policy && (
              <p className="mt-4 text-sm text-muted">
                Judged by{' '}
                <a href={`#blast-radius/${encodeURIComponent(`${d.policy.id}@${d.policy.version}`)}`} className="underline">
                  {d.policy.name} v{d.policy.version}
                </a>
                : {describeRules(d.rules).join(' · ') || 'no limits'}
              </p>
            )}
            {d.status === 'pending' && (
              <p className="mt-4 font-semibold">
                {d.approver ? `Waiting for ${d.approver.name}, ${d.approver.title}` : 'Nobody can approve this right now'}
              </p>
            )}
            <Actions decision={d} actAs={actAs} withNote />
          </Card>
          <Card title="Evidence">
            <ul className="divide-y divide-line">
              {d.missing_evidence.map((kind) => (
                <li key={kind} className="py-2">
                  <Pill tone="bad">Missing: {words(kind)}</Pill>
                </li>
              ))}
              {d.evidence_items.map((e, i) => (
                <li key={i} className="py-2">
                  <b className="capitalize">{words(e.kind)}</b>
                  <div className="text-sm text-muted">{e.summary ?? 'No summary given'}</div>
                  {e.blob_ref && (
                    <a href={`/api/evidence/${e.blob_ref}`} target="_blank" className="text-sm font-semibold underline">
                      View raw evidence
                    </a>
                  )}
                </li>
              ))}
            </ul>
            {d.evidence_items.length + d.missing_evidence.length === 0 && <p className="text-muted">None attached.</p>}
          </Card>
        </div>
        <div className="grid gap-5">
          <Card title="Details">
            <dl className="grid gap-2.5 text-sm">
              <Fact label="Acts on">{d.subject ? <SubjectLink decision={d} /> : 'Nothing named'}</Fact>
              {d.value !== null && (
                <Fact label="Value">
                  {d.value} {d.type.value_field}
                </Fact>
              )}
              <Fact label="Affects">
                <a href={`#outcomes/${d.outcome.id}`} className="underline">
                  {d.outcome.name}
                </a>
              </Fact>
              <Fact label="Agent's confidence">
                <Confidence decision={d} />
              </Fact>
              {d.invokes.length > 0 && <Fact label="Uses">{d.invokes.map((i) => i.name).join(', ')}</Fact>}
            </dl>
          </Card>
          <History decision={d} />
        </div>
      </div>
    </>
  )
}

const Fact = ({ label, children }: { label: string; children: ReactNode }) => (
  <div>
    <dt className="text-xs font-semibold text-muted">{label}</dt>
    <dd>{children}</dd>
  </div>
)

const OUTCOME = {
  pending: 'sent for approval', approved: 'approved by policy', blocked: 'blocked', logged: 'logged', rejected: 'rejected',
}

function History({ decision: d }: { decision: DecisionDetail }) {
  const { data: graph } = useGraph()
  const name = (id: string) => graph?.nodes.find((n) => n.id === id)?.name ?? id
  return (
    <Card title="History">
      <ol className="grid gap-3 text-sm">
        {d.history.map((e, i) => (
          <li key={i}>
            <time dateTime={e.at} className="block text-xs text-muted">
              {new Date(e.at).toLocaleString()}
            </time>
            {i === 0
              ? `Proposed by ${name(e.actor)}, ${OUTCOME[e.kind]}`
              : `${e.kind === 'approved' ? 'Approved' : 'Rejected'} by ${name(e.actor)}`}
            {e.detail.reason && <div className="text-muted">“{e.detail.reason}”</div>}
          </li>
        ))}
      </ol>
      <p className="mt-3 text-sm text-muted">This record can't be edited.</p>
    </Card>
  )
}

type MeterProps = { label: string; before: number; added?: number; limit: number; unit: string; windowDays: number }

/** A running total against its limit. */
function Meter({ label, before, added = 0, limit, unit, windowDays }: MeterProps) {
  const total = +(before + added).toFixed(6)
  const scale = Math.max(total, limit) || 1
  const over = total > limit
  return (
    <div>
      <div className="flex flex-wrap justify-between gap-x-3 text-sm">
        <span className="font-semibold">{label}</span>
        <span className={over ? 'font-bold text-bad' : ''}>
          {total} of {limit} {unit} in {windowDays} days
        </span>
      </div>
      <div aria-hidden className="relative mt-1.5 flex h-3 overflow-hidden rounded-full bg-panel">
        <div className="bg-ink" style={{ width: `${(before / scale) * 100}%` }} />
        <div className={over ? 'bg-bad' : 'bg-brand'} style={{ width: `${(added / scale) * 100}%` }} />
        {over && <div className="absolute inset-y-0 w-0.5 bg-white" style={{ left: `${(limit / scale) * 100}%` }} />}
      </div>
      {added > 0 && (
        <div className="mt-1 text-xs text-muted">
          {before} before, {added} from this decision
        </div>
      )}
    </div>
  )
}

export function SubjectPage({ id }: { id: string }) {
  const { data: s, error } = useSubject(id)
  if (!s)
    return (
      <>
        <Back />
        <ErrorNote error={error} />
      </>
    )
  const agents = new Set(s.decisions.map((d) => d.agent_name)).size
  return (
    <>
      <Back />
      <h1>{s.external_id}</h1>
      <p className="mt-1.5 mb-6 text-muted">
        <span className="capitalize">{s.kind}</span> · {s.decisions.length} decision{s.decisions.length === 1 ? '' : 's'} by{' '}
        {agents} agent{agents === 1 ? '' : 's'}
      </p>
      {s.totals.length > 0 && (
        <div className="mb-5">
          <Card title="Running totals">
            <div className="grid gap-4">
              {s.totals.map((t) => (
                <div key={t.type.id}>
                  <Meter label={t.type.name} before={t.total} limit={t.limit} unit={t.unit} windowDays={t.window_days} />
                  <p className="mt-1 text-sm text-muted">
                    {t.decisions.length ? `From ${t.decisions.join(', ')}` : 'Nothing counted'} · Limit set by {t.policy}
                  </p>
                </div>
              ))}
            </div>
            <p className="mt-3 text-sm text-muted">
              Pending decisions count, so two agents can't pass the limit together. Rejected and blocked ones don't.
            </p>
          </Card>
        </div>
      )}
      <DecisionTable decisions={s.decisions} />
    </>
  )
}
