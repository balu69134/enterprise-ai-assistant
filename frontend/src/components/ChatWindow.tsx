import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent, KeyboardEvent } from 'react'
import {
  ArrowUp,
  AtSign,
  Briefcase,
  ChevronDown,
  FileText,
  FolderKanban,
  Layers,
  ListChecks,
  Paperclip,
  Plus,
  Search,
  Sparkles,
  Square,
  Trash2,
  User as UserIcon,
  X,
} from 'lucide-react'
import type {
  AuthStatusResponse,
  ChatMessage,
  MentionEntity,
  MentionReference,
  MentionType,
  OAuthProviderId,
} from '../services/api'
import {
  extractApiError,
  searchMentions,
  streamQueryAssistant,
} from '../services/api'
import { MessageBubble } from './MessageBubble'

interface ChatWindowProps {
  messages: ChatMessage[]
  onMessagesChange: React.Dispatch<React.SetStateAction<ChatMessage[]>>
  indexedFiles: string[]
  selectedFile: string
  onSelectFile: (file: string) => void
  onOpenUpload: () => void
  onOpenIntegrations: () => void
  authStatus: AuthStatusResponse | null
  disabled?: boolean
}

interface MentionTrigger {
  start: number
  end: number
  query: string
}

const APP_CATALOG: ReadonlyArray<{ provider: OAuthProviderId; label: string }> = [
  { provider: 'github', label: 'GitHub' },
  { provider: 'notion', label: 'Notion' },
  { provider: 'gmail', label: 'Gmail' },
  { provider: 'google_calendar', label: 'Google Calendar' },
  { provider: 'outlook', label: 'Outlook' },
  { provider: 'google_drive', label: 'Google Drive' },
  { provider: 'slack', label: 'Slack' },
]

type MentionDropdownItem =
  | { kind: 'entity'; entity: MentionEntity }
  | {
    kind: 'connect_app'
    provider: OAuthProviderId
    label: string
    subtitle: string
    configured: boolean
  }

let messageCounter = 0
function createMessageId(prefix: string): string {
  messageCounter += 1
  return `${prefix}-${messageCounter}`
}

function formatCurrentTime(): string {
  return new Date().toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })
}

function detectMentionTrigger(
  value: string,
  cursorPos: number,
): MentionTrigger | null {
  const beforeCursor = value.slice(0, cursorPos)
  const match = beforeCursor.match(/(?:^|\s)@([^\s@]{0,40})$/)
  if (!match) return null
  const atIndex = beforeCursor.lastIndexOf('@')
  if (atIndex < 0) return null
  return {
    start: atIndex,
    end: cursorPos,
    query: match[1] ?? '',
  }
}

function MentionTypeIcon({
  type,
  sourcePlatform,
}: {
  type: MentionType
  sourcePlatform?: string | null
}) {
  if (type === 'platform') {
    if (sourcePlatform === 'talent') return <Briefcase className="h-3.5 w-3.5 text-stone-700" />
    if (sourcePlatform === 'gmail') return <GmailBrandIcon />
    if (sourcePlatform === 'google_calendar') return <GoogleCalendarBrandIcon />
    if (sourcePlatform === 'outlook') return <OutlookBrandIcon />
    if (sourcePlatform === 'slack') return <SlackBrandIcon />
    if (sourcePlatform === 'github') return <GitHubBrandIcon />
    if (sourcePlatform === 'notion') return <NotionBrandIcon />
    if (sourcePlatform === 'google_drive') return <GoogleDriveBrandIcon />
    return <Layers className="h-3.5 w-3.5 text-indigo-500" />
  }
  if (type === 'document') return <FileText className="h-3.5 w-3.5 text-stone-500" />
  if (type === 'project') {
    return sourcePlatform === 'talent' ? (
      <Briefcase className="h-3.5 w-3.5 text-stone-700" />
    ) : (
      <FolderKanban className="h-3.5 w-3.5 text-amber-600" />
    )
  }
  return <UserIcon className="h-3.5 w-3.5 text-emerald-600" />
}

function NotionAvatarLarge() {
  return (
    <div className="flex h-13 w-13 items-center justify-center rounded-full border border-stone-200/90 bg-white shadow-[0_2px_12px_rgba(0,0,0,0.06)]">
      <svg
        viewBox="0 0 32 32"
        className="h-7 w-7 text-stone-900"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M9.5 12c1.6-1.4 3.6-1.4 5.2 0" />
        <path d="M17.8 12c1.6-1.4 3.6-1.4 5.2 0" />
        <circle cx="12.2" cy="14.8" r="1.2" fill="currentColor" stroke="none" />
        <circle cx="20.4" cy="14.8" r="1.2" fill="currentColor" stroke="none" />
        <path d="M16.2 14l-2 5.6h3" />
      </svg>
    </div>
  )
}

function SlackBrandIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4">
      <path
        fill="#E01E5A"
        d="M5.042 15.165a2.528 2.528 0 0 1-2.52 2.523A2.528 2.528 0 0 1 0 15.165a2.527 2.527 0 0 1 2.522-2.52h2.52v2.52zm1.271 0a2.527 2.527 0 0 1 2.521-2.52 2.527 2.527 0 0 1 2.521 2.52v6.313A2.528 2.528 0 0 1 8.834 24a2.528 2.528 0 0 1-2.521-2.522v-6.313z"
      />
      <path
        fill="#36C5F0"
        d="M8.834 5.042a2.528 2.528 0 0 1-2.521-2.52A2.528 2.528 0 0 1 8.834 0a2.528 2.528 0 0 1 2.521 2.522v2.52H8.834zm0 1.271a2.528 2.528 0 0 1 2.521 2.521 2.528 2.528 0 0 1-2.521 2.521H2.522A2.528 2.528 0 0 1 0 8.834a2.528 2.528 0 0 1 2.522-2.521h6.312z"
      />
      <path
        fill="#2EB67D"
        d="M18.956 8.834a2.528 2.528 0 0 1 2.522-2.521A2.528 2.528 0 0 1 24 8.834a2.528 2.528 0 0 1-2.522 2.521h-2.522V8.834zm-1.268 0a2.528 2.528 0 0 1-2.523 2.521 2.527 2.527 0 0 1-2.52-2.521V2.522A2.527 2.527 0 0 1 15.165 0a2.528 2.528 0 0 1 2.523 2.522v6.312z"
      />
      <path
        fill="#ECB22E"
        d="M15.165 18.956a2.528 2.528 0 0 1 2.523 2.522A2.528 2.528 0 0 1 15.165 24a2.527 2.527 0 0 1-2.52-2.522v-2.522h2.52zm0-1.268a2.527 2.527 0 0 1-2.52-2.523 2.526 2.526 0 0 1 2.52-2.52h6.313A2.527 2.527 0 0 1 24 15.165a2.528 2.528 0 0 1-2.522 2.523h-6.313z"
      />
    </svg>
  )
}

function GmailBrandIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4">
      <path
        fill="#EA4335"
        d="M24 5.457v13.909c0 .904-.732 1.636-1.636 1.636h-3.819V11.73L12 16.64l-6.545-4.91v9.273H1.636A1.636 1.636 0 0 1 0 19.366V5.457c0-2.023 2.309-3.178 3.927-1.964L5.455 4.64 12 9.548l6.545-4.91 1.528-1.145C21.69 2.28 24 3.434 24 5.457z"
      />
    </svg>
  )
}

function GitHubBrandIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4 fill-stone-900">
      <path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12" />
    </svg>
  )
}

function NotionBrandIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4">
      <rect
        x="3"
        y="3"
        width="18"
        height="18"
        rx="3"
        fill="#FFFFFF"
        stroke="#1C1917"
        strokeWidth="1.8"
      />
      <path
        fill="#1C1917"
        d="M8.5 16.5V7.5h1.8l3.7 5.6V7.5h1.6v9h-1.7l-3.8-5.7v5.7H8.5z"
      />
    </svg>
  )
}

function GoogleDriveBrandIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4">
      <path fill="#0F9D58" d="M8.5 3.5L2 14.8l3.3 5.7 6.5-11.3z" />
      <path fill="#FFCD40" d="M15.5 3.5h-7l6.5 11.3h7z" />
      <path fill="#4285F4" d="M5.3 20.5h13.4l3.3-5.7H8.6z" />
    </svg>
  )
}

function OutlookBrandIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4">
      <rect x="2" y="4" width="12" height="16" rx="2" fill="#0078D4" />
      <path
        fill="#FFFFFF"
        d="M8 8.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6zm0 5.9a2.1 2.1 0 1 1 0-4.2 2.1 2.1 0 0 1 0 4.2z"
      />
      <path fill="#28A8EA" d="M14 7h8v10h-8z" />
    </svg>
  )
}

function GoogleCalendarBrandIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4">
      <rect x="3" y="3" width="18" height="18" rx="3" fill="#4285F4" />
      <rect x="6" y="7" width="12" height="11" rx="1.5" fill="#FFFFFF" />
      <text
        x="12"
        y="15.5"
        textAnchor="middle"
        fontSize="8"
        fontWeight="700"
        fill="#1967D2"
      >
        31
      </text>
    </svg>
  )
}

export function ChatWindow({
  messages,
  onMessagesChange,
  indexedFiles,
  selectedFile,
  onSelectFile,
  onOpenUpload,
  onOpenIntegrations,
  authStatus,
  disabled = false,
}: ChatWindowProps) {
  const [input, setInput] = useState('')
  const [sourceScope, setSourceScope] = useState<string>('')
  const [hybridEnabled, setHybridEnabled] = useState(true)
  const [showAppsStrip, setShowAppsStrip] = useState(true)
  const [isStreaming, setIsStreaming] = useState(false)

  // @ Mention autocomplete and structured token state
  const [mentionTrigger, setMentionTrigger] = useState<MentionTrigger | null>(
    null,
  )
  const [mentionResults, setMentionResults] = useState<MentionEntity[]>([])
  const [mentionLoading, setMentionLoading] = useState(false)
  const [activeIndex, setActiveIndex] = useState(0)
  const [selectedMentions, setSelectedMentions] = useState<MentionReference[]>(
    [],
  )
  const [focusTick, setFocusTick] = useState(0)

  const textareaRef = useRef<HTMLTextAreaElement | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const scrollEndRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (focusTick > 0) {
      textareaRef.current?.focus()
    }
  }, [focusTick])

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isStreaming])

  // Debounced entity search via backend /mentions/search
  useEffect(() => {
    if (!mentionTrigger) return
    let active = true
    const timer = window.setTimeout(() => {
      setMentionLoading(true)
      searchMentions(mentionTrigger.query, 20)
        .then((items) => {
          if (!active) return
          setMentionResults(items)
          setActiveIndex(0)
        })
        .catch(() => {
          if (active) setMentionResults([])
        })
        .finally(() => {
          if (active) setMentionLoading(false)
        })
    }, 110)

    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [mentionTrigger])

  const connectedCount = authStatus
    ? Object.values(authStatus.providers).filter((p) => p.connected).length
    : 0

  const effectiveScopeValue = selectedFile
    ? `file:${selectedFile}`
    : sourceScope

  const handleScopeChange = (val: string) => {
    if (val.startsWith('file:')) {
      onSelectFile(val.slice(5))
      setSourceScope('')
    } else {
      onSelectFile('')
      setSourceScope(val)
    }
  }

  const handleInputChange = (e: ChangeEvent<HTMLTextAreaElement>) => {
    const nextVal = e.target.value
    const cursor = e.target.selectionStart ?? nextVal.length
    setInput(nextVal)
    const trigger = detectMentionTrigger(nextVal, cursor)
    setMentionTrigger(trigger)
    if (!trigger) {
      setMentionResults([])
      setActiveIndex(0)
    }
  }

  const insertMentionToken = (entity: MentionEntity) => {
    const refToken: MentionReference = {
      id: entity.id,
      type: entity.type,
      label: entity.label,
      source_platform: entity.source_platform ?? null,
    }

    setSelectedMentions((prev) =>
      prev.some((m) => m.id === refToken.id && m.type === refToken.type)
        ? prev
        : [...prev, refToken],
    )

    if (mentionTrigger) {
      const before = input.slice(0, mentionTrigger.start)
      const after = input.slice(mentionTrigger.end)
      const nextText = `${before}${after}`.replace(/^\s+/, '')
      setInput(nextText)
    }

    setMentionTrigger(null)
    setMentionResults([])
    setActiveIndex(0)
    setFocusTick((prev) => prev + 1)
  }

  const selectDropdownItem = (item: MentionDropdownItem) => {
    if (item.kind === 'entity') {
      insertMentionToken(item.entity)
      return
    }
    if (mentionTrigger) {
      const before = input.slice(0, mentionTrigger.start)
      const after = input.slice(mentionTrigger.end)
      setInput(`${before}${after}`.replace(/^\s+/, ''))
    }
    setMentionTrigger(null)
    setMentionResults([])
    setActiveIndex(0)
    onOpenIntegrations()
  }

  const normalizedMentionQuery = (mentionTrigger?.query ?? '').trim().toLowerCase()
  const connectedAppResults = mentionResults.filter(
    (entity) =>
      entity.type === 'platform' &&
      entity.source_platform &&
      entity.source_platform !== 'local',
  )
  const connectedProviderSet = new Set(
    connectedAppResults.map((entity) => entity.source_platform ?? ''),
  )
  const instantConnectedApps: MentionEntity[] = mentionTrigger
    ? APP_CATALOG.filter(({ provider, label }) => {
      if (connectedProviderSet.has(provider)) return false
      if (!authStatus?.providers[provider]?.connected) return false
      if (!normalizedMentionQuery) return true
      return (
        label.toLowerCase().includes(normalizedMentionQuery) ||
        provider.toLowerCase().includes(normalizedMentionQuery)
      )
    }).map(({ provider, label }) => {
      const providerStatus = authStatus?.providers[provider]
      return {
        id: `platform:${provider}`,
        type: 'platform',
        label: providerStatus?.label ?? label,
        subtitle: providerStatus?.account_label || 'Connected app',
        source_platform: provider,
      }
    })
    : []
  const allConnectedApps = [...connectedAppResults, ...instantConnectedApps]
  const allConnectedSet = new Set(
    allConnectedApps.map((entity) => entity.source_platform ?? ''),
  )
  const connectableApps: MentionDropdownItem[] = mentionTrigger
    ? APP_CATALOG.filter(({ provider, label }) => {
      if (allConnectedSet.has(provider)) return false
      if (!normalizedMentionQuery) return true
      return (
        label.toLowerCase().includes(normalizedMentionQuery) ||
        provider.toLowerCase().includes(normalizedMentionQuery)
      )
    }).map(({ provider, label }) => {
      const providerStatus = authStatus?.providers[provider]
      const isConfigured = Boolean(providerStatus?.configured)
      return {
        kind: 'connect_app',
        provider,
        label: providerStatus?.label ?? label,
        subtitle: isConfigured
          ? `Click to connect ${providerStatus?.label ?? label}`
          : 'Click to connect & configure integration',
        configured: isConfigured,
      }
    })
    : []
  const otherMentionResults = mentionResults.filter(
    (entity) =>
      !(
        entity.type === 'platform' &&
        entity.source_platform &&
        entity.source_platform !== 'local'
      ),
  )
  const dropdownItems: MentionDropdownItem[] = mentionTrigger
    ? [
      ...allConnectedApps.map((entity) => ({
        kind: 'entity' as const,
        entity,
      })),
      ...connectableApps,
      ...otherMentionResults.map((entity) => ({
        kind: 'entity' as const,
        entity,
      })),
    ]
    : []

  const removeMentionToken = (id: string, type: MentionType) => {
    setSelectedMentions((prev) =>
      prev.filter((m) => !(m.id === id && m.type === type)),
    )
  }

  const openMentionPicker = () => {
    const cursor = textareaRef.current?.selectionStart ?? input.length
    const prefix = input.slice(0, cursor)
    const needsSpace = prefix.length > 0 && !/\s$/.test(prefix)
    const insertText = needsSpace ? ' @' : '@'
    const nextVal = `${prefix}${insertText}${input.slice(cursor)}`
    const nextCursor = cursor + insertText.length
    setInput(nextVal)
    setMentionTrigger(detectMentionTrigger(nextVal, nextCursor))
    window.requestAnimationFrame(() => {
      textareaRef.current?.focus()
      textareaRef.current?.setSelectionRange(nextCursor, nextCursor)
    })
  }

  const quickActions = [
    {
      label: 'Summarize',
      icon: FileText,
      prompt:
        indexedFiles.length > 0
          ? `Summarize the key highlights and recommendations in ${indexedFiles[0]}.`
          : 'Summarize the key information in my knowledge base.',
    },
    {
      label: 'Action items',
      icon: ListChecks,
      prompt: 'List the key milestones, targets, and next steps from my documents.',
    },
    {
      label: 'Research',
      icon: Search,
      prompt: 'Compare and synthesize the main insights across all indexed documents.',
    },
    {
      label: 'App updates',
      icon: Sparkles,
      prompt: 'Find recent updates from my connected Gmail, Slack, and GitHub data.',
    },
  ]

  const stopGeneration = () => {
    abortRef.current?.abort()
    abortRef.current = null
  }

  const sendQuestion = async (
    questionText: string,
    overrideMentions?: MentionReference[],
  ) => {
    const trimmed = questionText.trim()
    const activeMentions = overrideMentions ?? selectedMentions
    if ((!trimmed && activeMentions.length === 0) || isStreaming || disabled) {
      return
    }

    const effectivePrompt =
      trimmed ||
      `Summarize ${activeMentions.map((m) => m.label).join(', ')}`

    const userMsg: ChatMessage = {
      id: createMessageId('user'),
      role: 'user',
      content: effectivePrompt,
      mentions: activeMentions.length > 0 ? activeMentions : undefined,
      timestamp: formatCurrentTime(),
    }
    const assistantId = createMessageId('assistant')
    const placeholderMsg: ChatMessage = {
      id: assistantId,
      role: 'assistant',
      content: '',
      timestamp: formatCurrentTime(),
      isStreaming: true,
    }

    onMessagesChange((prev) => [...prev, userMsg, placeholderMsg])
    setInput('')
    setSelectedMentions([])
    setMentionTrigger(null)
    setMentionResults([])
    setIsStreaming(true)

    const controller = new AbortController()
    abortRef.current = controller

    const activeSourceType = sourceScope.startsWith('source:')
      ? sourceScope.slice(7)
      : undefined

    try {
      await streamQueryAssistant({
        question: effectivePrompt,
        fileName: selectedFile || undefined,
        sourceType: activeSourceType,
        mentions: activeMentions,
        hybrid: hybridEnabled,
        signal: controller.signal,
        onToken: (delta) => {
          onMessagesChange((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, content: m.content + delta } : m,
            ),
          )
        },
        onDone: ({ answer, sources }) => {
          onMessagesChange((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? {
                  ...m,
                  content: m.content || answer,
                  sources,
                  isStreaming: false,
                  timestamp: formatCurrentTime(),
                }
                : m,
            ),
          )
        },
      })
    } catch (error) {
      if (controller.signal.aborted) {
        onMessagesChange((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? {
                ...m,
                content: m.content || 'Generation stopped.',
                isStreaming: false,
              }
              : m,
          ),
        )
      } else {
        const msgText = extractApiError(error)
        onMessagesChange((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? {
                ...m,
                content: msgText,
                isError: true,
                isStreaming: false,
              }
              : m,
          ),
        )
      }
    } finally {
      abortRef.current = null
      setIsStreaming(false)
      onMessagesChange((prev) =>
        prev.map((m) =>
          m.id === assistantId && m.isStreaming
            ? { ...m, isStreaming: false }
            : m,
        ),
      )
    }
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (isStreaming) {
      stopGeneration()
      return
    }
    void sendQuestion(input)
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (mentionTrigger) {
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        if (dropdownItems.length > 0) {
          setActiveIndex((prev) => (prev + 1) % dropdownItems.length)
        }
        return
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        if (dropdownItems.length > 0) {
          setActiveIndex(
            (prev) => (prev - 1 + dropdownItems.length) % dropdownItems.length,
          )
        }
        return
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        if (dropdownItems[activeIndex]) {
          e.preventDefault()
          selectDropdownItem(dropdownItems[activeIndex])
          return
        }
      }
      if (e.key === 'Escape') {
        e.preventDefault()
        setMentionTrigger(null)
        setMentionResults([])
        return
      }
    }

    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void sendQuestion(input)
    }
  }

  const showAppsBar = messages.length === 0

  const composerCard = (
    <div className="relative w-full">
      {/* @ Mention Autocomplete Dropdown */}
      {mentionTrigger && (
        <div className="absolute right-0 bottom-full left-0 z-40 mb-2 overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xl">
          <div className="flex items-center justify-between border-b border-stone-100 bg-[#FAF9F7] px-3 py-1.5 text-[11px] text-stone-500">
            <span>
              Mention document, app, project, or teammate
              {mentionTrigger.query ? ` matching "${mentionTrigger.query}"` : ''}
            </span>
            <span className="font-mono text-[10px] text-stone-400">
              ↑↓ · Enter · Esc
            </span>
          </div>

          <div className="max-h-72 overflow-y-auto p-1.5">
            {mentionLoading && dropdownItems.length === 0 ? (
              <div className="px-3 py-4 text-center text-xs text-stone-400">
                Searching authorized sources...
              </div>
            ) : dropdownItems.length === 0 ? (
              <div className="px-3 py-4 text-center text-xs text-stone-400">
                No accessible entities found.
              </div>
            ) : (
              dropdownItems.map((item, idx) => {
                const isSelected = idx === activeIndex
                const key =
                  item.kind === 'entity'
                    ? `${item.entity.type}:${item.entity.id}`
                    : `connect:${item.provider}`
                const label =
                  item.kind === 'entity' ? item.entity.label : item.label
                const subtitle =
                  item.kind === 'entity' ? item.entity.subtitle : item.subtitle
                const badgeText =
                  item.kind === 'connect_app'
                    ? item.configured
                      ? 'connect'
                      : 'setup'
                    : item.entity.type === 'platform'
                      ? item.entity.source_platform === 'local'
                        ? 'local'
                        : 'app'
                      : item.entity.type

                return (
                  <button
                    key={key}
                    type="button"
                    onMouseEnter={() => setActiveIndex(idx)}
                    onMouseDown={(e) => {
                      e.preventDefault()
                      selectDropdownItem(item)
                    }}
                    className={`flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-2 text-left transition ${isSelected
                      ? 'bg-stone-100 text-stone-900'
                      : 'text-stone-700 hover:bg-stone-50'
                      }`}
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-stone-200/80 bg-white">
                        {item.kind === 'entity' ? (
                          <MentionTypeIcon
                            type={item.entity.type}
                            sourcePlatform={item.entity.source_platform}
                          />
                        ) : (
                          <MentionTypeIcon
                            type="platform"
                            sourcePlatform={item.provider}
                          />
                        )}
                      </div>
                      <div className="min-w-0">
                        <div className="truncate text-xs font-medium text-stone-900">
                          {label}
                        </div>
                        <div className="truncate text-[11px] text-stone-400">
                          {subtitle}
                        </div>
                      </div>
                    </div>

                    <span
                      className={`shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase ${item.kind === 'connect_app'
                        ? 'border border-stone-200 bg-white text-stone-500'
                        : 'bg-stone-200/60 text-stone-600'
                        }`}
                    >
                      {badgeText}
                    </span>
                  </button>
                )
              })
            )}
          </div>
        </div>
      )}

      <form
        onSubmit={handleSubmit}
        className="w-full overflow-hidden rounded-2xl border border-stone-200/90 bg-white shadow-[0_4px_24px_rgba(0,0,0,0.05)] transition focus-within:border-stone-300 focus-within:shadow-[0_6px_28px_rgba(0,0,0,0.08)]"
      >
        <div className="px-4 pt-3.5 pb-2.5">
          {selectedMentions.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {selectedMentions.map((m) => (
                <span
                  key={`${m.type}:${m.id}`}
                  title={`${m.type} · ${m.id}`}
                  className="inline-flex items-center gap-1.5 rounded-md border border-stone-200 bg-[#F7F7F5] px-2 py-0.5 text-xs font-medium text-stone-800"
                >
                  <MentionTypeIcon
                    type={m.type}
                    sourcePlatform={m.source_platform}
                  />
                  <span className="max-w-[180px] truncate">{m.label}</span>
                  <button
                    type="button"
                    onClick={() => removeMentionToken(m.id, m.type)}
                    className="rounded p-0.5 text-stone-400 hover:bg-stone-200 hover:text-stone-700"
                    aria-label={`Remove ${m.label}`}
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          )}

          <textarea
            ref={textareaRef}
            rows={messages.length === 0 ? 2 : 1}
            value={input}
            onChange={handleInputChange}
            onKeyDown={handleKeyDown}
            disabled={disabled || isStreaming}
            placeholder={
              disabled
                ? 'Upload documents or connect apps to start asking...'
                : selectedFile
                  ? `Ask about ${selectedFile} (type @ to mention)...`
                  : 'Ask Enterprise AI (type @ to mention docs, apps, or people)'
            }
            className="max-h-36 min-h-[38px] w-full resize-none bg-transparent text-[15px] text-stone-900 placeholder:text-stone-400 focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
          />

          <div className="mt-2 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={onOpenUpload}
                title="Upload documents"
                className="flex h-7 w-7 items-center justify-center rounded-lg text-stone-500 transition hover:bg-stone-100 hover:text-stone-800"
              >
                <Plus className="h-4 w-4" />
              </button>

              <button
                type="button"
                onClick={openMentionPicker}
                title="Mention a document, app, project, or person (@)"
                className="flex h-7 w-7 items-center justify-center rounded-lg text-stone-500 transition hover:bg-stone-100 hover:text-stone-800"
              >
                <AtSign className="h-3.5 w-3.5" />
              </button>

              <div className="relative flex items-center rounded-lg px-2 py-1 text-xs font-medium text-stone-500 transition hover:bg-stone-100 hover:text-stone-800">
                <select
                  value={effectiveScopeValue}
                  onChange={(e) => handleScopeChange(e.target.value)}
                  aria-label="Filter by source or document"
                  className="max-w-[170px] cursor-pointer appearance-none truncate bg-transparent pr-4 text-xs font-medium text-stone-600 focus:outline-none"
                >
                  <option value="">All sources</option>
                  <optgroup label="By Connector">
                    <option value="source:talent">Email AI Talent</option>
                    <option value="source:local">Local Documents</option>
                    <option value="source:gmail">Gmail</option>
                    <option value="source:google_calendar">Google Calendar</option>
                    <option value="source:outlook">Outlook</option>
                    <option value="source:slack">Slack</option>
                    <option value="source:github">GitHub</option>
                    <option value="source:notion">Notion</option>
                    <option value="source:google_drive">Google Drive</option>
                  </optgroup>
                  {indexedFiles.length > 0 && (
                    <optgroup label="By Document">
                      {indexedFiles.map((file) => (
                        <option key={file} value={`file:${file}`}>
                          {file}
                        </option>
                      ))}
                    </optgroup>
                  )}
                </select>
                <ChevronDown className="pointer-events-none absolute right-1 h-3 w-3 text-stone-400" />
              </div>

              {effectiveScopeValue && (
                <button
                  type="button"
                  onClick={() => handleScopeChange('')}
                  title="Clear scope filter"
                  className="rounded-md p-1 text-stone-400 hover:bg-stone-100 hover:text-stone-700"
                >
                  <X className="h-3 w-3" />
                </button>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setHybridEnabled((prev) => !prev)}
                title="Toggle Hybrid (Vector + Keyword) vs Vector search"
                className="rounded-lg px-2 py-1 text-xs font-medium text-stone-500 transition hover:bg-stone-100 hover:text-stone-800"
              >
                {hybridEnabled ? 'Hybrid' : 'Vector'}
              </button>

              {isStreaming ? (
                <button
                  type="submit"
                  title="Stop generating"
                  className="flex h-7 w-7 items-center justify-center rounded-full bg-stone-900 text-white transition hover:bg-stone-700"
                >
                  <Square className="h-3 w-3 fill-current" />
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={(!input.trim() && selectedMentions.length === 0) || disabled}
                  title="Send message"
                  className="flex h-7 w-7 items-center justify-center rounded-full bg-stone-900 text-white transition hover:bg-stone-700 disabled:cursor-not-allowed disabled:bg-stone-200 disabled:text-stone-400"
                >
                  <ArrowUp className="h-4 w-4" />
                </button>
              )}
            </div>
          </div>
        </div>

        {showAppsBar && showAppsStrip && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-stone-100 bg-[#FAF9F7] px-4 py-2.5">
            <span className="text-xs text-stone-500">
              Get better answers from your apps
            </span>

            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={onOpenIntegrations}
                title="Connect Slack"
                className="relative rounded-md p-1 transition hover:bg-stone-200/60"
              >
                <SlackBrandIcon />
                {authStatus?.providers.slack.connected && (
                  <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-emerald-500 ring-2 ring-[#FAF9F7]" />
                )}
              </button>

              <button
                type="button"
                onClick={onOpenIntegrations}
                title="Connect Gmail"
                className="relative rounded-md p-1 transition hover:bg-stone-200/60"
              >
                <GmailBrandIcon />
                {authStatus?.providers.gmail.connected && (
                  <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-emerald-500 ring-2 ring-[#FAF9F7]" />
                )}
              </button>

              <button
                type="button"
                onClick={onOpenIntegrations}
                title="Connect GitHub"
                className="relative rounded-md p-1 transition hover:bg-stone-200/60"
              >
                <GitHubBrandIcon />
                {authStatus?.providers.github.connected && (
                  <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-emerald-500 ring-2 ring-[#FAF9F7]" />
                )}
              </button>

              <button
                type="button"
                onClick={onOpenIntegrations}
                title="Connect Notion"
                className="relative rounded-md p-1 transition hover:bg-stone-200/60"
              >
                <NotionBrandIcon />
                {authStatus?.providers.notion?.connected && (
                  <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-emerald-500 ring-2 ring-[#FAF9F7]" />
                )}
              </button>

              <button
                type="button"
                onClick={onOpenIntegrations}
                title="Connect Google Drive"
                className="relative rounded-md p-1 transition hover:bg-stone-200/60"
              >
                <GoogleDriveBrandIcon />
                {authStatus?.providers.google_drive?.connected && (
                  <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-emerald-500 ring-2 ring-[#FAF9F7]" />
                )}
              </button>

              <button
                type="button"
                onClick={() => setShowAppsStrip(false)}
                title="Dismiss"
                className="ml-1 rounded p-0.5 text-stone-400 transition hover:bg-stone-200/60 hover:text-stone-700"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
      </form>
    </div>
  )

  return (
    <div className="flex h-full min-h-0 flex-col bg-white">
      {/* Minimal Top Bar */}
      <div className="flex h-12 shrink-0 items-center justify-between px-5">
        <div className="text-xs font-medium text-stone-400">
          {messages.length > 0 ? 'Enterprise AI Assistant' : ''}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={onOpenIntegrations}
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-stone-600 transition hover:bg-stone-100 hover:text-stone-900"
          >
            <span>Apps</span>
            {connectedCount > 0 && (
              <span className="rounded-full bg-emerald-100 px-1.5 py-0.2 font-mono text-[10px] font-semibold text-emerald-700">
                {connectedCount}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={onOpenUpload}
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-stone-600 transition hover:bg-stone-100 hover:text-stone-900"
          >
            <Paperclip className="h-3.5 w-3.5" />
            <span>Upload</span>
          </button>

          {messages.length > 0 && (
            <button
              type="button"
              onClick={() => onMessagesChange([])}
              className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium text-stone-500 transition hover:bg-stone-100 hover:text-stone-900"
            >
              <Trash2 className="h-3.5 w-3.5" />
              <span>Clear</span>
            </button>
          )}
        </div>
      </div>

      {messages.length === 0 ? (
        /* Centered Notion AI Empty State */
        <div className="flex flex-1 flex-col items-center justify-center px-4 pb-16">
          <div className="flex w-full max-w-2xl flex-col items-center">
            <NotionAvatarLarge />
            <h2 className="mt-5 mb-7 text-center text-[26px] font-semibold tracking-tight text-stone-900">
              How can I help you today?
            </h2>

            {composerCard}

            <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
              {quickActions.map((action) => {
                const Icon = action.icon
                return (
                  <button
                    key={action.label}
                    type="button"
                    disabled={disabled || isStreaming}
                    onClick={() => void sendQuestion(action.prompt, [])}
                    className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-medium text-stone-600 transition hover:bg-stone-100 hover:text-stone-900 disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    <Icon className="h-3.5 w-3.5 text-stone-400" />
                    <span>{action.label}</span>
                  </button>
                )
              })}
            </div>
          </div>
        </div>
      ) : (
        /* Active Conversation Thread + Bottom Composer */
        <>
          <div className="flex-1 overflow-y-auto px-4 py-4">
            <div className="mx-auto max-w-3xl space-y-6">
              {messages.map((msg) => (
                <MessageBubble key={msg.id} message={msg} />
              ))}
              <div ref={scrollEndRef} />
            </div>
          </div>

          <div className="shrink-0 bg-white px-4 pt-2 pb-5">
            <div className="mx-auto max-w-3xl">{composerCard}</div>
          </div>
        </>
      )}
    </div>
  )
}
