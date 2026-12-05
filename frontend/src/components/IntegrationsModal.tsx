import { useState } from 'react'
import {
  AlertCircle,
  BookOpen,
  Calendar,
  CheckCircle2,
  ExternalLink,
  GitBranch,
  HardDrive,
  Hash,
  Loader2,
  Mail,
  RefreshCw,
  Share2,
  Unplug,
  X,
} from 'lucide-react'
import type {
  AuthStatusResponse,
  OAuthProviderId,
} from '../services/api'
import {
  disconnectProvider,
  extractApiError,
  getOAuthStartUrl,
  syncConnector,
} from '../services/api'

interface IntegrationsModalProps {
  open: boolean
  onClose: () => void
  authStatus: AuthStatusResponse | null
  onRefreshAll: () => Promise<void>
}

const PROVIDER_META: {
  id: OAuthProviderId
  title: string
  description: string
  envHint: string
  icon: typeof Mail
  accent: string
}[] = [
  {
    id: 'gmail',
    title: 'Gmail',
    description: 'Emails, threads & attachments',
    envHint: 'GOOGLE_CLIENT_ID & GOOGLE_CLIENT_SECRET',
    icon: Mail,
    accent: 'bg-rose-50 text-rose-600 ring-rose-200',
  },
  {
    id: 'google_calendar',
    title: 'Google Calendar',
    description: 'Availability, events & Google Meet links',
    envHint: 'GOOGLE_CALENDAR_CLIENT_ID & GOOGLE_CALENDAR_CLIENT_SECRET',
    icon: Calendar,
    accent: 'bg-blue-50 text-blue-600 ring-blue-200',
  },
  {
    id: 'outlook',
    title: 'Outlook',
    description: 'Outlook mail & resume attachments',
    envHint: 'MICROSOFT_CLIENT_ID & MICROSOFT_CLIENT_SECRET',
    icon: Mail,
    accent: 'bg-sky-50 text-sky-600 ring-sky-200',
  },
  {
    id: 'slack',
    title: 'Slack',
    description: 'Channels, messages & threads',
    envHint: 'SLACK_CLIENT_ID & SLACK_CLIENT_SECRET',
    icon: Hash,
    accent: 'bg-violet-50 text-violet-600 ring-violet-200',
  },
  {
    id: 'github',
    title: 'GitHub',
    description: 'Repos, READMEs, issues & PRs',
    envHint: 'GITHUB_CLIENT_ID & GITHUB_CLIENT_SECRET',
    icon: GitBranch,
    accent: 'bg-stone-100 text-stone-800 ring-stone-200',
  },
  {
    id: 'notion',
    title: 'Notion',
    description: 'Pages, subpages & databases',
    envHint: 'NOTION_CLIENT_ID & NOTION_CLIENT_SECRET',
    icon: BookOpen,
    accent: 'bg-stone-100 text-stone-800 ring-stone-200',
  },
  {
    id: 'google_drive',
    title: 'Google Drive',
    description: 'Docs, Sheets, Slides & PDFs',
    envHint: 'GOOGLE_CLIENT_ID & GOOGLE_CLIENT_SECRET',
    icon: HardDrive,
    accent: 'bg-sky-50 text-sky-700 ring-sky-200',
  },
  {
    id: 'linkedin',
    title: 'LinkedIn',
    description: 'Publish job openings & track shared posts',
    envHint: 'LINKEDIN_CLIENT_ID & LINKEDIN_CLIENT_SECRET',
    icon: Share2,
    accent: 'bg-sky-50 text-[#0A66C2] ring-sky-200',
  },
]

export function IntegrationsModal({
  open,
  onClose,
  authStatus,
  onRefreshAll,
}: IntegrationsModalProps) {
  const [busyProvider, setBusyProvider] = useState<OAuthProviderId | null>(null)
  const [feedback, setFeedback] = useState<{
    type: 'success' | 'error'
    text: string
  } | null>(null)

  if (!open) return null

  const handleSync = async (provider: OAuthProviderId) => {
    setBusyProvider(provider)
    setFeedback(null)
    try {
      const res = await syncConnector(provider)
      await onRefreshAll()
      setFeedback({ type: 'success', text: res.message })
    } catch (error) {
      setFeedback({ type: 'error', text: extractApiError(error) })
    } finally {
      setBusyProvider(null)
    }
  }

  const handleDisconnect = async (provider: OAuthProviderId) => {
    setBusyProvider(provider)
    setFeedback(null)
    try {
      await disconnectProvider(provider)
      await onRefreshAll()
      setFeedback({
        type: 'success',
        text: `Disconnected ${provider.toUpperCase()}.`,
      })
    } catch (error) {
      setFeedback({ type: 'error', text: extractApiError(error) })
    } finally {
      setBusyProvider(null)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/45 p-4 backdrop-blur-xs">
      <div className="flex max-h-[85vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-stone-200 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-stone-900">
              Connected Apps (OAuth 2.0)
            </h2>
            <p className="text-[11px] text-stone-500">
              Connect accounts to search across your workspace.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close integrations"
            className="rounded-lg p-1 text-stone-400 transition hover:bg-stone-100 hover:text-stone-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-2 overflow-y-auto p-4">
          {feedback && (
            <div
              className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-xs ${
                feedback.type === 'success'
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                  : 'border-rose-200 bg-rose-50 text-rose-800'
              }`}
            >
              {feedback.type === 'success' ? (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
              ) : (
                <AlertCircle className="h-3.5 w-3.5 shrink-0 text-rose-600" />
              )}
              <span>{feedback.text}</span>
            </div>
          )}

          {PROVIDER_META.map((item) => {
            const Icon = item.icon
            const status = authStatus?.providers[item.id]
            const isConnected = status?.connected ?? false
            const isConfigured = status?.configured ?? false
            const isBusy = busyProvider === item.id

            return (
              <div
                key={item.id}
                className="flex items-center justify-between gap-3 rounded-xl border border-stone-200/80 bg-[#FAF9F7] px-3.5 py-2.5"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <div
                    className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ring-1 ${item.accent}`}
                  >
                    <Icon className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-stone-900">
                        {item.title}
                      </span>
                      {isConnected ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 ring-1 ring-emerald-200">
                          <CheckCircle2 className="h-2.5 w-2.5" />
                          {status?.account_label || 'Connected'}
                        </span>
                      ) : (
                        <span className="rounded-full bg-stone-200/70 px-1.5 py-0.5 text-[10px] font-medium text-stone-600">
                          Not connected
                        </span>
                      )}
                    </div>
                    <p className="truncate text-[11px] text-stone-500">
                      {isConnected && status?.last_synced_at
                        ? `${status.synced_items_count} synced · ${new Date(status.last_synced_at).toLocaleDateString()}`
                        : item.description}
                    </p>
                    {status?.last_error && (
                      <p className="truncate text-[10px] text-rose-600">
                        {status.last_error}
                      </p>
                    )}
                  </div>
                </div>

                <div className="flex shrink-0 items-center gap-1.5">
                  {isConnected ? (
                    <>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleSync(item.id)}
                        className="inline-flex items-center gap-1 rounded-lg bg-stone-900 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-stone-800 disabled:opacity-60"
                      >
                        {isBusy ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <RefreshCw className="h-3 w-3" />
                        )}
                        Sync
                      </button>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleDisconnect(item.id)}
                        title="Disconnect"
                        className="inline-flex items-center rounded-lg border border-stone-200 bg-white p-1.5 text-stone-500 transition hover:bg-rose-50 hover:text-rose-700 disabled:opacity-60"
                      >
                        <Unplug className="h-3.5 w-3.5" />
                      </button>
                    </>
                  ) : (
                    <a
                      href={isConfigured ? getOAuthStartUrl(item.id) : undefined}
                      title={!isConfigured ? `Requires ${item.envHint} in .env` : undefined}
                      onClick={(e) => {
                        if (!isConfigured) {
                          e.preventDefault()
                          setFeedback({
                            type: 'error',
                            text: `Set ${item.envHint} in .env to connect ${item.title}.`,
                          })
                        }
                      }}
                      className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] font-medium transition ${
                        isConfigured
                          ? 'bg-stone-900 text-white hover:bg-stone-800'
                          : 'cursor-not-allowed border border-stone-200 bg-white text-stone-400'
                      }`}
                    >
                      <span>Connect</span>
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
              </div>
            )
          })}
        </div>

        <div className="flex justify-end border-t border-stone-200 bg-[#FAF9F7] px-5 py-3">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-stone-200 bg-white px-3.5 py-1.5 text-xs font-medium text-stone-700 transition hover:bg-stone-100 hover:text-stone-900"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  )
}
