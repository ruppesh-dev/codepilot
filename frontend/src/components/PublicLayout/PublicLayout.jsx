import { lazy, Suspense } from 'react'
import { Outlet, useLocation } from 'react-router'
import PublicHeader from '@/components/PublicHeader/PublicHeader'
import { useTheme } from '@/hooks/useTheme'
import './PublicLayout.css'

// three.js is loaded on demand: the page paints instantly on its CSS backdrop and the ocean fades in once it is ready.
const LuminousParticleOcean = lazy(() => import('@/components/LuminousParticleOcean/LuminousParticleOcean'))

const OCEAN = {
  dark: { sphereColor: '#2aa8ff', bgColor1: '#050a30', bgColor2: '#0b1650' },
  light: { sphereColor: '#3c2cda', bgColor1: '#f7f8ff', bgColor2: '#e4f3fb' },
}

/**
 * Shared shell for the public pages (landing, candidate sign-in, organization login). One animated ocean sits behind
 * all three, so it keeps flowing while the page content and the header transition.
 */
function PublicLayout() {
  const { pathname } = useLocation()
  const { theme } = useTheme()
  return (
    <div className="public">
      <div className="public__bg" aria-hidden="true">
        <Suspense fallback={null}>
          <LuminousParticleOcean {...OCEAN[theme]} />
        </Suspense>
        <div className="public__veil" />
      </div>
      <PublicHeader />
      {/* Keyed by route: only the page fades in; the header stays perfectly still. */}
      <main className="public__main">
        <div key={pathname} className="public__page page-enter">
          <Outlet />
        </div>
      </main>
    </div>
  )
}

export default PublicLayout
