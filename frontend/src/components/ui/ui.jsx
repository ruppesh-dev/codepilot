/* eslint-disable react-refresh/only-export-components -- shared UI kit exports helpers alongside components */
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import './ui.css'

export function Card({ title, actions, children, className = '', padded = true }) {
  return (
    <section className={`card ${padded ? 'card--padded' : ''} ${className}`}>
      {(title || actions) && (
        <header className="card__header">
          {title && <h3 className="card__title">{title}</h3>}
          {actions && <div className="card__actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  )
}

export function StatTile({ label, value, hint, tone }) {
  return (
    <div className={`stat-tile ${tone ? `stat-tile--${tone}` : ''}`}>
      <span className="stat-tile__value">{value}</span>
      <span className="stat-tile__label">{label}</span>
      {hint && <span className="stat-tile__hint">{hint}</span>}
    </div>
  )
}

export function Badge({ children, tone = 'neutral' }) {
  return <span className={`badge badge--${tone}`}>{children}</span>
}

export const STATUS_TONE = {
  ACTIVE: 'success', PUBLISHED: 'success', SCORED: 'success', SUBMITTED: 'success', OK: 'success',
  DRAFT: 'warning', IN_PROGRESS: 'info', OPENED: 'info', INVITED: 'neutral', SUSPENDED: 'danger', FAILED: 'danger',
  UNTESTED: 'neutral', SCHEDULED: 'info', BUILD: 'info', DEBUG: 'warning', MANAGED: 'info', BYOM: 'accent',
}

export function Table({ columns, rows, empty = 'Nothing here yet.', rowKey, onRowClick }) {
  if (!rows?.length) return <p className="table-empty">{empty}</p>
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} style={c.width ? { width: c.width } : undefined} className={c.align ? `align-${c.align}` : ''}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={rowKey ? rowKey(row) : i} onClick={onRowClick ? () => onRowClick(row) : undefined} className={onRowClick ? 'table__row--click' : ''}>
              {columns.map((c) => (
                <td key={c.key} className={c.align ? `align-${c.align}` : ''}>
                  {c.render ? c.render(row) : row[c.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Field({ label, hint, error, children, inline = false }) {
  return (
    <label className={`field ${inline ? 'field--inline' : ''}`}>
      {label && <span className="field__label">{label}</span>}
      {children}
      {hint && !error && <span className="field__hint">{hint}</span>}
      {error && <span className="field__error">{error}</span>}
    </label>
  )
}

export function Input(props) {
  return <input className="input" {...props} />
}

export function Select({ children, ...props }) {
  return (
    <select className="input" {...props}>
      {children}
    </select>
  )
}

export function Textarea(props) {
  return <textarea className="input input--area" {...props} />
}

export function Alert({ tone = 'info', children, onClose }) {
  return (
    <div className={`alert alert--${tone}`} role="status">
      <div>{children}</div>
      {onClose && (
        <button type="button" className="alert__close" onClick={onClose} aria-label="Dismiss">
          <X strokeWidth={1.5} />
        </button>
      )}
    </div>
  )
}

/** Floating notice above modals (portaled to body). Auto-dismisses unless sticky. */
export function Toast({ open, tone = 'info', children, onClose, duration = 4500 }) {
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose
  useEffect(() => {
    if (!open || duration <= 0) return undefined
    const t = setTimeout(() => onCloseRef.current?.(), duration)
    return () => clearTimeout(t)
  }, [open, duration, children])

  if (!open || children == null) return null
  return createPortal(
    <div className={`toast toast--${tone}`} role="status" aria-live="polite">
      <div className="toast__body">{children}</div>
      {onClose && (
        <button type="button" className="alert__close" onClick={onClose} aria-label="Dismiss">
          <X strokeWidth={1.5} />
        </button>
      )}
    </div>,
    document.body,
  )
}

export function Modal({ title, open, onClose, children, wide = false }) {
  // Stay mounted for the fade-out. While open, always render live children so actions
  // (e.g. Publish after Validate) update immediately — only freeze a snapshot while closing.
  const [mounted, setMounted] = useState(open)
  const closingSnap = useRef({ title, children })
  if (open) {
    closingSnap.current = { title, children }
    if (!mounted) setMounted(true)
  }

  useEffect(() => {
    if (open || !mounted) return undefined
    const t = setTimeout(() => setMounted(false), 220)
    return () => clearTimeout(t)
  }, [open, mounted])

  useEffect(() => {
    if (!open) return undefined
    const onKey = (e) => e.key === 'Escape' && onClose?.()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!mounted) return null
  const shown = open ? { title, children } : closingSnap.current
  return createPortal(
    <div className={`modal__backdrop ${open ? '' : 'modal__backdrop--closing'}`} onClick={onClose}>
      <div className={`modal ${wide ? 'modal--wide' : ''}`} onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <header className="modal__header">
          <h3>{shown.title}</h3>
          <button type="button" className="alert__close" onClick={onClose} aria-label="Close">
            <X strokeWidth={1.5} />
          </button>
        </header>
        <div className="modal__body">{shown.children}</div>
      </div>
    </div>,
    document.body,
  )
}

export function Progress({ value, max = 100, tone = 'accent' }) {
  const pct = Math.min(100, Math.round((value / (max || 1)) * 100))
  return (
    <div className="progress" aria-valuenow={value} aria-valuemax={max} role="progressbar">
      <div className={`progress__bar progress__bar--${tone}`} style={{ width: `${pct}%` }} />
    </div>
  )
}

export function Tabs({ tabs, active, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.key} type="button" role="tab" aria-selected={active === t.key} className={`tabs__tab ${active === t.key ? 'tabs__tab--active' : ''}`} onClick={() => onChange(t.key)}>
          {t.label}
          {t.count != null && <span className="tabs__count">{t.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function PageHeader({ eyebrow, title, lead, actions }) {
  return (
    <div className="page-header">
      <div>
        {eyebrow && <span className="eyebrow">{eyebrow}</span>}
        <h1 className="page-header__title">{title}</h1>
        {lead && <p className="lead page-header__lead">{lead}</p>}
      </div>
      {actions && <div className="page-header__actions">{actions}</div>}
    </div>
  )
}

export function Loading({ label = 'Loading…' }) {
  // The global overlay (GlobalLoader) is the visible indicator; this stays for screen readers and layout.
  return <p className="loading" role="status" style={{ minHeight: 80, opacity: 0, margin: 0 }}>{label}</p>
}

/** Small hook for async loaders with error + reload. */
export function useAsync(fn, deps = []) {
  const [tick, setTick] = useState(0)
  const key = JSON.stringify([...deps, tick])
  // `key` records which request the stored result belongs to, so loading = key mismatch (no setState in the effect body).
  const [state, setState] = useState({ key: null, data: null, error: null })
  // Bumps when setData wins so an in-flight GET cannot overwrite fresher POST/PUT results (e.g. after Validate).
  const genRef = useRef(0)
  useEffect(() => {
    const gen = ++genRef.current
    fn()
      .then((data) => {
        if (gen !== genRef.current) return
        setState({ key, data, error: null })
      })
      .catch((error) => {
        if (gen !== genRef.current) return
        setState({ key, data: null, error })
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return {
    loading: state.key !== key,
    data: state.data,
    error: state.key === key ? state.error : null,
    reload: () => setTick((t) => t + 1),
    setData: (data) => {
      genRef.current += 1
      setState({ key, data, error: null })
    },
  }
}

export function formatDate(value, withTime = true) {
  if (!value) return '—'
  const d = new Date(value.endsWith?.('Z') || value.includes?.('+') ? value : `${value}Z`)
  return d.toLocaleString(undefined, withTime ? { dateStyle: 'medium', timeStyle: 'short' } : { dateStyle: 'medium' })
}

export function formatNumber(n) {
  return n == null ? '—' : Number(n).toLocaleString()
}
