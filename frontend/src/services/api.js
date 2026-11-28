// Fetch wrapper. All calls go to /api/... (proxied to FastAPI in dev, same origin in prod).
import { getToken } from '@/services/auth'
import { loadingStore } from '@/services/loading'

const BASE_URL = import.meta.env.VITE_API_URL ?? '/api'

export class ApiError extends Error {
  constructor(status, detail, errors) {
    super(detail || `API ${status}`)
    this.status = status
    this.detail = detail
    this.errors = errors
  }
}

async function request(path, { silent = false, ...opts } = {}) {
  // `silent` = background traffic (autosave, integrity pings) that must not blur the page.
  if (silent) return doRequest(path, opts)
  loadingStore.start()
  try {
    return await doRequest(path, opts)
  } finally {
    loadingStore.end()
  }
}

async function doRequest(path, { scope = 'admin', raw = false, json = true, ...options } = {}) {
  const token = getToken(scope)
  const headers = {
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...options.headers,
  }
  if (json && !(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }
  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  })
  if (!res.ok) {
    let detail = res.statusText
    let errors
    try {
      const body = await res.json()
      detail = body.detail || detail
      errors = body.errors || body
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail, errors)
  }
  if (raw) return res
  return res.status === 204 ? null : res.json()
}

export const api = {
  get: (path, opts) => request(path, opts),
  post: (path, body, opts) => request(path, { method: 'POST', body: JSON.stringify(body ?? {}), ...opts }),
  put: (path, body, opts) => request(path, { method: 'PUT', body: JSON.stringify(body ?? {}), ...opts }),
  patch: (path, body, opts) => request(path, { method: 'PATCH', body: JSON.stringify(body ?? {}), ...opts }),
  delete: (path, opts) => request(path, { method: 'DELETE', ...opts }),
  upload: (path, formData, opts) => request(path, { method: 'POST', body: formData, json: false, ...opts }),
  download: async (path, filename, opts) => {
    const res = await request(path, { raw: true, ...opts })
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  },
}
