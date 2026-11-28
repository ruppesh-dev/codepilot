/* eslint-disable react-refresh/only-export-components -- context file exports provider, hook and guard together */
import { createContext, useCallback, useContext, useMemo, useState } from 'react'
import { Navigate, useLocation } from 'react-router'
import { api } from '@/services/api'
import { clearAdminSession, getAdminUser, ROLE_HOME, setAdminSession } from '@/services/auth'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => getAdminUser())

  const login = useCallback(async (email, password) => {
    const data = await api.post('/auth/login', { email, password })
    setAdminSession(data.access_token, data.user)
    setUser(data.user)
    return data.user
  }, [])

  const logout = useCallback(() => {
    clearAdminSession()
    setUser(null)
  }, [])

  /** After invite setup (password set) the API returns a token + user — same as login. */
  const acceptSession = useCallback((accessToken, nextUser) => {
    setAdminSession(accessToken, nextUser)
    setUser(nextUser)
    return nextUser
  }, [])

  const value = useMemo(
    () => ({ user, login, logout, acceptSession, home: user ? ROLE_HOME[user.role] : '/org-login' }),
    [user, login, logout, acceptSession],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  return useContext(AuthContext)
}

/** Guards a portal route: redirects to /login (or to the user's own portal) when the role does not match. */
export function RequireRole({ role, children }) {
  const { user } = useAuth()
  const location = useLocation()
  if (!user) return <Navigate to="/org-login" replace state={{ from: location.pathname }} />
  if (user.role !== role) return <Navigate to={ROLE_HOME[user.role] ?? '/'} replace />
  return children
}
