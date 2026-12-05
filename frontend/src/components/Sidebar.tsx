import { BarChart3, Briefcase, Cpu, Loader2, LogOut, MessageSquare, Plus, Shield, Sparkles } from 'lucide-react'
import type { AiProviderId, HealthStatus, WorkspaceUser } from '../services/api'

export type ActivePage = 'dashboard' | 'hiring_dashboard' | 'talent' | 'documents'

interface SidebarProps {
  activePage: ActivePage
  onNavigate: (page: ActivePage) => void
  onNewChat: () => void
  health?: HealthStatus | null
  user?: WorkspaceUser | null
  onLogout?: () => void
  onClaimWorkspace?: () => void
  switchingProvider?: boolean
  providerError?: string | null
  onSwitchAiProvider?: (provider: AiProviderId) => void
}

export function Sidebar({
  activePage,
  onNavigate,
  onNewChat,
  health,
  user = null,
  onLogout,
  onClaimWorkspace,
  switchingProvider = false,
  providerError = null,
  onSwitchAiProvider,
}: SidebarProps) {
  const isAssistantActive = activePage === 'dashboard'
  const isHiringDashboardActive = activePage === 'hiring_dashboard'
  const isTalentActive = activePage === 'talent'
  const activeProvider: AiProviderId =
    health?.ai_provider === 'gemini' ? 'gemini' : 'ollama'

  return (
    <aside className="flex h-full w-60 shrink-0 flex-col justify-between border-r border-stone-200/80 bg-[#F7F7F5] text-stone-700">
      <div className="p-3.5">
        <div className="mb-4 flex items-center justify-between px-2 py-1.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-stone-900 text-white shadow-2xs">
              <Sparkles className="h-3.5 w-3.5" />
            </div>
            <span className="text-sm font-semibold tracking-tight text-stone-900">
              Enterprise AI
            </span>
          </div>

          <button
            type="button"
            onClick={onNewChat}
            title="New chat"
            className="rounded-lg p-1.5 text-stone-500 transition hover:bg-stone-200/70 hover:text-stone-900"
          >
            <Plus className="h-4 w-4" />
          </button>
        </div>

        <nav className="space-y-0.5" aria-label="Primary Navigation">
          <button
            type="button"
            onClick={() => onNavigate('dashboard')}
            className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] font-medium transition ${
              isAssistantActive
                ? 'bg-stone-200/75 text-stone-900'
                : 'text-stone-600 hover:bg-stone-200/50 hover:text-stone-900'
            }`}
          >
            <MessageSquare className="h-4 w-4 text-stone-500" />
            <span>AI Assistant</span>
          </button>

          <button
            type="button"
            onClick={() => onNavigate('hiring_dashboard')}
            className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] font-medium transition ${
              isHiringDashboardActive
                ? 'bg-stone-200/75 text-stone-900'
                : 'text-stone-600 hover:bg-stone-200/50 hover:text-stone-900'
            }`}
          >
            <BarChart3 className="h-4 w-4 text-stone-500" />
            <span>Hiring Dashboard</span>
          </button>

          <button
            type="button"
            onClick={() => onNavigate('talent')}
            className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] font-medium transition ${
              isTalentActive
                ? 'bg-stone-200/75 text-stone-900'
                : 'text-stone-600 hover:bg-stone-200/50 hover:text-stone-900'
            }`}
          >
            <Briefcase className="h-4 w-4 text-stone-500" />
            <span>Email AI Talent</span>
          </button>
        </nav>
      </div>

      <div className="space-y-2.5 border-t border-stone-200/80 p-3.5 text-[11px] text-stone-500">
        {onSwitchAiProvider && (
          <div className="space-y-1.5 px-1">
            <div className="flex items-center justify-between text-[10px] font-semibold tracking-wider text-stone-400 uppercase">
              <span className="inline-flex items-center gap-1">
                <Cpu className="h-3 w-3" />
                AI Provider
              </span>
              {switchingProvider && <Loader2 className="h-3 w-3 animate-spin" />}
            </div>
            <div className="grid grid-cols-2 gap-1 rounded-lg border border-stone-200 bg-white p-0.5">
              <button
                type="button"
                disabled={switchingProvider}
                onClick={() => onSwitchAiProvider('ollama')}
                className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${
                  activeProvider === 'ollama'
                    ? 'bg-stone-900 text-white shadow-2xs'
                    : 'text-stone-600 hover:bg-stone-100'
                }`}
              >
                Ollama
              </button>
              <button
                type="button"
                disabled={switchingProvider}
                onClick={() => onSwitchAiProvider('gemini')}
                className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${
                  activeProvider === 'gemini'
                    ? 'bg-stone-900 text-white shadow-2xs'
                    : 'text-stone-600 hover:bg-stone-100'
                }`}
              >
                Gemini
              </button>
            </div>
            <div className="truncate px-0.5 text-[10px] text-stone-400">
              Active: {health?.chat_model || (activeProvider === 'ollama' ? 'qwen3:8b' : 'gemini-2.5-flash')}
            </div>
            {providerError && (
              <div className="rounded bg-rose-50 px-1.5 py-1 text-[10px] text-rose-700">
                {providerError}
              </div>
            )}
          </div>
        )}
        <div className="px-2 text-[10px] text-stone-400">
          {activeProvider === 'ollama' ? 'Ollama Qwen3' : 'Google Gemini'} · pgvector Hybrid RAG
        </div>

        {user && (
          <div className="space-y-1.5 rounded-xl border border-stone-200 bg-white p-2.5">
            <div className="truncate text-[11px] font-semibold text-stone-900">
              {user.workspace_name || 'Workspace'}
            </div>
            <div className="truncate text-[10px] text-stone-500">
              {user.email || user.display_name || user.id}
            </div>
            {user.has_password === false && onClaimWorkspace && (
              <button
                type="button"
                onClick={onClaimWorkspace}
                className="inline-flex w-full items-center justify-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2 py-1 text-[10px] font-medium text-amber-900 transition hover:bg-amber-100"
              >
                <Shield className="h-3 w-3" />
                Set Email & Password
              </button>
            )}
            {onLogout && (
              <button
                type="button"
                onClick={onLogout}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-stone-200 bg-[#FAF9F7] px-2 py-1 text-[11px] font-medium text-stone-700 transition hover:bg-stone-100"
              >
                <LogOut className="h-3 w-3" />
                Sign Out
              </button>
            )}
          </div>
        )}
      </div>
    </aside>
  )
}
