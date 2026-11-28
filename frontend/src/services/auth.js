// Token storage. Two scopes so an admin can open a candidate link in the same browser:
//   'admin'     -> Super Admin / Org Admin JWT + user profile
//   'candidate' -> candidate session JWT
const KEYS = {
  admin: { token: 'aca.admin.token', user: 'aca.admin.user' },
  candidate: { token: 'aca.candidate.token', session: 'aca.candidate.session' },
}

function read(key) {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}
function write(key, value) {
  try {
    if (value == null) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
  } catch {
    /* storage unavailable */
  }
}

export function getToken(scope = 'admin') {
  return read(KEYS[scope].token)
}

export function setAdminSession(token, user) {
  write(KEYS.admin.token, token)
  write(KEYS.admin.user, JSON.stringify(user))
}

export function getAdminUser() {
  const raw = read(KEYS.admin.user)
  if (!raw) return null
  try {
    return JSON.parse(raw)
  } catch {
    return null
  }
}

export function clearAdminSession() {
  write(KEYS.admin.token, null)
  write(KEYS.admin.user, null)
}

export function setCandidateSession(token, sessionId) {
  write(KEYS.candidate.token, token)
  write(KEYS.candidate.session, JSON.stringify({ sessionId }))
}

export function getCandidateSession() {
  const raw = read(KEYS.candidate.session)
  if (!raw) return null
  try {
    return JSON.parse(raw)
  } catch {
    return null
  }
}

export function clearCandidateSession() {
  write(KEYS.candidate.token, null)
  write(KEYS.candidate.session, null)
}

export const ROLE_HOME = {
  SUPER_ADMIN: '/platform',
  ORG_ADMIN: '/org',
}
