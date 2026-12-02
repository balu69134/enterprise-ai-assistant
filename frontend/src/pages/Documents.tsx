import { useState } from 'react'
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Clock,
  Database,
  FileText,
  FolderOpen,
  Loader2,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  Search,
} from 'lucide-react'
import { DocumentUpload } from '../components/DocumentUpload'
import type { DocumentsResponse, IngestionResult } from '../services/api'
import { extractApiError, triggerIngestion } from '../services/api'

interface DocumentsProps {
  documentsData: DocumentsResponse | null
  onRefresh: () => Promise<void>
  onAskAboutFile: (fileName: string) => void
  onBackToAssistant: () => void
}

function getFileTypeStyle(fileName: string): {
  ext: string
  badgeClass: string
} {
  const ext = fileName.split('.').pop()?.toUpperCase() ?? 'DOC'
  if (ext === 'PDF') {
    return { ext: 'PDF', badgeClass: 'bg-rose-50 text-rose-700 ring-rose-200' }
  }
  if (ext === 'MD' || ext === 'MARKDOWN' || ext === 'TXT') {
    return {
      ext: ext === 'MARKDOWN' ? 'MD' : ext,
      badgeClass: 'bg-indigo-50 text-indigo-700 ring-indigo-200',
    }
  }
  if (ext === 'JSON' || ext === 'CSV' || ext === 'YAML' || ext === 'YML') {
    return {
      ext,
      badgeClass: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
    }
  }
  return {
    ext: ext.slice(0, 4),
    badgeClass: 'bg-slate-100 text-slate-700 ring-slate-200',
  }
}

export function Documents({
  documentsData,
  onRefresh,
  onAskAboutFile,
  onBackToAssistant,
}: DocumentsProps) {
  const [isIngesting, setIsIngesting] = useState(false)
  const [ingestResult, setIngestResult] = useState<IngestionResult | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [searchQuery, setSearchQuery] = useState('')

  const handleIngest = async (reset: boolean) => {
    if (isIngesting) return
    setIsIngesting(true)
    setErrorMsg(null)
    setIngestResult(null)

    try {
      const result = await triggerIngestion(reset)
      setIngestResult(result)
      await onRefresh()
    } catch (error) {
      setErrorMsg(extractApiError(error))
    } finally {
      setIsIngesting(false)
    }
  }

  const filesOnDisk = documentsData?.files_on_disk ?? []
  const filteredFiles = filesOnDisk.filter((relPath) =>
    relPath.toLowerCase().includes(searchQuery.trim().toLowerCase()),
  )
  const indexedSet = new Set(documentsData?.index_stats.indexed_files ?? [])
  const pendingCount = filesOnDisk.filter((relPath) => {
    const fileName = relPath.split(/[/\\]/).pop() ?? relPath
    return !indexedSet.has(fileName)
  }).length
  const totalChunks = documentsData?.index_stats.total_chunks ?? 0
  const collectionName =
    documentsData?.index_stats.collection_name ?? 'enterprise_documents'

  return (
    <div className="h-full overflow-y-auto p-5 sm:p-7">
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <button
              type="button"
              onClick={onBackToAssistant}
              className="mt-0.5 inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 shadow-2xs transition hover:bg-slate-50 hover:text-slate-900"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back
            </button>
            <div>
              <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
                Document Uploads
              </h1>
              <p className="mt-1 text-sm text-slate-500">
                Manually upload source files and synchronize your ChromaDB
                vector index.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => void handleIngest(false)}
              disabled={isIngesting}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2.5 text-sm font-medium text-white shadow-sm shadow-indigo-500/20 transition hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60"
            >
              {isIngesting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RefreshCw className="h-4 w-4" />
              )}
              Index All Documents
            </button>

            <button
              type="button"
              onClick={() => void handleIngest(true)}
              disabled={isIngesting}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 shadow-2xs transition hover:bg-slate-50 hover:text-slate-900 disabled:opacity-60"
            >
              <RotateCcw className="h-4 w-4" />
              Rebuild Index
            </button>
          </div>
        </div>

        {errorMsg && (
          <div className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
            <span>{errorMsg}</span>
          </div>
        )}

        {pendingCount > 0 && !ingestResult && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
            <div className="flex items-center gap-2.5">
              <Clock className="h-4 w-4 shrink-0 text-amber-600" />
              <span>
                <strong>{pendingCount}</strong> pending file
                {pendingCount > 1 ? 's' : ''} on disk need indexing before the
                assistant can answer questions from them.
              </span>
            </div>
            <button
              type="button"
              onClick={() => void handleIngest(false)}
              disabled={isIngesting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-amber-700 disabled:opacity-60"
            >
              {isIngesting ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              Index Now
            </button>
          </div>
        )}

        {ingestResult && (
          <div
            className={`flex items-start gap-2.5 rounded-xl border px-4 py-3 text-sm ${ingestResult.status === 'success'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                : 'border-amber-200 bg-amber-50 text-amber-900'
              }`}
          >
            {ingestResult.status === 'success' ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
            ) : (
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            )}
            <div>
              <div className="font-medium">{ingestResult.message}</div>
              {ingestResult.skipped_files.length > 0 && (
                <div className="mt-1 text-xs">
                  Skipped files: {ingestResult.skipped_files.join(', ')}
                </div>
              )}
            </div>
          </div>
        )}

        <DocumentUpload onUploadComplete={() => void onRefresh()} />

        <div className="overflow-hidden rounded-2xl border border-slate-200/90 bg-white shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200/80 px-6 py-4">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
                <FolderOpen className="h-4 w-4" />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  Document Inventory
                </h2>
                <p className="text-xs text-slate-500">
                  {filesOnDisk.length} file{filesOnDisk.length === 1 ? '' : 's'}{' '}
                  on disk · {totalChunks} chunks in{' '}
                  <code className="font-mono text-slate-700">
                    {collectionName}
                  </code>
                </p>
              </div>
            </div>

            <div className="flex items-center gap-3">
              {filesOnDisk.length > 0 && (
                <div className="relative">
                  <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Filter files..."
                    className="w-48 rounded-xl border border-slate-200 bg-slate-50 py-1.5 pr-3 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-400 focus:bg-white focus:outline-none"
                  />
                </div>
              )}

              <span className="hidden items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-600 sm:inline-flex">
                <Database className="h-3.5 w-3.5 text-indigo-500" />
                {totalChunks} chunks
              </span>
            </div>
          </div>

          {filesOnDisk.length === 0 ? (
            <div className="px-6 py-14 text-center">
              <FileText className="mx-auto mb-3 h-9 w-9 text-slate-300" />
              <p className="text-sm font-medium text-slate-700">
                No documents found yet
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Upload files above or drop them into{' '}
                <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-slate-700">
                  {documentsData?.documents_dir ?? 'data/documents'}
                </code>
                .
              </p>
            </div>
          ) : filteredFiles.length === 0 ? (
            <div className="px-6 py-10 text-center text-sm text-slate-500">
              No files match &ldquo;{searchQuery}&rdquo;.
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {filteredFiles.map((relPath) => {
                const fileName = relPath.split(/[/\\]/).pop() ?? relPath
                const isIndexed = indexedSet.has(fileName)
                const style = getFileTypeStyle(fileName)

                return (
                  <li
                    key={relPath}
                    className="flex flex-wrap items-center justify-between gap-4 px-6 py-4 text-sm transition hover:bg-slate-50/70"
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <span
                        className={`rounded-lg px-2 py-1 font-mono text-[10px] font-semibold ring-1 ${style.badgeClass}`}
                      >
                        {style.ext}
                      </span>
                      <div className="min-w-0">
                        <div className="truncate font-medium text-slate-900">
                          {fileName}
                        </div>
                        {relPath !== fileName && (
                          <div className="truncate font-mono text-[11px] text-slate-400">
                            {relPath}
                          </div>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-2.5">
                      <span
                        className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${isIndexed
                            ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200/80'
                            : 'bg-amber-50 text-amber-700 ring-1 ring-amber-200/80'
                          }`}
                      >
                        {isIndexed ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                        ) : (
                          <Clock className="h-3.5 w-3.5 text-amber-600" />
                        )}
                        {isIndexed ? 'Indexed' : 'Pending'}
                      </span>

                      {isIndexed && (
                        <button
                          type="button"
                          onClick={() => onAskAboutFile(fileName)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:border-indigo-300 hover:bg-indigo-50/40 hover:text-indigo-700"
                        >
                          <MessageSquare className="h-3.5 w-3.5" />
                          Ask AI
                          <ArrowRight className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      </div>
    </div>
  )
}
