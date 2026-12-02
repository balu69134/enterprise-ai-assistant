import { useRef, useState } from 'react'
import type { ChangeEvent, DragEvent } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  FileText,
  Loader2,
  UploadCloud,
  X,
} from 'lucide-react'
import type { UploadResponse } from '../services/api'
import { extractApiError, uploadDocuments } from '../services/api'

interface DocumentUploadProps {
  onUploadComplete: () => void
}

const ACCEPTED_EXTENSIONS =
  '.txt,.md,.markdown,.csv,.json,.yaml,.yml,.log,.rst,.html,.xml,.pdf,.docx,.xlsx'

const FORMAT_BADGES = ['PDF', 'DOCX', 'XLSX', 'MD', 'TXT', 'CSV', 'JSON']

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function getExtensionBadge(filename: string): {
  label: string
  classes: string
} {
  const ext = filename.split('.').pop()?.toUpperCase() ?? 'FILE'
  if (ext === 'PDF') {
    return { label: 'PDF', classes: 'bg-rose-50 text-rose-700 ring-rose-200' }
  }
  if (ext === 'MD' || ext === 'MARKDOWN' || ext === 'TXT') {
    return {
      label: ext === 'MARKDOWN' ? 'MD' : ext,
      classes: 'bg-indigo-50 text-indigo-700 ring-indigo-200',
    }
  }
  if (ext === 'JSON' || ext === 'CSV' || ext === 'YAML' || ext === 'YML') {
    return {
      label: ext,
      classes: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
    }
  }
  return {
    label: ext.slice(0, 4),
    classes: 'bg-slate-100 text-slate-700 ring-slate-200',
  }
}

export function DocumentUpload({ onUploadComplete }: DocumentUploadProps) {
  const [selectedFiles, setSelectedFiles] = useState<File[]>([])
  const [autoIngest, setAutoIngest] = useState(true)
  const [isDragging, setIsDragging] = useState(false)
  const [isUploading, setIsUploading] = useState(false)
  const [result, setResult] = useState<UploadResponse | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)

  const addFiles = (incoming: FileList | null) => {
    if (!incoming) return
    const next = Array.from(incoming)
    setSelectedFiles((prev) => {
      const existingNames = new Set(prev.map((f) => f.name))
      const unique = next.filter((f) => !existingNames.has(f.name))
      return [...prev, ...unique]
    })
    setErrorMsg(null)
    setResult(null)
  }

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    addFiles(e.target.files)
    e.target.value = ''
  }

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setIsDragging(false)
    addFiles(e.dataTransfer.files)
  }

  const removeFile = (name: string) => {
    setSelectedFiles((prev) => prev.filter((f) => f.name !== name))
  }

  const handleUpload = async () => {
    if (selectedFiles.length === 0 || isUploading) return
    setIsUploading(true)
    setErrorMsg(null)
    setResult(null)

    try {
      const response = await uploadDocuments(selectedFiles, autoIngest)
      setResult(response)
      setSelectedFiles([])
      onUploadComplete()
    } catch (error) {
      setErrorMsg(extractApiError(error))
    } finally {
      setIsUploading(false)
    }
  }

  return (
    <div className="rounded-2xl border border-slate-200/90 bg-white p-6 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            Upload Source Documents
          </h2>
          <p className="mt-0.5 text-sm text-slate-500">
            Files are stored in{' '}
            <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs text-slate-700">
              data/documents/
            </code>{' '}
            and automatically indexed into pgvector.
          </p>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {FORMAT_BADGES.map((fmt) => (
            <span
              key={fmt}
              className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[10px] font-medium text-slate-500"
            >
              {fmt}
            </span>
          ))}
        </div>
      </div>

      <div
        onDragOver={(e) => {
          e.preventDefault()
          setIsDragging(true)
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        onClick={() => inputRef.current?.click()}
        className={`group flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-9 text-center transition-all ${isDragging
            ? 'scale-[0.995] border-indigo-500 bg-indigo-50/70 ring-4 ring-indigo-500/10'
            : 'border-slate-300/90 bg-gradient-to-b from-slate-50/80 to-white hover:border-indigo-400 hover:bg-indigo-50/20'
          }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPTED_EXTENSIONS}
          onChange={handleFileChange}
          className="hidden"
        />
        <div
          className={`mb-3 flex h-12 w-12 items-center justify-center rounded-2xl transition ${isDragging
              ? 'bg-indigo-600 text-white shadow-md shadow-indigo-500/25'
              : 'bg-indigo-50 text-indigo-600 group-hover:bg-indigo-100'
            }`}
        >
          <UploadCloud className="h-5 w-5" />
        </div>
        <p className="text-sm font-semibold text-slate-800">
          Drop documents here, or{' '}
          <span className="text-indigo-600 underline-offset-2 group-hover:underline">
            browse files
          </span>
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Multiple files supported · Automatic chunking &amp; Ollama vector embedding
        </p>
      </div>

      {selectedFiles.length > 0 && (
        <div className="mt-5 space-y-2.5">
          <div className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
            Ready to upload ({selectedFiles.length})
          </div>
          {selectedFiles.map((file) => {
            const badge = getExtensionBadge(file.name)
            return (
              <div
                key={file.name}
                className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50/80 px-3.5 py-2.5 text-sm"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span
                    className={`rounded-md px-1.5 py-0.5 font-mono text-[10px] font-semibold ring-1 ${badge.classes}`}
                  >
                    {badge.label}
                  </span>
                  <FileText className="hidden h-4 w-4 shrink-0 text-slate-400 sm:block" />
                  <span className="truncate font-medium text-slate-800">
                    {file.name}
                  </span>
                  <span className="shrink-0 text-xs text-slate-400">
                    {formatBytes(file.size)}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => removeFile(file.name)}
                  className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-200 hover:text-slate-700"
                  aria-label={`Remove ${file.name}`}
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            )
          })}

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={autoIngest}
                onChange={(e) => setAutoIngest(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
              />
              Index into ChromaDB immediately after upload
            </label>

            <button
              type="button"
              onClick={() => void handleUpload()}
              disabled={isUploading}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm shadow-indigo-500/20 transition hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60"
            >
              {isUploading && <Loader2 className="h-4 w-4 animate-spin" />}
              {isUploading
                ? 'Uploading & Indexing...'
                : `Upload ${selectedFiles.length} file${selectedFiles.length > 1 ? 's' : ''}`}
            </button>
          </div>
        </div>
      )}

      {errorMsg && (
        <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{errorMsg}</span>
        </div>
      )}

      {result && (
        <div
          className={`mt-4 flex items-start gap-2.5 rounded-xl border px-4 py-3 text-sm ${result.ingestion?.status === 'skipped'
              ? 'border-amber-200 bg-amber-50 text-amber-900'
              : 'border-emerald-200 bg-emerald-50 text-emerald-800'
            }`}
        >
          {result.ingestion?.status === 'skipped' ? (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          ) : (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
          )}
          <div>
            <div className="font-medium">
              Saved {result.saved_files.join(', ')}
            </div>
            {result.ingestion && (
              <div className="mt-0.5 text-xs">{result.ingestion.message}</div>
            )}
            {result.ingestion && result.ingestion.skipped_files.length > 0 && (
              <div className="mt-1 text-xs font-medium">
                Skipped (could not parse):{' '}
                {result.ingestion.skipped_files.join(', ')}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
