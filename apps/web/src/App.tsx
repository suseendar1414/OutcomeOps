import { lazy, Suspense, useState, useSyncExternalStore } from 'react'
import { useGaps, useGraph, useIncidents } from './api'
import { BlastRadiusPage } from './pages/BlastRadius'
import { DecisionPage, Decisions, SubjectPage } from './pages/Decisions'
import { Gaps } from './pages/Gaps'
import { IncidentPage } from './pages/Incident'
import { Outcomes } from './pages/Outcomes'
import { Overview } from './pages/Overview'
import { Registry } from './pages/Registry'
import { useSimulate } from './simulate'
import { Button, ErrorNote, Pill } from './ui'

// React Flow is as big as the rest of the app, so load it only when needed.
const GraphPage = lazy(() => import('./pages/Graph').then((m) => ({ default: m.GraphPage })))

const NAV = [
  ['overview', 'Overview'],
  ['incident', 'Incident'],
  ['graph', 'Graph'],
  ['gaps', 'Gaps'],
  ['decisions', 'Decisions'],
  ['outcomes', 'Outcomes'],
  ['registry', 'Registry'],
] as const

const useHash = () =>
  useSyncExternalStore(
    (onChange) => {
      addEventListener('hashchange', onChange)
      return () => removeEventListener('hashchange', onChange)
    },
    () => location.hash.slice(1),
  )

export function App() {
  const [page, param, item] = useHash().split('/')
  // Pages reached from others sit under the menu item they belong to.
  const isSubject = page === 'subjects' && !!param
  const isBlast = page === 'blast-radius'
  const view = isSubject ? 'decisions' : isBlast ? 'graph' : NAV.some(([key]) => key === page) ? page : 'overview'
  const incidents = useIncidents()
  const graph = useGraph()
  const gaps = useGaps()
  const [savedActAs, setActAs] = useState(() => localStorage.getItem('actAs'))

  const list = incidents.data?.incidents ?? []
  const active = list.filter((i) => i.status !== 'resolved').length
  const badges: Record<string, number | undefined> = { incident: active, gaps: gaps.data?.gaps.length }
  const clock = incidents.data?.demo_clock ?? 1
  const people = graph.data?.nodes.filter((n) => n.type === 'Person') ?? []
  const actAs = (people.find((p) => p.id === savedActAs) ?? people[0])?.id ?? ''
  const incidentId = Number(param) || list[0]?.id

  return (
    <div className="min-h-screen md:grid md:grid-cols-[220px_minmax(0,1fr)]">
      <aside className="flex items-center gap-1 overflow-x-auto bg-ink p-3 text-[#e8ebef] md:sticky md:top-0 md:h-screen md:flex-col md:items-stretch md:px-3.5 md:py-5">
        <div className="px-2.5 text-lg font-extrabold tracking-tight md:pb-4">
          Outcome<span className="text-brand">Ops</span>
        </div>
        <nav className="flex gap-1 md:flex-col">
          {NAV.map(([key, label]) => (
            <a
              key={key}
              href={`#${key}`}
              aria-current={view === key ? 'page' : undefined}
              className={`flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 font-semibold ${view === key ? 'bg-[#232a32] text-white' : 'text-[#c9d0d6] hover:bg-[#1e242b]'}`}
            >
              {label}
              {!!badges[key] && <span className="rounded-full bg-bad px-2 text-xs text-white">{badges[key]}</span>}
            </a>
          ))}
        </nav>
        {/* AGPL: people using a modified version over a network must be offered its source. */}
        <a
          href="https://github.com/suseendar1414/OutcomeOps"
          className="px-2.5 py-2 text-xs whitespace-nowrap text-[#8b959e] hover:underline md:mt-auto"
        >
          Source code (AGPL v3)
        </a>
      </aside>

      <div className="min-w-0">
        <header className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-2.5 border-b border-line bg-white px-4 py-2.5 md:px-8">
          <div className="flex items-center gap-2.5">
            <span className="font-bold">{NAV.find(([key]) => key === view)![1]}</span>
            {clock !== 1 && <Pill tone="neutral">Demo clock: 1 s = {+(clock / 60).toFixed(1)} min</Pill>}
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <label className="flex items-center gap-2 text-sm text-muted">
              View as
              <select
                value={actAs}
                onChange={(e) => {
                  setActAs(e.target.value)
                  localStorage.setItem('actAs', e.target.value)
                }}
                className="min-h-10 rounded-lg border border-line bg-white px-2.5 text-ink"
              >
                {people.length === 0 && <option value="">Nobody yet</option>}
                {people.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} · {p.title}
                  </option>
                ))}
              </select>
            </label>
            <SimulateFailure />
          </div>
        </header>
        <main className="max-w-[1240px] px-4 py-6 md:px-8">
          <ErrorNote error={incidents.error ?? graph.error} />
          {view === 'incident' ? (
            <IncidentPage key={incidentId} id={incidentId} loading={incidents.isPending} demoClock={clock} actAs={actAs} />
          ) : isBlast ? (
            <BlastRadiusPage id={param && decodeURIComponent(param)} />
          ) : view === 'graph' ? (
            <Suspense>
              <GraphPage selected={param} />
            </Suspense>
          ) : view === 'gaps' ? (
            <Gaps actAs={actAs} />
          ) : view === 'decisions' ? (
            isSubject ? (
              <SubjectPage id={decodeURIComponent(param)} />
            ) : param ? (
              <DecisionPage key={param} id={param} actAs={actAs} />
            ) : (
              <Decisions actAs={actAs} />
            )
          ) : view === 'outcomes' ? (
            <Outcomes id={param} />
          ) : view === 'registry' ? (
            <Registry kind={param} item={item} actAs={actAs} />
          ) : (
            <Overview actAs={actAs} />
          )}
        </main>
      </div>
    </div>
  )
}

function SimulateFailure() {
  const { data } = useGraph()
  const simulate = useSimulate()
  const nodes = new Map(data?.nodes.map((n) => [n.id, n]))
  const failures = data?.edges.filter((e) => e.type === 'CAN_FAIL_AS') ?? []

  return (
    <>
      <Button look="danger" popoverTarget="simulate">
        Simulate failure
      </Button>
      <div
        id="simulate"
        popover="auto"
        className="fixed inset-auto top-16 right-4 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-line bg-white p-1.5 shadow-xl md:right-8"
      >
        {failures.map((e) => {
          const source = nodes.get(e.source)!
          return (
            <button
              key={e.target}
              disabled={simulate.isPending}
              onClick={() =>
                simulate.mutate(e.target, { onSuccess: () => document.getElementById('simulate')?.hidePopover() })
              }
              className="block w-full rounded-md px-2.5 py-2 text-left hover:bg-panel"
            >
              {nodes.get(e.target)!.name}
              <small className="block text-muted">
                {source.type}: {source.name}
              </small>
            </button>
          )
        })}
        {failures.length === 0 && <p className="p-2.5 text-muted">No failure modes yet. Add them in the Registry.</p>}
        <ErrorNote error={simulate.error} />
      </div>
    </>
  )
}
