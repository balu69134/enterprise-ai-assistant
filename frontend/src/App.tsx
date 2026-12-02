import { useCallback, useEffect, useState } from 'react'
import { Menu, X } from 'lucide-react'
import { IntegrationsModal } from './components/IntegrationsModal'
import { Sidebar } from './components/Sidebar'
import type { ActivePage } from './components/Sidebar'
import { Dashboard } from './pages/Dashboard'
import { Documents } from './pages/Documents'
import { TalentPipeline } from './pages/TalentPipeline'
import {
  extractApiError,
  extractStatusCode,
  getAuthStatus,
  getDocuments,
  getHealth,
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
  const [backendOnline, setBackendOnline] = useState(false)
  const [backendErrorCode, setBackendErrorCode] = useState<number | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [selectedFile, setSelectedFile] = useState('')
  const [switchingProvider, setSwitchingProvider] = useState(false)
  const [providerError, setProviderError] = useState<string | null>(null)

  const refreshData = useCallback(async () => {
    try {
      const [healthRes, docsRes, authRes] = await Promise.all([
        getHealth(),
        getDocuments(),
        getAuthStatus(),
      ])
      setHealth(healthRes)
      setDocumentsData(docsRes)
      setAuthStatus(authRes)
      setBackendOnline(true)
      setBackendErrorCode(null)
    } catch (err) {
      setBackendOnline(false)
      setBackendErrorCode(extractStatusCode(err))
    }
  }, [])

  useEffect(() => {
    let active = true
    Promise.all([getHealth(), getDocuments(), getAuthStatus()])
      .then(([healthRes, docsRes, authRes]) => {
        if (!active) return
        setHealth(healthRes)
        setDocumentsData(docsRes)
        setAuthStatus(authRes)
        setBackendOnline(true)
        setBackendErrorCode(null)
      })
      .catch((err) => {
        if (active) {
          setBackendOnline(false)
          setBackendErrorCode(extractStatusCode(err))
        }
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

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-white text-stone-900">
      {/* Desktop Sidebar */}
      <div className="hidden h-full md:block">
        <Sidebar
          activePage={activePage}
          onNavigate={handleNavigate}
          onNewChat={handleNewChat}
          health={health}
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
    </div>
  )
}

export default App
