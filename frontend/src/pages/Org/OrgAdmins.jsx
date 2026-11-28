import { useState } from 'react'
import { Trash2, UserPlus } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Field, Input, Loading, Modal, PageHeader, STATUS_TONE, Table, Toast, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import './Org.css'

function OrgAdmins() {
  const list = useAsync(() => api.get('/org/admins'))
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({ name: '', email: '' })
  const [error, setError] = useState(null)
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)
  const [cancelId, setCancelId] = useState(null)

  function showInviteResult(r) {
    const mailNote = r.email_sent === false
      ? `Email failed (${r.email_error || 'unknown'}) — copy the link below.`
      : r.email_sent
        ? `Invite emailed to ${r.email}.`
        : `Invite created for ${r.email}.`
    setMsg({
      tone: r.email_sent === false ? 'warning' : 'success',
      text: `${mailNote} They open the link, enter the code, and set their password.`,
      invite_url: r.invite_url || null,
      invite_code: r.invite_code || null,
    })
  }

  async function invite(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await api.post('/org/admins', { name: form.name.trim(), email: form.email.trim() })
      setOpen(false)
      setForm({ name: '', email: '' })
      list.reload()
      showInviteResult(r)
    } catch (err) {
      setError(err.detail)
    } finally {
      setBusy(false)
    }
  }

  async function cancelInvite(r) {
    if (!window.confirm(`Cancel invite for ${r.name} (${r.email})? Their setup link will stop working.`)) return
    setCancelId(r.id)
    setMsg(null)
    try {
      await api.delete(`/org/admins/${r.id}`)
      setMsg({ tone: 'success', text: `Cancelled invite for ${r.email}.` })
      list.reload()
    } catch (err) {
      setMsg({ tone: 'danger', text: err.detail || 'Could not cancel invite.' })
    } finally {
      setCancelId(null)
    }
  }

  function copyInviteBits(url, code) {
    navigator.clipboard?.writeText(`Setup link: ${url}\nInvite code: ${code}`)
    setMsg((n) => (n ? { ...n, text: `${n.text} (Copied.)` } : n))
  }

  return (
    <>
      <Toast open={!!msg} tone={msg?.tone || 'success'} onClose={() => setMsg(null)} duration={0}>
        {msg && (
          <div className="stack" style={{ gap: 8 }}>
            <span>{msg.text}</span>
            {msg.invite_url && (
              <>
                <div>
                  <strong>Setup link</strong>
                  <div className="mono" style={{ wordBreak: 'break-all' }}>{msg.invite_url}</div>
                </div>
                <div>
                  <strong>Invite code</strong>
                  <div className="mono">{msg.invite_code}</div>
                </div>
                <Button size="sm" variant="secondary" type="button" onClick={() => copyInviteBits(msg.invite_url, msg.invite_code)}>
                  Copy link + code
                </Button>
              </>
            )}
          </div>
        )}
      </Toast>
      <PageHeader
        eyebrow="Team"
        title="Organisation admins"
        lead="Everyone listed here shares this organisation dashboard. Pending invites can be cancelled until they set a password."
        actions={
          <Button onClick={() => { setError(null); setOpen(true) }}>
            <UserPlus strokeWidth={1.5} /> Invite admin
          </Button>
        }
      />
      <Card>
        {list.loading && <Loading />}
        {list.data && (
          <Table
            rowKey={(r) => r.id}
            rows={list.data}
            empty="No admins yet."
            columns={[
              { key: 'name', label: 'Name', render: (r) => <strong>{r.name}</strong> },
              { key: 'email', label: 'Email' },
              {
                key: 'status',
                label: 'Status',
                render: (r) => (
                  <Badge tone={r.status === 'INVITED' ? 'warning' : STATUS_TONE[r.status]}>
                    {r.status === 'INVITED' ? 'Invite pending' : r.status}
                  </Badge>
                ),
              },
              {
                key: 'actions',
                label: '',
                align: 'right',
                render: (r) => (
                  r.status === 'INVITED' ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={cancelId === r.id}
                      onClick={() => cancelInvite(r)}
                    >
                      <Trash2 strokeWidth={1.5} />
                      {cancelId === r.id ? 'Cancelling…' : 'Cancel invite'}
                    </Button>
                  ) : null
                ),
              },
            ]}
          />
        )}
      </Card>

      <Modal open={open} title="Invite organisation admin" onClose={() => setOpen(false)}>
        <form onSubmit={invite} className="stack">
          {error && <Alert tone="danger">{error}</Alert>}
          <p className="subtle" style={{ margin: 0 }}>
            Enter their name and email. We email an invite link and code so they can set their own password.
          </p>
          <Field label="Full name">
            <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required minLength={1} />
          </Field>
          <Field label="Email">
            <Input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
          </Field>
          <div className="form-actions">
            <Button variant="ghost" type="button" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={busy}>{busy ? 'Sending…' : 'Send invite'}</Button>
          </div>
        </form>
      </Modal>
    </>
  )
}

export default OrgAdmins
