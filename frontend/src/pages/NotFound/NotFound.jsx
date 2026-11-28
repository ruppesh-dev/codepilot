import { ArrowLeft } from 'lucide-react'
import Button from '@/components/Button/Button'
import './NotFound.css'

function NotFound() {
  return (
    <section className="not-found container page-enter">
      <span className="eyebrow">Error 404</span>
      <h1 className="display">
        Page <span className="accent">not found.</span>
      </h1>
      <p className="lead">The page you are looking for doesn’t exist or has moved.</p>
      <Button variant="secondary" to="/">
        <ArrowLeft strokeWidth={1.5} /> Back to home
      </Button>
    </section>
  )
}

export default NotFound
