import { useEffect, useState } from 'react'
import { Navigate, useNavigate, useSearchParams } from 'react-router'
import { Alert } from '@/components/ui/ui'
import { useAuth } from '@/hooks/useAuth'
import { api } from '@/services/api'
import { ROLE_HOME } from '@/services/auth'
import './Login.css'

/** Completes Microsoft SSO: exchanges one-time code for the app JWT. */
function AuthSuccess() {
  const [params] = useSearchParams()
  const { acceptSession, user } = useAuth()
  const navigate = useNavigate()
  const [error, setError] = useState(null)
  const code = params.get('code') || ''

  useEffect(() => {
    if (!code) {
      setError('Missing login code.')
      return
    }
    let cancelled = false
    ;(async () => {
      try {
        const res = await api.post('/auth/token', { code })
        if (cancelled) return
        const u = acceptSession(res.access_token, res.user)
        navigate(ROLE_HOME[u.role] ?? '/platform', { replace: true })
      } catch (err) {
        if (!cancelled) setError(err.detail || 'SSO sign-in failed.')
      }
    })()
    return () => { cancelled = true }
  }, [code, acceptSession, navigate])

  if (user && !error) return <Navigate to={ROLE_HOME[user.role] ?? '/platform'} replace />

  return (
    <section className="orglogin">
      <div className="card-form card-form--narrow">
        <span className="eyebrow">SSO</span>
        <h1 className="card-form__title">Signing you in…</h1>
        {error ? (
          <Alert tone="danger">{error}</Alert>
        ) : (
          <p className="muted">Completing SSO…</p>
        )}
        {error && (
          <p className="card-form__alt">
            <a href="/org-login">Back to organization login</a>
          </p>
        )}
      </div>
    </section>
  )
}

export default AuthSuccess
