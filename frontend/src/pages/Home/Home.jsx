import { useRef } from 'react'
import { useSearchParams } from 'react-router'
import { ArrowRight, Bug, Gauge, Sparkles } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import logoUrl from '@/assets/brand/codepilot-logo.png'
import './Home.css'

const POINTS = [
  { icon: Sparkles, text: 'Build with an AI pair-programmer' },
  { icon: Bug, text: 'Find and fix an injected bug' },
  { icon: Gauge, text: 'Scored on results and token-smart prompting' },
]

/** Living logo: floats, glows, and leans toward the pointer (CSS vars --tx/--ty drive the tilt). */
function LiveLogo() {
  const ref = useRef(null)
  const onMove = (e) => {
    const el = ref.current
    if (!el) return
    const r = el.getBoundingClientRect()
    const x = (e.clientX - (r.left + r.width / 2)) / (window.innerWidth / 2)
    const y = (e.clientY - (r.top + r.height / 2)) / (window.innerHeight / 2)
    el.style.setProperty('--tx', Math.max(-1, Math.min(1, x)).toFixed(3))
    el.style.setProperty('--ty', Math.max(-1, Math.min(1, y)).toFixed(3))
  }
  const onLeave = () => {
    ref.current?.style.setProperty('--tx', '0')
    ref.current?.style.setProperty('--ty', '0')
  }
  return (
    <div className="livelogo" ref={ref} onPointerMove={onMove} onPointerLeave={onLeave} aria-hidden="true">
      <span className="livelogo__glow" />
      <span className="livelogo__orbit livelogo__orbit--a"><i /></span>
      <span className="livelogo__orbit livelogo__orbit--b"><i /></span>
      <span className="livelogo__tilt">
        <img className="livelogo__img" src={logoUrl} alt="" draggable="false" />
      </span>
    </div>
  )
}

/** The one landing page. "Get started" leads to the candidate sign-in; the invite token (if any) is carried along. */
function Home() {
  const [params] = useSearchParams()
  const invite = params.get('invite')
  const info = useAsync(() => (invite ? api.get(`/assess/invite/${invite}`) : Promise.resolve(null)), [invite])
  const d = info.data

  return (
    <section className="hero">
      <div className="container hero__inner">
        <div className="hero__copy on-ocean">
        <span className="eyebrow">CodePilot</span>
        <h1 className="display hero__title">
          Show how you <span className="accent">work with AI.</span>
        </h1>
        <p className="lead hero__lead">
          Prompt an AI assistant to write code, run the tests, debug a bug we introduce, and get scored on your results and how wisely you
          use your tokens.
        </p>

        {d && (
          <p className="hero__invite">
            <strong>{d.org_name}</strong> invited you to <strong>{d.assessment_name}</strong>.
          </p>
        )}
        {info.error && <Alert tone="danger">This invitation link is not valid. Check the link in your email.</Alert>}

        <div className="hero__cta">
          <Button size="lg" to={invite ? `/login?invite=${encodeURIComponent(invite)}` : '/login'}>
            Get started <ArrowRight strokeWidth={1.5} />
          </Button>
        </div>

        <ul className="hero__points">
          {POINTS.map(({ icon: Icon, text }) => (
            <li key={text}>
              <Icon strokeWidth={1.5} aria-hidden="true" />
              <span>{text}</span>
            </li>
          ))}
        </ul>
        </div>
        <LiveLogo />
      </div>
    </section>
  )
}

export default Home
