import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { ChevronDown, ChevronUp, Pencil, Plus, Trash2 } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Field, Input, Loading, Modal, PageHeader, Select, Table, Textarea, formatDate, formatNumber, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import { languageLabel } from '@/utils/challengeLanguages'
import './Org.css'

const DIFFICULTY_FILTERS = [
  { key: 'ALL', label: 'All' },
  { key: 'EASY', label: 'Easy' },
  { key: 'MEDIUM', label: 'Medium' },
  { key: 'HARD', label: 'Hard' },
]
const DIFFICULTY_TONE = { EASY: 'success', MEDIUM: 'warning', HARD: 'danger' }

function toLocalInput(date) {
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function fromIsoToLocal(iso) {
  if (!iso) return ''
  return toLocalInput(new Date(iso))
}

function OrgAssessments() {
  const location = useLocation()
  const navigate = useNavigate()
  const list = useAsync(() => api.get('/org/assessments'))
  const lib = useAsync(() => api.get('/org/challenges'))
  const limits = useAsync(() => api.get('/org/limits'))
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const [pendingDelete, setPendingDelete] = useState(null)
  const [deleting, setDeleting] = useState(false)
  const [difficultyFilter, setDifficultyFilter] = useState('ALL')
  const [pickerValue, setPickerValue] = useState('')

  // Assessments use only My challenges (published). Hexaware “Generally available”
  // challenges must be cloned + edited + published first — otherwise the original duration shows up.
  const challenges = lib.data
    ? (lib.data.own || []).filter((c) => c.status === 'PUBLISHED')
    : []
  const draftCount = lib.data ? (lib.data.own || []).filter((c) => c.status !== 'PUBLISHED').length : 0
  const l = limits.data
  const editing = Boolean(form?.id)
  const challengesLocked = Boolean(form?.id && (form.in_progress || 0) > 0)

  const filteredChallenges = useMemo(() => {
    const list = difficultyFilter === 'ALL'
      ? challenges
      : challenges.filter((c) => c.difficulty === difficultyFilter)
    return [...list].sort((a, b) => a.title.localeCompare(b.title))
  }, [challenges, difficultyFilter])

  const availableToAdd = useMemo(() => {
    const selected = new Set(form?.selected || [])
    return filteredChallenges.filter((c) => !selected.has(c.id))
  }, [filteredChallenges, form?.selected])

  const challengeLookup = useMemo(() => {
    const map = new Map()
    for (const c of challenges) map.set(c.id, c)
    for (const row of form?.challengeMeta || []) {
      if (!map.has(row.challenge_id)) {
        map.set(row.challenge_id, {
          id: row.challenge_id,
          title: row.challenge_title,
          difficulty: row.difficulty,
          language: row.language,
          default_duration_min: row.duration_min,
        })
      }
    }
    return map
  }, [challenges, form?.challengeMeta])

  const totalDuration = useMemo(() => {
    if (!form?.selected?.length) return 0
    return form.selected.reduce((sum, id) => {
      const c = challengeLookup.get(id)
      const override = form.durations?.[id]
      return sum + Number(override || c?.default_duration_min || 90)
    }, 0)
  }, [form, challengeLookup])

  function blankForm() {
    const now = new Date()
    const end = new Date(now.getTime() + 7 * 24 * 3600 * 1000)
    return {
      id: null,
      selected: [],
      durations: {},
      challengeMeta: [],
      in_progress: 0,
      name: '',
      window_start: toLocalInput(now),
      window_end: toLocalInput(end),
      token_budget: Math.min(20000, l?.max_tokens_per_session ?? 20000),
      results_visibility: 'SCORE_ONLY',
      instructions: 'Read each problem carefully. Webcam and microphone must stay on. Complete challenges in order — you cannot go back after submitting.',
      require_webcam: true,
      require_mic: true,
    }
  }

  function start() {
    lib.reload()
    setForm(blankForm())
    setDifficultyFilter('ALL')
    setPickerValue('')
    setError(null)
    setOpen(true)
  }

  function startEdit(a) {
    if (!a) return
    lib.reload()
    const rows = a.challenges || []
    setForm({
      id: a.id,
      selected: rows.map((c) => c.challenge_id),
      durations: Object.fromEntries(rows.map((c) => [c.challenge_id, c.duration_min])),
      challengeMeta: rows,
      in_progress: a.in_progress || 0,
      name: a.name || '',
      window_start: fromIsoToLocal(a.window_start),
      window_end: fromIsoToLocal(a.window_end),
      token_budget: a.token_budget,
      results_visibility: a.results_visibility || 'SCORE_ONLY',
      instructions: a.instructions || '',
      require_webcam: a.require_webcam !== false,
      require_mic: a.require_mic !== false,
    })
    setDifficultyFilter('ALL')
    setPickerValue('')
    setError(null)
    setOpen(true)
  }

  useEffect(() => {
    const editId = location.state?.editId
    if (!editId || !list.data) return
    const row = list.data.find((r) => r.id === editId)
    if (row) startEdit(row)
    navigate('.', { replace: true, state: {} })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state?.editId, list.data])

  function addChallenge(id) {
    if (!id || !form || form.selected.includes(id) || challengesLocked) return
    const c = challenges.find((x) => x.id === id)
    if (!c) return
    setForm({
      ...form,
      selected: [...form.selected, id],
      durations: {
        ...form.durations,
        [id]: c.default_duration_min ?? 90,
      },
      token_budget: form.selected.length
        ? form.token_budget
        : Math.min(c.default_token_budget ?? 20000, l?.max_tokens_per_session ?? 20000),
    })
    setPickerValue('')
  }

  function removeChallenge(id) {
    if (!form || challengesLocked) return
    const durations = { ...form.durations }
    delete durations[id]
    setForm({ ...form, selected: form.selected.filter((x) => x !== id), durations })
  }

  function moveChallenge(id, dir) {
    if (!form || challengesLocked) return
    const idx = form.selected.indexOf(id)
    const next = idx + dir
    if (idx < 0 || next < 0 || next >= form.selected.length) return
    const selected = [...form.selected]
    ;[selected[idx], selected[next]] = [selected[next], selected[idx]]
    setForm({ ...form, selected })
  }

  async function submit(e) {
    e.preventDefault()
    if (!form.selected.length) return setError('Select at least one challenge.')
    setBusy(true)
    setError(null)
    const payload = {
      name: form.name,
      window_start: new Date(form.window_start).toISOString(),
      window_end: new Date(form.window_end).toISOString(),
      token_budget: Number(form.token_budget),
      results_visibility: form.results_visibility,
      instructions: form.instructions,
      require_webcam: form.require_webcam,
      require_mic: form.require_mic,
      challenges: form.selected.map((id) => ({
        challenge_id: id,
        duration_min: Number(form.durations[id] || 90),
      })),
    }
    try {
      if (form.id) {
        await api.put(`/org/assessments/${form.id}`, payload)
        setMsg({ tone: 'success', text: `Saved “${form.name}”.` })
      } else {
        await api.post('/org/assessments', payload)
        setMsg({ tone: 'success', text: `Created “${form.name}”.` })
      }
      setOpen(false)
      list.reload()
    } catch (err) {
      setError(err.detail)
    } finally {
      setBusy(false)
    }
  }

  const overBudget = form && l && Number(form.token_budget) > l.max_tokens_per_session
  const del = pendingDelete
  const hasLive = (del?.in_progress ?? 0) > 0

  return (
    <>
      <PageHeader
        eyebrow="Scheduling"
        title="Assessments"
        lead="Pick published challenges from My challenges (with the durations you set), set the window and token budget, then invite candidates. You can edit and save an assessment any time."
        actions={
          <Button onClick={start} disabled={!challenges.length}>
            <Plus strokeWidth={1.5} /> New assessment
          </Button>
        }
      />
      {msg && (
        <Alert tone={msg.tone} onClose={() => setMsg(null)}>
          {msg.text}
        </Alert>
      )}
      {!lib.loading && !challenges.length && (
        <Alert tone="info">
          {draftCount > 0
            ? `You have ${draftCount} draft challenge${draftCount === 1 ? '' : 's'} in My challenges. Validate and Publish them (after editing duration) before scheduling an assessment.`
            : 'No published challenges yet. Clone one from Generally available (or create new), edit duration if needed, then Validate and Publish under My challenges.'}
          {' '}
          <Link to="/org/challenges">Open challenge library</Link>
        </Alert>
      )}
      <Card>
        {list.loading && <Loading />}
        {list.data && (
          <Table
            rowKey={(r) => r.id}
            rows={list.data}
            empty="No assessments yet."
            columns={[
              { key: 'name', label: 'Name', render: (r) => <Link to={`/org/assessments/${r.id}`}><strong>{r.name}</strong></Link> },
              {
                key: 'challenge_title',
                label: 'Challenges',
                render: (r) => (r.challenges?.length ? `${r.challenges.length}: ${r.challenge_title}` : r.challenge_title),
              },
              { key: 'window', label: 'Window', render: (r) => `${formatDate(r.window_start)} → ${formatDate(r.window_end)}` },
              { key: 'duration_min', label: 'Total duration', render: (r) => `${r.duration_min} min` },
              { key: 'token_budget', label: 'Token budget', align: 'right', render: (r) => formatNumber(r.token_budget) },
              { key: 'results_visibility', label: 'Results to candidate' },
              { key: 'progress', label: 'Invited / In progress / Submitted', align: 'right', render: (r) => `${r.invited} / ${r.in_progress} / ${r.submitted}` },
              {
                key: 'actions',
                label: '',
                align: 'right',
                render: (r) => (
                  <span className="row" style={{ gap: 4, justifyContent: 'flex-end' }}>
                    <Button size="sm" variant="ghost" onClick={() => startEdit(r)}>
                      <Pencil strokeWidth={1.5} /> Edit
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setPendingDelete(r)}>
                      <Trash2 strokeWidth={1.5} /> Delete
                    </Button>
                  </span>
                ),
              },
            ]}
          />
        )}
      </Card>

      <Modal open={open} title={editing ? `Edit assessment · ${form?.name || ''}` : 'New assessment'} onClose={() => setOpen(false)} wide>
        {form && (
          <form onSubmit={submit} className="stack">
            {error && <Alert tone="danger">{error}</Alert>}
            {challengesLocked && (
              <Alert tone="warning">
                Candidates are still in progress. You can change name, window, instructions, durations and budget — challenge add/remove/reorder is locked until those sessions finish.
              </Alert>
            )}
            <Field label="Assessment name">
              <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required minLength={2} placeholder="e.g. Python Hiring Drive – Dec 2026" />
            </Field>
            <Field
              label="Challenges (in order)"
              hint="Only your published My challenges (cloned or created here). Hexaware library challenges do not appear until you clone and publish them. Reorder with the arrows."
            >
              <div className="stack" style={{ gap: 12 }}>
                <div className="challenge-picker__filters" role="group" aria-label="Difficulty filter">
                  {DIFFICULTY_FILTERS.map((f) => (
                    <button
                      key={f.key}
                      type="button"
                      className={`challenge-picker__chip${difficultyFilter === f.key ? ' challenge-picker__chip--active' : ''}`}
                      onClick={() => {
                        setDifficultyFilter(f.key)
                        setPickerValue('')
                      }}
                    >
                      {f.label}
                      <span className="challenge-picker__chip-count">
                        {f.key === 'ALL'
                          ? challenges.length
                          : challenges.filter((c) => c.difficulty === f.key).length}
                      </span>
                    </button>
                  ))}
                </div>
                <div className="row" style={{ gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                  <Select
                    aria-label="Add challenge"
                    value={pickerValue}
                    onChange={(e) => addChallenge(e.target.value)}
                    style={{ flex: 1, minWidth: 220 }}
                    disabled={challengesLocked || !availableToAdd.length}
                  >
                    <option value="">
                      {challengesLocked
                        ? 'Challenge list locked while candidates are in progress'
                        : availableToAdd.length
                          ? `Add a challenge${difficultyFilter !== 'ALL' ? ` (${difficultyFilter.toLowerCase()})` : ''}…`
                          : filteredChallenges.length
                            ? 'All matching challenges already added'
                            : 'No published challenges for this filter'}
                    </option>
                    {availableToAdd.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.title} · {c.difficulty} · {languageLabel(c.language, { short: true })} · {c.default_duration_min} min
                      </option>
                    ))}
                  </Select>
                </div>
                {form.selected.length === 0 ? (
                  <p className="subtle" style={{ margin: 0 }}>No challenges selected yet.</p>
                ) : (
                  <ol className="challenge-picker__list">
                    {form.selected.map((id, index) => {
                      const c = challengeLookup.get(id)
                      if (!c) return null
                      return (
                        <li key={id} className="challenge-picker__item">
                          <span className="challenge-picker__order">{index + 1}</span>
                          <div className="challenge-picker__meta">
                            <strong>{c.title}</strong>
                            <span className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
                              <Badge tone={DIFFICULTY_TONE[c.difficulty] || 'neutral'}>{c.difficulty}</Badge>
                              <span className="subtle">{languageLabel(c.language, { short: true })}</span>
                            </span>
                          </div>
                          <label className="challenge-picker__duration">
                            <span className="subtle">min</span>
                            <Input
                              type="number"
                              min={1}
                              value={form.durations[id] ?? c.default_duration_min}
                              onChange={(e) => setForm({
                                ...form,
                                durations: { ...form.durations, [id]: e.target.value },
                              })}
                            />
                          </label>
                          <div className="challenge-picker__move">
                            <Button type="button" size="sm" variant="ghost" disabled={challengesLocked || index === 0} onClick={() => moveChallenge(id, -1)} aria-label="Move up">
                              <ChevronUp strokeWidth={1.5} />
                            </Button>
                            <Button type="button" size="sm" variant="ghost" disabled={challengesLocked || index === form.selected.length - 1} onClick={() => moveChallenge(id, 1)} aria-label="Move down">
                              <ChevronDown strokeWidth={1.5} />
                            </Button>
                            <Button type="button" size="sm" variant="ghost" disabled={challengesLocked} onClick={() => removeChallenge(id)} aria-label="Remove">
                              <Trash2 strokeWidth={1.5} />
                            </Button>
                          </div>
                        </li>
                      )
                    })}
                  </ol>
                )}
              </div>
            </Field>
            {form.selected.length === 0 ? (
              <Alert tone="info">Select at least one challenge from the dropdown.</Alert>
            ) : (
              <Alert tone="info">
                {form.selected.length === 1
                  ? `1 challenge · ${totalDuration} min`
                  : `${form.selected.length} challenges · ${totalDuration} min total (sum of each)`}
              </Alert>
            )}
            <div className="form-grid">
              <Field label="Window opens">
                <Input type="datetime-local" value={form.window_start} onChange={(e) => setForm({ ...form, window_start: e.target.value })} required />
              </Field>
              <Field label="Window closes">
                <Input type="datetime-local" value={form.window_end} onChange={(e) => setForm({ ...form, window_end: e.target.value })} required />
              </Field>
              <Field label="Token budget per candidate" hint={l ? `Plan max ${formatNumber(l.max_tokens_per_session)}` : undefined} error={overBudget ? `Exceeds plan limit` : undefined}>
                <Input type="number" min={1} step={1} value={form.token_budget} onChange={(e) => setForm({ ...form, token_budget: e.target.value })} required />
              </Field>
              <Field label="Total duration (auto)" hint="Sum of each challenge’s minutes — no plan cap">
                <Input type="number" value={totalDuration} readOnly />
              </Field>
            </div>
            <Field label="Instructions (shown before the candidate starts)">
              <Textarea rows={4} value={form.instructions} onChange={(e) => setForm({ ...form, instructions: e.target.value })} />
            </Field>
            <div className="form-grid">
              <Field inline label="Require webcam">
                <input type="checkbox" checked={form.require_webcam} onChange={(e) => setForm({ ...form, require_webcam: e.target.checked })} />
              </Field>
              <Field inline label="Require microphone">
                <input type="checkbox" checked={form.require_mic} onChange={(e) => setForm({ ...form, require_mic: e.target.checked })} />
              </Field>
            </div>
            <Field label="What candidates see after submitting">
              <Select value={form.results_visibility} onChange={(e) => setForm({ ...form, results_visibility: e.target.value })}>
                <option value="NONE">Nothing (confirmation only)</option>
                <option value="SCORE_ONLY">Total score only</option>
                <option value="FULL">Full scorecard with explanations</option>
              </Select>
            </Field>
            <div className="form-actions">
              <Button variant="ghost" type="button" onClick={() => setOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={busy || !form.selected.length || overBudget}>
                {busy ? (editing ? 'Saving…' : 'Creating…') : (editing ? 'Save assessment' : 'Create assessment')}
              </Button>
            </div>
          </form>
        )}
      </Modal>

      <Modal open={!!pendingDelete} title="Delete assessment?" onClose={() => !deleting && setPendingDelete(null)}>
        {del && (
          <div className="stack">
            {hasLive ? (
              <Alert tone="danger">
                <strong>{del.in_progress} candidate(s) are still in progress.</strong> Deleting will end their live sessions.
              </Alert>
            ) : (
              <Alert tone="danger">
                This will permanently delete <strong>{del.name}</strong>. This cannot be undone.
              </Alert>
            )}
            <div className="form-actions">
              <Button variant="ghost" type="button" disabled={deleting} onClick={() => setPendingDelete(null)}>Cancel</Button>
              <Button
                type="button"
                disabled={deleting}
                onClick={async () => {
                  setDeleting(true)
                  setMsg(null)
                  try {
                    await api.delete(`/org/assessments/${del.id}?confirm_in_progress=true`)
                    setPendingDelete(null)
                    setMsg({ tone: 'success', text: `Deleted “${del.name}”.` })
                    list.reload()
                  } catch (err) {
                    setMsg({ tone: 'danger', text: err.detail })
                  } finally {
                    setDeleting(false)
                  }
                }}
              >
                {deleting ? 'Deleting…' : 'Delete assessment'}
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </>
  )
}

export default OrgAssessments
