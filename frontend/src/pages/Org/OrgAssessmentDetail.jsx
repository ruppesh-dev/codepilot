import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { Copy, Download, Mail, Pencil, Plus, Trash2, UserPlus } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Field, Input, Loading, Modal, PageHeader, STATUS_TONE, Select, Table, Tabs, formatDate, formatNumber, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import './Org.css'

const EMPTY_EXTRA = () => ({ name: '', email: '', mobile: '' })

function OrgAssessmentDetail() {
  const navigate = useNavigate()
  const { assessmentId } = useParams()
  const assessment = useAsync(() => api.get(`/org/assessments/${assessmentId}`), [assessmentId])
  const invitations = useAsync(() => api.get(`/org/assessments/${assessmentId}/invitations`), [assessmentId])
  const results = useAsync(() => api.get(`/org/assessments/${assessmentId}/results`), [assessmentId])
  const batches = useAsync(() => api.get('/org/batches'))
  const limits = useAsync(() => api.get('/org/limits'))
  const [tab, setTab] = useState('candidates')
  const [inviteOpen, setInviteOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [batchId, setBatchId] = useState('')
  const [extras, setExtras] = useState([EMPTY_EXTRA()])
  const [sendEmail, setSendEmail] = useState(true)
  const [error, setError] = useState(null)
  const [msg, setMsg] = useState(null)
  const [deleting, setDeleting] = useState(false)
  const [inviteActionId, setInviteActionId] = useState(null)

  const PENDING_INVITE = new Set(['INVITED', 'OPENED'])

  const MIN_TOKENS_TO_INVITE = 500
  const l = limits.data
  const remainingTokens = l && l.monthly_token_quota
    ? Math.max(0, (l.monthly_token_quota || 0) - (l.tokens_used_month || 0))
    : null
  const managedQuotaBlocked = l?.ai_mode === 'MANAGED' && remainingTokens != null && remainingTokens < MIN_TOKENS_TO_INVITE
  const byomNotConfigured = l?.ai_mode === 'BYOM' && l?.byom_configured === false
  const inviteBlocked = managedQuotaBlocked || byomNotConfigured
  const inviteBlockMsg = managedQuotaBlocked
    ? `Not enough AI credit to invite candidates (${formatNumber(remainingTokens)} tokens left; need at least ${formatNumber(MIN_TOKENS_TO_INVITE)}). Kindly contact the CodePilot admin to increase your organisation's credit.`
    : byomNotConfigured
      ? 'Configure your organisation’s AI model under AI settings before inviting candidates.'
      : null

  function openInvite() {
    if (inviteBlocked) {
      setMsg({ tone: 'danger', text: inviteBlockMsg })
      return
    }
    setBatchId('')
    setExtras([EMPTY_EXTRA()])
    setSendEmail(true)
    setError(null)
    setInviteOpen(true)
  }

  function updateExtra(i, patch) {
    setExtras((rows) => rows.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  }

  function addExtraRow() {
    setExtras((rows) => [...rows, EMPTY_EXTRA()])
  }

  function removeExtraRow(i) {
    setExtras((rows) => (rows.length <= 1 ? [EMPTY_EXTRA()] : rows.filter((_, j) => j !== i)))
  }

  async function invite(e) {
    e.preventDefault()
    setError(null)
    const candidates = extras
      .map((r) => ({
        name: r.name.trim(),
        email: r.email.trim(),
        mobile: r.mobile.trim() || null,
      }))
      .filter((r) => r.name || r.email || r.mobile)

    for (const c of candidates) {
      if (!c.name || !c.email) {
        return setError('Each additional candidate needs a name and email. Clear empty rows or fill them in.')
      }
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(c.email)) {
        return setError(`Invalid email: ${c.email}`)
      }
    }

    if (!batchId && !candidates.length) {
      return setError('Select a candidate batch and/or add at least one additional candidate.')
    }
    try {
      const created = await api.post(`/org/assessments/${assessmentId}/invitations`, {
        batch_id: batchId || null,
        candidates,
        send_email: sendEmail,
      })
      const emailed = created.filter((c) => c.email_sent).length
      const failed = created.filter((c) => c.email_sent === false).length
      setMsg({
        tone: 'success',
        text: `${created.length} invitation(s) created${sendEmail ? ` · emailed ${emailed}${failed ? `, ${failed} email failed` : ''}` : ''}. You can still copy links.`,
      })
      setInviteOpen(false)
      setExtras([EMPTY_EXTRA()])
      setBatchId('')
      invitations.reload()
      assessment.reload()
    } catch (err) {
      setError(err.detail)
    }
  }

  function copyInvite(r) {
    const url = r.invite_url || `${window.location.origin}${r.link_path}`
    navigator.clipboard?.writeText(`Assessment link: ${url}\nEmail: ${r.candidate_email}\nAccess code: ${r.access_code}`)
    setMsg({ tone: 'info', text: `Copied the invitation for ${r.candidate_name}: link, email and access code.` })
  }

  async function reinvite(r) {
    setInviteActionId(`mail-${r.id}`)
    setMsg(null)
    try {
      await api.post(`/org/assessments/${assessmentId}/invitations/${r.id}/resend`)
      setMsg({ tone: 'success', text: `Reinvited ${r.candidate_email}.` })
    } catch (err) {
      setMsg({ tone: 'danger', text: err.detail || 'Could not reinvite.' })
    } finally {
      setInviteActionId(null)
    }
  }

  async function cancelInvite(r) {
    if (!window.confirm(`Cancel invite for ${r.candidate_name} (${r.candidate_email})? They will no longer be able to use this link.`)) return
    setInviteActionId(`cancel-${r.id}`)
    setMsg(null)
    try {
      await api.delete(`/org/assessments/${assessmentId}/invitations/${r.id}`)
      setMsg({ tone: 'success', text: `Cancelled invite for ${r.candidate_name}.` })
      invitations.reload()
      assessment.reload()
    } catch (err) {
      setMsg({ tone: 'danger', text: err.detail || 'Could not cancel invite.' })
    } finally {
      setInviteActionId(null)
    }
  }

  async function exportXlsx() {
    await api.download(`/org/assessments/${assessmentId}/export.xlsx`, `${assessment.data?.name ?? 'assessment'}.xlsx`)
  }

  const a = assessment.data
  const hasLive = (a?.in_progress ?? 0) > 0

  async function confirmDelete() {
    setDeleting(true)
    setMsg(null)
    try {
      await api.delete(`/org/assessments/${assessmentId}?confirm_in_progress=true`)
      navigate('/org/assessments', { replace: true, state: { flash: `Deleted assessment "${a?.name}".` } })
    } catch (err) {
      setMsg({ tone: 'danger', text: err.detail })
      setDeleteOpen(false)
    } finally {
      setDeleting(false)
    }
  }

  return (
    <>
      <PageHeader
        eyebrow={<Link to="/org/assessments">← Assessments</Link>}
        title={a?.name ?? 'Assessment'}
        lead={a ? `${a.challenges?.length || 1} challenge(s): ${a.challenge_title} · ${a.duration_min} min total · ${formatNumber(a.token_budget)} tokens · ${formatDate(a.window_start)} → ${formatDate(a.window_end)}` : ''}
        actions={
          <>
            <Button
              variant="secondary"
              onClick={() => navigate('/org/assessments', { state: { editId: assessmentId } })}
            >
              <Pencil strokeWidth={1.5} /> Edit
            </Button>
            <Button variant="secondary" onClick={openInvite} disabled={inviteBlocked} title={inviteBlockMsg || undefined}>
              <UserPlus strokeWidth={1.5} /> Invite candidates
            </Button>
            <Button onClick={exportXlsx}>
              <Download strokeWidth={1.5} /> Export Excel
            </Button>
            <Button variant="ghost" onClick={() => setDeleteOpen(true)}>
              <Trash2 strokeWidth={1.5} /> Delete
            </Button>
          </>
        }
      />
      {msg && (
        <Alert tone={msg.tone} onClose={() => setMsg(null)}>
          {msg.text}
        </Alert>
      )}
      {inviteBlocked && (
        <Alert tone="warning">
          {inviteBlockMsg}
        </Alert>
      )}
      <Card>
        <Tabs
          active={tab}
          onChange={setTab}
          tabs={[
            { key: 'candidates', label: 'Candidates & links', count: invitations.data?.length },
            { key: 'results', label: 'Results', count: results.data?.length },
          ]}
        />
        {tab === 'candidates' && (
          <>
            {invitations.loading && <Loading />}
            {invitations.data && (
              <Table
                rowKey={(r) => r.id}
                rows={invitations.data}
                empty="No candidates invited yet."
                columns={[
                  { key: 'candidate_name', label: 'Candidate', render: (r) => (<><strong>{r.candidate_name}</strong><br /><span className="subtle">{r.candidate_email}</span></>) },
                  { key: 'status', label: 'Status', render: (r) => <Badge tone={STATUS_TONE[r.status]}>{r.status.replace('_', ' ')}</Badge> },
                  { key: 'expires_at', label: 'Link expires', render: (r) => formatDate(r.expires_at) },
                  { key: 'score_total', label: 'Score', align: 'right', render: (r) => (r.score_total == null ? '—' : r.score_total) },
                  { key: 'access_code', label: 'Access code', render: (r) => <code className="mono">{r.access_code}</code> },
                  {
                    key: 'link_path',
                    label: 'Invitation',
                    render: (r) => (
                      <span className="row" style={{ gap: 4, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                        <Button size="sm" variant="ghost" onClick={() => copyInvite(r)}>
                          <Copy strokeWidth={1.5} /> Copy
                        </Button>
                        {PENDING_INVITE.has(r.status) && (
                          <>
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={inviteActionId != null}
                              onClick={() => reinvite(r)}
                            >
                              <Mail strokeWidth={1.5} />
                              {inviteActionId === `mail-${r.id}` ? 'Reinviting…' : 'Reinvite'}
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={inviteActionId != null}
                              onClick={() => cancelInvite(r)}
                            >
                              <Trash2 strokeWidth={1.5} />
                              {inviteActionId === `cancel-${r.id}` ? 'Cancelling…' : 'Cancel invite'}
                            </Button>
                          </>
                        )}
                      </span>
                    ),
                  },
                  { key: 'session_id', label: '', align: 'right', render: (r) => (r.session_id ? <Link to={`/org/sessions/${r.session_id}`}>Review</Link> : null) },
                ]}
              />
            )}
          </>
        )}
        {tab === 'results' && (
          <>
            {results.loading && <Loading />}
            {results.data && (
              <Table
                rowKey={(r) => r.session_id}
                rows={[...results.data].sort((x, y) => (y.total ?? -1) - (x.total ?? -1))}
                empty="No sessions yet."
                columns={[
                  { key: 'candidate_name', label: 'Candidate', render: (r) => <Link to={`/org/sessions/${r.session_id}`}><strong>{r.candidate_name}</strong></Link> },
                  { key: 'status', label: 'Status', render: (r) => <Badge tone={STATUS_TONE[r.status]}>{r.status === 'IN_PROGRESS' ? `${r.phase} phase` : r.status}</Badge> },
                  { key: 'total', label: 'Total', align: 'right', render: (r) => (r.total == null ? '—' : <strong>{r.total}</strong>) },
                  { key: 'prompt_quality', label: 'PQ /40', align: 'right', render: (r) => r.prompt_quality ?? '—' },
                  { key: 'prompt_improvement', label: 'PI /10', align: 'right', render: (r) => r.prompt_improvement ?? '—' },
                  { key: 'test_cases', label: 'Tests /30', align: 'right', render: (r) => r.test_cases ?? '—' },
                  { key: 'debug_test_cases', label: 'Debug /20', align: 'right', render: (r) => r.debug_test_cases ?? '—' },
                  { key: 'tokens_used', label: 'Tokens', align: 'right', render: (r) => `${formatNumber(r.tokens_used)} / ${formatNumber(r.token_budget)}` },
                  { key: 'tokens_saved', label: 'Saved', align: 'right', render: (r) => formatNumber(r.tokens_saved) },
                  { key: 'prompts', label: 'Prompts', align: 'right' },
                  { key: 'integrity_flags', label: 'Flags', align: 'right', render: (r) => (r.integrity_flags ? <Badge tone="warning">{r.integrity_flags}</Badge> : '0') },
                  { key: 'review_decision', label: 'Decision', render: (r) => (r.review_decision ? <Badge tone={r.review_decision === 'ADVANCE' ? 'success' : r.review_decision === 'REJECT' ? 'danger' : 'warning'}>{r.review_decision.toLowerCase()}</Badge> : r.reviewed_by ? <Badge tone="neutral">score edited</Badge> : <span className="subtle">pending</span>) },
                ]}
              />
            )}
          </>
        )}
      </Card>

      <Modal open={inviteOpen} wide title="Invite candidates" onClose={() => setInviteOpen(false)}>
        <form onSubmit={invite} className="stack">
          {error && <Alert tone="danger">{error}</Alert>}
          <Field label="Candidate batch" hint="Onboard batches under Candidates (Excel: email IDs in column A, with email in A1). Optional if you only add people below.">
            <Select value={batchId} onChange={(e) => setBatchId(e.target.value)}>
              <option value="">— none —</option>
              {(batches.data || []).map((b) => (
                <option key={b.id} value={b.id}>{b.name} ({b.member_count})</option>
              ))}
            </Select>
          </Field>
          <Field
            label="Additional candidates (optional)"
            hint="Extra people beyond the batch. Combined with the batch; duplicate emails are skipped."
          >
            <div className="extra-candidates">
              <div className="extra-candidates__head" aria-hidden="true">
                <span>Name</span>
                <span>Email</span>
                <span>Mobile</span>
                <span />
              </div>
              {extras.map((row, i) => (
                <div key={i} className="extra-candidates__row">
                  <Input
                    aria-label={`Name ${i + 1}`}
                    placeholder="Full name"
                    value={row.name}
                    onChange={(e) => updateExtra(i, { name: e.target.value })}
                    autoComplete="off"
                  />
                  <Input
                    type="email"
                    aria-label={`Email ${i + 1}`}
                    placeholder="name@company.com"
                    value={row.email}
                    onChange={(e) => updateExtra(i, { email: e.target.value })}
                    autoComplete="off"
                  />
                  <Input
                    aria-label={`Mobile ${i + 1}`}
                    placeholder="Optional"
                    value={row.mobile}
                    onChange={(e) => updateExtra(i, { mobile: e.target.value })}
                    autoComplete="off"
                  />
                  <Button type="button" size="sm" variant="ghost" onClick={() => removeExtraRow(i)} aria-label={`Remove row ${i + 1}`}>
                    <Trash2 strokeWidth={1.5} />
                  </Button>
                </div>
              ))}
              <div>
                <Button type="button" size="sm" variant="secondary" onClick={addExtraRow}>
                  <Plus strokeWidth={1.5} /> Add another candidate
                </Button>
              </div>
            </div>
          </Field>
          <Field inline label="Send invite email (link + access code)">
            <input type="checkbox" checked={sendEmail} onChange={(e) => setSendEmail(e.target.checked)} />
          </Field>
          <div className="form-actions">
            <Button variant="ghost" type="button" onClick={() => setInviteOpen(false)}>
              Cancel
            </Button>
            <Button type="submit">Create invitations</Button>
          </div>
        </form>
      </Modal>

      <Modal open={deleteOpen} title="Delete assessment?" onClose={() => !deleting && setDeleteOpen(false)}>
        {a && (
          <div className="stack">
            {hasLive ? (
              <Alert tone="danger">
                <strong>{a.in_progress} candidate(s) are still in progress.</strong> Deleting will end their live sessions and
                permanently remove invites, prompts, code, scores and exports for this assessment.
              </Alert>
            ) : (
              <Alert tone="danger">
                This will permanently delete <strong>{a.name}</strong>
                {(a.invited || a.submitted) ? ` (invited ${a.invited}, submitted ${a.submitted}).` : '.'} This cannot be undone.
              </Alert>
            )}
            <div className="form-actions">
              <Button variant="ghost" type="button" disabled={deleting} onClick={() => setDeleteOpen(false)}>
                Cancel
              </Button>
              <Button type="button" disabled={deleting} onClick={confirmDelete}>
                <Trash2 strokeWidth={1.5} /> {deleting ? 'Deleting…' : hasLive ? 'Delete anyway' : 'Delete assessment'}
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </>
  )
}

export default OrgAssessmentDetail
