import { useState } from 'react'
import { Eye, Pencil, Plus, Trash2 } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Field, Input, Loading, Modal, Select, Table, Tabs, Textarea, formatDate, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import { CHALLENGE_LANGUAGES, languageLabel } from '@/utils/challengeLanguages'
import { renderMarkdown } from '@/utils/markdown'
import './ChallengeLibrary.css'

const DIFFICULTY_TONE = { EASY: 'success', MEDIUM: 'warning', HARD: 'danger' }
const CREATOR_LABEL = { SUPER_ADMIN: 'Super Admin', ORG_ADMIN: 'Org Admin' }

const BLANK = {
  title: '',
  entrypoint: '',
  difficulty: 'MEDIUM',
  language: 'python',
  default_duration_min: 90,
  default_token_budget: 20000,
  statement: '## Title\n\nDescribe the task, examples and constraints.',
  starter_code: '',
  test_cases: [{ kind: 'PUBLIC', name: 'example_1', input: '', output: '' }],
}

const toForm = (d) => ({
  id: d.id,
  title: d.title,
  entrypoint: d.entrypoint,
  difficulty: d.difficulty,
  language: d.language,
  default_duration_min: d.default_duration_min,
  default_token_budget: d.default_token_budget,
  statement: d.statement,
  starter_code: d.starter_code,
  test_cases: d.test_cases.map((t) => ({ kind: t.kind, name: t.name, input: t.input, output: t.output })),
})

/** Tests are free text: any notation works for the input and the expected output. */
function TestEditor({ tests, onChange }) {
  const update = (i, patch) => onChange(tests.map((t, j) => (j === i ? { ...t, ...patch } : t)))
  return (
    <div className="stack">
      <p className="subtle" style={{ margin: 0 }}>
        Write the input and expected output in whatever format fits the challenge: <span className="mono">nums = [2,7], target = 9</span>,
        JSON, plain text or anything else. It is stored exactly as typed.
      </p>
      {tests.map((t, i) => (
        <div key={i} className="lib-test">
          <div className="lib-test__head">
            <Select value={t.kind} onChange={(e) => update(i, { kind: e.target.value })} aria-label="Test kind">
              <option value="PUBLIC">PUBLIC</option>
              <option value="HIDDEN">HIDDEN</option>
            </Select>
            <Input placeholder="Test name" value={t.name} onChange={(e) => update(i, { name: e.target.value })} aria-label="Test name" />
            <Button size="sm" variant="ghost" type="button" disabled={tests.length === 1} onClick={() => onChange(tests.filter((_, j) => j !== i))}>
              Remove
            </Button>
          </div>
          <div className="lib-test__body">
            <Textarea placeholder="Input" value={t.input} onChange={(e) => update(i, { input: e.target.value })} aria-label="Test input" />
            <Textarea placeholder="Expected output" value={t.output} onChange={(e) => update(i, { output: e.target.value })} aria-label="Expected output" />
          </div>
        </div>
      ))}
      <div>
        <Button
          size="sm"
          variant="secondary"
          type="button"
          onClick={() => onChange([...tests, { kind: 'PUBLIC', name: `test_${tests.length + 1}`, input: '', output: '' }])}
        >
          <Plus strokeWidth={1.5} /> Add test
        </Button>
      </div>
    </div>
  )
}

/** Create / edit form: only the Task and Tests sections. */
function ChallengeForm({ initial, onSaved, onCancel }) {
  const [form, setForm] = useState(initial)
  const [tab, setTab] = useState('task')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === 'number' ? Number(e.target.value) : e.target.value })

  async function submit(e) {
    e.preventDefault()
    setError(null)
    const names = form.test_cases.map((t) => t.name.trim().toLowerCase())
    if (new Set(names).size !== names.length) {
      setTab('tests')
      setError('Test names must be unique.')
      return
    }
    setBusy(true)
    const { id, ...payload } = form
    try {
      const saved = id ? await api.put(`/library/custom/${id}`, payload) : await api.post('/library/custom', payload)
      onSaved(saved)
    } catch (err) {
      setError(err.detail || 'Could not save the challenge.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="stack">
      {error && <Alert tone="danger">{error}</Alert>}
      <Tabs
        active={tab}
        onChange={setTab}
        tabs={[
          { key: 'task', label: 'Task' },
          { key: 'tests', label: 'Tests', count: form.test_cases.length },
        ]}
      />
      {tab === 'task' && (
        <>
          <div className="form-grid">
            <Field label="Title">
              <Input value={form.title} onChange={set('title')} required minLength={2} maxLength={200} />
            </Field>
            <Field label="Entry point" hint="A function, class, method or anything else, e.g. solve, Solution().twoSum, MyClass.run.">
              <Input value={form.entrypoint} onChange={set('entrypoint')} required maxLength={200} className="input mono" />
            </Field>
            <Field label="Difficulty">
              <Select value={form.difficulty} onChange={set('difficulty')}>
                <option>EASY</option>
                <option>MEDIUM</option>
                <option>HARD</option>
              </Select>
            </Field>
            <Field label="Language">
              <Select value={form.language} onChange={set('language')}>
                {CHALLENGE_LANGUAGES.map((opt) => (
                  <option key={opt.id} value={opt.id}>{opt.label}</option>
                ))}
              </Select>
            </Field>
            <Field label="Default duration (min)">
              <Input type="number" min={1} value={form.default_duration_min} onChange={set('default_duration_min')} required />
            </Field>
            <Field label="Default token budget">
              <Input type="number" min={1} value={form.default_token_budget} onChange={set('default_token_budget')} required />
            </Field>
          </div>
          <Field label="Statement (markdown)">
            <Textarea rows={8} value={form.statement} onChange={set('statement')} required minLength={10} />
          </Field>
          <Field label="Starter code (optional)">
            <Textarea className="input input--code" rows={5} value={form.starter_code} onChange={set('starter_code')} />
          </Field>
        </>
      )}
      {tab === 'tests' && <TestEditor tests={form.test_cases} onChange={(test_cases) => setForm({ ...form, test_cases })} />}
      <div className="form-actions">
        <Button variant="ghost" type="button" onClick={onCancel}>Cancel</Button>
        <Button type="submit" disabled={busy}>
          {busy ? 'Saving…' : form.id ? 'Save changes' : 'Create challenge'}
        </Button>
      </div>
    </form>
  )
}

function ChallengeView({ d }) {
  return (
    <div className="stack">
      <div className="row" style={{ flexWrap: 'wrap', gap: 8 }}>
        <Badge tone={DIFFICULTY_TONE[d.difficulty] ?? 'neutral'}>{d.difficulty}</Badge>
        <Badge tone="neutral">{languageLabel(d.language, { short: true })}</Badge>
        <Badge tone={d.created_by === 'SUPER_ADMIN' ? 'accent' : 'info'}>Created by {CREATOR_LABEL[d.created_by] ?? d.created_by}</Badge>
        {d.created_by_name && <span className="subtle">{d.created_by_name}</span>}
      </div>
      <dl className="lib-facts">
        <dt>Entry point</dt>
        <dd className="mono">{d.entrypoint}</dd>
        <dt>Defaults</dt>
        <dd>{d.default_duration_min} min · {d.default_token_budget.toLocaleString()} tokens</dd>
        <dt>Updated</dt>
        <dd>{formatDate(d.updated_at)}</dd>
      </dl>
      <div className="markdown" dangerouslySetInnerHTML={{ __html: renderMarkdown(d.statement) }} />
      {d.starter_code && (
        <div>
          <span className="field__label">Starter code</span>
          <pre className="code-block">{d.starter_code}</pre>
        </div>
      )}
      <div>
        <span className="field__label">Tests</span>
        <div className="lib-tests-scroll">
          <Table
            rowKey={(r) => r.name}
            rows={d.test_cases}
            columns={[
              { key: 'kind', label: 'Kind', render: (r) => <Badge tone={r.kind === 'PUBLIC' ? 'info' : 'neutral'}>{r.kind}</Badge> },
              { key: 'name', label: 'Name', render: (r) => <span className="mono">{r.name}</span> },
              { key: 'input', label: 'Input', render: (r) => <span className="mono lib-cell-text">{r.input}</span> },
              { key: 'output', label: 'Expected output', render: (r) => <span className="mono lib-cell-text">{r.output}</span> },
            ]}
          />
        </div>
      </div>
    </div>
  )
}

/**
 * Challenges created in the UI (table custom_created_challenges). Used by both admin roles;
 * the server decides what each role can see and change (`editable` on each row).
 */
function CustomChallenges({ canAuthor = true, cannotAuthorMessage }) {
  const list = useAsync(() => api.get('/library/custom'))
  const [editing, setEditing] = useState(null)
  const [viewId, setViewId] = useState(null)
  const view = useAsync(() => (viewId ? api.get(`/library/custom/${viewId}`) : Promise.resolve(null)), [viewId])
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)

  async function openEdit(id) {
    try {
      setEditing(toForm(await api.get(`/library/custom/${id}`)))
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail })
    }
  }

  async function remove(row) {
    if (!window.confirm(`Delete "${row.title}"? This cannot be undone.`)) return
    setBusy(true)
    setMsg(null)
    try {
      await api.delete(`/library/custom/${row.id}`)
      if (viewId === row.id) setViewId(null)
      list.reload()
      setMsg({ tone: 'success', text: `Deleted "${row.title}".` })
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card
      actions={
        canAuthor ? (
          <Button size="sm" onClick={() => setEditing({ ...BLANK, test_cases: BLANK.test_cases.map((t) => ({ ...t })) })}>
            <Plus strokeWidth={1.5} /> New challenge
          </Button>
        ) : null
      }
    >
      <p className="subtle" style={{ marginTop: 0 }}>
        Challenges created by admins. Each one records who created it and keeps its task details and tests exactly as entered.
      </p>
      {!canAuthor && <Alert tone="warning">{cannotAuthorMessage || 'Your plan does not include creating challenges.'}</Alert>}
      {msg && <Alert tone={msg.tone} onClose={() => setMsg(null)}>{msg.text}</Alert>}
      {list.error && <Alert tone="danger">{list.error.detail || 'Could not load challenges.'}</Alert>}
      {list.loading && !list.data && <Loading />}
      {list.data && (
        <Table
          rowKey={(r) => r.id}
          rows={list.data}
          empty="Nothing created yet. Use New challenge to add the first one."
          columns={[
            { key: 'title', label: 'Challenge', render: (r) => <strong>{r.title}</strong> },
            { key: 'difficulty', label: 'Difficulty', render: (r) => <Badge tone={DIFFICULTY_TONE[r.difficulty] ?? 'neutral'}>{r.difficulty}</Badge> },
            { key: 'entrypoint', label: 'Entry point', render: (r) => <span className="mono">{r.entrypoint}</span> },
            { key: 'tests', label: 'Tests', render: (r) => `${r.public_tests} public · ${r.hidden_tests} hidden` },
            {
              key: 'created_by',
              label: 'Created by',
              render: (r) => (
                <span className="row" style={{ gap: 6 }}>
                  <Badge tone={r.created_by === 'SUPER_ADMIN' ? 'accent' : 'info'}>{CREATOR_LABEL[r.created_by] ?? r.created_by}</Badge>
                  {r.created_by_name && <span className="subtle">{r.created_by_name}</span>}
                </span>
              ),
            },
            { key: 'updated_at', label: 'Updated', render: (r) => formatDate(r.updated_at) },
            {
              key: 'actions',
              label: '',
              align: 'right',
              render: (r) => (
                <span className="row" style={{ justifyContent: 'flex-end' }}>
                  <Button size="sm" variant="ghost" onClick={() => setViewId(r.id)}>
                    <Eye strokeWidth={1.5} /> Open
                  </Button>
                  {r.editable && canAuthor && (
                    <>
                      <Button size="sm" variant="secondary" onClick={() => openEdit(r.id)}>
                        <Pencil strokeWidth={1.5} /> Edit
                      </Button>
                      <Button size="sm" variant="ghost" disabled={busy} onClick={() => remove(r)}>
                        <Trash2 strokeWidth={1.5} /> Delete
                      </Button>
                    </>
                  )}
                </span>
              ),
            },
          ]}
        />
      )}

      <Modal open={!!viewId} wide title={view.data?.title ?? 'Challenge'} onClose={() => setViewId(null)}>
        {view.loading && <Loading />}
        {view.data && <ChallengeView d={view.data} />}
      </Modal>

      <Modal open={!!editing} wide title={editing?.id ? `Edit · ${editing.title}` : 'New challenge'} onClose={() => setEditing(null)}>
        {editing && (
          <ChallengeForm
            initial={editing}
            onCancel={() => setEditing(null)}
            onSaved={(saved) => {
              setEditing(null)
              list.reload()
              setMsg({ tone: 'success', text: `"${saved.title}" saved.` })
            }}
          />
        )}
      </Modal>
    </Card>
  )
}

export default CustomChallenges
