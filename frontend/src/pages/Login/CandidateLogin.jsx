import { useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'
import Button from '@/components/Button/Button'
import { Alert, Field, Input, formatDate, formatNumber, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import { setCandidateSession } from '@/services/auth'
import './Login.css'

/** Candidate sign-in (/login): email + access code from the invitation. */
function CandidateLogin() {
  const [params] = useSearchParams()
  const invite = params.get('invite')
  const navigate = useNavigate()
  const location = useLocation()
  const info = useAsync(() => (invite ? api.get(`/assess/invite/${invite}`) : Promise.resolve(null)), [invite])
  const [form, setForm] = useState({ email: '', code: '' })
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const flash = location.state?.flash

  async function signIn(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await api.post('/assess/login', { email: form.email, access_code: form.code, invite_token: invite })
      setCandidateSession(r.access_token, r.session_id)
      navigate('/preflight')
    } catch (err) {
      setError(err.detail || 'Sign-in failed.')
    } finally {
      setBusy(false)
    }
  }

  const d = info.data
  return (
    <section className="signin-page">
      <div className="container signin-page__inner">
        <div className="on-ocean">
          <span className="eyebrow">{d ? `${d.org_name} assessment` : 'Candidate sign in'}</span>
          <h1 className="signin-page__title">{d ? d.assessment_name : 'Welcome. Ready when you are.'}</h1>
          <p className="lead">
            {d
              ? `You'll solve ${d.challenge_title} with an AI assistant, then debug a regression.`
              : 'Sign in with the email and access code from your invitation to start your assessment.'}
          </p>
          {info.error && <Alert tone="danger">This invitation link is not valid. Check the link in your email.</Alert>}
          {d && (
            <dl className="signin-facts">
              <div>
                <dt>Duration</dt>
                <dd>{d.duration_min} minutes</dd>
              </div>
              <div>
                <dt>AI token budget</dt>
                <dd>{formatNumber(d.token_budget)} tokens</dd>
              </div>
              <div>
                <dt>Language</dt>
                <dd>{d.language_label || d.language}{d.can_choose_language ? ' · you choose in the editor' : ''}</dd>
              </div>
              <div>
                <dt>Available</dt>
                <dd>
                  {formatDate(d.window_start, false)} – {formatDate(d.window_end, false)}
                </dd>
              </div>
            </dl>
          )}
        </div>

        <form className="card-form" onSubmit={signIn}>
          <h2 className="card-form__title">Sign in</h2>
          {flash && <Alert tone="warning">{flash}</Alert>}
          {error && (
            <Alert tone="danger" onClose={() => setError(null)}>
              {error}
            </Alert>
          )}
          {d && !d.can_start && !d.has_session && <Alert tone="warning">{d.reason}</Alert>}
          <Field label="Email">
            <Input type="email" autoComplete="username" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
          </Field>
          <Field label="Access code" hint="Sent to you with the invitation link.">
            <Input autoComplete="off" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} required placeholder="XXXX-XXXX" />
          </Field>
          <label className="card-form__consent">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>I understand my prompts, code, test runs, token usage, paste events and tab switches are recorded, and that I have one attempt. Copy, paste, cut and right-click are disabled in the workspace. The timer starts when I sign in.</span>
          </label>
          <Button type="submit" disabled={busy || !consent}>
            {busy ? 'Signing in…' : 'Sign in and start'}
          </Button>
          <p className="card-form__alt">
            Organization admin? <Link to="/org-login">Organization login</Link>
          </p>
        </form>
      </div>
    </section>
  )
}

export default CandidateLogin
