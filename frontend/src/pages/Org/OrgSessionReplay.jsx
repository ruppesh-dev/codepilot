import { useState } from 'react'
import { Link, useParams } from 'react-router'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Field, Input, Loading, Modal, PageHeader, Progress, STATUS_TONE, Select, StatTile, Textarea, formatDate, formatNumber, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import './Org.css'

const COMPONENTS = [
  { key: 'prompt_quality', label: 'Prompt Quality' },
  { key: 'prompt_improvement', label: 'Prompt Improvement' },
  { key: 'test_cases', label: 'Test Cases' },
  { key: 'debug_test_cases', label: 'Debug Test Cases' },
]

function TimelineEntry({ e }) {
  const [open, setOpen] = useState(false)
  const time = formatDate(e.at)
  if (e.type === 'prompt')
    return (
      <li className="tl tl--prompt">
        <span className="tl__time">{time}</span>
        <div className="tl__body">
          <div className="row">
            <Badge tone="accent">Prompt {e.seq}</Badge> <Badge tone={STATUS_TONE[e.phase]}>{e.phase}</Badge>
            <span className="subtle">↑{e.tokens_in} ↓{e.tokens_out} tokens{e.cached ? ` · ${e.cached} cached` : ''} · naive {e.naive} · {e.provider}</span>
            {e.hints?.map((h) => (
              <Badge key={h.id} tone="warning">{h.id}</Badge>
            ))}
          </div>
          <p className="tl__text">{e.text}</p>
          <button type="button" className="tl__toggle" onClick={() => setOpen(!open)}>
            {open ? 'Hide' : 'Show'} AI response
          </button>
          {open && <pre className="code-block">{e.response}</pre>}
        </div>
      </li>
    )
  if (e.type === 'code')
    return (
      <li className="tl tl--code">
        <span className="tl__time">{time}</span>
        <div className="tl__body">
          <div className="row">
            <Badge tone={e.source === 'BUG_INJECTED' ? 'danger' : e.source === 'AI' ? 'info' : 'neutral'}>Code v{e.seq} · {e.source.replace('_', ' ')}</Badge>
            <button type="button" className="tl__toggle" onClick={() => setOpen(!open)}>
              {open ? 'Hide' : 'Show'} code
            </button>
          </div>
          {open && <pre className="code-block">{e.code}</pre>}
        </div>
      </li>
    )
  if (e.type === 'run')
    return (
      <li className="tl tl--run">
        <span className="tl__time">{time}</span>
        <div className="tl__body row">
          <Badge tone="info">Test run · {e.scope}</Badge>
          <span>public {e.public}</span>
          {e.scope !== 'PUBLIC' && <span>debug {e.debug}</span>}
          {e.scope === 'FINAL' && <span>hidden {e.hidden}</span>}
        </div>
      </li>
    )
  if (e.type === 'bug')
    return (
      <li className="tl tl--bug">
        <span className="tl__time">{time}</span>
        <div className="tl__body">
          <Badge tone="danger">🐞 Bug injected</Badge> <span>{e.title}</span>
        </div>
      </li>
    )
  return (
    <li className="tl">
      <span className="tl__time">{time}</span>
      <div className="tl__body">
        <Badge tone="success">Submitted</Badge>
      </div>
    </li>
  )
}

function OrgSessionReplay() {
  const { sessionId } = useParams()
  const replay = useAsync(() => api.get(`/org/sessions/${sessionId}/replay`), [sessionId])
  const [override, setOverride] = useState(null)
  const [error, setError] = useState(null)
  const [review, setReview] = useState(null) // draft { decision, notes } while editing
  const [savingReview, setSavingReview] = useState(false)
  const r = replay.data

  async function saveOverride(e) {
    e.preventDefault()
    setError(null)
    try {
      await api.patch(`/org/sessions/${sessionId}/score`, { ...override, new_score: Number(override.new_score) })
      setOverride(null)
      replay.reload()
    } catch (err) {
      setError(err.detail)
    }
  }

  async function saveReview(e) {
    e.preventDefault()
    setError(null)
    setSavingReview(true)
    try {
      await api.put(`/org/sessions/${sessionId}/review`, review)
      setReview(null)
      replay.reload()
    } catch (err) {
      setError(err.detail)
    } finally {
      setSavingReview(false)
    }
  }

  if (replay.loading) return <Loading />
  if (replay.error) return <Alert tone="danger">{replay.error.detail}</Alert>
  const s = r.session
  const score = r.score
  const rubric = score?.explanation?.meta?.rubric ?? { prompt_quality: 40, prompt_improvement: 10, test_cases: 30, debug_test_cases: 20 }

  return (
    <>
      <PageHeader
        eyebrow={<Link to="/org/assessments">← Back</Link>}
        title={r.candidate.name}
        lead={`${r.candidate.email} · ${r.challenge.title} · started ${formatDate(s.started_at)} · ${s.submitted_at ? `submitted ${formatDate(s.submitted_at)}` : 'in progress'}`}
        actions={score && <Button variant="secondary" onClick={() => setOverride({ component: 'prompt_quality', new_score: score.prompt_quality, comment: '' })}>Override a score</Button>}
      />
      <div className="stat-grid" style={{ marginBottom: 'var(--space-4)' }}>
        <StatTile label="Total score" value={score ? `${score.total} / 100` : 'not scored'} tone="success" />
        <StatTile label="Tokens used" value={`${formatNumber(s.tokens_used)} / ${formatNumber(s.token_budget)}`} hint={`${Math.round((100 * s.tokens_used) / s.token_budget)}% of budget`} />
        <StatTile label="Tokens saved" value={formatNumber(s.tokens_saved)} hint="context reduction vs. naive history" />
        <StatTile label="AI cost" value={`$${s.cost_usd}`} />
        <StatTile label="Integrity flags" value={r.integrity.length} tone={r.integrity.length ? 'warning' : undefined} />
      </div>
      {score && (
        <Card
          title="Evaluator review"
          style={{ marginBottom: "var(--space-4)" }}
          actions={!review && <Button variant="secondary" onClick={() => setReview({ decision: score.review_decision ?? 'ADVANCE', notes: score.review_notes ?? '' })}>{score.review_decision ? 'Edit review' : 'Add review'}</Button>}
        >
          {error && <Alert tone="danger" onClose={() => setError(null)}>{error}</Alert>}
          {!review && !score.review_decision && <p className="subtle">Not reviewed yet. Record a decision and notes once you have looked at the scorecard, prompts and integrity log.</p>}
          {!review && score.review_decision && (
            <>
              <p>
                <Badge tone={score.review_decision === 'ADVANCE' ? 'success' : score.review_decision === 'REJECT' ? 'danger' : 'warning'}>{score.review_decision.toLowerCase()}</Badge>{' '}
                <span className="subtle">by {score.reviewed_by} · {formatDate(score.reviewed_at)}</span>
              </p>
              {score.review_notes && <p style={{ whiteSpace: 'pre-wrap' }}>{score.review_notes}</p>}
            </>
          )}
          {review && (
            <form onSubmit={saveReview} className="stack">
              <Field label="Decision">
                <Select value={review.decision} onChange={(e) => setReview({ ...review, decision: e.target.value })}>
                  <option value="ADVANCE">Advance to next stage</option>
                  <option value="HOLD">Hold for discussion</option>
                  <option value="REJECT">Do not proceed</option>
                </Select>
              </Field>
              <Field label="Notes">
                <Textarea rows={4} value={review.notes} onChange={(e) => setReview({ ...review, notes: e.target.value })} placeholder="What stood out in the prompts, debugging approach or integrity log?" />
              </Field>
              <div className="row">
                <Button type="submit" disabled={savingReview}>{savingReview ? 'Saving…' : 'Save review'}</Button>
                <Button variant="ghost" type="button" onClick={() => setReview(null)}>Cancel</Button>
              </div>
            </form>
          )}
        </Card>
      )}
      <div className="grid-2">
        <Card title="Scorecard with evidence">
          {!score && <p className="subtle">The candidate has not submitted yet.</p>}
          {score &&
            COMPONENTS.map((c) => {
              const ex = score.explanation[c.key]
              const ov = score.overrides?.[c.key]
              return (
                <div key={c.key} className="score-block">
                  <div className="row" style={{ justifyContent: 'space-between' }}>
                    <strong>{c.label}</strong>
                    <span>
                      <strong>{score[c.key]}</strong> / {rubric[c.key]} {ov && <Badge tone="warning">overridden from {ov.from}</Badge>}
                    </span>
                  </div>
                  <ul className="evidence">
                    {ex?.items?.map((it, i) => (
                      <li key={i}>
                        <span className="evidence__pts">{it.earned}/{it.max}</span>
                        <span>
                          <strong>{it.criterion}</strong> — {it.evidence}
                        </span>
                      </li>
                    ))}
                    {ov && (
                      <li>
                        <span className="evidence__pts">✎</span>
                        <span>
                          Evaluator ({ov.by}): {ov.comment}
                        </span>
                      </li>
                    )}
                  </ul>
                </div>
              )
            })}
        </Card>
        <div className="stack">
          <Card title="Token usage">
            <p style={{ margin: '0 0 8px', fontSize: '1.25rem' }}>
              <strong>{formatNumber(s.tokens_used)}</strong>
              <span className="subtle"> of {formatNumber(s.token_budget)} allocated</span>
            </p>
            <Progress
              value={s.token_budget ? Math.min(100, Math.round((100 * s.tokens_used) / s.token_budget)) : 0}
              tone={s.tokens_used >= s.token_budget ? 'danger' : 'accent'}
            />
            <p className="subtle" style={{ marginTop: 8 }}>
              {s.token_budget
                ? `${Math.round((100 * s.tokens_used) / s.token_budget)}% of the candidate’s session budget used`
                : 'No token budget set for this session'}
            </p>
          </Card>
          <Card title="Integrity timeline">
            {r.integrity.length === 0 && <p className="subtle">No events recorded.</p>}
            <ul className="plain">
              {r.integrity.map((e, i) => (
                <li key={i} className="row">
                  <Badge tone="warning">{e.type}</Badge> <span className="subtle">{formatDate(e.at)}</span> <span className="mono">{JSON.stringify(e.meta)}</span>
                </li>
              ))}
            </ul>
            <p className="subtle">Flags are for the evaluator's judgement; they never change the score automatically.</p>
          </Card>
          <Card title="Final code">
            <pre className="code-block">{s.final_code}</pre>
          </Card>
        </div>
      </div>
      <Card title="Session replay" className="mt">
        <ol className="timeline">
          {r.timeline.map((e, i) => (
            <TimelineEntry key={i} e={e} />
          ))}
        </ol>
      </Card>

      <Modal open={!!override} title="Override a component score" onClose={() => setOverride(null)}>
        {override && (
          <form onSubmit={saveOverride} className="stack">
            {error && <Alert tone="danger">{error}</Alert>}
            <Field label="Component">
              <Select value={override.component} onChange={(e) => setOverride({ ...override, component: e.target.value, new_score: score[e.target.value] })}>
                {COMPONENTS.map((c) => (
                  <option key={c.key} value={c.key}>
                    {c.label} (max {rubric[c.key]})
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="New score">
              <Input type="number" min={0} max={rubric[override.component]} step={0.5} value={override.new_score} onChange={(e) => setOverride({ ...override, new_score: e.target.value })} required />
            </Field>
            <Field label="Reason (logged in the audit trail)">
              <Textarea rows={3} value={override.comment} onChange={(e) => setOverride({ ...override, comment: e.target.value })} required minLength={3} />
            </Field>
            <div className="form-actions">
              <Button variant="ghost" type="button" onClick={() => setOverride(null)}>
                Cancel
              </Button>
              <Button type="submit">Save override</Button>
            </div>
          </form>
        )}
      </Modal>
    </>
  )
}

export default OrgSessionReplay
