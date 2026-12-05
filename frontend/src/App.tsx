import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Loader2, Menu, X } from 'lucide-react'
import { AuthGate } from './components/AuthGate'
import { IntegrationsModal } from './components/IntegrationsModal'
import { Sidebar } from './components/Sidebar'
import type { ActivePage } from './components/Sidebar'
import { Dashboard } from './pages/Dashboard'
import { Documents } from './pages/Documents'
import { HiringDashboard } from './pages/HiringDashboard'
import { TalentPipeline } from './pages/TalentPipeline'
import {
  claimWorkspace,
  extractApiError,
  extractStatusCode,
  getAuthStatus,
  getDocuments,
  getHealth,
  logoutWorkspace,
  setAiProvider,
} from './services/api'
import type {
  AiProviderId,
  AuthStatusResponse,
  ChatMessage,
  DocumentsResponse,
  HealthStatus,
} from './services/api'

function getInitialOAuthNotice(): {
  type: 'success' | 'error'
  text: string
  openModal: boolean
} | null {
  const params = new URLSearchParams(window.location.search)
  const connected = params.get('connected')
  const authError = params.get('auth_error')
  const provider = params.get('provider')

  if (!connected && !authError) return null
  window.history.replaceState({}, '', window.location.pathname)

  if (connected) {
    return {
      type: 'success',
      text: `${connected.toUpperCase()} connected!`,
      openModal: true,
    }
  }

  return {
    type: 'error',
    text: `${provider ? `${provider.toUpperCase()} ` : ''}OAuth error: ${authError}`,
    openModal: true,
  }
}

interface AppRoute {
  page: ActivePage
  jobId: string | null
  candidateId: string | null
  focus: 'book' | null
}

function parseLocationRoute(pathname: string): AppRoute {
  if (pathname === '/hiring' || pathname === '/hiring/') {
    return { page: 'hiring_dashboard', jobId: null, candidateId: null, focus: null }
  }
  if (pathname === '/jobs' || pathname === '/jobs/') {
    return { page: 'talent', jobId: null, candidateId: null, focus: null }
  }
  if (pathname.startsWith('/jobs/')) {
    const parts = pathname.slice('/jobs/'.length).split('/').filter(Boolean)
    const jobId = parts[0] ? decodeURIComponent(parts[0]).trim() : null
    const candidateId =
      parts[1] === 'candidates' && parts[2]
        ? decodeURIComponent(parts[2]).trim()
        : null
    const focus = parts[3] === 'book' ? 'book' : null
    return { page: 'talent', jobId: jobId || null, candidateId, focus }
  }
  if (pathname === '/documents' || pathname === '/documents/') {
    return { page: 'documents', jobId: null, candidateId: null, focus: null }
  }
  return { page: 'dashboard', jobId: null, candidateId: null, focus: null }
}

export function App() {
  const [initialNotice] = useState(getInitialOAuthNotice)
  const [initialRoute] = useState<AppRoute>(() =>
    parseLocationRoute(window.location.pathname),
  )
  const [activePage, setActivePage] = useState<ActivePage>(initialRoute.page)
  const [activeJobRouteId, setActiveJobRouteId] = useState<string | null>(
    initialRoute.jobId,
  )
  const [activeCandidateRouteId, setActiveCandidateRouteId] = useState<string | null>(
    initialRoute.candidateId,
  )
  const [activeJobFocus, setActiveJobFocus] = useState<'book' | null>(
    initialRoute.focus,
  )
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [integrationsOpen, setIntegrationsOpen] = useState(
    initialNotice?.openModal ?? false,
  )
  const [oauthNotice, setOauthNotice] = useState<{
    type: 'success' | 'error'
    text: string
  } | null>(
    initialNotice
      ? { type: initialNotice.type, text: initialNotice.text }
      : null,
  )
  const [health, setHealth] = useState<HealthStatus | null>(null)
  const [documentsData, setDocumentsData] = useState<DocumentsResponse | null>(
    null,
  )
  const [authStatus, setAuthStatus] = useState<AuthStatusResponse | null>(null)
  const [authLoaded, setAuthLoaded] = useState(false)
  const [backendOnline, setBackendOnline] = useState(false)
  const [backendErrorCode, setBackendErrorCode] = useState<number | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [selectedFile, setSelectedFile] = useState('')
  const [switchingProvider, setSwitchingProvider] = useState(false)
  const [providerError, setProviderError] = useState<string | null>(null)
  const [claimOpen, setClaimOpen] = useState(false)
  const [claimEmail, setClaimEmail] = useState('')
  const [claimPassword, setClaimPassword] = useState('')
  const [claimWsName, setClaimWsName] = useState('')
  const [claimBusy, setClaimBusy] = useState(false)
  const [claimError, setClaimError] = useState<string | null>(null)

  const refreshData = useCallback(async () => {
    try {
      const [healthRes, authRes] = await Promise.all([
        getHealth(),
        getAuthStatus(),
      ])
      setHealth(healthRes)
      setAuthStatus(authRes)
      setBackendOnline(true)
      setBackendErrorCode(null)
      if (authRes.authenticated) {
        const docsRes = await getDocuments()
        setDocumentsData(docsRes)
      } else {
        setDocumentsData(null)
      }
    } catch (err) {
      setBackendOnline(false)
      setBackendErrorCode(extractStatusCode(err))
    } finally {
      setAuthLoaded(true)
    }
  }, [])

  useEffect(() => {
    let active = true
    Promise.all([getHealth(), getAuthStatus()])
      .then(async ([healthRes, authRes]) => {
        if (!active) return
        setHealth(healthRes)
        setAuthStatus(authRes)
        setBackendOnline(true)
        setBackendErrorCode(null)
        if (authRes.authenticated) {
          const docsRes = await getDocuments()
          if (active) setDocumentsData(docsRes)
        }
      })
      .catch((err) => {
        if (active) {
          setBackendOnline(false)
          setBackendErrorCode(extractStatusCode(err))
        }
      })
      .finally(() => {
        if (active) setAuthLoaded(true)
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    const onPopState = () => {
      const next = parseLocationRoute(window.location.pathname)
      setActivePage(next.page)
      setActiveJobRouteId(next.jobId)
      setActiveCandidateRouteId(next.candidateId)
      setActiveJobFocus(next.focus)
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  const navigatePath = (path: string) => {
    if (window.location.pathname !== path) {
      window.history.pushState({}, '', path)
    }
    const next = parseLocationRoute(path)
    setActivePage(next.page)
    setActiveJobRouteId(next.jobId)
    setActiveCandidateRouteId(next.candidateId)
    setActiveJobFocus(next.focus)
    setMobileNavOpen(false)
  }

  const handleNavigate = (page: ActivePage) => {
    if (page === 'hiring_dashboard') {
      navigatePath('/hiring')
      return
    }
    if (page === 'talent') {
      navigatePath('/jobs')
      return
    }
    if (page === 'documents') {
      navigatePath('/documents')
      return
    }
    navigatePath('/')
  }

  const handleAskAboutFile = (fileName: string) => {
    setSelectedFile(fileName)
    navigatePath('/')
  }

  const handleNewChat = () => {
    setMessages([])
    setSelectedFile('')
    navigatePath('/')
  }

  const handleSwitchAiProvider = async (provider: AiProviderId) => {
    if (switchingProvider) return
    setSwitchingProvider(true)
    setProviderError(null)
    try {
      await setAiProvider(provider)
      await refreshData()
    } catch (err) {
      setProviderError(extractApiError(err))
    } finally {
      setSwitchingProvider(false)
    }
  }

  const handleLogout = async () => {
    try {
      await logoutWorkspace()
    } catch {
      // Ignore logout transport errors and clear local UI session state cleanly.
    }
    setMessages([])
    setSelectedFile('')
    setDocumentsData(null)
    setAuthStatus((prev) =>
      prev ? { ...prev, authenticated: false, user: null } : null,
    )
    navigatePath('/')
  }

  const handleClaimSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (claimBusy) return
    setClaimBusy(true)
    setClaimError(null)
    try {
      const updated = await claimWorkspace({
        email: claimEmail.trim(),
        password: claimPassword,
        workspace_name: claimWsName.trim() || undefined,
      })
      setAuthStatus(updated)
      setClaimOpen(false)
      setClaimEmail('')
      setClaimPassword('')
      setClaimWsName('')
    } catch (err) {
      setClaimError(extractApiError(err))
    } finally {
      setClaimBusy(false)
    }
  }

  if (!authLoaded) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-[#FAF9F7] text-xs text-stone-500">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" />
        Loading workspace...
      </div>
    )
  }

  if (!authStatus?.authenticated || !authStatus.user) {
    return (
      <AuthGate
        backendOnline={backendOnline}
        onAuthenticated={async (auth) => {
          setAuthStatus(auth)
          setMessages([])
          setSelectedFile('')
          await refreshData()
        }}
      />
    )
  }

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-white text-stone-900">
      {/* Desktop Sidebar */}
      <div className="hidden h-full md:block">
        <Sidebar
          activePage={activePage}
          onNavigate={handleNavigate}
          onNewChat={handleNewChat}
          health={health}
          user={authStatus.user}
          onLogout={() => void handleLogout()}
          onClaimWorkspace={() => setClaimOpen(true)}
          switchingProvider={switchingProvider}
          providerError={providerError}
          onSwitchAiProvider={(p) => void handleSwitchAiProvider(p)}
        />
      </div>

      {/* Mobile Sidebar Overlay */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-stone-950/40 backdrop-blur-xs"
            onClick={() => setMobileNavOpen(false)}
          />
          <div className="relative z-10 h-full">
            <Sidebar
              activePage={activePage}
              onNavigate={handleNavigate}
              onNewChat={handleNewChat}
              health={health}
              user={authStatus.user}
              onLogout={() => void handleLogout()}
              onClaimWorkspace={() => setClaimOpen(true)}
              switchingProvider={switchingProvider}
              providerError={providerError}
              onSwitchAiProvider={(p) => void handleSwitchAiProvider(p)}
            />
            <button
              type="button"
              onClick={() => setMobileNavOpen(false)}
              aria-label="Close navigation"
              className="absolute top-4 right-3 rounded-lg p-1.5 text-stone-500 hover:bg-stone-200/70 hover:text-stone-900"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Mobile Header */}
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 md:hidden">
          <button
            type="button"
            onClick={() => setMobileNavOpen(true)}
            aria-label="Open navigation"
            className="rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-50"
          >
            <Menu className="h-4 w-4" />
          </button>
          <span className="text-sm font-semibold text-slate-900">
            Enterprise AI Assistant
          </span>
          <span className="w-8" />
        </header>

        <main className="min-h-0 flex-1 overflow-hidden">
          {activePage === 'dashboard' ? (
            <Dashboard
              health={health}
              documentsData={documentsData}
              authStatus={authStatus}
              backendOnline={backendOnline}
              backendErrorCode={backendErrorCode}
              messages={messages}
              onMessagesChange={setMessages}
              selectedFile={selectedFile}
              onSelectFile={setSelectedFile}
              onOpenDocuments={() => handleNavigate('documents')}
              onOpenIntegrations={() => setIntegrationsOpen(true)}
              oauthNotice={oauthNotice}
              onDismissOauthNotice={() => setOauthNotice(null)}
              onRefresh={refreshData}
            />
          ) : activePage === 'hiring_dashboard' ? (
            <HiringDashboard
              user={authStatus.user}
              onOpenJob={(jobId, candId) =>
                navigatePath(
                  candId
                    ? `/jobs/${encodeURIComponent(jobId)}/candidates/${encodeURIComponent(candId)}`
                    : `/jobs/${encodeURIComponent(jobId)}`,
                )
              }
              onCreateNewJob={() => navigatePath('/jobs')}
            />
          ) : activePage === 'talent' ? (
            <TalentPipeline
              routeJobId={activeJobRouteId}
              routeCandidateId={activeCandidateRouteId}
              routeFocus={activeJobFocus}
              onNavigateJob={(jobId) =>
                navigatePath(jobId ? `/jobs/${encodeURIComponent(jobId)}` : '/jobs')
              }
              onNavigateBookingRoute={(jobId, candId) =>
                navigatePath(
                  `/jobs/${encodeURIComponent(jobId)}/candidates/${encodeURIComponent(candId)}/book`,
                )
              }
              authStatus={authStatus}
              onOpenIntegrations={() => setIntegrationsOpen(true)}
              onRefreshAll={refreshData}
            />
          ) : (
            <Documents
              documentsData={documentsData}
              onRefresh={refreshData}
              onAskAboutFile={handleAskAboutFile}
              onBackToAssistant={() => handleNavigate('dashboard')}
            />
          )}
        </main>
      </div>

      <IntegrationsModal
        open={integrationsOpen}
        onClose={() => setIntegrationsOpen(false)}
        authStatus={authStatus}
        onRefreshAll={refreshData}
      />

      {claimOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/40 p-4">
          <div className="w-full max-w-sm rounded-2xl border border-stone-200 bg-white p-5 shadow-lg">
            <h2 className="text-sm font-semibold text-stone-900">
              Secure Current Workspace
            </h2>
            <p className="mt-1 text-xs text-stone-500">
              Attach an email & password so you can sign back into this workspace anytime and keep other users out.
            </p>
            {claimError && (
              <div className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-800">
                {claimError}
              </div>
            )}
            <form onSubmit={(e) => void handleClaimSubmit(e)} className="mt-3 space-y-3">
              <input
                value={claimWsName}
                onChange={(e) => setClaimWsName(e.target.value)}
                placeholder="Workspace name (optional)"
                className="w-full rounded-lg border border-stone-200 px-3 py-2 text-xs focus:outline-none"
              />
              <input
                type="email"
                required
                value={claimEmail}
                onChange={(e) => setClaimEmail(e.target.value)}
                placeholder="Email address"
                className="w-full rounded-lg border border-stone-200 px-3 py-2 text-xs focus:outline-none"
              />
              <input
                type="password"
                required
                minLength={6}
                value={claimPassword}
                onChange={(e) => setClaimPassword(e.target.value)}
                placeholder="Password (min 6 chars)"
                className="w-full rounded-lg border border-stone-200 px-3 py-2 text-xs focus:outline-none"
              />
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setClaimOpen(false)}
                  className="rounded-lg border border-stone-200 px-3 py-1.5 text-xs text-stone-600 hover:bg-stone-100"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={claimBusy}
                  className="rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                >
                  {claimBusy ? 'Saving...' : 'Save Credentials'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}

export default App
