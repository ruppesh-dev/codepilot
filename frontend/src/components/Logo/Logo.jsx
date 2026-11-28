import { useTheme } from '@/hooks/useTheme'
import './Logo.css'

/**
 * Hexaware logo. Brand rule (p.10): only blue, white or black. Never stretch, rotate,
 * recolor or add effects.
 *
 * variant="auto" (default) picks blue on light and white on dark; or pass 'blue' | 'white' | 'black'.
 * Official SVGs live in src/assets/brand/ as hexaware-logo-{blue,white,black}.svg.
 */
const files = import.meta.glob('../../assets/brand/hexaware-logo-*.svg', {
  eager: true,
  query: '?url',
  import: 'default',
})

function Logo({ variant = 'auto', height = 20, className = '' }) {
  const { theme } = useTheme()
  const resolved = variant === 'auto' ? (theme === 'dark' ? 'white' : 'blue') : variant
  const src = files[`../../assets/brand/hexaware-logo-${resolved}.svg`]

  if (src) {
    return <img src={src} alt="Hexaware" className={`logo ${className}`} style={{ height, width: 'auto' }} />
  }

  return (
    <span
      className={`logo logo--text logo--${resolved} ${className}`}
      style={{ fontSize: height }}
      title="Placeholder: add the official logo SVG to src/assets/brand/"
    >
      HEXAWARE
    </span>
  )
}

export default Logo
