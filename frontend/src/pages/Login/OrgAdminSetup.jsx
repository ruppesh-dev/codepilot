import { useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router'
import Button from '@/components/Button/Button'
import { Alert, Field, Input, Loading, useAsync } from '@/components/ui/ui'
import { useAuth } from '@/hooks/useAuth'
import { api } from '@/services/api'
import { ROLE_HOME } from '@/services/auth'
import './Login.css'

/** Public page: invited org admin sets their own password with email invite link + code. */
function OrgAdminSetup() {
  const [params] = useSearchParams()
  const token = params.get('token') || ''
  const { user, acceptSession } = useAuth()
  const navigate = useNavigate()
  const info = useAsync(() => (token ? api.get(`/auth/admin-invite/${encodeURIComponent(token)}`) : Promise.reject({ detail: 'Missing invite token.' })), [token])
  const [form, setForm] = useState({ code: '', password: '', confirm: '' })
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to={ROLE_HOME[user.role] ?? '/org'} replace />

  async function submit(e) {
    e.preventDefault()
    setError(null)
    if (form.password !== form.confirm) {
      setError('Passwords do not match.')
      return
    }
    if (form.password.length < 6) {
      setError('Password must be at least 6 characters.')
      return
    }
    setBusy(true)
    try {
      const res = await api.post('/auth/admin-setup', { token, code: form.code, password: form.password })
      acceptSession(res.access_token, res.user)
      navigate('/org', { replace: true })
    } catch (err) {
      setError(err.detail || 'Could not set password.')
    } finally {
      setBusy(false)
    }
  }

  const d = info.data
  return (
    <section className="orglogin">
      <div className="card-form card-form--narrow">
        <span className="eyebrow">Organisation admin invite</span>
        <h1 className="card-form__title card-form__title--lg">Set your password</h1>
        {info.loading && <Loading />}
        {info.error && (
          <Alert tone="danger">
            {info.error.detail || 'This invite link is not valid.'}
            <div style={{ marginTop: 8 }}>
              Already set a password? <Link to="/org-login">Organisation login</Link>
            </div>
          </Alert>
        )}
        {d && (
          <>
            <p className="muted">
              Hi <strong>{d.admin_name}</strong> — you were invited to administer <strong>{d.org_name}</strong> (
              <span className="mono">{d.email}</span>). Use the invite code from your email (or from Super Admin).
            </p>
            {error && (
              <Alert tone="danger" onClose={() => setError(null)}>
                {error}
              </Alert>
            )}
            <form className="orglogin__form" onSubmit={submit}>
              <Field label="Invite code" hint="From your invitation email.">
                <Input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} required autoComplete="one-time-code" className="input mono" />
              </Field>
              <Field label="New password">
                <Input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required minLength={6} autoComplete="new-password" />
              </Field>
              <Field label="Confirm password">
                <Input type="password" value={form.confirm} onChange={(e) => setForm({ ...form, confirm: e.target.value })} required minLength={6} autoComplete="new-password" />
              </Field>
              <Button type="submit" disabled={busy}>
                {busy ? 'Saving…' : 'Save password & continue'}
              </Button>
            </form>
          </>
        )}
        <p className="card-form__alt">
          Already set up? <Link to="/org-login">Organisation login</Link>
        </p>
      </div>
    </section>
  )
}

export default OrgAdminSetup
