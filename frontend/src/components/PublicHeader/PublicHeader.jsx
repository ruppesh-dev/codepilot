import { Link, useLocation } from 'react-router'
import Button from '@/components/Button/Button'
import Logo from '@/components/Logo/Logo'
import ThemeToggle from '@/components/ThemeToggle/ThemeToggle'
import { useAuth } from '@/hooks/useAuth'
import './PublicHeader.css'

/** Transparent header for the public pages (landing, candidate sign-in, organization login). */
function PublicHeader() {
  const { user, home } = useAuth()
  const { pathname } = useLocation()
  const onOrgLogin = pathname === '/org-login'

  return (
    <header className="pubhead">
      <div className="container pubhead__inner">
        <Link to="/" className="pubhead__brand" aria-label="Home">
          <Logo height={18} />
          <span className="pubhead__product">CodePilot</span>
        </Link>
        <div className="pubhead__actions">
          <ThemeToggle />
          {onOrgLogin ? (
            <Button variant="ghost" size="sm" to="/login">
              ← Candidate sign in
            </Button>
          ) : (
            <Button variant="secondary" size="sm" to={user ? home : '/org-login'}>
              {user ? 'Open portal' : 'Organization login'}
            </Button>
          )}
        </div>
      </div>
    </header>
  )
}

export default PublicHeader
