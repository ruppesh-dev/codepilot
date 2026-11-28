import { Navigate, Route, Routes, useParams } from 'react-router'
import { BarChart3, Building2, ClipboardList, Cpu, FileCode2, LayoutDashboard, Library, UserCog, Users } from 'lucide-react'
import AppShell from '@/components/AppShell/AppShell'
import PublicLayout from '@/components/PublicLayout/PublicLayout'
import { AuthProvider, RequireRole } from '@/hooks/useAuth'
import { ThemeProvider } from '@/hooks/useTheme'
import GlobalLoader from '@/components/GlobalLoader/GlobalLoader'
import Home from '@/pages/Home/Home'
import CandidateLogin from '@/pages/Login/CandidateLogin'
import OrgLogin from '@/pages/Login/OrgLogin'
import OrgAdminSetup from '@/pages/Login/OrgAdminSetup'
import AuthSuccess from '@/pages/Login/AuthSuccess'
import AuthFailure from '@/pages/Login/AuthFailure'
import NotFound from '@/pages/NotFound/NotFound'
import PlatformDashboard from '@/pages/Platform/PlatformDashboard'
import PlatformOrganizations from '@/pages/Platform/PlatformOrganizations'
import PlatformChallenges from '@/pages/Platform/PlatformChallenges'
import PlatformAnalytics from '@/pages/Platform/PlatformAnalytics'
import OrgDashboard from '@/pages/Org/OrgDashboard'
import OrgAnalytics from '@/pages/Org/OrgAnalytics'
import OrgChallenges from '@/pages/Org/OrgChallenges'
import OrgAssessments from '@/pages/Org/OrgAssessments'
import OrgAssessmentDetail from '@/pages/Org/OrgAssessmentDetail'
import OrgCandidates from '@/pages/Org/OrgCandidates'
import OrgAdmins from '@/pages/Org/OrgAdmins'
import OrgAiSettings from '@/pages/Org/OrgAiSettings'
import OrgSessionReplay from '@/pages/Org/OrgSessionReplay'
import Preflight from '@/pages/Candidate/Preflight'
import Workspace from '@/pages/Candidate/Workspace'

const PLATFORM_NAV = [
  { to: '/platform', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/platform/organizations', label: 'Organizations', icon: Building2 },
  { to: '/platform/challenges', label: 'Challenge Library', icon: Library },
  { to: '/platform/analytics', label: 'AI Analytics', icon: BarChart3 },
]

const ORG_NAV = [
  { to: '/org', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/org/ai-settings', label: 'AI Settings', icon: Cpu },
  { to: '/org/analytics', label: 'AI Analytics', icon: BarChart3 },
  { to: '/org/challenges', label: 'Challenge Library', icon: FileCode2 },
  { to: '/org/candidates', label: 'Candidates', icon: Users },
  { to: '/org/assessments', label: 'Assessments', icon: ClipboardList },
  { to: '/org/admins', label: 'Admins', icon: UserCog },
]

/** Old-style invitation links (/assess/:token) land on the single landing page. */
function InviteRedirect() {
  const { token } = useParams()
  return <Navigate to={`/?invite=${encodeURIComponent(token)}`} replace />
}

function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <GlobalLoader />
        <Routes>
          {/* Public: landing → Get started → candidate sign-in; organizations use their own login */}
          <Route element={<PublicLayout />}>
            <Route path="/" element={<Home />} />
            <Route path="/login" element={<CandidateLogin />} />
            <Route path="/org-login" element={<OrgLogin />} />
            <Route path="/org-setup" element={<OrgAdminSetup />} />
            <Route path="/auth/success" element={<AuthSuccess />} />
            <Route path="/auth/failure" element={<AuthFailure />} />
          </Route>

          {/* Super Admin portal */}
          <Route
            path="/platform"
            element={
              <RequireRole role="SUPER_ADMIN">
                <AppShell title="Platform Console" subtitle="Hexaware · Super Admin" nav={PLATFORM_NAV} />
              </RequireRole>
            }
          >
            <Route index element={<PlatformDashboard />} />
            <Route path="organizations" element={<PlatformOrganizations />} />
            <Route path="challenges" element={<PlatformChallenges />} />
            <Route path="analytics" element={<PlatformAnalytics />} />
          </Route>

          {/* Organization Admin portal */}
          <Route
            path="/org"
            element={
              <RequireRole role="ORG_ADMIN">
                <AppShell title="Assessment Center" subtitle="Organization Admin" nav={ORG_NAV} />
              </RequireRole>
            }
          >
            <Route index element={<OrgDashboard />} />
            <Route path="ai-settings" element={<OrgAiSettings />} />
            <Route path="analytics" element={<OrgAnalytics />} />
            <Route path="challenges" element={<OrgChallenges />} />
            <Route path="candidates" element={<OrgCandidates />} />
            <Route path="assessments" element={<OrgAssessments />} />
            <Route path="assessments/:assessmentId" element={<OrgAssessmentDetail />} />
            <Route path="sessions/:sessionId" element={<OrgSessionReplay />} />
            <Route path="admins" element={<OrgAdmins />} />
          </Route>

          {/* Candidate (signed in from the landing page) */}
          <Route path="/preflight" element={<Preflight />} />
          <Route path="/workspace" element={<Workspace />} />
          <Route path="/assess/:token" element={<InviteRedirect />} />

          <Route path="*" element={<NotFound />} />
        </Routes>
      </AuthProvider>
    </ThemeProvider>
  )
}

export default App
