import { ChevronUp, Maximize2, Minimize2 } from 'lucide-react'
import './Panel.css'

/**
 * Workspace panel with a header bar. The body can be minimized (header stays, body collapses) and/or maximized
 * (the panel fills the whole work area; every other panel fades out). Sizing animation is done by the parent grid.
 *
 *   collapsed / maximized / hidden  state (owned by the parent)
 *   canMinimize / canMaximize       which controls this panel offers
 *   meta     small text next to the title (always visible)      summary  shown only while minimized
 *   actions  header controls shown while expanded (e.g. "Run tests")
 */
function Panel({
  id,
  title,
  icon: Icon,
  meta,
  summary,
  tone,
  actions,
  className = '',
  collapsed = false,
  maximized = false,
  hidden = false,
  canMinimize = true,
  canMaximize = true,
  onMinimize,
  onMaximize,
  children,
}) {
  const cls = [
    'panel',
    `panel--${id}`,
    collapsed && 'panel--collapsed',
    maximized && 'panel--maximized',
    hidden && 'panel--hidden',
    tone && tone !== 'normal' && `panel--tone-${tone}`,
    className,
  ]
    .filter(Boolean)
    .join(' ')

  return (
    <section className={cls} inert={hidden} aria-hidden={hidden || undefined} aria-label={title}>
      <header className="panel__bar" onClick={() => collapsed && canMinimize && onMinimize?.()}>
        <div className="panel__title">
          {Icon && <Icon strokeWidth={1.5} aria-hidden="true" />}
          <span className="panel__name">{title}</span>
          {meta && <span className="panel__meta">{meta}</span>}
          {summary && <span className="panel__summary">{summary}</span>}
        </div>
        <div className="panel__tools" onClick={(e) => e.stopPropagation()}>
          {!collapsed && actions}
          {canMaximize && !collapsed && (
            <button
              type="button"
              className="panel__btn panel__btn--max"
              onClick={onMaximize}
              aria-label={maximized ? `Restore ${title}` : `Maximize ${title}`}
              title={maximized ? 'Restore size (Esc)' : 'Maximize'}
            >
              {maximized ? <Minimize2 strokeWidth={1.5} /> : <Maximize2 strokeWidth={1.5} />}
            </button>
          )}
          {canMinimize && (
            <button
              type="button"
              className="panel__btn panel__btn--min"
              onClick={onMinimize}
              aria-label={collapsed ? `Expand ${title}` : `Minimize ${title}`}
              title={collapsed ? 'Expand' : 'Minimize'}
            >
              <ChevronUp strokeWidth={1.5} />
            </button>
          )}
        </div>
      </header>
      <div className="panel__body" inert={collapsed}>
        {children}
      </div>
    </section>
  )
}

export default Panel
