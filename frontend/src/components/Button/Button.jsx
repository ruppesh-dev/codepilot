import { Link } from 'react-router'
import './Button.css'

/**
 * Brand pill button.
 *   variant: 'primary' | 'secondary' | 'ghost' | 'on-dark'
 *   size:    'md' | 'sm'
 *   to:      renders a router <Link> instead of a <button>
 */
function Button({
  variant = 'primary',
  size = 'md',
  to,
  className = '',
  type = 'button',
  children,
  ...props
}) {
  const classes = `btn btn--${variant} btn--${size} ${className}`

  if (to) {
    return (
      <Link to={to} className={classes} {...props}>
        {children}
      </Link>
    )
  }

  return (
    <button type={type} className={classes} {...props}>
      {children}
    </button>
  )
}

export default Button
