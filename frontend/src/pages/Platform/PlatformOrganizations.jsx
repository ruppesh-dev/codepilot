import { useState } from 'react'
import { Plus, Trash2, UserPlus } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Field, Input, Loading, Modal, PageHeader, STATUS_TONE, Select, Table, Toast, formatNumber, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import './Platform.css'

/** Shown when AI mode is Managed: the Hexaware Foundry model (from env) that an org's candidates will use. */
function ManagedAiInfo({ conn }) {
  if (!conn) return null
  if (!conn.configured) {
    return (
      <Alert tone="warning">
        No Hexaware Azure AI Foundry model is configured on the platform yet, so a mock model is used. Set the Azure
        environment variables to expose a real model to this organization.
      </Alert>
    )
  }
  return (
    <Alert tone="info">
      Candidates in this organization use the Hexaware-managed Foundry model{' '}
      <strong>{conn.deployment}</strong> ({conn.provider}, {conn.api_mode}) at <span className="mono">{conn.endpoint_masked}</span>.
    </Alert>
  )
}

function PlatformOrganizations() {
  const orgs = useAsync(() => api.get('/platform/orgs'))
  const challenges = useAsync(() => api.get('/platform/challenges'))
  const aiConn = useAsync(() => api.get('/platform/ai-connection'))
  const [modal, setModal] = useState(null) // {type:'create'|'quota'|'admin'|'admins', org}
  const [form, setForm] = useState({})
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null) // string | { text, invite_url, invite_code }
  const admins = useAsync(() => (modal?.type === 'admins' ? api.get(`/platform/orgs/${modal.org.id}/admins`) : Promise.resolve(null)), [modal?.type, modal?.org?.id])

  function open(type, org) {
    setError(null)
    if (type === 'create') setForm({ name: '', ai_mode: 'MANAGED', monthly_token_quota: 5_000_000 })
    if (type === 'quota') setForm({ monthly_token_quota: org.entitlement?.monthly_token_quota ?? 5_000_000 })
    if (type === 'admin') setForm({ name: '', email: '' })
    setModal({ type, org })
  }

  async function save(e) {
    e.preventDefault()
    setError(null)
    try {
      if (modal.type === 'create') {
        const payload = {
          name: form.name,
          ai_mode: form.ai_mode,
          // BYOM has no Hexaware monthly quota — omit it; backend sets 0.
          entitlement: form.ai_mode === 'BYOM'
            ? { max_tokens_per_session: 30000 }
            : { monthly_token_quota: Number(form.monthly_token_quota) || 5_000_000 },
        }
        await api.post('/platform/orgs', payload)
        setNotice(
          form.ai_mode === 'BYOM'
            ? 'Organisation created. Next: Add admin — they get a link + code to set their password, then configure AI keys.'
            : 'Organisation created. Next: Add admin — they get a link + code to set their password.',
        )
      }
      if (modal.type === 'quota') {
        const ent = modal.org.entitlement || {}
        await api.put(`/platform/orgs/${modal.org.id}/entitlements`, {
          max_tokens_per_session: ent.max_tokens_per_session ?? 30000,
          monthly_token_quota: Number(form.monthly_token_quota) || 5_000_000,
          allowed_languages: ent.allowed_languages?.length ? ent.allowed_languages : ['python', 'javascript', 'java'],
        })
      }
      if (modal.type === 'admin') {
        const r = await api.post(`/platform/orgs/${modal.org.id}/admins`, { name: form.name.trim(), email: form.email.trim() })
        const mailNote = r.email_sent === false
          ? `Email failed (${r.email_error || 'unknown'}) — copy the link below.`
          : r.email_sent
            ? `Invite emailed to ${r.email}.`
            : `Invite created for ${r.email}.`
        setNotice({
          text: `${mailNote} They open the link, enter the invite code, and set their own password. If you invite the same person again, only the newest link works.`,
          invite_url: r.invite_url || null,
          invite_code: r.invite_code || null,
        })
      }
      setModal(null)
      orgs.reload()
    } catch (err) {
      setError(err.detail)
    }
  }

  function copyInviteBits(url, code) {
    const text = `Setup link: ${url}\nInvite code: ${code}`
    navigator.clipboard?.writeText(text)
    setNotice((n) => (typeof n === 'object' && n ? { ...n, text: `${n.text} (Copied link + code.)` } : n))
  }

  async function toggleStatus(org) {
    await api.patch(`/platform/orgs/${org.id}`, { status: org.status === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE' })
    orgs.reload()
  }

  async function deleteOrg(org) {
    if (
      !window.confirm(
        `Permanently delete “${org.name}”? This removes admins, candidates, assessments and sessions. Admin emails can be reused afterward. This cannot be undone.`,
      )
    ) {
      return
    }
    try {
      await api.delete(`/platform/orgs/${org.id}`)
      setNotice(`Deleted organisation “${org.name}”. Those admin emails are free to invite elsewhere.`)
      orgs.reload()
    } catch (err) {
      setNotice({ text: err.detail || 'Could not delete organisation.', tone: 'danger' })
    }
  }

  async function toggleAssignment(org, challengeId, assigned) {
    await api.post(`/platform/challenges/${challengeId}/${assigned ? 'unassign' : 'assign'}`, { org_id: org.id })
    orgs.reload()
  }

  const noticeTone = typeof notice === 'object' && notice?.tone ? notice.tone : 'success'
  const noticeHasInvite = typeof notice === 'object' && notice?.invite_url

  return (
    <>
      <Toast
        open={!!notice}
        tone={noticeTone}
        onClose={() => setNotice(null)}
        duration={noticeHasInvite ? 0 : 4500}
      >
        {typeof notice === 'string' ? (
          notice
        ) : notice ? (
          <div className="stack" style={{ gap: 8 }}>
            <span>{notice.text}</span>
            {notice.invite_url && (
              <>
                <div>
                  <strong>Setup link</strong>
                  <div className="mono" style={{ wordBreak: 'break-all' }}>{notice.invite_url}</div>
                </div>
                <div>
                  <strong>Invite code</strong>
                  <div className="mono">{notice.invite_code}</div>
                </div>
                <Button
                  size="sm"
                  variant="secondary"
                  type="button"
                  onClick={() => copyInviteBits(notice.invite_url, notice.invite_code)}
                >
                  Copy link + code
                </Button>
              </>
            )}
          </div>
        ) : null}
      </Toast>
      <PageHeader
        eyebrow="Tenants"
        title="Organizations"
        lead="Create each customer org, choose Hexaware-managed AI or bring-your-own-model, assign challenges, and invite admins. BYOM API keys are configured by the org admin — not here."
        actions={
          <Button onClick={() => open('create')}>
            <Plus strokeWidth={1.5} /> New organization
          </Button>
        }
      />
      {orgs.loading && <Loading />}
      <div className="stack">
        {orgs.data?.map((org) => (
          <Card
            key={org.id}
            title={
              <span className="row">
                {org.name} <Badge tone={STATUS_TONE[org.status]}>{org.status}</Badge> <Badge tone={STATUS_TONE[org.ai_mode]}>{org.ai_mode === 'MANAGED' ? 'Hexaware managed AI' : 'BYOM'}</Badge>
              </span>
            }
            actions={
              <>
                <Button size="sm" variant="ghost" onClick={() => setModal({ type: 'admins', org })}>
                  Admins ({org.admin_count})
                </Button>
                <Button size="sm" variant="ghost" onClick={() => open('admin', org)}>
                  <UserPlus strokeWidth={1.5} /> Add admin
                </Button>
                {org.ai_mode === 'MANAGED' && (
                  <Button size="sm" variant="secondary" onClick={() => open('quota', org)}>
                    Assigned tokens
                  </Button>
                )}
                <Button size="sm" variant="ghost" onClick={() => toggleStatus(org)}>
                  {org.status === 'ACTIVE' ? 'Suspend' : 'Activate'}
                </Button>
                {org.status === 'SUSPENDED' && (
                  <Button size="sm" variant="ghost" onClick={() => deleteOrg(org)}>
                    <Trash2 strokeWidth={1.5} /> Delete
                  </Button>
                )}
              </>
            }
          >
            <div className="org-grid">
              <dl className="kv">
                <dt>AI model</dt>
                <dd>
                  {org.ai_mode === 'BYOM'
                    ? org.ai_connection?.configured
                      ? (
                        <>
                          BYOM configured by org admin · <span className="mono">{org.ai_connection.deployment}</span>{' '}
                          <Badge tone={STATUS_TONE[org.ai_connection.status] ?? 'neutral'}>{org.ai_connection.status}</Badge>
                        </>
                      )
                      : <span className="subtle">BYOM · waiting for org admin to configure their model</span>
                    : <>Hexaware managed{aiConn.data?.deployment ? <> · <span className="mono">{aiConn.data.deployment}</span></> : ''}</>}
                </dd>
                <dt>{org.ai_mode === 'MANAGED' ? 'Tokens assigned (per month)' : 'Tokens assigned'}</dt>
                <dd>
                  {org.ai_mode === 'MANAGED'
                    ? formatNumber(org.entitlement?.monthly_token_quota)
                    : <span className="subtle">None — customer-paid / org-controlled</span>}
                </dd>
                <dt>Candidates</dt>
                <dd>{org.candidate_count}</dd>
                <dt>Assessments</dt>
                <dd>{org.assessment_count}</dd>
                {org.ai_mode === 'MANAGED' && (
                  <>
                    <dt>Tokens this month</dt>
                    <dd>{formatNumber(org.tokens_used_month)}</dd>
                  </>
                )}
              </dl>
              <div>
                <span className="field__label">Assigned platform challenges</span>
                <ul className="assign-list">
                  {challenges.data?.filter((c) => c.status === 'PUBLISHED').map((c) => {
                    const assigned = org.assigned_challenge_ids.includes(c.id)
                    return (
                      <li key={c.id}>
                        <label className="row">
                          <input type="checkbox" checked={assigned} onChange={() => toggleAssignment(org, c.id, assigned)} />
                          <span>{c.title}</span> <span className="subtle">v{c.version}</span>
                        </label>
                      </li>
                    )
                  })}
                  {challenges.data && !challenges.data.some((c) => c.status === 'PUBLISHED') && <li className="subtle">No published challenges yet.</li>}
                </ul>
              </div>
            </div>
          </Card>
        ))}
      </div>

      <Modal open={modal?.type === 'create'} wide title="New organization" onClose={() => setModal(null)}>
        <form onSubmit={save} className="stack">
          {error && <Alert tone="danger">{error}</Alert>}
          <div className="form-grid">
            <Field label="Name">
              <Input value={form.name ?? ''} onChange={(e) => setForm({ ...form, name: e.target.value })} required minLength={2} />
            </Field>
            <Field label="AI mode" hint="Managed: Hexaware Foundry. BYOM: org admin enters their own API keys later.">
              <Select value={form.ai_mode} onChange={(e) => setForm({ ...form, ai_mode: e.target.value })}>
                <option value="MANAGED">Hexaware managed AI</option>
                <option value="BYOM">Bring your own model</option>
              </Select>
            </Field>
          </div>
          {form.ai_mode === 'MANAGED' ? (
            <ManagedAiInfo conn={aiConn.data} />
          ) : (
            <Alert tone="info">
              Bring-your-own-model: create the organisation and invite an admin. They configure Azure endpoint, deployment and API key in their dashboard. Hexaware does not set keys or a monthly quota for BYOM.
            </Alert>
          )}
          {form.ai_mode === 'MANAGED' && (
            <Field
              label="Tokens assigned to this organization (per month)"
              hint="Total Hexaware-managed AI tokens the whole organization can use each calendar month, shared by all its candidates. Resets monthly."
            >
              <Input
                type="number"
                min={1}
                step={100000}
                value={form.monthly_token_quota ?? 5_000_000}
                onChange={(e) => setForm({ ...form, monthly_token_quota: e.target.value })}
                required
              />
            </Field>
          )}
          <div className="form-actions">
            <Button variant="ghost" type="button" onClick={() => setModal(null)}>
              Cancel
            </Button>
            <Button type="submit">Create</Button>
          </div>
        </form>
      </Modal>

      <Modal open={modal?.type === 'quota'} title={`Assigned tokens · ${modal?.org?.name}`} onClose={() => setModal(null)}>
        <form onSubmit={save} className="stack">
          {error && <Alert tone="danger">{error}</Alert>}
          <Field
            label="Tokens assigned to this organization (per month)"
            hint="Total Hexaware-managed AI tokens shared by all of this organization's candidates. Resets monthly."
          >
            <Input
              type="number"
              min={1}
              step={100000}
              value={form.monthly_token_quota ?? ''}
              onChange={(e) => setForm({ ...form, monthly_token_quota: e.target.value })}
              required
            />
          </Field>
          <div className="form-actions">
            <Button variant="ghost" type="button" onClick={() => setModal(null)}>
              Cancel
            </Button>
            <Button type="submit">Save</Button>
          </div>
        </form>
      </Modal>

      <Modal open={modal?.type === 'admin'} title={`Invite org admin · ${modal?.org?.name}`} onClose={() => setModal(null)}>
        <form onSubmit={save} className="stack">
          {error && <Alert tone="danger">{error}</Alert>}
          <p className="subtle" style={{ margin: 0 }}>
            Name and email only. We send an invite link and code so they set their own password.
          </p>
          <Field label="Full name">
            <Input value={form.name ?? ''} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
          </Field>
          <Field label="Email">
            <Input type="email" value={form.email ?? ''} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
          </Field>
          <div className="form-actions">
            <Button variant="ghost" type="button" onClick={() => setModal(null)}>
              Cancel
            </Button>
            <Button type="submit">Send invite</Button>
          </div>
        </form>
      </Modal>

      <Modal open={modal?.type === 'admins'} title={`Org admins · ${modal?.org?.name}`} onClose={() => setModal(null)}>
        {admins.loading && <Loading />}
        {admins.data && (
          <Table
            rowKey={(r) => r.id}
            rows={admins.data}
            empty="No admins yet."
            columns={[
              { key: 'name', label: 'Name' },
              { key: 'email', label: 'Email' },
              {
                key: 'status',
                label: 'Status',
                render: (r) => (
                  <Badge tone={r.status === 'INVITED' ? 'warning' : STATUS_TONE[r.status]}>
                    {r.status === 'INVITED' ? 'Invite pending — set password' : r.status}
                  </Badge>
                ),
              },
              {
                key: 'actions',
                label: 'Actions',
                align: 'right',
                render: (r) => (
                  r.status === 'INVITED' ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={async () => {
                        if (!window.confirm(`Cancel invite for ${r.name} (${r.email})?`)) return
                        try {
                          await api.delete(`/platform/orgs/${modal.org.id}/admins/${r.id}`)
                          setNotice(`Cancelled invite for ${r.email}.`)
                          admins.reload()
                          orgs.reload()
                        } catch (err) {
                          setError(err.detail || 'Could not cancel invite.')
                        }
                      }}
                    >
                      <Trash2 strokeWidth={1.5} /> Cancel invite
                    </Button>
                  ) : null
                ),
              },
            ]}
          />
        )}
      </Modal>
    </>
  )
}

export default PlatformOrganizations
