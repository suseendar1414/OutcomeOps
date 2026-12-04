import type { ReactNode } from 'react'
import { useBlastRadius, useGraph } from '../api'
import { Options, inputClass } from '../forms'
import { Card, Empty, ErrorNote, Pill } from '../ui'
import { DecisionTable } from './Decisions'

const KINDS = [
  ['Dependency', 'Dependencies'],
  ['Agent', 'Agents'],
  ['Policy', 'Policies'],
  ['Outcome', 'Outcomes'],
  ['Team', 'Teams'],
  ['Person', 'People'],
] as const

const link = (id: string) => `#blast-radius/${encodeURIComponent(id)}`
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

export function BlastRadiusPage({ id }: { id: string | undefined }) {
  const { data: graph } = useGraph()
  // An old policy version isn't in the graph the screens load, so show its policy as chosen.
  const chosen = id?.split('@')[0] ?? ''

  return (
    <>
      <p className="mb-2 text-sm">
        <a href="#graph" className="underline">
          Accountability graph
        </a>
      </p>
      <h1>Blast radius</h1>
      <p className="mt-1.5 mb-4 text-muted">
        If something turned out to be broken, wrong or too loose, see every decision it touched and who to tell.
      </p>
      <label className="mb-6 flex flex-wrap items-center gap-2 font-semibold">
        What went wrong?
        <select
          value={chosen}
          onChange={(e) => {
            location.hash = link(e.target.value)
          }}
          className={`${inputClass} max-w-full font-normal`}
        >
          <option value="" disabled>
            Choose…
          </option>
          {graph &&
            KINDS.map(([type, label]) => (
              <optgroup key={type} label={label}>
                <Options graph={graph} type={type} />
              </optgroup>
            ))}
        </select>
      </label>
      {id && <Result id={id} />}
    </>
  )
}

function Result({ id }: { id: string }) {
  const { data: r, error } = useBlastRadius(id)
  if (!r) return <ErrorNote error={error} />
  const total = Object.values(r.statuses).reduce((a, b) => a + b, 0)
  const { approved = 0, logged = 0, pending = 0, blocked = 0, rejected = 0 } = r.statuses
  const live = approved + logged + pending

  return (
    <>
      {r.policy_versions.length > 0 && (
        <nav aria-label="Policy versions" className="mb-5 flex flex-wrap gap-1.5">
          {[
            { id: r.policy_versions[0].id.split('@')[0], label: 'All versions' },
            ...r.policy_versions.map((v) => ({
              id: v.id,
              label: `Version ${v.version}${v.current ? ' (current)' : ''} · ${plural(v.decisions, 'decision')}`,
            })),
          ].map((v) => (
            <a
              key={v.id}
              href={link(v.id)}
              aria-current={v.id === id ? 'page' : undefined}
              className={`rounded-lg border px-3 py-1.5 text-sm font-semibold ${v.id === id ? 'border-ink bg-ink text-white' : 'border-line hover:border-ink'}`}
            >
              {v.label}
            </a>
          ))}
        </nav>
      )}
      <h2 className="text-xl">
        {r.node.name} touched {plural(live, 'decision')}, {plural(r.outcomes.length, 'outcome')} and{' '}
        {plural(r.subjects.length, 'subject')}
      </h2>
      <p className="mb-5 text-muted">
        {[
          total === 0 && 'No decisions on record.',
          live > 0 && `${approved + logged} went ahead and ${pending} ${pending === 1 ? 'is' : 'are'} waiting.`,
          blocked + rejected > 0 && `${plural(blocked + rejected, 'decision')} had no effect (${blocked} blocked, ${rejected} rejected).`,
        ]
          .filter(Boolean)
          .join(' ')}
      </p>
      <div className="mb-5 grid items-start gap-5 md:grid-cols-2 xl:grid-cols-4">
        <Card title="Who to tell">
          <List empty="Nobody is accountable.">
            {r.tell.map((p) => (
              <Row key={p.id} detail={p.title}>
                {p.name}
              </Row>
            ))}
          </List>
        </Card>
        <Card title="Outcomes">
          <List empty="None.">
            {r.outcomes.map((o) => (
              <Row key={o.id} detail={`${o.owner?.name ?? 'No owner'} · ${o.decisions ? plural(o.decisions, 'decision') : 'relies on it'}`}>
                <a href={`#outcomes/${o.id}`} className="hover:underline">
                  {o.name}
                </a>
              </Row>
            ))}
          </List>
        </Card>
        <Card title="Subjects">
          <List empty="None.">
            {r.subjects.slice(0, 10).map((s) => (
              <Row key={s.id} detail={`${s.kind} · ${plural(s.decisions, 'decision')}`}>
                <a href={`#subjects/${encodeURIComponent(s.id)}`} className="hover:underline">
                  {s.external_id}
                </a>
              </Row>
            ))}
          </List>
          {r.subjects.length > 10 && <p className="mt-2 text-sm text-muted">And {r.subjects.length - 10} more.</p>}
        </Card>
        <Card title="Teams whose agents decided">
          <List empty="None.">
            {r.teams.map((t) => (
              <Row key={t.id} detail={plural(t.decisions, 'decision')}>
                {t.name} {!t.lead && <Pill tone="bad">No lead</Pill>}
              </Row>
            ))}
          </List>
        </Card>
      </div>
      {r.decisions.length > 0 ? (
        <>
          <DecisionTable decisions={r.decisions} />
          {live > r.decisions.length && (
            <p className="mt-2 text-sm text-muted">
              Showing {r.decisions.length} of {live}. The counts above cover all of them.
            </p>
          )}
        </>
      ) : (
        <Empty>No decisions that took effect.</Empty>
      )}
    </>
  )
}

const List = ({ empty, children }: { empty: string; children: ReactNode[] }) =>
  children.length ? <ul className="divide-y divide-line">{children}</ul> : <p className="text-muted">{empty}</p>

const Row = ({ detail, children }: { detail: string; children: ReactNode }) => (
  <li className="py-2">
    <b>{children}</b>
    <div className="text-sm text-muted">{detail}</div>
  </li>
)
