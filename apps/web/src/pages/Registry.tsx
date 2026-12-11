import { useGraph, useShadow, type Graph, type GraphNode } from '../api'
import { ApproverSelect, Options, PlaybookForm, RouteForm, inputClass, onSubmit, useSave } from '../forms'
import { describeRules, index, type Index } from '../graph'
import { ImportOrg } from '../ImportOrg'
import { Button, ErrorNote } from '../ui'

type Field = { key: string; label: string } & (
  | { input: 'text' | 'optional-text' | 'list' | 'minutes' | 'criticality' }
  | { input: 'one' | 'many'; rel: string; types: string[]; inward?: boolean; optional?: boolean }
)
type Kind = { title: string; one: string; type: string; fields: Field[] }

const name: Field = { key: 'name', label: 'Name', input: 'text' }
const team = (rel: string): Field => ({
  key: 'team', label: 'Owning team', input: 'one', rel, types: ['Team'], inward: true, optional: true,
})

// Mirrors registry.KINDS in the API.
const KINDS: Record<string, Kind> = {
  people: { title: 'People', one: 'person', type: 'Person', fields: [name, { key: 'title', label: 'Job title', input: 'text' }] },
  teams: {
    title: 'Teams', one: 'team', type: 'Team',
    fields: [
      name,
      { key: 'lead', label: 'Team lead', input: 'one', rel: 'LEADS_TEAM', types: ['Person'], inward: true, optional: true },
    ],
  },
  dependencies: {
    title: 'Dependencies', one: 'dependency', type: 'Dependency',
    fields: [name, { key: 'kind', label: 'Kind (API, database, vendor…)', input: 'optional-text' }, team('OWNS_DEPENDENCY')],
  },
  outcomes: {
    title: 'Outcomes', one: 'outcome', type: 'Outcome',
    fields: [
      name,
      {
        key: 'owner', label: 'Accountable person', input: 'one', rel: 'OWNS_OUTCOME', types: ['Person'], inward: true,
        optional: true,
      },
      { key: 'criticality', label: 'Criticality', input: 'criticality' },
      { key: 'sla_min', label: 'Recovery SLA (minutes)', input: 'minutes' },
      { key: 'dependencies', label: 'Depends on', input: 'many', rel: 'DEPENDS_ON', types: ['Dependency'] },
    ],
  },
  agents: { title: 'Agents', one: 'agent', type: 'Agent', fields: [name, team('OWNS_AGENT')] },
  'decision-types': {
    title: 'Decision types', one: 'decision type', type: 'DecisionType',
    fields: [
      name,
      { key: 'value_field', label: 'What its number means (percent, amount…), if it has one', input: 'optional-text' },
      { key: 'evidence_kinds', label: 'Kinds of evidence, separated by commas', input: 'list' },
      { key: 'agents', label: 'May be proposed by', input: 'many', rel: 'MAY_PROPOSE', types: ['Agent'], inward: true },
      { key: 'outcomes', label: 'Affects', input: 'many', rel: 'AFFECTS', types: ['Outcome'] },
    ],
  },
  policies: {
    title: 'Policies', one: 'policy', type: 'Policy',
    fields: [name, { key: 'governs', label: 'Governs', input: 'one', rel: 'GOVERNS', types: ['DecisionType'] }],
  },
  'failure-modes': {
    title: 'Failure modes', one: 'failure mode', type: 'FailureMode',
    fields: [
      name,
      { key: 'source', label: 'What fails', input: 'one', rel: 'CAN_FAIL_AS', types: ['Dependency', 'Agent'], inward: true },
    ],
  },
}

const list = (value: FormDataEntryValue | null) =>
  String(value ?? '').split(',').map((v) => v.trim()).filter(Boolean)
const number = (value: FormDataEntryValue | null) => (value ? Number(value) : null)

const linked = (n: GraphNode | undefined, f: Field, g: Index) =>
  !n || !('rel' in f) ? [] : f.inward ? g.into(n.id, f.rel) : g.out(n.id, f.rel)

type Props = { kind: string | undefined; item: string | undefined; actAs: string }

export function Registry({ kind: param, item, actAs }: Props) {
  const { data: graph } = useGraph()
  if (!graph) return null
  const kindId = param && KINDS[param] ? param : 'people'
  const kind = KINDS[kindId]
  const g = index(graph)
  const items = graph.nodes.filter((n) => n.type === kind.type).sort((a, b) => a.name.localeCompare(b.name))
  const form = (node?: GraphNode) => (
    <Editor key={`${kindId} ${node?.id}`} kindId={kindId} node={node} graph={graph} g={g} actAs={actAs} />
  )

  return (
    <>
      <h1>Registry</h1>
      <p className="mt-1.5 mb-5 text-muted">
        Who and what is in the accountability graph. Every change is logged with who made it. Open incidents keep the
        answers they started with.
      </p>
      <nav aria-label="Registry sections" className="mb-5 flex flex-wrap gap-1.5">
        {Object.entries(KINDS).map(([key, k]) => (
          <a
            key={key}
            href={`#registry/${key}`}
            aria-current={key === kindId ? 'page' : undefined}
            className={`rounded-lg border px-3 py-1.5 text-sm font-semibold ${key === kindId ? 'border-ink bg-ink text-white' : 'border-line hover:border-ink'}`}
          >
            {k.title}
          </a>
        ))}
      </nav>
      {item === 'new' ? (
        form()
      ) : (
        <a
          href={`#registry/${kindId}/new`}
          className="inline-block rounded-lg border border-ink bg-ink px-3.5 py-2 font-bold text-white"
        >
          Add {kind.one}
        </a>
      )}
      <ul className="mt-4 divide-y divide-line rounded-xl border border-line px-4">
        {items.length === 0 && <li className="py-4 text-muted">Nothing here yet.</li>}
        {items.map((n) => (
          <li key={n.id} className="py-3">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <b>{n.name}</b>
                <div className="text-sm text-muted">{describe(n, kind, g)}</div>
                {!['decision-types', 'failure-modes'].includes(kindId) && (
                  <a href={`#blast-radius/${n.id}`} className="text-sm underline">
                    What it touched
                  </a>
                )}
              </div>
              <a
                href={item === n.id ? `#registry/${kindId}` : `#registry/${kindId}/${n.id}`}
                aria-label={`${item === n.id ? 'Close' : 'Edit'} ${n.name}`}
                className="py-1 font-semibold underline"
              >
                {item === n.id ? 'Close' : 'Edit'}
              </a>
            </div>
            {item === n.id && form(n)}
          </li>
        ))}
      </ul>
      <details className="mt-6">
        <summary className="cursor-pointer font-semibold">Import from a YAML file</summary>
        <div className="mt-3">
          <ImportOrg actAs={actAs} />
        </div>
      </details>
    </>
  )
}

const describe = (n: GraphNode, kind: Kind, g: Index) =>
  kind.fields
    .slice(1)
    .map((f) =>
      'rel' in f
        ? `${f.label}: ${linked(n, f, g).map((t) => t.name).join(', ') || 'none'}`
        : `${f.label.split(/ \(|,/)[0]}: ${[n[f.key as 'title'] ?? []].flat().join(', ') || 'none'}`,
    )
    .concat(kind.type === 'Policy' ? describeVersion(g.out(n.id, 'CURRENT')[0], g) : [])
    .join(' · ')

const describeVersion = (v: GraphNode | undefined, g: Index) =>
  v?.rules
    ? [
        `Version ${v.version}`,
        `Approver: ${g.approverOf(v) ?? 'none'}`,
        v.gated ? 'Checked before it runs' : 'Logged only',
        ...describeRules(v.rules),
      ]
    : []

type EditorProps = { kindId: string; node?: GraphNode; graph: Graph; g: Index; actAs: string }

function Editor({ kindId, node, graph, g, actAs }: EditorProps) {
  const kind = KINDS[kindId]
  const close = () => {
    location.hash = `registry/${kindId}`
  }
  const save = useSave(actAs, close)
  const path = `/${kindId}/${node?.id}`
  const playbook = node && g.out(node.id, 'RECOVERED_BY')[0]

  const version = node && kindId === 'policies' ? g.out(node.id, 'CURRENT')[0] : undefined

  const read = (form: FormData) => ({
    ...Object.fromEntries(
      kind.fields.map((f) => [
        f.key,
        f.input === 'many'
          ? form.getAll(f.key)
          : f.input === 'list'
            ? list(form.get(f.key))
            : f.input === 'minutes'
              ? Number(form.get(f.key))
              : form.get(f.key) || null,
      ]),
    ),
    ...(kindId === 'policies' && {
      gated: form.has('gated'),
      approver: form.get('approver') || null,
      rules: {
        max_value: number(form.get('max_value')),
        cumulative: form.get('max_total')
          ? { max_total: number(form.get('max_total')), window_days: number(form.get('window_days')) }
          : null,
        min_confidence: number(form.get('min_confidence')),
        required_evidence: list(form.get('required_evidence')),
      },
    }),
  })

  return (
    <fieldset disabled={save.isPending} className="mt-3 grid gap-5 rounded-lg bg-panel p-4">
      <form
        onSubmit={onSubmit((form) =>
          save.mutate(node ? { method: 'PUT', path, body: read(form) } : { method: 'POST', path: `/${kindId}`, body: read(form) }),
        )}
        className="grid gap-3"
      >
        {!node && <h2 className="mb-0">Add {kind.one}</h2>}
        <div className="grid gap-3 sm:grid-cols-2">
          {kind.fields.map((f) => (
            <FieldInput key={f.key} field={f} node={node} graph={graph} g={g} />
          ))}
          {kindId === 'policies' && <PolicyRules version={version} graph={graph} />}
        </div>
        <div className="flex gap-2">
          <Button look="primary">{node ? 'Save' : `Add ${kind.one}`}</Button>
          <Button type="button" onClick={close}>
            Cancel
          </Button>
        </div>
      </form>
      {node && ['failure-modes', 'outcomes'].includes(kindId) && (
        <section>
          <h2>{kindId === 'outcomes' ? 'Fallback escalation route' : 'Escalation route'}</h2>
          {kindId === 'outcomes' && (
            <p className="mb-2 text-sm text-muted">Used when a failure that hits this outcome has no route of its own.</p>
          )}
          <RouteForm
            nodeId={node.id}
            graph={graph}
            onSave={(body) => save.mutate({ method: 'PUT', path: `${path}/route`, body })}
          />
        </section>
      )}
      {node && kindId === 'failure-modes' && (
        <section>
          <h2>Recovery playbook</h2>
          <PlaybookForm
            graph={graph}
            playbook={playbook}
            approverId={playbook && g.out(playbook.id, 'APPROVER')[0]?.id}
            onSave={(body) => save.mutate({ method: 'PUT', path: `${path}/playbook`, body })}
          />
        </section>
      )}
      {node && kindId === 'policies' && version && !version.gated && (
        <ShadowRun
          policyId={node.id}
          onTurnOn={() => save.mutate({ method: 'PUT', path: `${path}/gated`, body: { gated: true } })}
        />
      )}
      <ErrorNote error={save.error} />
    </fieldset>
  )
}

function FieldInput({ field: f, node, graph, g }: { field: Field; node?: GraphNode; graph: Graph; g: Index }) {
  const current = linked(node, f, g).map((n) => n.id)
  if (f.input === 'many')
    return (
      <fieldset className="sm:col-span-2">
        <legend className="mb-1 text-sm font-semibold">{f.label}</legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1.5">
          {graph.nodes
            .filter((n) => f.types.includes(n.type))
            .map((n) => (
              <label key={n.id} className="flex items-center gap-1.5 text-sm">
                <input type="checkbox" name={f.key} value={n.id} defaultChecked={current.includes(n.id)} />
                {n.name}
              </label>
            ))}
        </div>
      </fieldset>
    )
  return (
    <label className="grid gap-1 text-sm font-semibold">
      {f.label}
      {f.input === 'text' || f.input === 'optional-text' || f.input === 'list' ? (
        <input
          name={f.key}
          required={f.input === 'text'}
          maxLength={f.input === 'list' ? 1000 : 200}
          defaultValue={[node?.[f.key as 'name'] ?? []].flat().join(', ')}
          className={inputClass}
        />
      ) : f.input === 'minutes' ? (
        <input
          name={f.key}
          type="number"
          required
          min={1}
          max={100000}
          defaultValue={node?.[f.key as 'sla_min'] ?? 60}
          className={inputClass}
        />
      ) : f.input === 'criticality' ? (
        <select name={f.key} defaultValue={node?.criticality ?? 'P2'} className={inputClass}>
          {['P1', 'P2', 'P3', 'P4'].map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
      ) : 'rel' in f ? (
        <select name={f.key} required={!f.optional} defaultValue={current[0] ?? ''} className={inputClass}>
          <option value="" disabled={!f.optional}>
            {f.optional ? 'None (shows as a gap)' : 'Choose…'}
          </option>
          {f.types.map((type) => (
            <Options key={type} graph={graph} type={type} />
          ))}
        </select>
      ) : null}
    </label>
  )
}

function ShadowRun({ policyId, onTurnOn }: { policyId: string; onTurnOn: () => void }) {
  const { data } = useShadow(policyId)
  if (!data) return null
  const stopped = data.block + data.escalate
  return (
    <section>
      <h2>Shadow run</h2>
      <p className="mb-2 text-sm text-muted">
        Decisions this policy logged, run through its current rules as if blocking were on. Nothing was stopped.
      </p>
      <p>
        Checked {data.checked}: {data.block} would have been blocked, {data.escalate} would have waited for approval,{' '}
        {data.allow} would have gone ahead.
      </p>
      {data.items.length > 0 && (
        <ul className="mt-2 divide-y divide-line rounded-lg border border-line px-3">
          {data.items.map((i) => (
            <li key={i.id} className="py-2 text-sm">
              <b>{i.id}</b> {i.summary} <span className="text-muted">({i.agent}) · {i.verdict}</span>
              <div className="text-muted">{i.reasons.join('. ')}</div>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3">
        <Button look="primary" onClick={onTurnOn}>
          {stopped > 0 ? `Turn on blocking (stops ${stopped} of ${data.checked})` : 'Turn on blocking'}
        </Button>
      </div>
    </section>
  )
}

function PolicyRules({ version, graph }: { version?: GraphNode; graph: Graph }) {
  const rules = version?.rules
  const numberField = (name: string, label: string, value: number | undefined, extra?: { max?: number; min?: number }) => (
    <label className="grid gap-1 text-sm font-semibold">
      {label}
      <input name={name} type="number" step="any" min={0} {...extra} defaultValue={value} className={inputClass} />
    </label>
  )
  return (
    <>
      <label className="grid gap-1 text-sm font-semibold">
        Approver
        <ApproverSelect optional graph={graph} value={version?.approver} />
      </label>
      {numberField('min_confidence', 'Minimum confidence (0 to 1)', rules?.min_confidence, { max: 1 })}
      {numberField('max_value', 'Most allowed per decision', rules?.max_value)}
      {numberField('max_total', 'Most allowed in total per subject', rules?.cumulative?.max_total)}
      {numberField('window_days', 'Days that total covers', rules?.cumulative?.window_days ?? 30, { min: 1, max: 3650 })}
      <label className="grid gap-1 text-sm font-semibold">
        Required evidence, separated by commas
        <input name="required_evidence" defaultValue={rules?.required_evidence.join(', ')} className={inputClass} />
      </label>
      <label className="flex items-center gap-2 text-sm font-semibold">
        <input type="checkbox" name="gated" defaultChecked={version?.gated ?? true} />
        Check decisions before they run
      </label>
      <p className="text-sm text-muted sm:col-span-2">
        Leave a limit empty for no limit. Changing any rule saves a new version; past decisions keep the version that
        judged them.
      </p>
    </>
  )
}
