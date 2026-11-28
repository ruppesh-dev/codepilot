import { useCallback, useEffect, useRef, useState } from 'react'
import { Camera, CameraOff, Mic, MicOff, ShieldAlert } from 'lucide-react'
import { api } from '@/services/api'
import { clearCandidateSession } from '@/services/auth'

const SCOPE = { scope: 'candidate', silent: true }
/** Polls before we treat media as intentionally off (avoids brief browser glitches). */
const OFF_STREAK_NEEDED = 3
const POLL_MS = 2000

/**
 * Keeps camera/mic on for the whole exam. Tab switches or media off → warning.
 * After 3 warnings → force logout (best-effort submit of current code first).
 */
function ProctorMonitor({
  active,
  requireWebcam = true,
  requireMic = true,
  initialWarnings = 0,
  maxWarnings = 3,
  getCode,
  onWarning,
  onForceLogout,
}) {
  const videoRef = useRef(null)
  const streamRef = useRef(null)
  const reporting = useRef(false)
  const activeRef = useRef(active)
  const stoppingRef = useRef(false)
  const camOffStreak = useRef(0)
  const micOffStreak = useRef(0)
  const getCodeRef = useRef(getCode)
  const onWarningRef = useRef(onWarning)
  const onForceLogoutRef = useRef(onForceLogout)
  const [warnings, setWarnings] = useState(initialWarnings)
  const [camLive, setCamLive] = useState(false)
  const [micLive, setMicLive] = useState(false)
  const [banner, setBanner] = useState(null)
  const needCam = requireWebcam !== false
  const needMic = requireMic !== false

  useEffect(() => { activeRef.current = active }, [active])
  useEffect(() => { setWarnings(initialWarnings || 0) }, [initialWarnings])
  useEffect(() => { getCodeRef.current = getCode }, [getCode])
  useEffect(() => { onWarningRef.current = onWarning }, [onWarning])
  useEffect(() => { onForceLogoutRef.current = onForceLogout }, [onForceLogout])

  const forceOut = useCallback(async (message) => {
    try {
      const code = typeof getCodeRef.current === 'function' ? getCodeRef.current() : ''
      if (code != null) {
        await api.post('/assess/submit', { code }, { scope: 'candidate', silent: true }).catch(() => {})
      }
    } finally {
      clearCandidateSession()
      onForceLogoutRef.current?.(message || 'Logged out after too many proctoring warnings.')
    }
  }, [])

  const report = useCallback(async (eventType) => {
    if (!activeRef.current || stoppingRef.current || reporting.current) return
    reporting.current = true
    try {
      const res = await api.post('/assess/integrity', { event_type: eventType, meta: {} }, SCOPE)
      const count = res.proctor_warnings ?? 0
      setWarnings(count)
      if (res.ignored) {
        reporting.current = false
        return
      }
      const text = res.warning || `Proctoring warning ${count}/${res.proctor_max_warnings || maxWarnings}.`
      setBanner(text)
      onWarningRef.current?.(text, count)
      if (res.force_logout) await forceOut(text)
    } catch {
      /* ignore offline integrity posts */
    } finally {
      setTimeout(() => { reporting.current = false }, 2000)
    }
  }, [maxWarnings, forceOut])

  const reportRef = useRef(report)
  useEffect(() => { reportRef.current = report }, [report])

  const trackOk = (track) => Boolean(track && track.readyState === 'live')

  // Keep camera + mic streams alive while the exam is in progress.
  // Intentionally depends only on active/needCam/needMic so parent re-renders
  // do not stop() the tracks (that was falsely counted as WEBCAM_OFF).
  useEffect(() => {
    if (!active || (!needCam && !needMic)) return undefined
    let cancelled = false
    let pollId
    stoppingRef.current = false
    camOffStreak.current = 0
    micOffStreak.current = 0

    async function acquire() {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: needCam,
        audio: needMic,
      })
      if (cancelled || stoppingRef.current) {
        stream.getTracks().forEach((t) => t.stop())
        return null
      }
      streamRef.current = stream
      if (videoRef.current && needCam) {
        videoRef.current.srcObject = stream
        await videoRef.current.play().catch(() => {})
      }
      setCamLive(needCam ? trackOk(stream.getVideoTracks()[0]) : false)
      setMicLive(needMic ? trackOk(stream.getAudioTracks()[0]) : false)
      return stream
    }

    async function tryRecover(kind) {
      try {
        streamRef.current?.getTracks().forEach((t) => t.stop())
        streamRef.current = null
        const stream = await acquire()
        if (!stream) return false
        if (kind === 'video') return trackOk(stream.getVideoTracks()[0])
        return trackOk(stream.getAudioTracks()[0])
      } catch {
        return false
      }
    }

    async function start() {
      try {
        await acquire()
      } catch {
        // First acquire failed — give the browser a moment (permission prompt / device settle)
        // then retry once before counting a warning.
        await new Promise((r) => setTimeout(r, 1500))
        if (cancelled || stoppingRef.current || !activeRef.current) return
        try {
          await acquire()
        } catch {
          if (needCam) reportRef.current('WEBCAM_OFF')
          else if (needMic) reportRef.current('MIC_OFF')
        }
      }
    }

    start()

    pollId = setInterval(async () => {
      if (!activeRef.current || stoppingRef.current || cancelled) return
      const stream = streamRef.current
      const v = stream?.getVideoTracks()[0]
      const a = stream?.getAudioTracks()[0]

      if (needCam) {
        const ok = trackOk(v)
        setCamLive(ok)
        if (ok) {
          camOffStreak.current = 0
        } else {
          camOffStreak.current += 1
          if (camOffStreak.current === OFF_STREAK_NEEDED) {
            const recovered = await tryRecover('video')
            if (cancelled || stoppingRef.current) return
            if (recovered) {
              camOffStreak.current = 0
              setCamLive(true)
            } else {
              reportRef.current('WEBCAM_OFF')
            }
          }
        }
      }

      if (needMic) {
        const ok = trackOk(a)
        setMicLive(ok)
        if (ok) {
          micOffStreak.current = 0
        } else {
          micOffStreak.current += 1
          if (micOffStreak.current === OFF_STREAK_NEEDED) {
            const recovered = await tryRecover('audio')
            if (cancelled || stoppingRef.current) return
            if (recovered) {
              micOffStreak.current = 0
              setMicLive(true)
            } else {
              reportRef.current('MIC_OFF')
            }
          }
        }
      }
    }, POLL_MS)

    return () => {
      cancelled = true
      stoppingRef.current = true
      clearInterval(pollId)
      streamRef.current?.getTracks().forEach((t) => t.stop())
      streamRef.current = null
    }
  }, [active, needCam, needMic])

  // Tab / window switch → warning.
  useEffect(() => {
    if (!active) return undefined
    let lastBlurAt = 0
    const onVis = () => {
      if (!document.hidden) return
      const now = Date.now()
      // Ignore rapid duplicate visibility events (browser quirk / focus steal).
      if (now - lastBlurAt < 4000) return
      lastBlurAt = now
      reportRef.current('TAB_BLUR')
    }
    document.addEventListener('visibilitychange', onVis)
    return () => document.removeEventListener('visibilitychange', onVis)
  }, [active])

  if (!active) return null

  return (
    <div className="proctor" aria-live="polite">
      {(needCam || needMic) && (
        <div className={`proctor__pip${(needCam && !camLive) || (needMic && !micLive) ? ' proctor__pip--off' : ''}`}>
          {needCam ? (
            <video ref={videoRef} muted playsInline autoPlay className="proctor__video" aria-label="Proctor camera" />
          ) : (
            <div className="proctor__video proctor__video--empty" />
          )}
          <div className="proctor__status">
            {needCam && (camLive ? <Camera size={14} strokeWidth={1.5} /> : <CameraOff size={14} strokeWidth={1.5} />)}
            {needMic && (micLive ? <Mic size={14} strokeWidth={1.5} /> : <MicOff size={14} strokeWidth={1.5} />)}
            <span>Warnings {warnings}/{maxWarnings}</span>
          </div>
        </div>
      )}
      {banner && (
        <div className="proctor__banner" role="alert">
          <ShieldAlert size={18} strokeWidth={1.5} />
          <span>{banner}</span>
          <button type="button" className="proctor__dismiss" onClick={() => setBanner(null)} aria-label="Dismiss">×</button>
        </div>
      )}
    </div>
  )
}

export default ProctorMonitor
