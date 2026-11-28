import { useEffect, useRef } from 'react'
import {
  AmbientLight, Color, DynamicDrawUsage, Fog, InstancedMesh, MeshStandardMaterial, Object3D, PerspectiveCamera, Plane,
  PointLight, Raycaster, Scene, SphereGeometry, Vector2, Vector3, WebGLRenderer,
} from 'three'
import './LuminousParticleOcean.css'

const MAX_DPR = 1.75 // cap the pixel ratio: the ocean is soft, so retina sharpness is not worth the fill-rate
const IDLE_MS = 2600 // after this long without pointer movement a virtual pointer drifts on its own
const ease = (dt, rate) => 1 - Math.exp(-dt * rate)

/** Everything colour-related, derived from the props, so a light/dark switch only has to ease towards a new palette. */
function paletteFor(sphereColor, bg1, bg2) {
  const top = new Color(bg1)
  const bottom = new Color(bg2)
  const dark = top.getHSL({ h: 0, s: 0, l: 0 }).l < 0.5
  const sphere = new Color(sphereColor)
  const white = new Color('#ffffff')
  return {
    dark,
    base: dark ? sphere.clone().multiplyScalar(0.55) : sphere.clone().lerp(top, 0.5),
    highlight: dark ? sphere.clone().lerp(white, 0.6) : sphere.clone(),
    emissive: sphere.clone(),
    emissiveIntensity: dark ? 0.6 : 0.1,
    fog: top.clone().lerp(bottom, 0.35),
    lightColor: dark ? sphere.clone().lerp(white, 0.5) : sphere.clone(),
    lightIntensity: dark ? 2200 : 700,
    ambient: dark ? 1.4 : 2.4,
  }
}

/**
 * Luminous Particle Ocean: a 3D sea of glowing spheres that swells on its own and ripples (and lights up) under the pointer.
 * Purely decorative: it ignores pointer events itself (it listens on the window), is hidden from assistive tech,
 * renders a single still frame when the user prefers reduced motion, pauses in background tabs, and falls back to the
 * plain gradient if WebGL is unavailable.
 *
 *   sphereCount          spheres per side of the square grid (100 -> 10,000 spheres). Reduced on small screens, and the
 *                        far rows are dropped automatically if the device cannot keep up.
 *   sphereColor          base colour of the spheres
 *   interactionStrength  how strongly the pointer ripples the surface
 *   separation           distance between neighbouring spheres
 *   bgColor1 / bgColor2  top / bottom colour of the background gradient (a dark pair gives glowing spheres, a light pair gives soft ones)
 */
function LuminousParticleOcean({
  sphereCount = 100,
  sphereColor = '#00aaff',
  interactionStrength = 15,
  separation = 4,
  bgColor1 = '#010a2d',
  bgColor2 = '#001133',
  className = '',
}) {
  const wrapRef = useRef(null)
  const props = useRef({ interactionStrength })
  const target = useRef(paletteFor(sphereColor, bgColor1, bgColor2))
  const kick = useRef(() => {}) // re-renders a still frame (reduced motion) after a palette change

  // Latest values for the animation loop (no scene rebuild when only colours or strength change).
  useEffect(() => {
    props.current = { interactionStrength }
    target.current = paletteFor(sphereColor, bgColor1, bgColor2)
    kick.current()
  }, [interactionStrength, sphereColor, bgColor1, bgColor2])

  // Build the scene (once per grid-shaping prop).
  useEffect(() => {
    const wrap = wrapRef.current
    const canvas = document.createElement('canvas')
    canvas.className = 'lpo__canvas'
    canvas.setAttribute('aria-hidden', 'true')
    let renderer
    try {
      renderer = new WebGLRenderer({ canvas, antialias: window.devicePixelRatio < 2, alpha: true, powerPreference: 'high-performance' })
    } catch {
      wrap.dataset.webgl = 'unavailable' // the CSS gradient stays as the background
      return undefined
    }
    wrap.appendChild(canvas)
    wrap.dataset.webgl = 'ready'
    renderer.setClearColor(0x000000, 0)

    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)')
    const small = window.innerWidth < 700
    const n = Math.max(8, Math.round(small ? Math.min(sphereCount, 56) : sphereCount))
    const sep = separation
    const nearZ = 14
    const radius = sep * 0.07
    const cur = paletteFor(sphereColor, bgColor1, bgColor2)
    Object.assign(cur, { base: cur.base.clone(), highlight: cur.highlight.clone(), fog: cur.fog.clone(), lightColor: cur.lightColor.clone(), emissive: cur.emissive.clone() })

    const scene = new Scene()
    scene.fog = new Fog(cur.fog, 70, Math.min(260, n * sep * 0.6))
    const camera = new PerspectiveCamera(52, 1, 0.1, 1200)
    camera.position.set(0, 24, 60)
    camera.lookAt(0, 21, 0) // nearly level: the horizon sits ~45% down the screen, so headline text rides above the water

    const geometry = new SphereGeometry(radius, 8, 6)
    const material = new MeshStandardMaterial({ color: 0xffffff, roughness: 0.35, metalness: 0.1, emissive: cur.emissive, emissiveIntensity: cur.emissiveIntensity })
    const mesh = new InstancedMesh(geometry, material, n * n)
    mesh.instanceMatrix.setUsage(DynamicDrawUsage)
    mesh.setColorAt(0, cur.base)
    mesh.instanceColor.setUsage(DynamicDrawUsage)
    mesh.frustumCulled = false
    scene.add(mesh)
    const ambient = new AmbientLight(0xffffff, cur.ambient)
    const light = new PointLight(cur.lightColor, cur.lightIntensity, 90, 2)
    scene.add(ambient, light)

    const colX = new Float32Array(n)
    for (let c = 0; c < n; c++) colX[c] = (c - (n - 1) / 2) * sep
    const dummy = new Object3D()
    const tmp = new Color()
    const ndc = new Vector2(0, 0)
    const ray = new Raycaster()
    const plane = new Plane(new Vector3(0, 1, 0), 0)
    const hit = new Vector3()
    const pointer = { x: 0, z: nearZ - 70, tx: 0, tz: nearZ - 70 }
    let lastMove = -Infinity
    let rows = n // far rows are dropped (mesh.count) if the frame rate collapses
    let emaMs = 16
    let lastFrameAt = performance.now()
    let frames = 0

    const update = (t, dt, now) => {
      // ease the palette (a theme switch cross-fades instead of flashing)
      const goal = target.current
      const k = dt > 0 ? ease(dt, 5) : 1
      cur.base.lerp(goal.base, k)
      cur.highlight.lerp(goal.highlight, k)
      cur.emissive.lerp(goal.emissive, k)
      cur.fog.lerp(goal.fog, k)
      cur.lightColor.lerp(goal.lightColor, k)
      cur.emissiveIntensity += (goal.emissiveIntensity - cur.emissiveIntensity) * k
      cur.lightIntensity += (goal.lightIntensity - cur.lightIntensity) * k
      cur.ambient += (goal.ambient - cur.ambient) * k
      material.emissiveIntensity = cur.emissiveIntensity
      scene.fog.color.copy(cur.fog)
      ambient.intensity = cur.ambient
      light.color.copy(cur.lightColor)
      light.intensity = cur.lightIntensity

      // pointer on the water: the real one while it moves, otherwise a slow virtual one
      if (now - lastMove > IDLE_MS || reduce.matches) {
        pointer.tx = Math.sin(t * 0.31) * 38
        pointer.tz = nearZ - 70 + Math.cos(t * 0.23) * 34
      } else {
        ray.setFromCamera(ndc, camera)
        if (ray.ray.intersectPlane(plane, hit)) {
          pointer.tx = Math.max(-120, Math.min(120, hit.x))
          pointer.tz = Math.max(nearZ - 200, Math.min(nearZ + 20, hit.z))
        }
      }
      const pk = dt > 0 ? ease(dt, 4) : 1
      pointer.x += (pointer.tx - pointer.x) * pk
      pointer.z += (pointer.tz - pointer.z) * pk
      light.position.set(pointer.x, 7, pointer.z)

      const amp = props.current.interactionStrength * 0.18
      const inv2s2 = 1 / (2 * 16 * 16)
      let i = 0
      for (let r = 0; r < rows; r++) {
        const z = nearZ - r * sep
        const dz = z - pointer.z
        const swellZ = Math.cos(z * 0.06 + t * 0.7) * 1.4
        for (let c = 0; c < n; c++, i++) {
          const x = colX[c]
          let y = Math.sin(x * 0.045 + t * 0.9) * 1.6 + swellZ + Math.sin((x + z) * 0.03 + t * 0.5) * 1.1
          const dx = x - pointer.x
          const d2 = dx * dx + dz * dz
          const fall = Math.exp(-d2 * inv2s2)
          if (fall > 0.002) y += amp * fall * Math.cos(Math.sqrt(d2) * 0.45 - t * 4.2) // an outward-travelling ring
          const glow = Math.min(1, Math.max(0, 0.22 + (y + 3) * 0.07 + fall * 0.85))
          dummy.position.set(x, y, z)
          dummy.scale.setScalar(0.7 + glow * 1.1)
          dummy.updateMatrix()
          mesh.setMatrixAt(i, dummy.matrix)
          mesh.setColorAt(i, tmp.copy(cur.base).lerp(cur.highlight, glow * glow))
        }
      }
      mesh.count = rows * n
      mesh.instanceMatrix.needsUpdate = true
      mesh.instanceColor.needsUpdate = true
    }

    const resize = () => {
      const w = Math.max(1, wrap.clientWidth)
      const h = Math.max(1, wrap.clientHeight)
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, MAX_DPR))
      renderer.setSize(w, h, false)
      camera.aspect = w / h
      camera.fov = camera.aspect < 1 ? 62 : 52 // a little wider on portrait phones
      camera.updateProjectionMatrix()
    }

    let raf = 0
    let last = performance.now()
    let clock = 0
    const frame = (now) => {
      raf = requestAnimationFrame(frame)
      const dt = Math.min(0.05, (now - last) / 1000)
      last = now
      clock += dt
      update(clock, dt, now)
      renderer.render(scene, camera)
      // governor: if the device cannot hold ~28fps, drop the far rows (hidden by fog anyway)
      emaMs = emaMs * 0.7 + Math.min(200, (now - lastFrameAt) || 16) * 0.3
      lastFrameAt = now
      if (++frames % 12 === 0 && emaMs > 34 && rows > Math.ceil(n * 0.3)) rows = Math.max(Math.ceil(n * 0.3), Math.floor(rows * 0.75))
    }
    const still = () => {
      resize()
      update(0, 0, performance.now())
      renderer.render(scene, camera)
    }
    const start = () => {
      if (raf || reduce.matches || document.hidden) return
      last = performance.now()
      raf = requestAnimationFrame(frame)
    }
    const stop = () => {
      cancelAnimationFrame(raf)
      raf = 0
    }
    const refresh = () => {
      if (reduce.matches) {
        stop()
        still()
      } else {
        start()
      }
    }
    kick.current = () => {
      if (reduce.matches) still()
    }
    const onVisibility = () => (document.hidden ? stop() : start())
    const onMove = (e) => {
      const rect = wrap.getBoundingClientRect()
      ndc.set(((e.clientX - rect.left) / rect.width) * 2 - 1, -(((e.clientY - rect.top) / rect.height) * 2 - 1))
      lastMove = performance.now()
    }
    const ro = new ResizeObserver(() => {
      resize()
      if (reduce.matches) still()
    })
    ro.observe(wrap)
    resize()
    window.addEventListener('pointermove', onMove, { passive: true })
    document.addEventListener('visibilitychange', onVisibility)
    reduce.addEventListener('change', refresh)
    refresh()

    return () => {
      stop()
      ro.disconnect()
      window.removeEventListener('pointermove', onMove)
      document.removeEventListener('visibilitychange', onVisibility)
      reduce.removeEventListener('change', refresh)
      kick.current = () => {}
      geometry.dispose()
      material.dispose()
      mesh.dispose()
      renderer.dispose()
      renderer.forceContextLoss()
      canvas.remove()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- colours / strength are applied live through refs
  }, [sphereCount, separation])

  return (
    <div
      ref={wrapRef}
      className={`lpo ${className}`}
      aria-hidden="true"
      data-webgl="pending"
      style={{ '--lpo-1': bgColor1, '--lpo-2': bgColor2 }}
    />
  )
}

export default LuminousParticleOcean
