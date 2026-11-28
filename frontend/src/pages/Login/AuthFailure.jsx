import { Link, useSearchParams } from 'react-router'
import { Alert } from '@/components/ui/ui'
import './Login.css'

function AuthFailure() {
  const [params] = useSearchParams()
  const error = params.get('error') || 'SSO sign-in failed.'

  return (
    <section className="orglogin">
      <div className="card-form card-form--narrow">
        <span className="eyebrow">SSO</span>
        <h1 className="card-form__title">Sign-in failed</h1>
        <Alert tone="danger">{error}</Alert>
        <p className="card-form__alt">
          <Link to="/org-login">Back to organization login</Link>
        </p>
      </div>
    </section>
  )
}

export default AuthFailure
