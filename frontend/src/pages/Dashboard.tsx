import { useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  RefreshCw,
  X,
} from 'lucide-react'
import { ChatWindow } from '../components/ChatWindow'
import type {
  AuthStatusResponse,
  ChatMessage,
  DocumentsResponse,
  HealthStatus,
} from '../services/api'
import { extractApiError, triggerIngestion } from '../services/api'

interface DashboardProps {
  health: HealthStatus | null
  documentsData: DocumentsResponse | null
  authStatus: AuthStatusResponse | null
  backendOnline: boolean
  backendErrorCode: number | null
  messages: ChatMessage[]
  onMessagesChange: React.Dispatch<React.SetStateAction<ChatMessage[]>>
  selectedFile: string
  onSelectFile: (file: string) => void
  onOpenDocuments: () => void
  onOpenIntegrations: () => void
  oauthNotice: { type: 'success' | 'error'; text: string } | null
  onDismissOauthNotice: () => void
  onRefresh: () => Promise<void>
}

export function Dashboard({
  health,
  documentsData,
  authStatus,
  backendOnline,
  backendErrorCode,
  messages,
  onMessagesChange,
  selectedFile,
  onSelectFile,
  onOpenDocuments,
  onOpenIntegrations,
  oauthNotice,
  onDismissOauthNotice,
  onRefresh,
}: DashboardProps) {
  const [isSyncing, setIsSyncing] = useState(false)
  const [syncError, setSyncError] = useState<string | null>(null)

  const indexedFiles = health?.indexed_files ?? []
  const chatDisabled = !backendOnline

  const indexedSet = new Set(indexedFiles)
  const pendingFiles = (documentsData?.files_on_disk ?? []).filter(
    (relPath) => {
      const fileName = relPath.split(/[/\\]/).pop() ?? relPath
      return !indexedSet.has(fileName)
    },
  )

  const handleSyncPending = async () => {
    if (isSyncing) return
    setIsSyncing(true)
    setSyncError(null)
    try {
      await triggerIngestion(false)
      await onRefresh()
    } catch (error) {
      setSyncError(extractApiError(error))
    } finally {
      setIsSyncing(false)
    }
  }

  const hasBanners =
    Boolean(oauthNotice) ||
    !backendOnline ||
    (backendOnline && health?.infrastructure?.postgres === false) ||
    (backendOnline && !health?.api_key_configured) ||
    (backendOnline && pendingFiles.length > 0) ||
    Boolean(syncError)

  return (
    <div className="flex h-full min-h-0 flex-col bg-white">
      {hasBanners && (
        <div className="mx-auto w-full max-w-3xl space-y-2 px-4 pt-3">
          {oauthNotice && (
            <div
              className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs ${oauthNotice.type === 'success'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                : 'border-rose-200 bg-rose-50 text-rose-800'
                }`}
            >
              <div className="flex items-center gap-2">
                {oauthNotice.type === 'success' ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                ) : (
                  <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
                )}
                <span>{oauthNotice.text}</span>
              </div>
              <button
                type="button"
                onClick={onDismissOauthNotice}
                className="rounded p-1 opacity-70 hover:bg-black/5 hover:opacity-100"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {!backendOnline && (
            <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-800">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-rose-600" />
              <span className="font-mono">{backendErrorCode ?? 503}</span>
            </div>
          )}

          {backendOnline && health?.infrastructure?.postgres === false && (
            <div className="flex items-center gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
              <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
              {health.infrastructure.database_target === 'supabase' ? (
                <span>
                  Supabase PostgreSQL is not connected yet.{' '}
                  {health.infrastructure.postgres_error ||
                    'Replace [YOUR-DATABASE-PASSWORD] in .env and restart the backend.'}
                </span>
              ) : (
                <span>
                  PostgreSQL + pgvector is offline. Start Docker Desktop and run{' '}
                  <code className="rounded bg-rose-100 px-1.5 py-0.5 font-mono">
                    docker compose up -d
                  </code>
                  .
                </span>
              )}
            </div>
          )}

          {backendOnline && !health?.api_key_configured && (
            <div className="flex items-center gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
              {health?.ai_provider === 'ollama' ? (
                <span>
                  Ollama server at{' '}
                  <code className="rounded bg-amber-100 px-1.5 py-0.5 font-mono">
                    {health.ollama?.base_url || 'http://localhost:11434'}
                  </code>{' '}
                  is unreachable. Start Ollama and ensure{' '}
                  <code className="font-mono">{health.chat_model || 'qwen3:8b'}</code>{' '}
                  and{' '}
                  <code className="font-mono">
                    {health.embedding_model || 'qwen3-embedding:0.6b'}
                  </code>{' '}
                  are pulled.
                </span>
              ) : (
                <span>
                  <code className="rounded bg-amber-100 px-1.5 py-0.5 font-mono">
                    GOOGLE_API_KEY
                  </code>{' '}
                  is not configured in <code className="font-mono">.env</code>.
                </span>
              )}
            </div>
          )}

          {backendOnline && pendingFiles.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-950">
              <span>
                <strong>{pendingFiles.length}</strong> file
                {pendingFiles.length > 1 ? 's' : ''} in{' '}
                <code className="rounded bg-amber-100 px-1 py-0.5 font-mono">
                  data/documents
                </code>{' '}
                not yet indexed.
              </span>
              <button
                type="button"
                onClick={() => void handleSyncPending()}
                disabled={isSyncing}
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 font-medium text-white transition hover:bg-amber-700 disabled:opacity-60"
              >
                {isSyncing ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <RefreshCw className="h-3 w-3" />
                )}
                {isSyncing ? 'Indexing...' : 'Index Pending Files'}
              </button>
            </div>
          )}

          {syncError && (
            <div className="flex items-center gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
              <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
              <span>{syncError}</span>
            </div>
          )}
        </div>
      )}

      <div className="min-h-0 flex-1">
        <ChatWindow
          messages={messages}
          onMessagesChange={onMessagesChange}
          indexedFiles={indexedFiles}
          selectedFile={selectedFile}
          onSelectFile={onSelectFile}
          onOpenUpload={onOpenDocuments}
          onOpenIntegrations={onOpenIntegrations}
          authStatus={authStatus}
          disabled={chatDisabled}
        />
      </div>
    </div>
  )
}
