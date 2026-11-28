// Layout maths for the candidate workspace panels (kept pure so it can be tested without a browser).
//
// The workspace is 3 columns; each column is a 2-row grid. Every track is written as `minmax(<px>, <n>fr)`
// so that when a panel is minimized / maximized the browser can ANIMATE grid-template-* between states
// (same number of tracks, same unit types) instead of snapping.

export const PANELS = {
  // Chat is the primary left-column surface — give it more height than the problem statement.
  problem: { col: 'left', minPx: 100, weight: 0.55, minimize: true, maximize: true },
  chat: { col: 'left', minPx: 280, weight: 1.45, minimize: true, maximize: true },
  editor: { col: 'mid', minPx: 240, weight: 1.5, minimize: false, maximize: true },
  tests: { col: 'mid', minPx: 140, weight: 1, minimize: true, maximize: true },
  meter: { col: 'right', minPx: 310, weight: 0, minimize: true, maximize: false },
  history: { col: 'right', minPx: 120, weight: 1, minimize: true, maximize: false },
}

export const HEAD_PX = 46 // height of a minimized panel (header bar only)
const GAP_PX = 16
const COLS = ['left', 'mid', 'right']
const BASE_COLS = { left: 'minmax(300px, 1fr)', mid: 'minmax(320px, 1.3fr)', right: 'minmax(280px, 0.62fr)' }
const NARROW_COL = 'minmax(260px, 0.01fr)' // every panel in the column is minimized
const HIDDEN_TRACK = 'minmax(0px, 0fr)'
export const DESKTOP_QUERY = '(min-width: 1101px)'

const panelsOf = (col) => Object.keys(PANELS).filter((id) => PANELS[id].col === col)

/** CSS custom properties consumed by .ws__grid / .ws__col (see Candidate.css). */
export function layoutVars({ collapsed = {}, maxed = null }) {
  const maxCol = maxed ? PANELS[maxed].col : null
  const isMin = (id) => PANELS[id].minimize && !!collapsed[id]
  const vars = {}

  const cols = COLS.map((col) => {
    const ids = panelsOf(col)
    const focused = maxCol === col
    vars[`--rows-${col}`] = ids
      .map((id) => {
        const p = PANELS[id]
        if (focused) return id === maxed ? `minmax(${p.minPx}px, 1fr)` : HIDDEN_TRACK
        if (isMin(id)) return `minmax(${HEAD_PX}px, 0fr)`
        return `minmax(${p.minPx}px, ${p.weight}fr)`
      })
      .join(' ')
    vars[`--rgap-${col}`] = focused ? '0px' : `${GAP_PX}px`
    if (maxCol) return focused ? 'minmax(0px, 1fr)' : HIDDEN_TRACK
    return ids.every(isMin) ? NARROW_COL : BASE_COLS[col]
  })

  vars['--cols'] = cols.join(' ')
  vars['--cgap'] = maxCol ? '0px' : `${GAP_PX}px`
  return vars
}

// Minimized panels are remembered between visits; maximized state is intentionally not persisted.
const STORE_KEY = 'aca.ws.panels'

export function loadCollapsed() {
  try {
    const raw = JSON.parse(localStorage.getItem(STORE_KEY) ?? '{}')
    return raw && typeof raw === 'object' ? raw : {}
  } catch {
    return {}
  }
}

export function saveCollapsed(collapsed) {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(collapsed))
  } catch {
    /* storage unavailable */
  }
}
