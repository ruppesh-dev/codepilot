import { useEffect, useState } from 'react'
import { CheckCircle2, Copy, Eye, Loader2, Pencil, Plus, Sparkles, Trash2, Upload } from 'lucide-react'
import Button from '@/components/Button/Button'
import {
  Alert, Badge, Card, Field, Input, Loading, Modal, PageHeader, STATUS_TONE, Select, Table, Tabs, Textarea, Toast, formatDate, useAsync,
} from '@/components/ui/ui'
import { api } from '@/services/api'
import { CHALLENGE_LANGUAGES, languageLabel, starterStub } from '@/utils/challengeLanguages'
import { renderMarkdown } from '@/utils/markdown'
import './Org.css'
import '@/components/ChallengeLibrary/ChallengeLibrary.css'

const BLANK = {
  title: '',
  statement: '## Title\n\nDescribe the task, examples and constraints.',
  difficulty: 'MEDIUM',
  language: 'any',
  entrypoint: 'solve',
  starter_code: starterStub('any', 'solve'),
  reference_solution: '',
  default_duration_min: 90,
  default_token_budget: 20000,
  test_cases: [{ kind: 'PUBLIC', name: 'example_1', args: [], expected: null, weight: 1 }],
  bug: { title: '', description: '', buggy_code: '', hint: '' },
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
        <Button
          size="sm"
          variant="secondary"
          type="button"
          onClick={() => onChange([...tests, { kind: 'PUBLIC', name: `test_${tests.length + 1}`, args: [], expected: null, weight: 1 }])}
        >
          <Plus strokeWidth={1.5} /> Add test
        </Button>
      </div>
    </div>
  )
}

function ChallengeForm({ initial, onSaved, onCancel, assistPath = '/org/challenges/assist' }) {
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
      const res = await api.post(assistPath, {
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
      const saved = form.id ? await api.put(`/org/challenges/${form.id}`, payload) : await api.post('/org/challenges', payload)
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

const VALIDATE_STEPS = [
  'Preparing the challenge for validation…',
  'Running the reference solution on public tests…',
  'Running the reference solution on hidden tests…',
  'Checking the buggy version still passes public tests…',
  'Confirming the bug fails the debug tests…',
  'Building the validation report…',
]

function ValidationBusy({ active }) {
  const [step, setStep] = useState(0)
  useEffect(() => {
    if (!active) {
      setStep(0)
      return undefined
    }
    setStep(0)
    const id = setInterval(() => {
      setStep((s) => (s < VALIDATE_STEPS.length - 1 ? s + 1 : s))
    }, 1400)
    return () => clearInterval(id)
  }, [active])

  if (!active) return null
  return (
    <div className="validate-busy" role="status" aria-live="polite">
      <div className="validate-busy__head">
        <Loader2 className="validate-busy__spinner" strokeWidth={1.75} size={22} />
        <div>
          <strong>Validating challenge</strong>
          <p className="validate-busy__current">{VALIDATE_STEPS[step]}</p>
        </div>
      </div>
      <ol className="validate-busy__steps">
        {VALIDATE_STEPS.map((label, i) => (
          <li
            key={label}
            className={
              i < step ? 'validate-busy__step--done' : i === step ? 'validate-busy__step--active' : ''
            }
          >
            {label}
          </li>
        ))}
      </ol>
      <p className="subtle" style={{ margin: 0 }}>
        Please wait — this runs your reference and buggy code against every test on the server.
      </p>
    </div>
  )
}

function ValidationReport({ report, onFix, fixing, challengeId, onChallengeUpdated }) {
  const [chat, setChat] = useState([])
  const [draft, setDraft] = useState('Fix the buggy code so it fails at least one DEBUG test but still passes PUBLIC.')
  const [chatBusy, setChatBusy] = useState(false)
  const [chatNote, setChatNote] = useState(null)

  if (!report) return <p className="subtle">Not validated yet. Click Validate to run the reference solution and bug checks.</p>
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
      const res = await api.post(`/org/challenges/${challengeId}/fix-chat`, {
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
          <p className="subtle">Describe what to change (e.g. “make the bug fail the first DEBUG test”). AI can apply a patch and re-validate.</p>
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

function toEditForm(d) {
  return {
    id: d.id,
    title: d.title,
    statement: d.statement,
    difficulty: d.difficulty,
    language: d.language,
    entrypoint: d.entrypoint,
    starter_code: d.starter_code,
    reference_solution: d.reference_solution ?? '',
    default_duration_min: d.default_duration_min,
    default_token_budget: d.default_token_budget,
    test_cases: (d.test_cases || []).map((t) => ({
      kind: t.kind, name: t.name, args: t.args, expected: t.expected, weight: t.weight ?? 1,
    })),
    bug: d.bug ?? { ...BLANK.bug },
  }
}

function ChallengePreviewBody({ p, canAuthor, busy, onClone, onEdit, onValidate, onPublish, onDelete, onFix, onChallengeUpdated }) {
  if (!p) return null
  const validating = busy === 'validate'
  const fixing = busy === 'fix'
  const alreadyPublished = p.status === 'PUBLISHED'
  const canPublish = !alreadyPublished && Boolean(p.validated || p.validation_report?.ok)
  return (
    <div className={`challenge-preview${validating ? ' challenge-preview--busy' : ''}`}>
      <header className="challenge-preview__head">
        <div className="challenge-preview__meta">
          <Badge tone={STATUS_TONE[p.status]}>{p.status}</Badge>
          <Badge tone="neutral">{p.difficulty}</Badge>
          <Badge tone="neutral">{languageLabel(p.language, { short: true })}</Badge>
          <span className="subtle">v{p.version}</span>
          {p.editable && (p.validated || p.validation_report?.ok) && <Badge tone="success">Validated</Badge>}
          {!p.editable && <Badge tone="info">Hexaware</Badge>}
        </div>
        <div className="challenge-preview__actions">
          {!p.editable && canAuthor && (
            <Button size="sm" variant="secondary" onClick={onClone} disabled={busy != null}>
              <Copy strokeWidth={1.5} /> Clone &amp; edit
            </Button>
          )}
          {p.editable && canAuthor && (
            <>
              <Button size="sm" variant="ghost" onClick={onEdit} disabled={busy != null}>
                <Pencil strokeWidth={1.5} /> Edit
              </Button>
              <Button size="sm" variant="secondary" onClick={onValidate} disabled={busy != null}>
                {validating ? <Loader2 className="validate-busy__spinner" strokeWidth={1.75} size={16} /> : <CheckCircle2 strokeWidth={1.5} />}
                {validating ? 'Validating…' : 'Validate'}
              </Button>
              <Button
                size="sm"
                onClick={onPublish}
                disabled={busy != null || !canPublish}
                title={
                  alreadyPublished
                    ? 'Already published — ready to use in assessments'
                    : canPublish
                      ? 'Publish this challenge'
                      : 'Validate successfully before publishing'
                }
              >
                <Upload strokeWidth={1.5} />
                {busy === 'publish' ? 'Publishing…' : alreadyPublished ? 'Published' : 'Publish'}
              </Button>
              <Button size="sm" variant="ghost" disabled={busy != null} onClick={onDelete}>
                <Trash2 strokeWidth={1.5} /> Delete
              </Button>
            </>
          )}
        </div>
      </header>

      <dl className="lib-facts challenge-preview__facts">
        <dt>Entry point</dt>
        <dd className="mono">{p.entrypoint}</dd>
        <dt>Defaults</dt>
        <dd>{p.default_duration_min} min · {p.default_token_budget?.toLocaleString?.() ?? p.default_token_budget} tokens</dd>
        <dt>Tests</dt>
        <dd>
          {p.public_tests ?? p.test_cases?.filter((t) => t.kind === 'PUBLIC').length ?? 0} public ·{' '}
          {p.hidden_tests ?? p.test_cases?.filter((t) => t.kind === 'HIDDEN').length ?? 0} hidden ·{' '}
          {p.debug_tests ?? p.test_cases?.filter((t) => t.kind === 'DEBUG').length ?? 0} debug
        </dd>
      </dl>

      <section className="challenge-preview__section">
        <h4>Problem</h4>
        <div className="challenge-preview__statement markdown" dangerouslySetInnerHTML={{ __html: renderMarkdown(p.statement) }} />
      </section>

      <section className="challenge-preview__section">
        <h4>Starter code</h4>
        <pre className="code-block">{p.starter_code || '// no starter'}</pre>
      </section>

      <section className="challenge-preview__section">
        <h4>
          Tests{' '}
          {!p.editable && <span className="subtle">(hidden details masked)</span>}
        </h4>
        <div className="lib-tests-scroll">
          <Table
            rowKey={(r) => r.id || r.name}
            rows={p.test_cases || []}
            columns={[
              {
                key: 'kind',
                label: 'Kind',
                render: (r) => (
                  <Badge tone={r.kind === 'PUBLIC' ? 'info' : r.kind === 'DEBUG' ? 'warning' : 'neutral'}>{r.kind}</Badge>
                ),
              },
              { key: 'name', label: 'Name', render: (r) => <span className="mono">{r.name}</span> },
              {
                key: 'args',
                label: 'Args',
                render: (r) => (
                  <span className="mono lib-cell-text">
                    {!p.editable && r.kind === 'HIDDEN' ? '••••' : JSON.stringify(r.args)}
                  </span>
                ),
              },
              {
                key: 'expected',
                label: 'Expected',
                render: (r) => (
                  <span className="mono lib-cell-text">
                    {!p.editable && r.kind === 'HIDDEN' ? '••••' : JSON.stringify(r.expected)}
                  </span>
                ),
              },
            ]}
          />
        </div>
      </section>

      {p.bug && (
        <Alert tone="warning">
          <strong>Injected bug:</strong> {p.bug.title}
          {p.bug.description ? ` — ${p.bug.description}` : ''}
        </Alert>
      )}

      {p.editable && (
        <section className="challenge-preview__section" id="challenge-validation">
          <h4>Validation</h4>
          <ValidationBusy active={validating} />
          {!validating && (
            <ValidationReport
              report={p.validation_report}
              onFix={canAuthor ? onFix : undefined}
              fixing={fixing}
              challengeId={canAuthor ? p.id : undefined}
              onChallengeUpdated={onChallengeUpdated}
            />
          )}
        </section>
      )}
    </div>
  )
}

/** Generally available (Hexaware) + My challenges. Preview, clone, edit, create, use in assessments. */
function OrgChallenges() {
  const lib = useAsync(() => api.get('/org/challenges'))
  const limits = useAsync(() => api.get('/org/limits'))
  const [tab, setTab] = useState('assigned')
  const [previewId, setPreviewId] = useState(null)
  const preview = useAsync(() => (previewId ? api.get(`/org/challenges/${previewId}`) : Promise.resolve(null)), [previewId])
  const [editing, setEditing] = useState(null)
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(null)

  const canAuthor = limits.data?.allow_org_challenges !== false
  const rows = tab === 'assigned' ? (lib.data?.assigned ?? []) : (lib.data?.own ?? [])
  const p = preview.data

  async function clone(id) {
    try {
      const c = await api.post(`/org/challenges/${id}/clone`)
      setMsg({ tone: 'success', text: `Cloned “${c.title}” into My challenges. Edit, validate, publish, then use it in an assessment.` })
      lib.reload()
      setTab('own')
      setPreviewId(c.id)
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail })
    }
  }

  async function act(action) {
    if (!previewId || !p?.editable || busy != null) return
    setBusy(action)
    setMsg(
      action === 'validate'
        ? { tone: 'info', text: 'Validation started — running reference and bug checks on the server. This can take a moment.' }
        : null,
    )
    if (action === 'validate') {
      requestAnimationFrame(() => {
        document.getElementById('challenge-validation')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
      })
    }
    try {
      const d = await api.post(`/org/challenges/${previewId}/${action}`)
      const validated = Boolean(d.validated || d.validation_report?.ok)
      // Force a fresh object so the open modal re-renders Publish enabled immediately.
      preview.setData({
        ...d,
        validated,
        validation_report: d.validation_report
          ? { ...d.validation_report, ok: Boolean(d.validation_report.ok) }
          : d.validation_report,
      })
      lib.reload()
      if (action === 'validate') {
        setMsg({
          tone: validated ? 'success' : 'danger',
          text: validated
            ? (d.status === 'PUBLISHED'
              ? 'Validation passed. This challenge is already published and ready for assessments.'
              : 'Validation passed. You can publish this challenge.')
            : 'Validation failed — see the report, then use Fix with AI or edit manually.',
        })
      } else if (action === 'publish') {
        setMsg({ tone: 'success', text: 'Published. You can schedule this challenge in assessments.' })
      } else {
        setMsg({ tone: 'success', text: 'Done.' })
      }
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail || 'Something went wrong.' })
    } finally {
      setBusy(null)
    }
  }

  async function fixWithAi() {
    if (!previewId || !p?.editable || busy != null) return
    setBusy('fix')
    setMsg({ tone: 'info', text: 'AI is repairing the challenge from the validation failures…' })
    try {
      const res = await api.post(`/org/challenges/${previewId}/fix`)
      const d = res.challenge
      const validated = Boolean(res.validation_ok || d?.validated || d?.validation_report?.ok)
      preview.setData({
        ...d,
        validated,
        validation_report: d.validation_report
          ? { ...d.validation_report, ok: Boolean(d.validation_report.ok) }
          : d.validation_report,
      })
      lib.reload()
      setMsg({
        tone: validated ? 'success' : 'warning',
        text: `${res.fix_summary || 'AI applied fixes.'} ${res.note || ''}`.trim(),
      })
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail || 'AI fix failed. Edit manually or try again.' })
    } finally {
      setBusy(null)
    }
  }

  async function removeChallenge(id, title) {
    if (!canAuthor) return
    if (!window.confirm(`Delete "${title}"? Challenges used by assessments cannot be deleted.`)) return
    setBusy('delete')
    setMsg(null)
    try {
      await api.delete(`/org/challenges/${id}`)
      if (previewId === id) setPreviewId(null)
      lib.reload()
      setTab('own')
      setMsg({ tone: 'success', text: `Deleted "${title}".` })
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail })
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="Content"
        title="Challenge library"
        lead="Generally available challenges are published by Hexaware. Preview them, clone into My challenges to edit, or create a new one — then use published challenges in assessments."
        actions={
          canAuthor ? (
            <Button
              onClick={() => {
                setEditing({ ...BLANK })
                setTab('own')
              }}
            >
              <Plus strokeWidth={1.5} /> New challenge
            </Button>
          ) : null
        }
      />
      <Toast
        open={!!msg}
        tone={msg?.tone || 'info'}
        onClose={() => setMsg(null)}
        duration={busy === 'validate' ? 0 : 4500}
      >
        {msg?.text}
      </Toast>
      {!canAuthor && (
        <Alert tone="warning">Your plan does not include private challenges. Contact Hexaware to enable authoring and cloning.</Alert>
      )}
      <Card>
        <Tabs
          active={tab}
          onChange={setTab}
          tabs={[
            { key: 'assigned', label: 'Generally available', count: lib.data?.assigned?.length },
            { key: 'own', label: 'My challenges', count: lib.data?.own?.length },
          ]}
        />
        {lib.loading && <Loading />}
        {lib.data && (
          <Table
            rowKey={(r) => r.id}
            rows={rows}
            empty={
              tab === 'assigned'
                ? 'Hexaware has not published any challenges for your organisation yet.'
                : 'No challenges yet. Clone one from Generally available or create a new challenge.'
            }
            onRowClick={(r) => setPreviewId(r.id)}
            columns={[
              { key: 'title', label: 'Challenge', render: (r) => <strong>{r.title}</strong> },
              { key: 'difficulty', label: 'Difficulty', render: (r) => <Badge tone="neutral">{r.difficulty}</Badge> },
              { key: 'language', label: 'Language', render: (r) => languageLabel(r.language, { short: true }) },
              {
                key: 'tests',
                label: 'Tests',
                render: (r) => `${r.public_tests} public · ${r.hidden_tests} hidden · ${r.debug_tests} debug`,
              },
              {
                key: 'default_duration_min',
                label: 'Defaults',
                render: (r) => `${r.default_duration_min} min · ${r.default_token_budget.toLocaleString()} tokens`,
              },
              { key: 'status', label: 'Status', render: (r) => <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge> },
              {
                key: 'actions',
                label: '',
                align: 'right',
                render: (r) => (
                  <span className="row" style={{ justifyContent: 'flex-end' }} onClick={(e) => e.stopPropagation()}>
                    <Button size="sm" variant="ghost" onClick={() => setPreviewId(r.id)}>
                      <Eye strokeWidth={1.5} /> Preview
                    </Button>
                    {!r.editable && canAuthor && (
                      <Button size="sm" variant="secondary" onClick={() => clone(r.id)}>
                        <Copy strokeWidth={1.5} /> Clone
                      </Button>
                    )}
                    {r.editable && canAuthor && (
                      <>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={async () => {
                            try {
                              setEditing(toEditForm(await api.get(`/org/challenges/${r.id}`)))
                            } catch (e) {
                              setMsg({ tone: 'danger', text: e.detail })
                            }
                          }}
                        >
                          <Pencil strokeWidth={1.5} /> Edit
                        </Button>
                        <Button size="sm" variant="ghost" disabled={busy === 'delete'} onClick={() => removeChallenge(r.id, r.title)}>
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
      </Card>

      <Modal open={!!previewId} wide title={p?.title || 'Challenge preview'} onClose={() => setPreviewId(null)}>
        {preview.loading && <Loading />}
        {p && (
          <ChallengePreviewBody
            p={p}
            canAuthor={canAuthor}
            busy={busy}
            onClone={() => clone(p.id)}
            onEdit={() => {
              setEditing(toEditForm(p))
              setPreviewId(null)
            }}
            onValidate={() => act('validate')}
            onPublish={() => act('publish')}
            onDelete={() => removeChallenge(p.id, p.title)}
            onFix={fixWithAi}
            onChallengeUpdated={(d) => {
              const validated = Boolean(d.validated || d.validation_report?.ok)
              preview.setData({
                ...d,
                validated,
                validation_report: d.validation_report
                  ? { ...d.validation_report, ok: Boolean(d.validation_report.ok) }
                  : d.validation_report,
              })
              lib.reload()
              if (validated) {
                setMsg({ tone: 'success', text: 'Validation passed after AI chat fix. You can publish.' })
              }
            }}
          />
        )}
      </Modal>

      <Modal open={!!editing} wide title={editing?.id ? `Edit · ${editing.title}` : 'New challenge'} onClose={() => setEditing(null)}>
        {editing && (
          <ChallengeForm
            initial={editing}
            onCancel={() => setEditing(null)}
            onSaved={(saved) => {
              setEditing(null)
              setMsg({
                tone: 'success',
                text: saved.status === 'DRAFT'
                  ? `"${saved.title}" saved as draft. Validate and publish before scheduling.`
                  : `"${saved.title}" saved.`,
              })
              lib.reload()
              setTab('own')
              setPreviewId(saved.id)
            }}
          />
        )}
      </Modal>
    </>
  )
}

export default OrgChallenges
