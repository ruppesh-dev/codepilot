import { useEffect, useState } from 'react'
import { useIsLoading } from '@/services/loading'
import './GlobalLoader.css'

const SHOW_AFTER_MS = 250 // fast requests never flash the loader
const MIN_VISIBLE_MS = 450 // once shown, stay long enough not to flicker

/** Centered spinner over a blurred page. Shown whenever any (non-silent) API request is in flight. */
export function LoaderView({ label = 'Loading…' }) {
  return (
    <div className="gloader" role="status" aria-live="polite" aria-busy="true">
      <div className="gloader__card">
        <span className="gloader__ring" aria-hidden="true" />
        <span className="gloader__label">{label}</span>
      </div>
    </div>
  )
}

function GlobalLoader() {
  const loading = useIsLoading()
  const [visible, setVisible] = useState(false)
  const [shownAt, setShownAt] = useState(0)

  useEffect(() => {
    if (loading && !visible) {
      const id = setTimeout(() => {
        setShownAt(Date.now())
        setVisible(true)
      }, SHOW_AFTER_MS)
      return () => clearTimeout(id)
    }
    if (!loading && visible) {
      const id = setTimeout(() => setVisible(false), Math.max(0, MIN_VISIBLE_MS - (Date.now() - shownAt)))
      return () => clearTimeout(id)
    }
    return undefined
  }, [loading, visible, shownAt])

  return visible ? <LoaderView /> : null
}

export default GlobalLoader
