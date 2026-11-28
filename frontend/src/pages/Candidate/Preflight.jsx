import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import {
  ArrowLeft, ArrowRight, Ban, BookOpen, Bot, Bug, Camera, CameraOff, Check, ClipboardX, Clock, Code2, Eye, Gauge, LayoutGrid,
  ListChecks, Mic, MicOff, Play, RefreshCw, Send, ShieldCheck, Timer, Trophy,
} from 'lucide-react'
import Button from '@/components/Button/Button'
import Logo from '@/components/Logo/Logo'
import ThemeToggle from '@/components/ThemeToggle/ThemeToggle'
import { Alert, Badge } from '@/components/ui/ui'
import { api } from '@/services/api'
import { clearCandidateSession, getToken } from '@/services/auth'
import { renderMarkdown } from '@/utils/markdown'
import './Preflight.css'

const SCOPE = { scope: 'candidate' }
const MIC_THRESHOLD = 0.06 // normalised speaking level that counts as "heard"
const MIC_HEARD_MS = 600 // ...sustained for this long

const MEDIA_ERRORS = {
  NotAllowedError: 'Access was blocked. Click the camera icon in your browser’s address bar, choose Allow, then try again.',
  SecurityError: 'Access was blocked by the browser. Allow this site to use the device, then try again.',
  NotFoundError: 'No device was found. Connect one and try again.',
  NotReadableError: 'The device is being used by another app. Close that app and try again.',
  OverconstrainedError: 'The device could not be started. Try another one.',
}

const FLOW = [
  { icon: Bot, title: 'Build with the AI assistant', text: 'Describe the function you need. The assistant writes code; click Apply to editor, or edit it yourself.' },
  { icon: ListChecks, title: 'Pass the public tests', text: 'Run the tests as often as you like. Refine your prompt or your code until every public test is green.' },
  { icon: Bug, title: 'Debug round (you choose when)', text: 'Once all tests pass you choose when to start the debug round. Your editor is replaced by a different program that contains a bug, and the AI assistant is switched off: find and fix it yourself.' },
  { icon: Send, title: 'Submit', text: 'Hidden tests run on your final code and your score is calculated. With several challenges, submitting unlocks the next one.' },
]

const SCORING = [
  { pts: 40, label: 'Prompt quality', text: 'Clear, specific prompts with inputs, outputs and edge cases. No pasted walls of text.' },
  { pts: 10, label: 'Prompt improvement', text: 'Each refinement should move more tests to green and target what failed.' },
  { pts: 30, label: 'Test cases', text: 'Public tests plus hidden tests (weighted double) on your final code.' },
  { pts: 20, label: 'Debug test cases', text: 'Fixing the injected bug by hand: how many debug tests pass, how quickly, and how small your fix is.' },
]

const RULES = [
  { icon: Timer, text: 'The timer starts when you press Start assessment and keeps running if you close the tab. When it reaches zero your work is submitted automatically.' },
  { icon: ClipboardX, text: 'Copy, cut, paste, right-click and drag-and-drop are disabled in the workspace. Type your code and prompts.' },
  { icon: Eye, text: 'Stay on this tab. Switching tabs or windows counts as a warning.' },
  { icon: Camera, text: 'Keep your camera and microphone on until you finish. Turning them off counts as a warning.' },
  { icon: ShieldCheck, text: 'Three warnings (tab switch or camera/mic off) logs you out automatically. Work on your own.' },
]

/** Reads the mic level every frame into the --level CSS variable of `el`; calls onHeard once speech is detected. */
function startLevelMeter(stream, el, onHeard) {
  const Ctx = window.AudioContext || window.webkitAudioContext
  if (!Ctx || !el) return () => {}
  const ctx = new Ctx()
  const analyser = ctx.createAnalyser()
  analyser.fftSize = 512
  ctx.createMediaStreamSource(stream).connect(analyser)
  const data = new Uint8Array(analyser.fftSize)
  let raf = 0
  let last = performance.now()
  let loudMs = 0
  let heard = false
  const tick = () => {
    const now = performance.now()
    analyser.getByteTimeDomainData(data)
    let sum = 0
    for (const v of data) sum += ((v - 128) / 128) ** 2
    const level = Math.min(1, Math.sqrt(sum / data.length) * 4)
    el.style.setProperty('--level', level.toFixed(3))
    loudMs = level > MIC_THRESHOLD ? loudMs + (now - last) : Math.max(0, loudMs - (now - last) / 2)
    last = now
    if (!heard && loudMs >= MIC_HEARD_MS) {
      heard = true
      onHeard()
    }
    raf = requestAnimationFrame(tick)
  }
  tick()
  return () => {
    cancelAnimationFrame(raf)
    ctx.close().catch(() => {})
  }
}

function StepHeader({ icon: Icon, kicker, title, text }) {
  return (
    <div className="pf-stage__head">
      <span className="pf-stage__icon">
        <Icon strokeWidth={1.5} />
      </span>
      <div>
        <span className="eyebrow">{kicker}</span>
        <h2 className="pf-stage__title">{title}</h2>
        {text && <p className="lead pf-stage__lead">{text}</p>}
      </div>
    </div>
  )
}

function Preflight() {
  const navigate = useNavigate()
  const videoRef = useRef(null)
  const meterRef = useRef(null)
  const streamRef = useRef(null)
  const stopMeterRef = useRef(() => {})
  const endRef = useRef(null)
  const [state, setState] = useState(null)
  const [error, setError] = useState(null)
  const [stepIdx, setStepIdx] = useState(0)
  const [direction, setDirection] = useState('forward')
  const [readToEnd, setReadToEnd] = useState(false)
  const [understood, setUnderstood] = useState(false)
  const [cam, setCam] = useState('idle') // idle | requesting | live | blocked
  const [camConfirmed, setCamConfirmed] = useState(false)
  const [mic, setMic] = useState('idle') // idle | requesting | listening | blocked
  const [micHeard, setMicHeard] = useState(false)
  const [busy, setBusy] = useState(false)
  const [leaving, setLeaving] = useState(false)

  const stopMedia = () => {
    stopMeterRef.current()
    stopMeterRef.current = () => {}
    streamRef.current?.getTracks()?.forEach((t) => t.stop())
    streamRef.current = null
  }

  useEffect(() => {
    if (!getToken('candidate')) {
      navigate('/login', { replace: true })
      return undefined
    }
    let cancelled = false
    api
      .get('/assess/session', SCOPE)
      .then((s) => {
        if (cancelled) return
        if (s.status !== 'IN_PROGRESS' || s.ready_to_start) navigate('/workspace', { replace: true })
        else setState(s)
      })
      .catch((e) => {
        if (e.status === 401 || e.status === 404) {
          clearCandidateSession()
          navigate('/login', { replace: true })
        } else setError(e.detail)
      })
    return () => {
      cancelled = true
      stopMeterRef.current()
      streamRef.current?.getTracks()?.forEach((t) => t.stop())
    }
  }, [navigate])

  const needCam = state ? state.require_webcam !== false : true
  const needMic = state ? state.require_mic !== false : true
  const steps = [
    { id: 'instructions', label: 'Instructions' },
    ...(needCam ? [{ id: 'camera', label: 'Camera' }] : []),
    ...(needMic ? [{ id: 'mic', label: 'Microphone' }] : []),
    { id: 'start', label: 'Start' },
  ]
  const step = steps[stepIdx]?.id

  // "Read to the end": the acknowledgement unlocks once the bottom of the instructions has been on screen.
  useEffect(() => {
    if (step !== 'instructions' || readToEnd || !endRef.current) return undefined
    const io = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && setReadToEnd(true), { threshold: 0.6 })
    io.observe(endRef.current)
    return () => io.disconnect()
  }, [step, readToEnd, state])

  function go(delta) {
    stopMedia()
    setCam((c) => (c === 'live' || c === 'requesting' ? 'idle' : c))
    setMic((m) => (m === 'listening' || m === 'requesting' ? 'idle' : m))
    setError(null)
    setDirection(delta > 0 ? 'forward' : 'back')
    setStepIdx((i) => Math.min(steps.length - 1, Math.max(0, i + delta)))
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  async function startCamera() {
    setError(null)
    setCam('requesting')
    setCamConfirmed(false)
    try {
      stopMedia()
      const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false })
      streamRef.current = stream
      if (videoRef.current) {
        videoRef.current.srcObject = stream
        await videoRef.current.play().catch(() => {})
      }
      setCam('live')
    } catch (err) {
      setError(MEDIA_ERRORS[err?.name] ?? 'Could not start your camera. Allow access in the browser and try again.')
      setCam('blocked')
    }
  }

  async function startMic() {
    setError(null)
    setMic('requesting')
    setMicHeard(false)
    try {
      stopMedia()
      const stream = await navigator.mediaDevices.getUserMedia({ video: false, audio: true })
      streamRef.current = stream
      stopMeterRef.current = startLevelMeter(stream, meterRef.current, () => setMicHeard(true))
      setMic('listening')
    } catch (err) {
      setError(MEDIA_ERRORS[err?.name] ?? 'Could not start your microphone. Allow access in the browser and try again.')
      setMic('blocked')
    }
  }

  async function startAssessment() {
    setBusy(true)
    setError(null)
    try {
      await api.post('/assess/ready', { webcam_ok: !needCam || camConfirmed, mic_ok: !needMic || micHeard }, SCOPE)
      stopMedia()
      setLeaving(true) // fade the page out, then enter the workspace
      setTimeout(() => navigate('/workspace', { replace: true }), 280)
    } catch (e) {
      setError(e.detail || 'Could not start.')
      setBusy(false)
    }
  }

  if (!state) {
    return (
      <div className="pf">
        <header className="pf-head container">
          <Logo height={18} />
          <ThemeToggle />
        </header>
        <main className="pf-main container">
          {error ? <Alert tone="danger">{error}</Alert> : <div className="pf-skeleton pf-skeleton--tall" aria-busy="true" />}
        </main>
      </div>
    )
  }

  const totalMin = state.challenges.reduce((s, c) => s + (c.duration_min || 0), 0)
  const camOk = !needCam || camConfirmed
  const micOk = !needMic || micHeard

  return (
    <div className={`pf ${leaving ? 'pf--leaving' : ''}`}>
      <header className="pf-head container">
        <div className="pf-head__brand">
          <Logo height={18} />
          <span className="pf-head__product">CodePilot</span>
        </div>
        <ThemeToggle />
      </header>

      <main className="pf-main container">
        <div className="pf-intro page-enter">
          <div>
            <span className="eyebrow">{state.org_name} · before you start</span>
            <h1 className="pf-title">{state.assessment_name}</h1>
          </div>
          <ol className="pf-steps" aria-label="Progress" style={{ '--count': steps.length }}>
            {steps.map((s, i) => (
              <li key={s.id} className={`pf-step ${i < stepIdx ? 'pf-step--done' : i === stepIdx ? 'pf-step--active' : ''}`}>
                <span className="pf-step__n">{i < stepIdx ? <Check strokeWidth={2.2} /> : i + 1}</span>
                <span className="pf-step__label">{s.label}</span>
              </li>
            ))}
            <span className="pf-steps__line" style={{ '--progress': stepIdx / (steps.length - 1) }} aria-hidden="true" />
          </ol>
        </div>

        <div key={step} className={`pf-stage pf-stage--${direction}`}>
          {/* ---------------- 1. instructions ---------------- */}
          {step === 'instructions' && (
            <section className="pf-card pf-card--wide">
              <StepHeader icon={BookOpen} kicker="Step 1" title="How this assessment works" text="Please read everything below. It takes about two minutes and explains exactly how you are scored." />

              <div className="pf-section" style={{ '--i': 0 }}>
                <h3 className="pf-section__title">
                  <Clock strokeWidth={1.5} /> What you will do
                </h3>
                <div className="pf-facts">
                  <div className="pf-fact">
                    <span className="pf-fact__v">{state.challenge_count}</span>
                    <span className="pf-fact__l">coding challenge{state.challenge_count === 1 ? '' : 's'}</span>
                  </div>
                  <div className="pf-fact">
                    <span className="pf-fact__v">{totalMin}</span>
                    <span className="pf-fact__l">minutes in total</span>
                  </div>
                </div>
                <ol className="pf-challenges">
                  {state.challenges.map((c, i) => (
                    <li key={c.order_index} className="pf-challenge" style={{ '--i': i }}>
                      <span className="pf-challenge__n">{i + 1}</span>
                      <div className="pf-challenge__body">
                        <strong>{c.title}</strong>
                        <span className="subtle">
                          {c.difficulty} · {c.language_label}
                        </span>
                      </div>
                      <Badge tone="neutral">
                        <Clock strokeWidth={1.5} className="pf-inline-icon" /> {c.duration_min} min
                      </Badge>
                    </li>
                  ))}
                </ol>
                {state.instructions && <div className="markdown pf-instructions" dangerouslySetInnerHTML={{ __html: renderMarkdown(state.instructions) }} />}
              </div>

              <div className="pf-section" style={{ '--i': 1 }}>
                <h3 className="pf-section__title">
                  <Code2 strokeWidth={1.5} /> How each challenge works
                </h3>
                <ol className="pf-flow">
                  {FLOW.map(({ icon: Icon, title, text }, i) => (
                    <li key={title} className="pf-flow__item" style={{ '--i': i }}>
                      <span className="pf-flow__n">
                        <Icon strokeWidth={1.5} />
                      </span>
                      <div>
                        <strong>{title}</strong>
                        <p>{text}</p>
                      </div>
                    </li>
                  ))}
                </ol>
              </div>

              <div className="pf-section" style={{ '--i': 2 }}>
                <h3 className="pf-section__title">
                  <Gauge strokeWidth={1.5} /> The AI assistant and your token budget
                </h3>
                <ul className="pf-bullets">
                  <li>Every prompt uses tokens from a fixed budget. The Token budget panel shows what is left, and warns you at 70% and 90%.</li>
                  <li>If the budget runs out, the AI chat is disabled. You can still edit, run tests and submit.</li>
                  <li>The AI assistant is available in the build round only. It is switched off in the debug round.</li>
                  <li>Be specific: name the function, describe inputs and outputs, mention edge cases, and quote the failing test. Short, targeted prompts score best.</li>
                  <li>Live hints under &quot;Prompt efficiency&quot; tell you when a prompt is wasteful, for example a repeated or overly long prompt.</li>
                </ul>
              </div>

              <div className="pf-section" style={{ '--i': 3 }}>
                <h3 className="pf-section__title">
                  <Trophy strokeWidth={1.5} /> How you are scored (100 points)
                </h3>
                <div className="pf-scoring">
                  {SCORING.map((s, i) => (
                    <div key={s.label} className="pf-score" style={{ '--i': i }}>
                      <span className="pf-score__pts">{s.pts}</span>
                      <strong>{s.label}</strong>
                      <p>{s.text}</p>
                    </div>
                  ))}
                </div>
              </div>

              <div className="pf-section" style={{ '--i': 4 }}>
                <h3 className="pf-section__title">
                  <LayoutGrid strokeWidth={1.5} /> Your workspace
                </h3>
                <ul className="pf-bullets">
                  <li>Panels: problem, AI assistant, code editor, tests, token budget and tips. Minimize any panel or maximize it to full screen; press Esc to restore.</li>
                  <li>Your code is saved automatically every few seconds.</li>
                  <li>When you start the debug round, your editor is replaced by a different program that contains a bug and the AI assistant is switched off for that round. You cannot go back to the earlier code.</li>
                  <li>Use the sun/moon button for light or dark mode at any time.</li>
                </ul>
              </div>

              <div className="pf-section" style={{ '--i': 5 }}>
                <h3 className="pf-section__title">
                  <ShieldCheck strokeWidth={1.5} /> Rules and integrity
                </h3>
                <ul className="pf-rules">
                  {RULES.map(({ icon: Icon, text }) => (
                    <li key={text}>
                      <Icon strokeWidth={1.5} aria-hidden="true" />
                      <span>{text}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <div ref={endRef} className="pf-ack">
                <label className={`pf-ack__box ${readToEnd ? '' : 'pf-ack__box--locked'}`}>
                  <input type="checkbox" checked={understood} disabled={!readToEnd} onChange={(e) => setUnderstood(e.target.checked)} />
                  <span>I have read and understood how the assessment works, how I am scored, and the rules.</span>
                </label>
                <div className="pf-nav">
                  <span className="subtle">{readToEnd ? 'Next: camera test' : 'Scroll to the end to continue'}</span>
                  <Button onClick={() => go(1)} disabled={!understood}>
                    Continue <ArrowRight strokeWidth={1.5} />
                  </Button>
                </div>
              </div>
            </section>
          )}

          {/* ---------------- 2. camera ---------------- */}
          {step === 'camera' && (
            <section className="pf-card pf-card--device">
              <StepHeader icon={Camera} kicker={`Step ${stepIdx + 1}`} title="Camera test" text="Start your camera and check that your face is clearly visible and well lit." />
              <div className={`pf-video pf-video--${cam}`}>
                <video ref={videoRef} muted playsInline autoPlay className="pf-video__el" aria-label="Your camera preview" />
                {cam !== 'live' && (
                  <div className="pf-video__placeholder">
                    {cam === 'blocked' ? <CameraOff strokeWidth={1.25} /> : <Camera strokeWidth={1.25} />}
                    <span>{cam === 'requesting' ? 'Waiting for your permission…' : cam === 'blocked' ? 'Camera is not available' : 'Your camera preview appears here'}</span>
                  </div>
                )}
                {cam === 'live' && (
                  <span className="pf-live">
                    <span className="pf-live__dot" /> Live
                  </span>
                )}
                {camConfirmed && (
                  <span className="pf-ok">
                    <Check strokeWidth={2.2} /> Camera works
                  </span>
                )}
              </div>
              {error && (
                <Alert tone="danger" onClose={() => setError(null)}>
                  <Ban strokeWidth={1.5} className="pf-inline-icon" /> {error}
                </Alert>
              )}
              <div className="pf-device-actions">
                {cam !== 'live' && (
                  <Button onClick={startCamera} disabled={cam === 'requesting'}>
                    {cam === 'blocked' ? <RefreshCw strokeWidth={1.5} /> : <Camera strokeWidth={1.5} />}
                    {cam === 'requesting' ? 'Waiting for permission…' : cam === 'blocked' ? 'Try again' : 'Start camera test'}
                  </Button>
                )}
                {cam === 'live' && !camConfirmed && (
                  <div className="pf-question">
                    <span>Can you see yourself clearly?</span>
                    <div className="row">
                      <Button variant="ghost" size="sm" onClick={startCamera}>
                        <RefreshCw strokeWidth={1.5} /> Restart camera
                      </Button>
                      <Button size="sm" onClick={() => setCamConfirmed(true)}>
                        <Check strokeWidth={1.5} /> Yes, I can see myself
                      </Button>
                    </div>
                  </div>
                )}
              </div>
              <div className="pf-nav">
                <Button variant="ghost" onClick={() => go(-1)}>
                  <ArrowLeft strokeWidth={1.5} /> Back
                </Button>
                <Button onClick={() => go(1)} disabled={!camConfirmed}>
                  Continue <ArrowRight strokeWidth={1.5} />
                </Button>
              </div>
            </section>
          )}

          {/* ---------------- 3. microphone ---------------- */}
          {step === 'mic' && (
            <section className="pf-card pf-card--device">
              <StepHeader icon={Mic} kicker={`Step ${stepIdx + 1}`} title="Microphone test" text="Start your microphone and say a sentence out loud, for example: “Hello, I am ready to start.”" />
              <div className={`pf-mic pf-mic--${mic} ${micHeard ? 'pf-mic--heard' : ''}`} ref={meterRef}>
                <span className="pf-mic__orb">
                  {mic === 'blocked' ? <MicOff strokeWidth={1.5} /> : micHeard ? <Check strokeWidth={2} /> : <Mic strokeWidth={1.5} />}
                </span>
                <div className="pf-mic__bars" aria-hidden="true">
                  {Array.from({ length: 24 }, (_, i) => (
                    <span key={i} style={{ '--h': (0.35 + 0.65 * Math.abs(Math.sin(i * 1.7 + 0.4))).toFixed(2) }} />
                  ))}
                </div>
                <p className="pf-mic__status">
                  {mic === 'idle' && 'Press Start microphone test, then speak.'}
                  {mic === 'requesting' && 'Waiting for your permission…'}
                  {mic === 'listening' && !micHeard && 'Listening… say something out loud.'}
                  {micHeard && 'We can hear you. Your microphone works.'}
                  {mic === 'blocked' && 'Microphone is not available.'}
                </p>
              </div>
              {error && (
                <Alert tone="danger" onClose={() => setError(null)}>
                  <Ban strokeWidth={1.5} className="pf-inline-icon" /> {error}
                </Alert>
              )}
              <div className="pf-device-actions">
                {(mic === 'idle' || mic === 'requesting' || mic === 'blocked') && (
                  <Button onClick={startMic} disabled={mic === 'requesting'}>
                    {mic === 'blocked' ? <RefreshCw strokeWidth={1.5} /> : <Mic strokeWidth={1.5} />}
                    {mic === 'requesting' ? 'Waiting for permission…' : mic === 'blocked' ? 'Try again' : 'Start microphone test'}
                  </Button>
                )}
                {mic === 'listening' && !micHeard && <span className="subtle">Not picking you up? Check the microphone is not muted and is the one selected in your browser.</span>}
              </div>
              <div className="pf-nav">
                <Button variant="ghost" onClick={() => go(-1)}>
                  <ArrowLeft strokeWidth={1.5} /> Back
                </Button>
                <Button onClick={() => go(1)} disabled={!micHeard}>
                  Continue <ArrowRight strokeWidth={1.5} />
                </Button>
              </div>
            </section>
          )}

          {/* ---------------- 4. start ---------------- */}
          {step === 'start' && (
            <section className="pf-card pf-card--device">
              <StepHeader icon={Play} kicker="Ready" title="You are all set" text="When you press Start, the timer begins and the workspace opens." />
              <ul className="pf-checklist">
                {[
                  { ok: understood, label: 'Instructions read and understood' },
                  ...(needCam ? [{ ok: camOk, label: 'Camera works' }] : []),
                  ...(needMic ? [{ ok: micOk, label: 'Microphone works' }] : []),
                ].map((c, i) => (
                  <li key={c.label} className={c.ok ? 'pf-checklist--ok' : ''} style={{ '--i': i }}>
                    <span className="pf-checklist__icon">{c.ok ? <Check strokeWidth={2.2} /> : <Ban strokeWidth={1.5} />}</span>
                    {c.label}
                  </li>
                ))}
              </ul>
              <div className="pf-summary">
                <span>
                  <Clock strokeWidth={1.5} className="pf-inline-icon" /> {totalMin} minutes
                </span>
                <span>
                  <ListChecks strokeWidth={1.5} className="pf-inline-icon" /> {state.challenge_count} challenge{state.challenge_count === 1 ? '' : 's'}
                </span>
              </div>
              {error && <Alert tone="danger">{error}</Alert>}
              <Button onClick={startAssessment} disabled={busy || !understood || !camOk || !micOk} className="pf-start">
                <Play strokeWidth={1.5} /> {busy ? 'Starting…' : 'Start assessment'}
              </Button>
              <div className="pf-nav pf-nav--center">
                <Button variant="ghost" size="sm" onClick={() => go(-1)} disabled={busy}>
                  <ArrowLeft strokeWidth={1.5} /> Back
                </Button>
              </div>
            </section>
          )}
        </div>
      </main>
    </div>
  )
}

export default Preflight
