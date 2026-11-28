import { useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'
import Button from '@/components/Button/Button'
import { Alert, Field, Input, useAsync } from '@/components/ui/ui'
import { useAuth } from '@/hooks/useAuth'
import { api } from '@/services/api'
import { ROLE_HOME } from '@/services/auth'
import './Login.css'

/**
 * Organization login (/org-login): Super Admin and Org Admin share it; the account's role decides the portal.
 * Sign-in is email + password for everyone. Microsoft SSO is offered only when configured (Super Admin).
 */
function OrgLogin() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const sso = useAsync(() => api.get('/auth/sso/status').catch(() => ({ enabled: false })))
  const [form, setForm] = useState({ email: '', password: '' })
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to={ROLE_HOME[user.role] ?? '/'} replace />

  async function signIn(email, password) {
    setBusy(true)
    setError(null)
    try {
      const u = await login(email, password)
      const home = ROLE_HOME[u.role]
      const from = location.state?.from
      navigate(from && from.startsWith(home) ? from : home, { replace: true })
    } catch (err) {
      setError(err.detail || 'Sign-in failed.')
      setBusy(false)
    }
  }

  return (
    <section className="orglogin">
      <div className="card-form card-form--narrow">
        <span className="eyebrow">Organization login</span>
        <h1 className="card-form__title card-form__title--lg">Welcome back</h1>
        <p className="muted">Sign in with your work email and password. Super Admins may also use SSO when enabled.</p>
        {error && (
          <Alert tone="danger" onClose={() => setError(null)}>
            {error}
          </Alert>
        )}

        {sso.data?.enabled && (
          <div className="stack" style={{ gap: 8 }}>
            <Button
              type="button"
              variant="secondary"
              disabled={busy}
              onClick={() => {
                window.location.href = `${import.meta.env.VITE_API_URL ?? '/api'}/auth/sso`
              }}
            >
              <ShieldCheck strokeWidth={1.5} /> Super Admin · Sign in with SSO
            </Button>
            <span className="quick__divider">or email and password</span>
          </div>
        )}

        <form
          className="orglogin__form"
          onSubmit={(e) => {
            e.preventDefault()
            signIn(form.email, form.password)
          }}
        >
          <Field label="Email">
            <Input type="email" autoComplete="username" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
          </Field>
          <Field label="Password">
            <Input type="password" autoComplete="current-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required />
          </Field>
          <Button type="submit" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </Button>
        </form>
        <p className="card-form__alt">
          Taking an assessment? <Link to="/login">Candidate sign in</Link>
        </p>
      </div>
    </section>
  )
}

export default OrgLogin
