import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { AlertTriangle, ArrowRight, Bug, CheckCircle2, ChevronDown, FileCode2, FileText, Gauge, HelpCircle, History, ListChecks, Lock, Play, Send, ShieldAlert, Sparkles, Upload, XCircle } from 'lucide-react'
import Button from '@/components/Button/Button'
import Logo from '@/components/Logo/Logo'
import Panel from '@/components/Panel/Panel'
import ThemeToggle from '@/components/ThemeToggle/ThemeToggle'
import { Alert, Badge, Loading, Modal, Progress, formatNumber } from '@/components/ui/ui'
import { useAssessmentGuard } from '@/hooks/useAssessmentGuard'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { api } from '@/services/api'
import { clearCandidateSession, getToken } from '@/services/auth'
import { renderMarkdown } from '@/utils/markdown'
import { DESKTOP_QUERY, PANELS, layoutVars, loadCollapsed, saveCollapsed } from './panelLayout'
import ProctorMonitor from './ProctorMonitor'
import './Candidate.css'

const SCOPE = { scope: 'candidate' }

// The editor (Monaco) is a big chunk: load it only when the workspace opens, with a shimmer meanwhile.
const CodeEditor = lazy(() => import('@/components/CodeEditor/CodeEditor'))

const GUARD_MESSAGES = {
  COPY: 'Copying is disabled during this assessment.',
  CUT: 'Cutting is disabled during this assessment.',
  PASTE: 'Pasting is disabled during this assessment. Type your code and prompts.',
  CONTEXT_MENU: 'The right-click menu is disabled during this assessment.',
  DRAG: 'Drag and drop is disabled during this assessment.',
  PRINT: 'Printing is disabled during this assessment.',
  SHORTCUT: 'That shortcut is disabled during this assessment.',
  DEVTOOLS: 'Developer tools detected. This is recorded for the evaluator.',
}

function secondsLeft(deadline) {
  if (!deadline) return 0
  const end = new Date(/(?:Z|[+-]\d{2}:\d{2})$/i.test(deadline) ? deadline : `${deadline}Z`).getTime()
  return Math.max(0, Math.ceil((end - Date.now()) / 1000))
}

function useCountdown(deadline) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!deadline) return undefined
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [deadline])
  void now
  return secondsLeft(deadline)
}

function fmtTime(sec) {
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

const METER_BADGE = { normal: 'info', warning: 'warning', critical: 'danger', exhausted: 'danger' }
const METER_TONE = { normal: 'accent', warning: 'warning', critical: 'danger', exhausted: 'danger' }

/** Body of the "Token budget" panel (the panel header carries the title and level badge). */
function TokenMeter({ meter, estimate }) {
  const pct = Math.round(meter.ratio * 100)
  const series = meter.series
  const w = 200
  const h = 36
  const maxTok = Math.max(1, ...series.map((s) => s.tokens))
  return (
    <div className="meter">
      <div className="meter__numbers">
        <span className="meter__big">{formatNumber(meter.remaining)}</span>
        <span className="subtle">left of {formatNumber(meter.budget)}</span>
      </div>
      <Progress value={pct} tone={METER_TONE[meter.level]} />
      <div className="meter__row">
        <span>{pct}% used</span>
        {estimate > 0 && <span className="subtle">this prompt ≈ {estimate} tokens</span>}
      </div>
      <div className="meter__stats">
        <div>
          <span className="meter__stat-v">{formatNumber(meter.saved)}</span>
          <span className="meter__stat-l">saved by context reduction</span>
        </div>
        <div>
          <span className="meter__stat-v">{formatNumber(meter.cached)}</span>
          <span className="meter__stat-l">cached tokens</span>
        </div>
      </div>
      {series.length > 0 && (
        <svg viewBox={`0 0 ${w} ${h}`} className="meter__spark" role="img" aria-label="Tokens per request">
          {series.map((s, i) => {
            const bw = Math.min(14, Math.max(4, w / series.length - 3))
            const bh = Math.max(2, (s.tokens / maxTok) * h)
            return <rect key={s.seq} x={i * (w / series.length)} y={h - bh} width={bw} height={bh} rx="1" fill={s.phase === 'DEBUG' ? 'var(--warning)' : 'var(--chart-1)'} />
          })}
        </svg>
      )}
    </div>
  )
}

function TestList({ title, tests, results }) {
  const byName = useMemo(() => Object.fromEntries((results ?? []).map((r) => [r.name, r])), [results])
  return (
    <div className="tests">
      <h4>{title}</h4>
      <ul>
        {tests.map((t) => {
          const r = byName[t.name]
          return (
            <li key={t.id ?? t.name} className={`test ${r ? (r.passed ? 'test--pass' : 'test--fail') : ''}`}>
              <div className="test__head">
                {r ? r.passed ? <CheckCircle2 strokeWidth={1.5} /> : <XCircle strokeWidth={1.5} /> : <span className="test__dot" />}
                <span className="mono">{t.name}</span>
              </div>
              <div className="test__sample">
                <div><span className="subtle">Sample input (arguments)</span><pre>{JSON.stringify(t.args, null, 2)}</pre></div>
                <div><span className="subtle">Expected output</span><pre>{JSON.stringify(t.expected, null, 2)}</pre></div>
              </div>
              {r && !r.passed && (
                <div className="test__detail mono">
                  {r.error ? <span>{r.error}</span> : (<><span>expected {JSON.stringify(r.expected)}</span><span>actual {JSON.stringify(r.actual)}</span></>)}
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function CustomInputRunner({ code, entrypoint, canRun, disabled, onSessionExpired }) {
  const [input, setInput] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [running, setRunning] = useState(false)

  async function run(e) {
    e.preventDefault()
    if (running || disabled || !canRun) return
    setError(null)
    setResult(null)
    setRunning(true)
    try {
      const args = JSON.parse(input)
      if (!Array.isArray(args)) {
        setError('Enter a JSON array of function arguments, such as [5] or [[1, 2, 3]].')
        return
      }
      const response = await api.post('/assess/run-custom', { code, args }, SCOPE)
      if (response.error) setError(response.error)
      else setResult(response)
    } catch (err) {
      setError(err instanceof SyntaxError ? 'Invalid JSON. Enter a JSON array of function arguments.' : err.detail || 'Could not run your custom input.')
      if (err.status === 409) onSessionExpired()
    } finally {
      setRunning(false)
    }
  }

  return (
    <section className="custom-runner" aria-label="Custom input">
      <h4>Try your own input</h4>
      <p className="subtle">Arguments for {entrypoint}, as a JSON array. For one list argument, use [[1, 2, 3]]. Custom runs do not count toward your score or unlock debugging.</p>
      <form onSubmit={run}>
        <label htmlFor="custom-test-input">Your input</label>
        <textarea
          id="custom-test-input"
          className="input mono"
          rows={3}
          maxLength={8000}
          placeholder="[5]"
          value={input}
          onChange={(e) => { setInput(e.target.value); setResult(null); setError(null) }}
          disabled={running || disabled || !canRun}
        />
        <Button size="sm" type="submit" disabled={running || disabled || !canRun || !input.trim()}>
          <Play strokeWidth={1.5} /> {running ? 'Running...' : 'Run custom input'}
        </Button>
      </form>
      {!canRun && <p className="subtle">Custom input execution is not available for this language on the server right now.</p>}
      {error && <Alert tone="danger">{error}</Alert>}
      {result && (
        <div className="custom-runner__output" role="status">
          <span className="subtle">Output from your last custom run</span>
          <pre className="mono">{JSON.stringify(result.actual, null, 2)}</pre>
        </div>
      )}
    </section>
  )
}

function Workspace() {
  const navigate = useNavigate()
  const [state, setState] = useState(null)
  const [code, setCode] = useState('')
  const [prompt, setPrompt] = useState('')
  const [chat, setChat] = useState([])
  const [assistantView, setAssistantView] = useState('coding')
  const [helpQuestion, setHelpQuestion] = useState('')
  const [helpMessages, setHelpMessages] = useState([])
  const [helpBusy, setHelpBusy] = useState(false)
  const [helpError, setHelpError] = useState(null)
  const [lastRun, setLastRun] = useState(null)
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const [warning, setWarning] = useState(null)
  const [saveState, setSaveState] = useState('saved') // saved | saving | offline
  const warnedAt = useRef(new Set())
  const [bugModal, setBugModal] = useState(null)
  const [passModal, setPassModal] = useState(null) // run result shown when every public test passes
  const [confirmSubmit, setConfirmSubmit] = useState(false)
  const [result, setResult] = useState(null)
  const chatEnd = useRef(null)
  const helpChatEnd = useRef(null)
  const [savedCode, setSavedCode] = useState('')
  const remaining = useCountdown(state?.deadline_at)
  const estimate = Math.ceil(prompt.length / 4)

  // Strict mode: copy / cut / paste / right-click / drag / print / devtools shortcuts are blocked and recorded.
  const [guardNotice, setGuardNotice] = useState(null)
  const noticeTimer = useRef(null)
  const lastLogged = useRef({})
  const reportViolation = useCallback((type, meta = {}) => {
    setGuardNotice({ id: Date.now(), text: GUARD_MESSAGES[type] ?? 'That action is disabled during this assessment.' })
    clearTimeout(noticeTimer.current)
    noticeTimer.current = setTimeout(() => setGuardNotice(null), 2800)
    const now = Date.now()
    if (now - (lastLogged.current[type] ?? 0) > 1500) {
      lastLogged.current[type] = now // log each kind at most every 1.5s so a held-down key does not flood the audit trail
      api.post('/assess/integrity', { event_type: type, meta }, { ...SCOPE, silent: true }).catch(() => {})
    }
  }, [])
  useAssessmentGuard(state?.status === 'IN_PROGRESS', reportViolation)
  useEffect(() => () => clearTimeout(noticeTimer.current), [])

  // Panels: minimized ones are remembered; maximize is per-visit (Esc restores). Mobile never maximizes.
  // Always open the AI assistant on entry so candidates never land with chat hidden.
  const isDesktop = useMediaQuery(DESKTOP_QUERY)
  const [collapsed, setCollapsed] = useState(() => ({ ...loadCollapsed(), chat: false }))
  const [maxed, setMaxed] = useState(null)
  const focused = isDesktop ? maxed : null

  useEffect(() => {
    saveCollapsed(collapsed)
  }, [collapsed])

  useEffect(() => {
    if (!maxed) return undefined
    const onKey = (e) => e.key === 'Escape' && setMaxed(null)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [maxed])

  function toggleMinimize(id) {
    setCollapsed((c) => ({ ...c, [id]: !c[id] }))
    setMaxed((m) => (m === id ? null : m))
  }
  function toggleMaximize(id) {
    setMaxed((m) => (m === id ? null : id))
    setCollapsed((c) => (c[id] ? { ...c, [id]: false } : c))
  }
  const panelProps = (id) => ({
    id,
    collapsed: !!collapsed[id] && PANELS[id].minimize,
    maximized: focused === id,
    hidden: focused != null && focused !== id,
    canMinimize: PANELS[id].minimize,
    canMaximize: PANELS[id].maximize,
    onMinimize: () => toggleMinimize(id),
    onMaximize: () => toggleMaximize(id),
  })

  const load = useCallback(async () => {
    const s = await api.get('/assess/session', SCOPE)
    if (s.status === 'IN_PROGRESS' && s.ready_to_start === false) {
      navigate('/preflight', { replace: true })
      return
    }
    setState(s)
    setCode(s.current_code)
    setSavedCode(s.current_code)
    setChat(s.chat)
    setLastRun(s.last_run)
    if (s.advanced_to_next) {
      setBugModal(null)
      setConfirmSubmit(false)
      setWarning(`Moved to challenge ${(s.current_challenge_index ?? 0) + 1} of ${s.challenge_count}. Timer restarted.`)
    }
    if (s.status !== 'IN_PROGRESS') {
      const r = await api.get('/assess/result', SCOPE)
      setResult(r)
    }
  }, [navigate])

  useEffect(() => {
    if (!getToken('candidate')) {
      navigate('/login', { replace: true })
      return
    }
    // eslint-disable-next-line react-hooks/set-state-in-effect -- state updates happen after the awaited fetch resolves
    load().catch((e) => {
      if (e.status === 401 || e.status === 404) {
        clearCandidateSession()
        navigate('/login', { replace: true })
      } else setError(e.detail)
    })
  }, [navigate, load])

  // Autosave: 2s after the last keystroke, and immediately when the tab is hidden or closed (keepalive lets the request
  // outlive the page). `saveState` drives the Saved / Saving / Offline indicator.
  const liveCode = useRef({ code: '', savedCode: '' })
  const submitting = useRef(false)
  useEffect(() => {
    liveCode.current = { code, savedCode }
  }, [code, savedCode])
  const active = state?.status === 'IN_PROGRESS' && remaining > 0
  useEffect(() => {
    if (!active || code === savedCode) return undefined
    const id = setTimeout(() => {
      setSaveState('saving')
      api
        .post('/assess/code', { code, source: 'MANUAL' }, { ...SCOPE, silent: true })
        .then(() => {
          setSavedCode(code)
          setSaveState('saved')
        })
        .catch(() => setSaveState('offline'))
    }, 2000)
    return () => clearTimeout(id)
  }, [code, savedCode, active])
  useEffect(() => {
    if (!active) return undefined
    const flush = () => {
      const { code: c, savedCode: sc } = liveCode.current
      if (c !== sc) api.post('/assess/code', { code: c, source: 'MANUAL' }, { ...SCOPE, keepalive: true, silent: true }).catch(() => {})
    }
    const onHide = () => document.hidden && flush()
    document.addEventListener('visibilitychange', onHide)
    window.addEventListener('pagehide', flush)
    return () => {
      document.removeEventListener('visibilitychange', onHide)
      window.removeEventListener('pagehide', flush)
    }
  }, [active])

  // Time warnings at 10, 5 and 1 minute (once each per challenge; the set resets when the deadline moves).
  useEffect(() => {
    warnedAt.current = new Set()
  }, [state?.deadline_at])
  useEffect(() => {
    if (!active || !state?.deadline_at || remaining === 0) return
    for (const m of [10, 5, 1]) {
      if (remaining <= m * 60 && remaining > (m - 1) * 60 - 1 && !warnedAt.current.has(m)) {
        warnedAt.current.add(m)
        setWarning(m === 1 ? 'One minute left: your work is submitted automatically when the timer ends.' : `${m} minutes left. Your work is submitted automatically when the timer ends.`)
      }
    }
  }, [remaining, active, state?.deadline_at])

  // Submit the latest editor contents at expiry; retry failures instead of leaving the timer at zero.
  useEffect(() => {
    if (state?.status !== 'IN_PROGRESS' || remaining !== 0 || !state.deadline_at) return undefined
    let cancelled = false
    let timer
    let submission
    const finalCode = liveCode.current.code
    const challengeIndex = state.current_challenge_index
    async function finish() {
      if (submitting.current) {
        timer = setTimeout(finish, 500)
        return
      }
      submitting.current = true
      setBusy('submit')
      setConfirmSubmit(false)
      setWarning('Time is up. Submitting your work...')
      try {
        submission ??= await api.post('/assess/submit', { code: finalCode, challenge_index: challengeIndex }, SCOPE)
        const response = submission
        if (cancelled) return
        setError(null)
        setBugModal(null)
        setPassModal(null)
        if (response.status === 'IN_PROGRESS') {
          setPrompt('')
          await load()
          setWarning('Time is up on the previous challenge. You have moved to the next challenge.')
        } else {
          setResult(response)
          setState((s) => ({ ...s, status: response.status, phase: 'SUBMITTED' }))
          setWarning(null)
        }
        setBusy(null)
      } catch (err) {
        if (cancelled) return
        setError(`${err.detail || 'Could not submit your work.'} Retrying automatically...`)
        timer = setTimeout(finish, 3000)
      } finally {
        submitting.current = false
      }
    }
    timer = setTimeout(finish, 0)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [remaining, state?.status, state?.deadline_at, state?.current_challenge_index, load])

  useEffect(() => {
    chatEnd.current?.scrollIntoView({ behavior: 'smooth' })
  }, [chat])

  useEffect(() => {
    helpChatEnd.current?.scrollIntoView({ behavior: 'smooth' })
  }, [helpMessages])

  async function changeLanguage(nextLang) {
    if (!state || state.challenge.language_locked) return
    if (nextLang === state.challenge.selected_language) return
    const dirty = code !== savedCode || code !== state.current_code
    if (dirty && !window.confirm('Switch language and load a fresh starter? Unsaved edits will be replaced.')) return
    setBusy('language')
    setError(null)
    try {
      const r = await api.post('/assess/language', { language: nextLang, reset_starter: true }, SCOPE)
      setState((s) => ({ ...s, challenge: r.challenge || { ...s.challenge, selected_language: r.selected_language, filename: r.filename, can_run_tests: r.can_run_tests }, current_code: r.current_code }))
      setCode(r.current_code)
      setSavedCode(r.current_code)
    } catch (e) {
      setError(e.detail || 'Could not change language.')
    } finally {
      setBusy(null)
    }
  }

  async function sendPrompt(e) {
    e?.preventDefault()
    if (!prompt.trim() || state?.phase === 'DEBUG' || busy != null || remaining === 0) return
    setBusy('prompt')
    setError(null)
    const text = prompt
    try {
      const r = await api.post('/assess/prompt', { text, current_code: code }, { ...SCOPE, silent: true })
      setChat((c) => [...c, { role: 'user', seq: r.seq, text }, { role: 'assistant', seq: r.seq, text: r.response_text, code: r.code, prompt_id: r.prompt_id, tokens_in: r.usage.input_tokens, tokens_out: r.usage.output_tokens, cached: r.usage.cached_tokens, provider: r.provider }])
      setWarning(r.warning)
      setPrompt('')
      setState((s) => ({ ...s, meter: r.meter }))
    } catch (err) {
      setError(err.detail)
      if (err.status === 429) {
        setWarning(err.detail || 'AI is unavailable. You can still edit, run tests and submit.')
        setState((s) => (s ? { ...s, meter: { ...s.meter, level: 'exhausted' } } : s))
      }
      if (err.status === 409) load().catch(() => {})
    } finally {
      setBusy(null)
    }
  }

  async function sendHelpQuestion(e) {
    e?.preventDefault()
    const text = helpQuestion.trim()
    if (!text || helpBusy) return
    setHelpBusy(true)
    setHelpError(null)
    try {
      const r = await api.post('/assess/help-chat', { text }, { ...SCOPE, silent: true })
      setHelpMessages((messages) => [...messages, { role: 'user', text }, { role: 'assistant', text: r.answer }])
      setHelpQuestion('')
    } catch (err) {
      setHelpError(err.detail || 'Could not reach application help.')
    } finally {
      setHelpBusy(false)
    }
  }

  async function applyCode(msg) {
    setCode(msg.code)
    setSavedCode(msg.code)
    await api.post('/assess/code', { code: msg.code, source: 'AI', prompt_id: msg.prompt_id }, SCOPE).catch(() => {})
  }

  async function runTests() {
    setBusy('run')
    setError(null)
    try {
      const r = await api.post('/assess/run', { code }, SCOPE)
      setSavedCode(code)
      setLastRun(r)
      setState((s) => ({ ...s, debug_available: !!r.debug_available }))
      if (r.debug_available) setPassModal(r)
      if (r.bug_injected) {
        setCode(r.new_code)
        setSavedCode(r.new_code)
        setBugModal(r.bug_notice)
        setState((s) => ({ ...s, phase: 'DEBUG', bug_notice: r.bug_notice }))
        load().catch(() => {})
      }
    } catch (err) {
      setError(err.detail)
      if (err.status === 409) load().catch(() => {})
    } finally {
      setBusy(null)
    }
  }

  async function startDebugRound() {
    setBusy('debug')
    setError(null)
    try {
      const r = await api.post('/assess/debug-round', {}, SCOPE)
      setPassModal(null)
      setCode(r.new_code) // the whole editor is replaced, not edited
      setSavedCode(r.new_code)
      setChat([]) // the debug round starts with an empty chat...
      setPrompt('')
      setWarning(null)
      setLastRun(r)
      setState((s) => ({ ...s, phase: 'DEBUG', debug_available: false, bug_notice: r.bug_notice }))
      setBugModal(r.bug_notice)
      load().catch(() => {})
    } catch (err) {
      setError(err.detail)
      setPassModal(null)
      load().catch(() => {})
    } finally {
      setBusy(null)
    }
  }

  async function submit() {
    if (submitting.current) return
    submitting.current = true
    setBusy('submit')
    setConfirmSubmit(false)
    try {
      const r = await api.post('/assess/submit', { code, challenge_index: state.current_challenge_index }, SCOPE)
      if (r.status === 'IN_PROGRESS') {
        await load()
      } else {
        setResult(r)
        setState((s) => ({ ...s, status: r.status, phase: 'SUBMITTED' }))
      }
    } catch (err) {
      setError(err.detail)
      if (err.status === 409) load().catch(() => {})
    } finally {
      submitting.current = false
      setBusy(null)
    }
  }

  if (error && !state) return <div className="ws-center"><Alert tone="danger">{error}</Alert></div>
  if (!state) return <div className="ws-center"><Loading label="Loading your workspace…" /></div>

  const done = state.status !== 'IN_PROGRESS'
  const exhausted = state.meter.level === 'exhausted'
  const lineCount = code.split('\n').length
  const layout = layoutVars({ collapsed, maxed: focused })

  if (done) {
    const r = result?.result
    return (
      <div className="ws-center">
        <section className="result">
          <div className="result__brand">
            <Logo height={16} />
            <span className="eyebrow">{state.org_name} · {state.assessment_name}</span>
          </div>
          <h1>
            Submitted. <span className="accent">Thank you, you're done.</span>
          </h1>
          {!r && <p className="lead">{state.org_name} will review your assessment and get back to you.</p>}
          {r && (
            <>
              <div className="result__total">
                <span className="result__score">{r.total}</span>
                <span className="subtle">/ 100</span>
              </div>
              {result.visibility === 'FULL' && (
                <>
                  {(r.explanation.challenges || [{ title: null, explanation: r.explanation }]).map((card, index) => (
                    <section key={index}>
                      {card.title && <h3>{card.title}</h3>}
                      <div className="result__grid">
                        {[
                          ['Prompt Quality', card.explanation.prompt_quality.score, card.explanation.prompt_quality.max],
                          ['Prompt Improvement', card.explanation.prompt_improvement.score, card.explanation.prompt_improvement.max],
                          ['Test Cases', card.explanation.test_cases.score, card.explanation.test_cases.max],
                          ['Debug Test Cases', card.explanation.debug_test_cases.score, card.explanation.debug_test_cases.max],
                        ].map(([l, v, m]) => (
                          <div key={l} className="result__tile">
                            <span className="result__tile-v">{v}<span className="subtle"> / {m}</span></span>
                            <span className="result__tile-l">{l}</span>
                            <Progress value={v} max={m} tone="accent" />
                          </div>
                        ))}
                      </div>
                      <div className="result__evidence">
                        {['prompt_quality', 'prompt_improvement', 'test_cases', 'debug_test_cases'].map((k) => (
                          <div key={k}>
                            <strong>{k.replace(/_/g, ' ')}</strong>
                            <ul>
                              {card.explanation[k].items.map((it, i) => (
                                <li key={i}>
                                  <span className="result__pts">{it.earned}/{it.max}</span> {it.criterion}: <span className="muted">{it.evidence}</span>
                                </li>
                              ))}
                            </ul>
                          </div>
                        ))}
                      </div>
                    </section>
                  ))}
                  <p className="subtle">
                    Tokens: {formatNumber(r.tokens_used)} of {formatNumber(r.token_budget)} used · {formatNumber(r.tokens_saved)} saved by context reduction
                  </p>
                </>
              )}
            </>
          )}
        </section>
      </div>
    )
  }

  return (
    <div className="ws ws--guarded">
      <ProctorMonitor
        active={state.status === 'IN_PROGRESS' && remaining > 0}
        requireWebcam={state.require_webcam !== false}
        requireMic={state.require_mic !== false}
        initialWarnings={state.proctor_warnings || 0}
        maxWarnings={state.proctor_max_warnings || 3}
        getCode={() => liveCode.current.code}
        onWarning={(text) => setWarning(text)}
        onForceLogout={(message) => {
          clearCandidateSession()
          navigate('/login', { replace: true, state: { flash: message } })
        }}
      />
      <header className="ws__bar">
        <div className="row ws__brand">
          <Logo height={14} />
          <span className="ws__title">
            {state.org_name} · {state.challenge.title}
            {state.challenge_count > 1 ? ` (${(state.current_challenge_index ?? 0) + 1}/${state.challenge_count})` : ''}
          </span>
          <Badge tone="neutral">{state.challenge.language_label || state.challenge.language}</Badge>
        </div>
        <ol className="phases" aria-label={(state.challenges || []).length > 1 ? 'Challenge progress' : 'Assessment progress'}>
          {(state.challenges || []).length > 1
            ? state.challenges.map((c) => (
              <li key={c.order_index} className={`phases__step ${c.status === 'CURRENT' ? 'phases__step--active' : c.status === 'DONE' ? 'phases__step--done' : ''}`} aria-current={c.status === 'CURRENT' ? 'step' : undefined}>
                <span className="phases__number" aria-hidden="true">{c.order_index + 1}</span>
                <span>{c.title}</span>
              </li>
            ))
            : (
              <>
                <li className={`phases__step ${state.phase === 'BUILD' ? 'phases__step--active' : 'phases__step--done'}`} aria-current={state.phase === 'BUILD' ? 'step' : undefined}>
                  <span className="phases__number" aria-hidden="true">1</span><span>Build</span>
                </li>
                <li className={`phases__step ${state.phase === 'DEBUG' ? 'phases__step--active' : ''}`} aria-current={state.phase === 'DEBUG' ? 'step' : undefined}>
                  <span className="phases__number" aria-hidden="true">2</span><span>Debug</span>
                </li>
                <li className="phases__step">
                  <span className="phases__number" aria-hidden="true">3</span><span>Submit</span>
                </li>
              </>
            )}
        </ol>
        <div className="row">
          <ThemeToggle />
          <span className={`save-state save-state--${saveState === 'saved' && code !== savedCode ? 'saving' : saveState}`} role="status" aria-live="polite">
            {saveState === 'offline' ? 'Offline · retrying' : saveState === 'saving' || code !== savedCode ? 'Saving…' : 'Saved'}
          </span>
          <span className={`timer ${remaining < 300 ? 'timer--low' : ''}`}>⏱ {fmtTime(remaining)}</span>
          <Button size="sm" onClick={() => setConfirmSubmit(true)} disabled={busy != null}>
            <Upload strokeWidth={1.5} /> Submit
          </Button>
        </div>
      </header>

      {remaining === 0 && (
        <div className="ws__notice" role="status">
          <span>{error || 'Time is up. Submitting your work...'}</span>
        </div>
      )}

      {state.phase === 'BUILD' && state.debug_available && !passModal && (
        <div className="ws__notice ws__notice--success">
          <CheckCircle2 strokeWidth={1.5} /> <span>All public tests pass. Start the debug round whenever you are ready.</span>
          <Button size="sm" onClick={startDebugRound} disabled={busy != null}>
            <Bug strokeWidth={1.5} /> {busy === 'debug' ? 'Starting…' : 'Start debug round'}
          </Button>
        </div>
      )}

      {state.phase === 'DEBUG' && state.bug_notice && !bugModal && (
        <div className="ws__notice">
          <Bug strokeWidth={1.5} /> <span>{state.bug_notice}</span>
        </div>
      )}

      <div className="ws__grid" style={layout}>
        <section className="ws__col ws__col--left">
          <Panel {...panelProps('problem')} title="Problem" icon={FileText}>
            <div className="markdown" dangerouslySetInnerHTML={{ __html: renderMarkdown(state.challenge.statement) }} />
          </Panel>

          <Panel
            {...panelProps('chat')}
            title="AI assistant"
            icon={Sparkles}
            meta={assistantView === 'coding' ? (state.phase === 'DEBUG' ? 'AI off · debug by hand' : 'coding help · uses token budget') : 'CodePilot how-to only'}
            summary={assistantView === 'coding' ? (state.phase === 'DEBUG' ? 'AI off' : `${Math.floor(chat.length / 2)} prompt${Math.floor(chat.length / 2) === 1 ? '' : 's'}`) : 'platform help'}
          >
            <div className="assistant-tabs" role="tablist" aria-label="Assistant type">
              <button type="button" role="tab" aria-selected={assistantView === 'coding'} className={assistantView === 'coding' ? 'assistant-tabs__tab assistant-tabs__tab--active' : 'assistant-tabs__tab'} onClick={() => setAssistantView('coding')}>
                <Sparkles strokeWidth={1.5} /> Coding AI
              </button>
              <button type="button" role="tab" aria-selected={assistantView === 'help'} className={assistantView === 'help' ? 'assistant-tabs__tab assistant-tabs__tab--active' : 'assistant-tabs__tab'} onClick={() => setAssistantView('help')}>
                <HelpCircle strokeWidth={1.5} /> Platform help
              </button>
            </div>
            {assistantView === 'coding' && state.phase === 'DEBUG' ? (
              <div className="ai-locked" role="status">
                <span className="ai-locked__icon">
                  <Lock strokeWidth={1.5} aria-hidden="true" />
                </span>
                <h4 className="ai-locked__title">The AI assistant is off for the debug round</h4>
                <p>This round tests your own debugging.</p>
                <p className="subtle">Need help using CodePilot itself? Open the Platform help tab above.</p>
              </div>
            ) : assistantView === 'coding' ? (
              <div className="assistant-pane">
                <div className="chat" aria-live="polite">
                  {chat.length === 0 && (
                    <div className="subtle chat__empty">
                      <p className="chat__empty-title">Ask the coding AI for help</p>
                      <p>
                        Describe the function&apos;s behaviour, inputs, expected output and edge cases.
                        Clear challenge prompts generate code you can Apply to the editor.
                      </p>
                    </div>
                  )}
                  {chat.map((m, i) =>
                    m.role === 'user' ? (
                      <div key={i} className="msg msg--user">
                        <p>{m.text}</p>
                      </div>
                    ) : (
                      <div key={i} className="msg msg--ai">
                        <p className="msg__text">{m.text.replace(/```[\s\S]*?```/g, '').trim() || 'Code generated.'}</p>
                        {m.code && (
                          <details className="msg__code">
                            <summary>Generated code ({m.code.split('\n').length} lines)</summary>
                            <pre className="code-block">{m.code}</pre>
                          </details>
                        )}
                        <div className="msg__foot">
                          <span className="msg__meta">↑{m.tokens_in} ↓{m.tokens_out}{m.cached ? ` · ${m.cached} cached` : ''} · {m.provider}</span>
                          {m.code && (
                            <Button size="sm" variant="secondary" onClick={() => applyCode(m)}>
                              Apply to editor
                            </Button>
                          )}
                        </div>
                      </div>
                    ),
                  )}
                  {busy === 'prompt' && <div className="msg msg--ai msg--pending">Thinking…</div>}
                  <div ref={chatEnd} />
                </div>
                {warning && (
                  <Alert tone="warning" onClose={() => setWarning(null)}>
                    <AlertTriangle strokeWidth={1.5} style={{ width: 16, verticalAlign: 'middle' }} /> {warning}
                  </Alert>
                )}
                {error && (
                  <Alert tone="danger" onClose={() => setError(null)}>
                    {error}
                  </Alert>
                )}
                <form className="composer composer--compact" onSubmit={sendPrompt}>
                  <textarea
                    rows={2}
                    aria-label="Coding AI prompt"
                    value={prompt}
                    onChange={(e) => setPrompt(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && (e.metaKey || e.ctrlKey) && sendPrompt(e)}
                    placeholder={exhausted ? 'AI unavailable (session or organisation quota) — edit the code manually, run tests, and submit.' : 'Describe the function, inputs, expected output and edge cases…'}
                    disabled={busy != null || exhausted || remaining === 0}
                  />
                  <div className="composer__foot">
                    <span className={`subtle ${estimate > 500 ? 'text-warn' : ''}`}>≈ {estimate} tokens · Ctrl+Enter to send</span>
                    <Button size="sm" type="submit" disabled={busy != null || exhausted || remaining === 0 || !prompt.trim()}>
                      <Send strokeWidth={1.5} /> Send
                    </Button>
                  </div>
                </form>
                <p className="subtle help-scope">Challenge prompts only — each send uses your token budget.</p>
              </div>
            ) : (
              <div className="assistant-pane">
                <p className="subtle help-scope">
                  Ask anything about the candidate portal pages and controls. This tab does not solve coding challenges.
                </p>
                <div className="chat" aria-live="polite">
                  {helpMessages.length === 0 && (
                    <div className="subtle chat__empty">
                      <p className="chat__empty-title">Platform help</p>
                      <p>
                        Ask about invite &amp; sign-in, Preflight (briefing, camera, mic), the workspace panels,
                        Coding AI vs this help tab, token budget, Build/Debug, tests, submit, timer, scoring,
                        or integrity rules (tab / camera warnings).
                      </p>
                    </div>
                  )}
                  {helpMessages.map((message, index) => (
                    <div key={index} className={`msg ${message.role === 'user' ? 'msg--user' : 'msg--ai'}`}>
                      <p>{message.text}</p>
                    </div>
                  ))}
                  {helpBusy && <div className="msg msg--ai msg--pending">Checking CodePilot help…</div>}
                  <div ref={helpChatEnd} />
                </div>
                {helpError && (
                  <Alert tone="danger" onClose={() => setHelpError(null)}>
                    {helpError}
                  </Alert>
                )}
                <form className="composer composer--compact" onSubmit={sendHelpQuestion}>
                  <textarea
                    rows={2}
                    maxLength={2000}
                    aria-label="Platform help question"
                    value={helpQuestion}
                    onChange={(e) => setHelpQuestion(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && (e.metaKey || e.ctrlKey) && sendHelpQuestion(e)}
                    placeholder={exhausted ? 'AI help unavailable — you can still edit code, run tests, and submit.' : 'How do I start the assessment?'}
                    disabled={helpBusy || exhausted}
                  />
                  <div className="composer__foot">
                    <span className="subtle">CodePilot how-to only</span>
                    <Button size="sm" type="submit" disabled={helpBusy || exhausted || !helpQuestion.trim()}>
                      <Send strokeWidth={1.5} /> {helpBusy ? 'Sending…' : 'Ask'}
                    </Button>
                  </div>
                </form>
              </div>
            )}
          </Panel>
        </section>

        <section className="ws__col ws__col--mid">
          <Panel
            {...panelProps('editor')}
            title={state.challenge.filename || 'solution.py'}
            icon={FileCode2}
            meta={`${lineCount} lines · ${code === savedCode ? 'saved ✓' : 'unsaved'}`}
            actions={
              <>
                {!state.challenge.language_locked && state.challenge.language_choices?.length > 1 ? (
                  <label className="lang-picker">
                    <span className="subtle">Language</span>
                    <select
                      className="lang-picker__select"
                      value={state.challenge.selected_language}
                      disabled={busy != null || state.status !== 'IN_PROGRESS'}
                      onChange={(e) => changeLanguage(e.target.value)}
                    >
                      {state.challenge.language_choices.map((opt) => (
                        <option key={opt.id} value={opt.id}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : (
                  <span className="subtle lang-picker__locked">{state.challenge.selected_language || state.challenge.language}</span>
                )}
                <Button size="sm" onClick={runTests} disabled={busy != null || state.challenge.can_run_tests === false}>
                  <Play strokeWidth={1.5} /> {busy === 'run' ? 'Running…' : 'Run tests'}
                </Button>
              </>
            }
          >
            {state.challenge.can_run_tests === false && (
              <Alert tone="warning">Automated tests are unavailable for this language on the server (runtime missing). You can still edit and submit.</Alert>
            )}
            <Suspense fallback={<div className="code-editor code-editor--loading" aria-busy="true" />}>
              <CodeEditor
                value={code}
                onChange={setCode}
                language={state.challenge.selected_language || state.challenge.language}
                filename={state.challenge.filename}
                readOnly={state.status !== 'IN_PROGRESS' || remaining === 0}
                onViolation={reportViolation}
              />
            </Suspense>
          </Panel>

          <Panel
            {...panelProps('tests')}
            title="Tests"
            icon={ListChecks}
            meta={
              lastRun && (
                <span className="row">
                  <Badge tone={lastRun.public_pass === lastRun.public_total ? 'success' : 'warning'}>public {lastRun.public_pass}/{lastRun.public_total}</Badge>
                  {lastRun.debug_total > 0 && <Badge tone={lastRun.debug_pass === lastRun.debug_total ? 'success' : 'danger'}>debug {lastRun.debug_pass}/{lastRun.debug_total}</Badge>}
                </span>
              )
            }
            summary={lastRun ? `public ${lastRun.public_pass}/${lastRun.public_total}${lastRun.debug_total > 0 ? ` · debug ${lastRun.debug_pass}/${lastRun.debug_total}` : ''}` : 'not run yet'}
          >
            {lastRun?.runtime_error && <Alert tone="danger">{lastRun.runtime_error}</Alert>}
            <div className="tests-grid">
              <TestList title="Public tests" tests={state.public_tests} results={lastRun?.public} />
              {state.phase === 'DEBUG' && <TestList title="Debug tests (regression)" tests={state.debug_tests} results={lastRun?.debug} />}
            </div>
            <p className="subtle">Hidden tests run only at submission.</p>
            <CustomInputRunner
              key={`${state.current_challenge_index}-${state.phase}-${state.challenge.selected_language}`}
              code={code}
              entrypoint={state.challenge.entrypoint}
              canRun={state.challenge.can_run_tests !== false}
              disabled={busy != null}
              onSessionExpired={() => load().catch((err) => setError(err.detail || 'Could not refresh your session.'))}
            />
          </Panel>
        </section>

        <aside className="ws__col ws__col--right">
          <Panel
            {...panelProps('meter')}
            title="Token budget"
            icon={Gauge}
            tone={state.meter.level}
            meta={<Badge tone={METER_BADGE[state.meter.level]}>{state.meter.level}</Badge>}
            summary={`${formatNumber(state.meter.remaining)} left`}
          >
            <TokenMeter meter={state.meter} estimate={estimate} />
          </Panel>

          <Panel {...panelProps('history')} title="Prompt history" icon={History} summary={`${state.meter.series.length} messages`}>
            <p className="subtle prompt-history__note">Current challenge. Message content is not shown.</p>
            {state.meter.series.length === 0 ? (
              <p className="subtle">No coding prompts sent yet.</p>
            ) : (
              <ol className="prompt-history">
                {state.meter.series.map((entry) => (
                  <li key={entry.seq}>
                    <details className="prompt-history__entry">
                      <summary className="prompt-history__heading">
                        <span className="prompt-history__summary">
                          <span>Message {entry.seq}</span>
                          <span className="subtle prompt-history__total">{formatNumber(entry.tokens)} tokens consumed</span>
                        </span>
                        <ChevronDown className="prompt-history__chevron" strokeWidth={1.5} aria-hidden="true" />
                      </summary>
                      <div className="prompt-history__details">
                        <Badge tone="neutral">{entry.phase === 'DEBUG' ? 'Debug' : 'Build'}</Badge>
                        <p className="subtle">{formatNumber(entry.characters)} characters · {formatNumber(entry.words)} words typed</p>
                        <dl className="prompt-history__usage">
                          <dt>Input tokens (with context)</dt><dd>{formatNumber(entry.input_tokens)}</dd>
                          <dt>Output tokens</dt><dd>{formatNumber(entry.output_tokens)}</dd>
                          <dt>Total consumed</dt><dd>{formatNumber(entry.tokens)}</dd>
                        </dl>
                      </div>
                    </details>
                  </li>
                ))}
              </ol>
            )}
          </Panel>
        </aside>
      </div>

      <Modal open={!!passModal} title="Build round complete" onClose={() => setPassModal(null)}>
        {passModal && (
          <div className="pass">
            <div className="pass__hero">
              <span className="pass__badge">
                <CheckCircle2 strokeWidth={1.5} />
              </span>
              <div>
                <h3 className="pass__title">All public tests passed</h3>
                <p className="subtle">
                  {passModal.public_pass}/{passModal.public_total} public tests green. Nicely done.
                </p>
              </div>
            </div>
            <ul className="pass__tests">
              {passModal.public.map((t, i) => (
                <li key={t.name} style={{ '--i': i }}>
                  <CheckCircle2 strokeWidth={1.5} /> <span className="mono">{t.name}</span>
                </li>
              ))}
            </ul>
            <div className="pass__next">
              <strong>Next: the debug round</strong>
              <p>
                The editor is replaced with a different program that contains a bug. New debug tests will fail; find the cause and fix it
                <strong>by hand</strong>: the AI assistant is switched off for this round. It is worth up to <strong>20 points</strong>, and the debug clock starts when you begin.
              </p>
              <p className="subtle">You cannot go back to your earlier code or use the AI assistant once the round starts. Hidden tests still run when you submit.</p>
            </div>
            <div className="form-actions">
              <Button variant="ghost" onClick={() => setPassModal(null)}>
                Not yet, review my code
              </Button>
              <Button onClick={startDebugRound} disabled={busy === 'debug'}>
                <Bug strokeWidth={1.5} /> {busy === 'debug' ? 'Injecting bug…' : 'Inject bug & start debugging'} <ArrowRight strokeWidth={1.5} />
              </Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={!!bugModal} title="Regression reported" onClose={() => setBugModal(null)}>
        <p>{bugModal}</p>
        <p className="subtle">This is a new program, and the AI assistant is switched off for this round. Read the failing debug tests under Tests, find the cause and fix the code yourself. Run the tests, then submit.</p>
        <div className="form-actions">
          <Button onClick={() => setBugModal(null)}>Start debugging</Button>
        </div>
      </Modal>

      <Modal open={confirmSubmit} title="Submit your assessment?" onClose={() => setConfirmSubmit(false)}>
        <p>You cannot edit after submitting. Hidden tests will run on the code currently in the editor.</p>
        {state.phase === 'BUILD' && (
          <Alert tone="warning">
            {state.debug_available
              ? 'You have not started the debug round yet. If you submit now, Debug Test Cases (20 points) will score 0.'
              : 'The debug round (20 points) unlocks once all public tests pass. If you submit now, it will score 0.'}
          </Alert>
        )}
        <dl className="kv">
          <dt>Time left</dt>
          <dd>{fmtTime(remaining)}</dd>
          <dt>Tokens left</dt>
          <dd>{formatNumber(state.meter.remaining)}</dd>
          <dt>Last run</dt>
          <dd>{lastRun ? `public ${lastRun.public_pass}/${lastRun.public_total}${lastRun.debug_total ? ` · debug ${lastRun.debug_pass}/${lastRun.debug_total}` : ''}` : 'not run yet'}</dd>
        </dl>
        <div className="form-actions">
          <Button variant="ghost" onClick={() => setConfirmSubmit(false)}>
            Keep working
          </Button>
          <Button onClick={submit} disabled={busy === 'submit'}>
            {busy === 'submit' ? 'Submitting…' : 'Submit now'}
          </Button>
        </div>
      </Modal>

      {guardNotice && (
        <div key={guardNotice.id} className="guard-toast" role="status">
          <ShieldAlert strokeWidth={1.5} aria-hidden="true" /> {guardNotice.text}
        </div>
      )}
    </div>
  )
}

export default Workspace
