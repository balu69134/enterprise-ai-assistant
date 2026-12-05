import { useState } from 'react'
import type { FormEvent } from 'react'
import { Loader2, Lock, ShieldCheck, Sparkles, UserPlus } from 'lucide-react'
import type { AuthStatusResponse } from '../services/api'
import {
  extractApiError,
  loginWorkspace,
  registerWorkspace,
} from '../services/api'

interface AuthGateProps {
  onAuthenticated: (auth: AuthStatusResponse) => Promise<void> | void
  backendOnline: boolean
  initialNotice?: string | null
}

export function AuthGate({
  onAuthenticated,
  backendOnline,
  initialNotice = null,
}: AuthGateProps) {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [workspaceName, setWorkspaceName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(initialNotice)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const auth =
        mode === 'login'
          ? await loginWorkspace({ email: email.trim(), password })
          : await registerWorkspace({
              email: email.trim(),
              password,
              display_name: displayName.trim() || undefined,
              workspace_name: workspaceName.trim() || undefined,
            })
      await onAuthenticated(auth)
    } catch (err) {
      setError(extractApiError(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen w-screen items-center justify-center bg-[#FAF9F7] p-4 text-stone-900">
      <div className="w-full max-w-md rounded-2xl border border-stone-200 bg-white p-7 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-stone-900 text-white shadow-2xs">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-stone-900">
              Enterprise AI Platform
            </h1>
            <p className="text-xs text-stone-500">
              Isolated workspaces for AI Assistant & Email AI Talent
            </p>
          </div>
        </div>

        <div className="mt-5 grid grid-cols-2 gap-1 rounded-xl border border-stone-200 bg-[#FAF9F7] p-1">
          <button
            type="button"
            onClick={() => {
              setMode('login')
              setError(null)
            }}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium transition ${
              mode === 'login'
                ? 'bg-stone-900 text-white shadow-2xs'
                : 'text-stone-600 hover:text-stone-900'
            }`}
          >
            <Lock className="h-3.5 w-3.5" />
            Sign In
          </button>
          <button
            type="button"
            onClick={() => {
              setMode('register')
              setError(null)
            }}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium transition ${
              mode === 'register'
                ? 'bg-stone-900 text-white shadow-2xs'
                : 'text-stone-600 hover:text-stone-900'
            }`}
          >
            <UserPlus className="h-3.5 w-3.5" />
            Create Workspace
          </button>
        </div>

        {!backendOnline && (
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            Backend API is offline (`http://127.0.0.1:8000`). Start FastAPI before signing in.
          </div>
        )}

        {error && (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
            {error}
          </div>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-3.5">
          {mode === 'register' && (
            <>
              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">
                  Workspace Name
                </label>
                <input
                  value={workspaceName}
                  onChange={(e) => setWorkspaceName(e.target.value)}
                  placeholder="e.g. Acme Recruiting"
                  className="w-full rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">
                  Your Name
                </label>
                <input
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="e.g. Priya Sharma"
                  className="w-full rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                />
              </div>
            </>
          )}

          <div>
            <label className="mb-1 block text-xs font-medium text-stone-700">
              Email Address
            </label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@company.com"
              className="w-full rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-stone-700">
              Password {mode === 'register' && <span className="text-stone-400">(min 6 chars)</span>}
            </label>
            <input
              type="password"
              required
              minLength={mode === 'register' ? 6 : 1}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              className="w-full rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
            />
          </div>

          <button
            type="submit"
            disabled={busy || !backendOnline}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-stone-900 px-4 py-2.5 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-50"
          >
            {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {mode === 'login' ? 'Sign In to Workspace' : 'Create Isolated Workspace'}
          </button>
        </form>

        <div className="mt-5 flex items-start gap-2 rounded-xl bg-[#FAF9F7] p-3 text-[11px] leading-relaxed text-stone-500">
          <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-700" />
          <span>
            Each account gets an isolated workspace: private recruitment jobs, candidate evaluations, uploaded documents, and OAuth app connections.
          </span>
        </div>
      </div>
    </div>
  )
}
