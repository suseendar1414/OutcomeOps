import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, type ReactNode } from 'react'
import { post, useDecisions, useGraph, useIncident, type Incident } from '../api'
import { Button, Card, Empty, ErrorNote, Pill, formatMinutes, minutesBetween, useNow } from '../ui'

type Props = { id: number | undefined; loading: boolean; demoClock: number; actAs: string }

export function IncidentPage({ id, loading, ...rest }: Props) {
  if (id) return <LiveIncident id={id} {...rest} />
  if (loading) return null
  return (
    <>
      <h1>No incidents yet</h1>
      <p className="mt-1.5 mb-6 text-muted">
        Pick a failure from <b>Simulate failure</b> to open one.
      </p>
      <Empty>
        An incident answers six questions the moment something breaks: who owns the outcome, who responds, who approves,
        where it escalates, what recovery runs and whether the SLA holds.
      </Empty>
    </>
  )
}

function LiveIncident({ id, ...rest }: { id: number; demoClock: number; actAs: string }) {
  const client = useQueryClient()
  const { data, error } = useIncident(id)
  const live = data !== undefined && data.status !== 'resolved'

  useEffect(() => {
    if (!live) return
    const stream = new EventSource(`/api/incidents/${id}/stream`)
    stream.onmessage = (e) => {
      client.setQueryData(['incident', id], JSON.parse(e.data))
      client.invalidateQueries({ queryKey: ['incidents'] })
      client.invalidateQueries({ queryKey: ['decisions'] })
    }
    return () => stream.close()
  }, [client, id, live])

  return data ? <Details incident={data} {...rest} /> : <ErrorNote error={error} />
}

const STATUS = { open: 'Open', recovering: 'Recovering', resolved: 'Resolved' }

function Details({ incident: i, demoClock, actAs }: { incident: Incident; demoClock: number; actAs: string }) {
  const now = useNow()
  const s = i.snapshot
  const resolved = i.status === 'resolved'
  const elapsed = minutesBetween(i.opened_at, i.resolved_at ?? now, demoClock)
  const left = i.sla_deadline === null ? null : minutesBetween(now, i.sla_deadline, demoClock)
  const names = (items: (string | undefined)[]) => [...new Set(items.filter(Boolean))].join(', ')
  const owners = names(s.outcomes.map((o) => o.owner?.name))
  const endsAtPerson = s.route.at(-1)?.type === 'Person'

  return (
    <>
      <h1>
        {s.failure.name}: {s.outcomes.length} outcome{s.outcomes.length === 1 ? '' : 's'}{' '}
        {resolved ? 'recovered' : 'at risk'}
      </h1>
      <p className="mt-1.5 mb-6 text-muted">
        Incident {i.id} · Source: {s.source.name} · Status <b>{STATUS[i.status]}</b> ·{' '}
        {resolved ? `Recovered in ${formatMinutes(elapsed)}` : `Opened ${formatMinutes(elapsed)} ago`}
      </p>

      <dl className="mb-5 grid gap-px overflow-hidden rounded-xl border border-line bg-line sm:grid-cols-2 lg:grid-cols-3">
        <Answer
          question="1. Who owns the outcome?"
          bad={s.outcomes.some((o) => !o.owner)}
          detail={s.outcomes.map((o) => o.name).join(' · ') || 'No outcome depends on this'}
        >
          {owners || 'Nobody'}
        </Answer>
        <Answer
          question="2. Which team responds?"
          bad={s.route_from === 'owning_team' || !s.responder}
          detail={
            s.route_from === 'failure'
              ? "Level 1 of this failure's route"
              : s.route_from === 'outcome'
                ? "Level 1 of the outcome's fallback route"
                : 'No route defined for this failure'
          }
        >
          {s.responder ? s.responder.name + (s.route_from === 'owning_team' ? ' (fallback)' : '') : 'Nobody'}
        </Answer>
        <Answer
          question="3. Who approves the next action?"
          bad={!s.playbook?.approver}
          detail={s.playbook?.approver?.title ?? 'Nobody can authorise recovery'}
        >
          {s.playbook?.approver?.name ?? 'No approver'}
        </Answer>
        <Answer
          question="4. Where does it escalate?"
          bad={!endsAtPerson}
          detail={
            endsAtPerson
              ? 'Ends at a named person'
              : s.route.length
                ? 'Ends at a team: nobody is accountable'
                : 'No escalation path'
          }
        >
          {s.route.map((step) => step.name).join(' → ') || 'Orphaned'}
        </Answer>
        <Answer
          question="5. What recovery runs?"
          bad={!s.playbook}
          detail={s.playbook ? `About ${s.playbook.duration_min} min once approved` : 'Responders must improvise'}
        >
          {s.playbook?.name ?? 'No playbook'}
        </Answer>
        <Answer
          question="6. Is recovery within SLA?"
          bad={resolved ? i.sla_met === false : left !== null && left < 0}
          detail={
            s.sla_min === null
              ? 'No affected outcome has an SLA'
              : resolved
                ? `Recovered in ${formatMinutes(elapsed)} of ${formatMinutes(s.sla_min)}`
                : `left of ${formatMinutes(s.sla_min)} (strictest affected outcome)`
          }
        >
          <span
            className={`text-3xl tabular-nums ${resolved ? (i.sla_met ? 'text-good' : '') : left !== null && left < s.sla_min! / 4 ? 'text-bad' : ''}`}
          >
            {left === null ? 'No SLA' : resolved ? (i.sla_met ? 'Met' : 'Missed') : formatMinutes(left)}
          </span>
        </Answer>
      </dl>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="grid gap-5">
          <Recovery incident={i} actAs={actAs} />
          <Ladder incident={i} />
          <BlastRadius incident={i} />
        </div>
        <Card title="Timeline">
          <ol className="ml-1.5 border-l-2 border-line">
            {i.timeline.map((e, n) => (
              <li key={n} className="relative pb-3 pl-4 text-sm">
                <span
                  className={`absolute top-1.5 -left-[6px] size-2.5 rounded-full ${
                    ['opened', 'escalated', 'orphaned', 'sla_missed'].includes(e.kind)
                      ? 'bg-bad'
                      : ['approved', 'resolved', 'sla_met'].includes(e.kind)
                        ? 'bg-good'
                        : 'bg-ink'
                  }`}
                />
                <time dateTime={e.at} className="mr-1.5 text-xs text-muted tabular-nums">
                  +{formatMinutes(minutesBetween(i.opened_at, e.at, demoClock))}
                </time>
                {e.message}
              </li>
            ))}
          </ol>
          <p className="mt-2 text-sm text-muted">
            Answers were frozen when the incident opened, so the audit shows who was accountable at the time.
          </p>
        </Card>
      </div>
    </>
  )
}

const Answer = (p: { question: string; detail: string; bad: boolean; children: ReactNode }) => (
  <div className={`px-4 py-3.5 ${p.bad ? 'bg-bad-soft' : 'bg-white'}`}>
    <dt className="text-xs font-semibold text-muted">{p.question}</dt>
    <dd className={`mt-0.5 text-[17px] leading-snug font-extrabold ${p.bad ? 'text-bad' : ''}`}>{p.children}</dd>
    <dd className="text-sm text-muted">{p.detail}</dd>
  </div>
)

function Recovery({ incident: i, actAs }: { incident: Incident; actAs: string }) {
  const client = useQueryClient()
  const { data: graph } = useGraph()
  const act = useMutation({
    mutationFn: (action: 'approve' | 'resolve') => post<Incident>(`/incidents/${i.id}/${action}`, undefined, actAs),
    onSuccess: (incident) => {
      client.setQueryData(['incident', i.id], incident)
      client.invalidateQueries({ queryKey: ['incidents'] })
      client.invalidateQueries({ queryKey: ['decisions'] })
    },
  })
  const { playbook } = i.snapshot
  const approver = playbook?.approver
  const isApprover = approver?.id === actAs
  const me = graph?.nodes.find((n) => n.id === actAs)?.name

  return (
    <Card title="Recovery">
      {playbook ? (
        <p className="mb-2.5">
          <b>{playbook.name}</b>
          <br />
          <span className="text-muted">
            {approver ? `Requires approval from ${approver.name}` : 'This playbook has no approver'}
          </span>
        </p>
      ) : (
        <p className="mb-2.5 text-muted">
          No playbook exists for this failure. This is the kind of gap OutcomeOps flags before it happens.{' '}
          <a href="#gaps" className="font-semibold underline">
            Fix it in Gaps
          </a>
        </p>
      )}
      {i.status !== 'resolved' && (
        <div className="flex flex-wrap gap-2">
          {approver && (
            <Button
              look="primary"
              disabled={!isApprover || i.status !== 'open' || act.isPending}
              onClick={() => act.mutate('approve')}
            >
              Approve playbook
            </Button>
          )}
          <Button
            disabled={act.isPending || !actAs}
            onClick={() => confirm(`Mark this incident resolved as ${me}? This can't be undone.`) && act.mutate('resolve')}
          >
            Mark as resolved
          </Button>
        </div>
      )}
      <p className="mt-2 text-sm text-muted">
        {i.status === 'resolved'
          ? 'Done.'
          : i.status === 'recovering'
            ? `Approved by ${approver?.name}. Running now.`
            : !approver
              ? 'Nobody can approve a recovery, so someone has to resolve this by hand.'
              : isApprover
                ? 'You are the approver.'
                : `Viewing as ${me ?? 'nobody'}. Only ${approver.name} can approve. Switch “View as” to try it.`}
      </p>
      <ErrorNote error={act.error} />
    </Card>
  )
}

function Ladder({ incident: i }: { incident: Incident }) {
  const fired = new Set(i.escalations.filter((e) => e.fired_at).map((e) => e.level))
  return (
    <Card title="Escalation ladder">
      {i.snapshot.route.length === 0 && (
        <p className="text-muted">
          No escalation path. {i.snapshot.responder ? 'Only the owning team was paged.' : 'Nobody was paged.'}
        </p>
      )}
      <ol className="divide-y divide-line">
        {i.snapshot.route.map((step) => (
          <li key={step.level + step.id} className="flex items-center gap-2.5 py-2.5">
            <span
              className={`grid size-8 shrink-0 place-items-center rounded-full text-[13px] font-extrabold ${fired.has(step.level) ? 'bg-bad text-white' : 'bg-panel'}`}
            >
              L{step.level}
            </span>
            <span className="min-w-0 flex-1">
              <b>{step.name}</b>
              <br />
              <span className="text-sm text-muted">{step.title ?? 'Team'}</span>
            </span>
            <span className="text-sm whitespace-nowrap text-muted">
              {fired.has(step.level) ? 'Notified' : i.status === 'open' ? `at +${step.after_min}m` : 'Not needed'}
            </span>
          </li>
        ))}
      </ol>
    </Card>
  )
}

function BlastRadius({ incident: i }: { incident: Incident }) {
  const { data: decisions = [] } = useDecisions()
  const { outcomes, source } = i.snapshot
  const resolved = i.status === 'resolved'
  const affected = new Set(outcomes.map((o) => o.id))
  const paused = resolved ? [] : decisions.filter((d) => d.status === 'pending' && affected.has(d.outcome.id))
  const owners = new Set(outcomes.map((o) => o.owner?.id).filter(Boolean)).size
  const row = 'flex items-center justify-between gap-2.5 rounded-xl border border-line px-3 py-2.5'

  return (
    <Card title="Blast radius">
      <ul className="grid gap-2">
        {outcomes.map((o) => (
          <li key={o.id} className={row}>
            <span>
              <b>{o.name}</b>
              <br />
              <span className="text-sm text-muted">
                Owner {o.owner?.name ?? 'missing'} · {o.criticality}
                {o.sla_min !== null && ` · SLA ${formatMinutes(o.sla_min)}`}
              </span>
            </span>
            <Pill tone={resolved ? 'good' : 'bad'}>{resolved ? 'Recovered' : 'At risk'}</Pill>
          </li>
        ))}
        {paused.map((d) => (
          <li key={d.id} className={row}>
            <span>
              Decision {d.id}: {d.summary}
            </span>
            <Pill tone="warn">Paused</Pill>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-sm text-muted">
        {owners} owner{owners === 1 ? '' : 's'} affected by one {source.type.toLowerCase()} failure.{' '}
        <a href={`#blast-radius/${source.id}`} className="font-semibold text-ink underline">
          See everything {source.name} touched
        </a>
      </p>
    </Card>
  )
}
