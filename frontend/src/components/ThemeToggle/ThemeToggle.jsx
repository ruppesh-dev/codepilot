import { Moon, Sun } from 'lucide-react'
import { useTheme } from '@/hooks/useTheme'
import './ThemeToggle.css'

/** Light/dark switch. Shows the icon of the mode you would switch TO. `variant="on-dark"` for the dark sidebar. */
function ThemeToggle({ variant = 'default' }) {
  const { theme, toggle } = useTheme()
  const next = theme === 'dark' ? 'light' : 'dark'
  return (
    <button
      type="button"
      className={`theme-toggle ${variant === 'on-dark' ? 'theme-toggle--on-dark' : ''}`}
      onClick={toggle}
      aria-label={`Switch to ${next} mode`}
      title={`Switch to ${next} mode`}
    >
      {theme === 'dark' ? <Sun strokeWidth={1.5} /> : <Moon strokeWidth={1.5} />}
    </button>
  )
}

export default ThemeToggle
