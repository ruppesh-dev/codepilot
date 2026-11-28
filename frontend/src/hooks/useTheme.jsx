/* eslint-disable react-refresh/only-export-components -- provider and hook live together */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

const STORAGE_KEY = 'aca.theme'
const ThemeContext = createContext({ theme: 'light', toggle: () => {} })

// index.html already applied the saved theme to <html data-theme> before first paint; start from that.
function initialTheme() {
  return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light'
}

export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(initialTheme)

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    try {
      localStorage.setItem(STORAGE_KEY, theme)
    } catch {
      /* storage unavailable: the choice just won't persist */
    }
  }, [theme])

  const toggle = useCallback(() => {
    // Briefly enable colour transitions everywhere so the switch cross-fades instead of flashing.
    const root = document.documentElement
    root.classList.add('theme-anim')
    window.setTimeout(() => root.classList.remove('theme-anim'), 450)
    setTheme((t) => (t === 'dark' ? 'light' : 'dark'))
  }, [])
  const value = useMemo(() => ({ theme, toggle }), [theme, toggle])
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

export function useTheme() {
  return useContext(ThemeContext)
}
