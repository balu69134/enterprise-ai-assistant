import { useState } from 'react'
import type { ReactNode } from 'react'
import { AlertCircle, Check, Copy } from 'lucide-react'
import type { ChatMessage } from '../services/api'

interface MessageBubbleProps {
  message: ChatMessage
}

function renderInlineFormatting(text: string): ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g)
  return tokens.map((token, idx) => {
    if (token.startsWith('**') && token.endsWith('**') && token.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-stone-900">
          {token.slice(2, -2)}
        </strong>
      )
    }
    if (token.startsWith('`') && token.endsWith('`') && token.length > 2) {
      return (
        <code
          key={idx}
          className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[12px] text-stone-800"
        >
          {token.slice(1, -1)}
        </code>
      )
    }
    return token
  })
}

function FormattedAnswer({ content }: { content: string }) {
  const lines = content.split(/\r?\n/)

  return (
    <div className="space-y-1.5 text-[14.5px] leading-relaxed text-stone-800">
      {lines.map((line, idx) => {
        const trimmed = line.trim()
        if (!trimmed) {
          return <div key={idx} className="h-1" />
        }

        if (trimmed.startsWith('### ')) {
          return (
            <h4
              key={idx}
              className="pt-1.5 text-[14.5px] font-semibold text-stone-900"
            >
              {renderInlineFormatting(trimmed.slice(4))}
            </h4>
          )
        }

        if (trimmed.startsWith('## ')) {
          return (
            <h3
              key={idx}
              className="pt-2 text-base font-semibold text-stone-900"
            >
              {renderInlineFormatting(trimmed.slice(3))}
            </h3>
          )
        }

        const bulletMatch = trimmed.match(/^[-*]\s+(.*)$/)
        if (bulletMatch) {
          return (
            <div key={idx} className="flex items-start gap-2.5 pl-1">
              <span className="mt-2.5 h-1.5 w-1.5 shrink-0 rounded-full bg-stone-400" />
              <span>{renderInlineFormatting(bulletMatch[1])}</span>
            </div>
          )
        }

        const numberedMatch = trimmed.match(/^(\d+\.)\s+(.*)$/)
        if (numberedMatch) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="shrink-0 font-mono text-xs font-semibold text-stone-500">
                {numberedMatch[1]}
              </span>
              <span>{renderInlineFormatting(numberedMatch[2])}</span>
            </div>
          )
        }

        return <p key={idx}>{renderInlineFormatting(line)}</p>
      })}
    </div>
  )
}

function NotionFaceMini() {
  return (
    <svg
      viewBox="0 0 24 24"
      className="h-4 w-4 text-stone-800"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M7 9c1.2-1 2.8-1 4 0" />
      <path d="M13.5 9c1.2-1 2.8-1 4 0" />
      <circle cx="9.2" cy="11.2" r="0.9" fill="currentColor" stroke="none" />
      <circle cx="15.2" cy="11.2" r="0.9" fill="currentColor" stroke="none" />
      <path d="M12.2 10.5l-1.4 4.2h2.2" />
    </svg>
  )
}

export function MessageBubble({ message }: MessageBubbleProps) {
  const [copied, setCopied] = useState(false)
  const isUser = message.role === 'user'

  const handleCopy = () => {
    void navigator.clipboard.writeText(message.content)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1800)
  }

  if (isUser) {
    const mentions = message.mentions ?? []
    return (
      <div className="animate-message-in flex flex-col items-end gap-1.5">
        {mentions.length > 0 && (
          <div className="flex max-w-xl flex-wrap justify-end gap-1">
            {mentions.map((m) => (
              <span
                key={`${m.type}:${m.id}`}
                title={`${m.type} · ${m.id}`}
                className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2 py-0.5 text-[11px] font-medium text-stone-600"
              >
                <span className="text-stone-400">@</span>
                <span className="max-w-[180px] truncate">{m.label}</span>
              </span>
            ))}
          </div>
        )}
        <div className="max-w-xl rounded-2xl bg-[#F3F3F1] px-4 py-2.5 text-[14.5px] leading-relaxed whitespace-pre-wrap text-stone-900">
          {message.content}
        </div>
      </div>
    )
  }

  return (
    <div className="animate-message-in group flex items-start gap-3.5">
      <div
        className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border ${message.isError
            ? 'border-rose-200 bg-rose-50 text-rose-600'
            : 'border-stone-200/90 bg-white shadow-2xs'
          }`}
      >
        {message.isError ? (
          <AlertCircle className="h-3.5 w-3.5" />
        ) : (
          <NotionFaceMini />
        )}
      </div>

      <div className="min-w-0 flex-1 space-y-2">
        {message.isError ? (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {message.content}
          </div>
        ) : (
          <div className="pt-0.5">
            {message.content ? (
              <FormattedAnswer content={message.content} />
            ) : (
              <span className="text-sm text-stone-400">Thinking...</span>
            )}

            {message.isStreaming ? (
              <div className="mt-2 flex items-center gap-1.5 text-xs text-stone-400">
                <span className="inline-block h-3.5 w-1.5 animate-pulse rounded-xs bg-stone-500" />
              </div>
            ) : (
              <div className="mt-1.5 flex items-center gap-2 opacity-0 transition-opacity group-hover:opacity-100">
                <button
                  type="button"
                  onClick={handleCopy}
                  className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium text-stone-400 transition hover:bg-stone-100 hover:text-stone-700"
                >
                  {copied ? (
                    <>
                      <Check className="h-3 w-3 text-emerald-600" />
                      <span className="text-emerald-600">Copied</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      <span>Copy</span>
                    </>
                  )}
                </button>
                <span className="text-[11px] text-stone-300">
                  {message.timestamp}
                </span>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
