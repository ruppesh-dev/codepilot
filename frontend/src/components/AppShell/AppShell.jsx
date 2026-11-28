import { NavLink, Outlet, useLocation } from 'react-router'
import { LogOut } from 'lucide-react'
import Logo from '@/components/Logo/Logo'
import ThemeToggle from '@/components/ThemeToggle/ThemeToggle'
import { Badge } from '@/components/ui/ui'
import { useAuth } from '@/hooks/useAuth'
import './AppShell.css'

/**
 * Portal layout for Super Admin and Org Admin: left sidebar + content.
 *   nav: [{ to, label, icon, end }]
 */
function AppShell({ title, subtitle, nav }) {
  const { user, logout } = useAuth()
  const { pathname } = useLocation()
  return (
    <div className="shell">
      <aside className="shell__sidebar">
        <div className="shell__brand">
          <Logo variant="white" height={16} />
          <div className="shell__portal">
            <span className="shell__portal-title">{title}</span>
            {subtitle && <span className="shell__portal-sub">{subtitle}</span>}
          </div>
        </div>
        <nav className="shell__nav">
          {nav.map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end} className={({ isActive }) => `shell__link ${isActive ? 'shell__link--active' : ''}`}>
              {Icon && <Icon strokeWidth={1.5} />}
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="shell__user">
          <div className="shell__user-info">
            <span className="shell__user-name">{user?.name}</span>
            <span className="shell__user-email">{user?.email}</span>
            <Badge tone={user?.role === 'SUPER_ADMIN' ? 'accent' : 'info'}>{user?.role === 'SUPER_ADMIN' ? 'Super Admin' : user?.org_name}</Badge>
          </div>
          <div className="shell__user-actions">
            <ThemeToggle variant="on-dark" />
            <button type="button" className="shell__logout" onClick={logout} aria-label="Sign out" title="Sign out">
              <LogOut strokeWidth={1.5} />
            </button>
          </div>
        </div>
      </aside>
      <main className="shell__main">
        <div key={pathname} className="page-enter">
          <Outlet />
        </div>
      </main>
    </div>
  )
}

export default AppShell
