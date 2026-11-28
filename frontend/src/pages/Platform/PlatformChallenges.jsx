import { useMemo, useState } from 'react'
import { CheckCircle2, Plus, Sparkles, Upload } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Field, Input, Loading, Modal, PageHeader, STATUS_TONE, Select, Table, Tabs, Textarea, formatDate, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import { CHALLENGE_LANGUAGES, languageLabel, starterStub } from '@/utils/challengeLanguages'
import './Platform.css'

const BLANK = {
  title: '', statement: '## Title\n\nDescribe the task, examples and constraints.', difficulty: 'MEDIUM', language: 'any', entrypoint: 'solve',
  starter_code: starterStub('any', 'solve'), reference_solution: '', default_duration_min: 90, default_token_budget: 20000,
  test_cases: [{ kind: 'PUBLIC', name: 'example_1', args: [], expected: null, weight: 1 }], bug: { title: '', description: '', buggy_code: '', hint: '' },
}

function testCountsLabel(publicN, hiddenN, debugN) {
  return `${publicN} public · ${hiddenN} hidden · ${debugN} debug`
}

function orgAssignLabel(n) {
  if (n === 0) return 'Not assigned to any org'
  if (n === 1) return 'Assigned to 1 organisation'
  return `Assigned to ${n} organisations`
}

function TestEditor({ tests, onChange }) {
  const update = (i, patch) => onChange(tests.map((t, j) => (j === i ? { ...t, ...patch } : t)))
  const parse = (txt) => {
    try {
      return { ok: true, value: JSON.parse(txt) }
    } catch {
      return { ok: false }
    }
  }
  return (
    <div className="stack">
      {tests.map((t, i) => (
        <div key={i} className="test-row">
          <Select value={t.kind} onChange={(e) => update(i, { kind: e.target.value })}>
            <option>PUBLIC</option>
            <option>HIDDEN</option>
            <option>DEBUG</option>
          </Select>
          <Input placeholder="test name" value={t.name} onChange={(e) => update(i, { name: e.target.value })} />
          <Input
            className={`input mono ${t._argsErr ? 'input--error' : ''}`}
            placeholder='args JSON e.g. [[1,2],3]'
            defaultValue={JSON.stringify(t.args)}
            onBlur={(e) => {
              const p = parse(e.target.value)
              update(i, p.ok && Array.isArray(p.value) ? { args: p.value, _argsErr: false } : { _argsErr: true })
            }}
          />
          <Input
            className={`input mono ${t._expErr ? 'input--error' : ''}`}
            placeholder="expected JSON"
            defaultValue={JSON.stringify(t.expected)}
            onBlur={(e) => {
              const p = parse(e.target.value)
              update(i, p.ok ? { expected: p.value, _expErr: false } : { _expErr: true })
            }}
          />
          <Button size="sm" variant="ghost" type="button" onClick={() => onChange(tests.filter((_, j) => j !== i))}>
            Remove
          </Button>
        </div>
      ))}
      <div>
        <Button size="sm" variant="secondary" type="button" onClick={() => onChange([...tests, { kind: 'PUBLIC', name: `test_${tests.length + 1}`, args: [], expected: null, weight: 1 }])}>
          <Plus strokeWidth={1.5} /> Add test
        </Button>
      </div>
    </div>
  )
}

function ChallengeForm({ initial, onSaved, onCancel }) {
  const [form, setForm] = useState(initial)
  const [tab, setTab] = useState('task')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [assistBrief, setAssistBrief] = useState('')
  const [assistBusy, setAssistBusy] = useState(false)
  const [assistNote, setAssistNote] = useState(null)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === 'number' ? Number(e.target.value) : e.target.value })
  const setBug = (k) => (e) => setForm({ ...form, bug: { ...form.bug, [k]: e.target.value } })

  function onLanguageChange(e) {
    const next = e.target.value
    if (next === form.language) return
    const entry = form.entrypoint || 'solve'
    setForm({
      ...form,
      language: next,
      starter_code: starterStub(next, entry),
      reference_solution: '',
      language_variants: null,
      bug: { ...(form.bug || BLANK.bug), buggy_code: '' },
    })
    const label = languageLabel(next)
    setAssistNote({
      tone: 'info',
      text:
        next === 'any'
          ? 'Language set to Any — backend keeps Python + JavaScript + Java starters/solutions/bugs; candidates switch language in the portal (statement stays the same).'
          : `Language set to ${label}. Candidate editor will show a ${label} starter template.`,
    })
  }

  async function generateWithAi() {
    if (assistBrief.trim().length < 10) {
      setAssistNote({ tone: 'danger', text: 'Describe the challenge in at least a short sentence (10+ characters).' })
      return
    }
    setAssistBusy(true)
    setAssistNote(null)
    setError(null)
    try {
      const res = await api.post('/platform/challenges/assist', {
        brief: assistBrief.trim(),
      })
      const d = res.draft
      const detected = d.language || 'any'
      setForm({
        ...form,
        title: d.title,
        statement: d.statement,
        difficulty: d.difficulty || 'MEDIUM',
        language: detected,
        entrypoint: d.entrypoint,
        starter_code: d.starter_code || starterStub(detected, d.entrypoint || 'solve'),
        reference_solution: d.reference_solution || '',
        language_variants: d.language_variants || null,
        default_duration_min: d.default_duration_min ?? 75,
        default_token_budget: d.default_token_budget ?? 20000,
        test_cases: (d.test_cases || []).map((t) => ({
          kind: t.kind, name: t.name, args: t.args, expected: t.expected, weight: t.weight ?? 1,
        })),
        bug: d.bug ?? { title: '', description: '', buggy_code: '', hint: '' },
      })
      setTab('task')
      const used = (res.usage?.input_tokens || 0) + (res.usage?.output_tokens || 0)
      const fallback = String(res.provider || '').includes('template-fallback')
      setAssistNote({
        tone: fallback ? 'info' : 'success',
        text: `${res.note || 'AI filled the draft.'} ${d.difficulty || 'MEDIUM'} · ${languageLabel(detected)} · ${d.default_duration_min ?? '—'} min · ${(d.default_token_budget ?? 0).toLocaleString()} tokens. (${res.provider}, ${used.toLocaleString()} tokens)`,
      })
    } catch (err) {
      setAssistNote({ tone: 'danger', text: err.detail || 'AI assist failed.' })
    } finally {
      setAssistBusy(false)
    }
  }

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    const payload = {
      ...form,
      test_cases: form.test_cases.map((t) => ({ kind: t.kind, name: t.name, args: t.args, expected: t.expected, weight: t.weight ?? 1 })),
      bug: form.bug?.buggy_code?.trim() ? form.bug : null,
    }
    try {
      const saved = form.id ? await api.put(`/platform/challenges/${form.id}`, payload) : await api.post('/platform/challenges', payload)
      onSaved(saved)
    } catch (err) {
      setError(err.detail)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="stack">
      {error && <Alert tone="danger">{error}</Alert>}
      <Card
        title={
          <span className="row">
            <Sparkles strokeWidth={1.5} size={18} /> AI challenge helper
          </span>
        }
      >
        <p className="subtle" style={{ marginTop: 0 }}>
          Describe the problem. AI fills title, statement, language, difficulty, duration, token budget, starter, tests and bug. Name a language or difficulty in the brief to steer those fields.
        </p>
        <Field label="Brief for AI">
          <Textarea
            rows={3}
            value={assistBrief}
            onChange={(e) => setAssistBrief(e.target.value)}
            placeholder="e.g. Medium challenge: merge overlapping intervals. Or: Easy JavaScript challenge: reverse words."
          />
        </Field>
        <div className="form-actions" style={{ marginTop: 8 }}>
          <Button type="button" variant="secondary" onClick={generateWithAi} disabled={assistBusy || busy}>
            <Sparkles strokeWidth={1.5} /> {assistBusy ? 'Generating…' : 'Generate with AI'}
          </Button>
        </div>
        {assistNote && (
          <Alert tone={assistNote.tone} onClose={() => setAssistNote(null)}>
            {assistNote.text}
          </Alert>
        )}
      </Card>
      <Tabs
        active={tab}
        onChange={setTab}
        tabs={[
          { key: 'task', label: 'Task' },
          { key: 'tests', label: 'Tests', count: form.test_cases.length },
          { key: 'bug', label: 'Reference & bug' },
        ]}
      />
      {tab === 'task' && (
        <>
          <div className="form-grid">
            <Field label="Title">
              <Input value={form.title} onChange={set('title')} required minLength={2} />
            </Field>
            <Field label="Entrypoint function">
              <Input value={form.entrypoint} onChange={set('entrypoint')} required className="input mono" />
            </Field>
            <Field label="Difficulty">
              <Select value={form.difficulty} onChange={set('difficulty')}>
                <option>EASY</option>
                <option>MEDIUM</option>
                <option>HARD</option>
              </Select>
            </Field>
            <Field label="Language" hint="Any = candidates pick Python/JS/Java; AI authors all three variants. A single language locks the workspace.">
              <Select value={form.language} onChange={onLanguageChange}>
                {CHALLENGE_LANGUAGES.map((opt) => (
                  <option key={opt.id} value={opt.id}>{opt.label}</option>
                ))}
              </Select>
            </Field>
            <Field label="Default duration (min)">
              <Input type="number" min={1} value={form.default_duration_min} onChange={set('default_duration_min')} />
            </Field>
            <Field label="Default token budget">
              <Input type="number" min={1} value={form.default_token_budget} onChange={set('default_token_budget')} />
            </Field>
          </div>
          <Field label="Statement (markdown)">
            <Textarea rows={8} value={form.statement} onChange={set('statement')} required />
          </Field>
          <Field label="Starter code">
            <Textarea className="input input--code" rows={5} value={form.starter_code} onChange={set('starter_code')} />
          </Field>
        </>
      )}
      {tab === 'tests' && <TestEditor tests={form.test_cases} onChange={(test_cases) => setForm({ ...form, test_cases })} />}
      {tab === 'bug' && (
        <>
          <Field label="Reference solution" hint="Must pass every test. Used for validation and as the offline fallback answer.">
            <Textarea className="input input--code" rows={10} value={form.reference_solution} onChange={set('reference_solution')} />
          </Field>
          <div className="form-grid">
            <Field label="Bug title (shown to the candidate as the regression report)">
              <Input value={form.bug?.title ?? ''} onChange={setBug('title')} />
            </Field>
            <Field label="Evaluator description">
              <Input value={form.bug?.description ?? ''} onChange={setBug('description')} />
            </Field>
          </div>
          <Field label="Buggy code" hint="Must still pass the PUBLIC tests but fail at least one DEBUG test.">
            <Textarea className="input input--code" rows={10} value={form.bug?.buggy_code ?? ''} onChange={setBug('buggy_code')} />
          </Field>
          <Field label="Hint (optional, evaluator only)">
            <Input value={form.bug?.hint ?? ''} onChange={setBug('hint')} />
          </Field>
        </>
      )}
      <div className="form-actions">
        <Button variant="ghost" type="button" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy}>
          {busy ? 'Saving…' : form.id ? 'Save changes' : 'Create draft'}
        </Button>
      </div>
    </form>
  )
}

function ValidationReport({ report, onFix, fixing, challengeId, onChallengeUpdated }) {
  const [chat, setChat] = useState([])
  const [draft, setDraft] = useState('Fix the buggy code so it fails at least one DEBUG test but still passes PUBLIC.')
  const [chatBusy, setChatBusy] = useState(false)
  const [chatNote, setChatNote] = useState(null)

  if (!report) return <p className="subtle">Not validated yet.</p>
  const ref = report.reference
  const reasons = report.reasons || []
  const skipped = Boolean(report.skipped_execution)

  async function sendChat(e) {
    e?.preventDefault?.()
    if (!challengeId || !draft.trim() || chatBusy) return
    const message = draft.trim()
    setChatBusy(true)
    setChatNote(null)
    const history = chat.map((m) => ({ role: m.role, content: m.content }))
    setChat((prev) => [...prev, { role: 'user', content: message }])
    setDraft('')
    try {
      const res = await api.post(`/platform/challenges/${challengeId}/fix-chat`, {
        message,
        history,
        apply: true,
      })
      setChat((prev) => [...prev, { role: 'assistant', content: res.reply || '(no reply)' }])
      if (res.challenge && onChallengeUpdated) onChallengeUpdated(res.challenge)
      setChatNote({
        tone: res.validation_ok ? 'success' : (res.applied ? 'warning' : 'info'),
        text: [res.fix_summary, res.note].filter(Boolean).join(' ') || (res.applied ? 'Patch applied.' : 'AI replied — no patch applied yet.'),
      })
    } catch (err) {
      setChat((prev) => [...prev, { role: 'assistant', content: err.detail || 'Chat fix failed.' }])
      setChatNote({ tone: 'danger', text: err.detail || 'Chat fix failed.' })
    } finally {
      setChatBusy(false)
    }
  }

  return (
    <div className="stack">
      <Alert tone={report.ok ? (skipped ? 'warning' : 'success') : 'danger'}>
        {report.ok
          ? (skipped
            ? (report.note || 'Structural check only — automated tests were skipped (runtime not installed on this server).')
            : (report.variants
              ? 'Validation passed for available language variants (shared tests; per-language reference + bug).'
              : 'Validation passed: reference solves every test and the bug fails only debug tests.'))
          : 'Validation failed. See why below — chat with AI to fix it, use one-shot Fix with AI, or edit manually.'}
        <span className="subtle"> · {formatDate(report.validated_at)}</span>
      </Alert>
      {!report.ok && reasons.length > 0 && (
        <div>
          <span className="field__label">Why it failed</span>
          <ul className="plain" style={{ listStyle: 'disc', paddingLeft: 18 }}>
            {reasons.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </div>
      )}
      {ref && (
        <dl className="kv">
          <dt>Reference</dt>
          <dd>
            public {ref.public_pass}/{ref.public_total} · hidden {ref.hidden_pass}/{ref.hidden_total} · debug {ref.debug_pass}/{ref.debug_total}
            {ref.failed?.length > 0 && <span className="muted"> · failed: {ref.failed.join(', ')}</span>}
            {ref.runtime_error && <span className="muted"> · {ref.runtime_error}</span>}
          </dd>
          <dt>Buggy version</dt>
          <dd>
            {report.bug ? (
              <>
                public still pass: {report.bug.public_still_pass ? 'yes' : 'no'}
                {report.bug.failed_public_tests?.length > 0 && (
                  <span className="muted"> (broke: {report.bug.failed_public_tests.join(', ')})</span>
                )}
                {' · '}failing debug tests: {report.bug.failing_debug_tests?.join(', ') || 'none'}
              </>
            ) : (
              'no bug defined'
            )}
          </dd>
        </dl>
      )}
      {!report.ok && onFix && (
        <div className="form-actions">
          <Button type="button" variant="secondary" onClick={onFix} disabled={fixing || chatBusy}>
            <Sparkles strokeWidth={1.5} /> {fixing ? 'AI is fixing…' : 'Fix with AI'}
          </Button>
        </div>
      )}
      {!report.ok && challengeId && (
        <div className="stack" style={{ borderTop: '1px solid var(--border, #ddd)', paddingTop: 12 }}>
          <span className="field__label">Fix chat</span>
          <p className="subtle">Describe what to change. AI can apply a patch and re-validate.</p>
          <div className="stack" style={{ maxHeight: 220, overflow: 'auto', gap: 8 }}>
            {chat.length === 0 && <p className="subtle">No messages yet.</p>}
            {chat.map((m, i) => (
              <div key={i} className="subtle" style={{ whiteSpace: 'pre-wrap' }}>
                <strong>{m.role === 'user' ? 'You' : 'AI'}:</strong> {m.content}
              </div>
            ))}
          </div>
          {chatNote && <Alert tone={chatNote.tone}>{chatNote.text}</Alert>}
          <form className="stack" onSubmit={sendChat}>
            <Textarea
              rows={3}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Tell AI how to fix validation…"
              disabled={chatBusy}
            />
            <div className="form-actions">
              <Button type="submit" disabled={chatBusy || !draft.trim()}>
                <Sparkles strokeWidth={1.5} /> {chatBusy ? 'Working…' : 'Send & apply'}
              </Button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}

/** Platform challenges in our template format: create / AI draft → validate → publish → assign to orgs. */
function AssessmentLibrary({ mode = 'created', initialSelectedId = null, onPublished }) {
  const list = useAsync(() => api.get('/platform/challenges'))
  const orgs = useAsync(() => api.get('/platform/orgs'))
  const [selectedId, setSelectedId] = useState(initialSelectedId)
  const detail = useAsync(() => (selectedId ? api.get(`/platform/challenges/${selectedId}`) : Promise.resolve(null)), [selectedId])
  const [editing, setEditing] = useState(null)
  const [busy, setBusy] = useState(null)
  const [assignBusy, setAssignBusy] = useState(null)
  const [msg, setMsg] = useState(null)

  const rows = useMemo(() => {
    const all = list.data || []
    if (mode === 'published') return all.filter((c) => c.status === 'PUBLISHED')
    return all.filter((c) => c.status !== 'PUBLISHED')
  }, [list.data, mode])

  async function act(action) {
    setBusy(action)
    setMsg(null)
    try {
      const d = await api.post(`/platform/challenges/${selectedId}/${action}`)
      detail.setData(d)
      list.reload()
      if (action === 'publish' && d.status === 'PUBLISHED') {
        setMsg({ tone: 'success', text: 'Published. Select organisations below so it appears in their admin library.' })
        onPublished?.(d.id)
      } else {
        setMsg({
          tone: action === 'validate' && !d.validation_report?.ok ? 'danger' : 'success',
          text:
            action === 'validate'
              ? d.validation_report?.ok
                ? 'Validation passed.'
                : 'Validation failed — see reasons. Use Fix with AI or edit manually.'
              : 'Challenge published.',
        })
      }
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail })
    } finally {
      setBusy(null)
    }
  }

  async function fixWithAi() {
    if (!selectedId) return
    setBusy('fix')
    setMsg(null)
    try {
      const res = await api.post(`/platform/challenges/${selectedId}/fix`)
      detail.setData(res.challenge)
      list.reload()
      setMsg({ tone: res.validation_ok ? 'success' : 'danger', text: `${res.fix_summary} ${res.note}` })
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail })
    } finally {
      setBusy(null)
    }
  }

  async function toggleAssign(orgId, assigned) {
    if (!selectedId || assignBusy) return
    setAssignBusy(orgId)
    setMsg(null)
    try {
      const d = await api.post(`/platform/challenges/${selectedId}/${assigned ? 'unassign' : 'assign'}`, { org_id: orgId })
      detail.setData(d)
      list.reload()
      const name = orgs.data?.find((o) => o.id === orgId)?.name || 'Organisation'
      setMsg({
        tone: 'success',
        text: assigned
          ? `Removed from ${name} — no longer in their Generally available list.`
          : `Assigned to ${name} — visible in their admin Generally available list.`,
      })
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail || 'Could not update organisation assignment.' })
    } finally {
      setAssignBusy(null)
    }
  }

  async function setAllAssignments(assign) {
    if (!selectedId || !orgs.data?.length || assignBusy) return
    setAssignBusy('all')
    setMsg(null)
    try {
      let last = detail.data
      for (const o of orgs.data) {
        const isOn = (last?.assigned_org_ids || []).includes(o.id)
        if (assign === isOn) continue
        last = await api.post(`/platform/challenges/${selectedId}/${assign ? 'assign' : 'unassign'}`, { org_id: o.id })
      }
      if (last) detail.setData(last)
      list.reload()
      setMsg({
        tone: 'success',
        text: assign ? 'Assigned to all organisations.' : 'Removed from all organisations.',
      })
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail || 'Could not update assignments.' })
      list.reload()
      detail.reload?.()
    } finally {
      setAssignBusy(null)
    }
  }

  const d = detail.data
  const showCreate = mode === 'created'
  const assignedCount = d?.assigned_org_ids?.length || 0
  const orgCount = orgs.data?.length || 0
  return (
    <>
      <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12, marginBottom: 'var(--space-3)' }}>
        <p className="subtle" style={{ margin: 0, maxWidth: 640 }}>
          {showCreate
            ? 'Create a challenge (or use AI), then Validate and Publish. After publishing, choose which organisations can see it.'
            : 'Tick an organisation to show this challenge in their admin Generally available list. Untick to hide it.'}
        </p>
        {showCreate && (
          <Button onClick={() => setEditing({ ...BLANK })}>
            <Plus strokeWidth={1.5} /> New challenge
          </Button>
        )}
      </div>
      <div className="challenge-layout">
        <Card padded={false} className="challenge-list">
          {list.loading && <Loading />}
          {!list.loading && rows.length === 0 && (
            <p className="subtle" style={{ padding: 'var(--space-3)', margin: 0 }}>
              {showCreate ? 'No drafts yet. Create a new challenge to get started.' : 'Nothing published yet.'}
            </p>
          )}
          <ul>
            {rows.map((c) => (
              <li key={c.id}>
                <button type="button" className={`challenge-item ${selectedId === c.id ? 'challenge-item--active' : ''}`} onClick={() => setSelectedId(c.id)}>
                  <div className="row" style={{ justifyContent: 'space-between' }}>
                    <strong>{c.title}</strong>
                    <Badge tone={STATUS_TONE[c.status]}>{c.status}</Badge>
                  </div>
                  <span className="challenge-item__meta subtle">
                    v{c.version} · {c.difficulty} · {languageLabel(c.language, { short: true })}
                  </span>
                  <span className="challenge-item__tests subtle">
                    Tests: {testCountsLabel(c.public_tests, c.hidden_tests, c.debug_tests)}
                  </span>
                  <span className="challenge-item__orgs subtle">
                    {orgAssignLabel(c.assigned_org_ids.length)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </Card>
        <div className="stack">
          {!selectedId && <Card>{showCreate ? 'Select a draft to validate and publish, or create a new challenge.' : 'Select a published challenge to assign organisations.'}</Card>}
          {detail.loading && selectedId && <Loading />}
          {d && (
            <>
              {msg && (
                <Alert tone={msg.tone} onClose={() => setMsg(null)}>
                  {msg.text}
                </Alert>
              )}
              <Card
                title={
                  <span className="row">
                    {d.title} <Badge tone={STATUS_TONE[d.status]}>{d.status}</Badge>{' '}
                    <Badge tone="neutral">{languageLabel(d.language, { short: true })}</Badge>{' '}
                    <span className="subtle">v{d.version}</span>
                  </span>
                }
                actions={
                  <>
                    <Button size="sm" variant="ghost" onClick={() => setEditing({ ...d, bug: d.bug ?? BLANK.bug, test_cases: d.test_cases.map((t) => ({ kind: t.kind, name: t.name, args: t.args, expected: t.expected, weight: t.weight })) })}>
                      Edit
                    </Button>
                    <Button size="sm" variant="secondary" onClick={() => act('validate')} disabled={busy != null}>
                      <CheckCircle2 strokeWidth={1.5} /> {busy === 'validate' ? 'Validating…' : 'Validate'}
                    </Button>
                    <Button size="sm" onClick={() => act('publish')} disabled={busy != null || d.status === 'PUBLISHED' || !d.validated}>
                      <Upload strokeWidth={1.5} /> Publish
                    </Button>
                  </>
                }
              >
                <dl className="kv">
                  <dt>Entrypoint</dt>
                  <dd className="mono">{d.entrypoint}</dd>
                  <dt>Defaults</dt>
                  <dd>
                    {d.default_duration_min} min · {d.default_token_budget.toLocaleString()} tokens
                  </dd>
                  <dt>Test cases</dt>
                  <dd>
                    {testCountsLabel(
                      d.test_cases.filter((t) => t.kind === 'PUBLIC').length,
                      d.test_cases.filter((t) => t.kind === 'HIDDEN').length,
                      d.test_cases.filter((t) => t.kind === 'DEBUG').length,
                    )}
                    <span className="subtle"> — public (candidate sees) · hidden (scoring) · debug (bug round)</span>
                  </dd>
                  <dt>Bug</dt>
                  <dd>{d.bug ? d.bug.title : <span className="muted">none defined</span>}</dd>
                  <dt>Rubric (points)</dt>
                  <dd>
                    Prompt quality {d.rubric_weights.prompt_quality} · Prompt improvement {d.rubric_weights.prompt_improvement} · Test cases {d.rubric_weights.test_cases} · Debug {d.rubric_weights.debug_test_cases}
                  </dd>
                </dl>
              </Card>
              <Card title="Validation">
                <ValidationReport
                  report={d.validation_report}
                  onFix={fixWithAi}
                  fixing={busy === 'fix'}
                  challengeId={d.id}
                  onChallengeUpdated={(ch) => {
                    detail.setData(ch)
                    list.reload()
                    if (ch.validation_report?.ok) {
                      setMsg({ tone: 'success', text: 'Validation passed after AI chat fix.' })
                    }
                  }}
                />
              </Card>
              <Card title={`Tests (${d.test_cases.length})`}>
                <Table
                  rowKey={(r) => r.id}
                  rows={d.test_cases}
                  columns={[
                    { key: 'kind', label: 'Kind', render: (r) => <Badge tone={r.kind === 'PUBLIC' ? 'info' : r.kind === 'DEBUG' ? 'warning' : 'neutral'}>{r.kind}</Badge> },
                    { key: 'name', label: 'Name', render: (r) => <span className="mono">{r.name}</span> },
                    { key: 'args', label: 'Args', render: (r) => <span className="mono">{JSON.stringify(r.args)}</span> },
                    { key: 'expected', label: 'Expected', render: (r) => <span className="mono">{JSON.stringify(r.expected)}</span> },
                  ]}
                />
              </Card>
              <Card
                title={
                  <span className="row" style={{ justifyContent: 'space-between', width: '100%', flexWrap: 'wrap', gap: 8 }}>
                    <span>
                      Organisations that can see this
                      <span className="subtle" style={{ fontWeight: 400 }}>
                        {' '}
                        · {assignedCount}/{orgCount} selected
                      </span>
                    </span>
                    {d.status === 'PUBLISHED' && orgCount > 0 && (
                      <span className="row" style={{ gap: 8 }}>
                        <Button size="sm" variant="ghost" disabled={!!assignBusy || assignedCount === orgCount} onClick={() => setAllAssignments(true)}>
                          Select all
                        </Button>
                        <Button size="sm" variant="ghost" disabled={!!assignBusy || assignedCount === 0} onClick={() => setAllAssignments(false)}>
                          Clear
                        </Button>
                      </span>
                    )}
                  </span>
                }
              >
                {d.status !== 'PUBLISHED' ? (
                  <p className="subtle" style={{ margin: 0 }}>
                    Publish first, then tick organisations. Checked orgs see this under Generally available in admin.
                  </p>
                ) : (
                  <>
                    <p className="subtle" style={{ margin: '0 0 var(--space-2)' }}>
                      Checked = visible in that org’s admin library. Unchecked = hidden from them.
                    </p>
                    {!orgCount && <p className="subtle">No organisations yet. Create one under Organisations.</p>}
                    <ul className="assign-list">
                      {orgs.data?.map((o) => {
                        const assigned = d.assigned_org_ids.includes(o.id)
                        const rowBusy = assignBusy === o.id || assignBusy === 'all'
                        return (
                          <li key={o.id}>
                            <label className={`assign-row ${assigned ? 'assign-row--on' : ''} ${rowBusy ? 'assign-row--busy' : ''}`}>
                              <input
                                type="checkbox"
                                checked={assigned}
                                disabled={!!assignBusy}
                                onChange={() => toggleAssign(o.id, assigned)}
                              />
                              <span className="assign-row__name">{o.name}</span>
                              <Badge tone={STATUS_TONE[o.ai_mode]}>{o.ai_mode}</Badge>
                              <span className="assign-row__state subtle">{assigned ? 'Visible in admin' : 'Hidden'}</span>
                            </label>
                          </li>
                        )
                      })}
                    </ul>
                  </>
                )}
              </Card>
            </>
          )}
        </div>
      </div>

      <Modal open={!!editing} wide title={editing?.id ? `Edit · ${editing.title}` : 'New platform challenge'} onClose={() => setEditing(null)}>
        {editing && (
          <ChallengeForm
            initial={editing}
            onCancel={() => setEditing(null)}
            onSaved={(saved) => {
              setEditing(null)
              setSelectedId(saved.id)
              detail.setData(saved)
              list.reload()
            }}
          />
        )}
      </Modal>
    </>
  )
}

function PlatformChallenges() {
  const [tab, setTab] = useState('created')
  const [focusId, setFocusId] = useState(null)
  return (
    <>
      <PageHeader
        eyebrow="Platform content"
        title="Challenge library"
        lead="Create challenges with AI or by hand, validate them, publish, then tick which organisations can see them in admin."
      />
      <Tabs
        active={tab}
        onChange={(key) => {
          setTab(key)
          if (key === 'created') setFocusId(null)
        }}
        tabs={[
          { key: 'created', label: 'Create challenges' },
          { key: 'published', label: 'Published challenges' },
        ]}
      />
      <div style={{ marginTop: 'var(--space-4)' }}>
        {tab === 'created' && (
          <AssessmentLibrary
            mode="created"
            onPublished={(id) => {
              setFocusId(id)
              setTab('published')
            }}
          />
        )}
        {tab === 'published' && <AssessmentLibrary mode="published" initialSelectedId={focusId} />}
      </div>
    </>
  )
}

export default PlatformChallenges
