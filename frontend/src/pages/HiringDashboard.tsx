import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowUpRight,
  Briefcase,
  CheckCircle2,
  Download,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Users,
  X,
} from 'lucide-react'
import type {
  TalentDashboardCandidate,
  TalentDashboardResponse,
  WorkspaceUser,
} from '../services/api'
import {
  downloadCandidateScorecardPdf,
  downloadTalentDashboardExcel,
  downloadTalentJobExcel,
  downloadTalentJobPdf,
  extractApiError,
  getTalentDashboard,
} from '../services/api'

interface HiringDashboardProps {
  user: WorkspaceUser | null
  onOpenJob: (jobId: string, candidateId?: string) => void
  onCreateNewJob: () => void
}

type DashboardStatusFilter =
  | 'all'
  | 'shortlisted'
  | 'pending'
  | 'rejected'
  | 'scheduled'
  | 'done'

function decisionPill(hrStatus: string) {
  if (hrStatus === 'shortlisted') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-200">
        Shortlisted
      </span>
    )
  }
  if (hrStatus === 'rejected') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 ring-1 ring-rose-200">
        Rejected
      </span>
    )
  }
  if (hrStatus === 'review_required') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 ring-1 ring-amber-200">
        Review
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-700 ring-1 ring-stone-200">
      Pending HR
    </span>
  )
}

export function HiringDashboard({
  user,
  onOpenJob,
  onCreateNewJob,
}: HiringDashboardProps) {
  const [data, setData] = useState<TalentDashboardResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [activeTab, setActiveTab] = useState<'jobs' | 'candidates'>('jobs')
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<DashboardStatusFilter>('all')
  const [jobFilterId, setJobFilterId] = useState<string>('')
  const [selectedCandidateId, setSelectedCandidateId] = useState<string>('')
  const [busyDownload, setBusyDownload] = useState<string | null>(null)

  const loadDashboard = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await getTalentDashboard()
      setData(res)
      if (res.candidates.length > 0) {
        setSelectedCandidateId((prev) =>
          res.candidates.some((c) => c.id === prev) ? prev : res.candidates[0].id,
        )
      }
    } catch (err) {
      setError(extractApiError(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let active = true
    getTalentDashboard()
      .then((res) => {
        if (!active) return
        setData(res)
        if (res.candidates.length > 0) {
          setSelectedCandidateId((prev) =>
            res.candidates.some((c) => c.id === prev) ? prev : res.candidates[0].id,
          )
        }
      })
      .catch((err) => {
        if (active) setError(extractApiError(err))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  const kpis = data?.kpis
  const jobs = useMemo(() => data?.jobs ?? [], [data?.jobs])
  const candidates = useMemo(() => data?.candidates ?? [], [data?.candidates])

  const filteredJobs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    if (!q) return jobs
    return jobs.filter((j) => j.title.toLowerCase().includes(q))
  }, [jobs, searchQuery])

  const filteredCandidates = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return candidates.filter((cand) => {
      if (jobFilterId && cand.job_id !== jobFilterId) return false
      const hr = cand.evaluation?.hr_status ?? 'pending_approval'
      if (statusFilter === 'shortlisted' && hr !== 'shortlisted') return false
      if (statusFilter === 'rejected' && hr !== 'rejected') return false
      if (statusFilter === 'pending' && (hr === 'shortlisted' || hr === 'rejected')) {
        return false
      }
      if (statusFilter === 'scheduled' && cand.interview_display !== 'Scheduled') {
        return false
      }
      if (statusFilter === 'done' && cand.interview_display !== 'Done') {
        return false
      }
      if (q) {
        const hay = `${cand.name} ${cand.job_title} ${cand.email ?? ''} ${cand.skills.join(' ')}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [candidates, jobFilterId, statusFilter, searchQuery])

  const activeCandidate: TalentDashboardCandidate | undefined =
    filteredCandidates.find((c) => c.id === selectedCandidateId) ??
    filteredCandidates[0]

  const shortlistRate =
    kpis && kpis.total_resumes > 0
      ? ((kpis.shortlisted / kpis.total_resumes) * 100).toFixed(1)
      : '0.0'

  const pct = (part: number, total: number) =>
    total > 0 ? Math.round((part / total) * 100) : 0

  const handleDrillDown = (jobId: string, nextStatus: DashboardStatusFilter) => {
    setJobFilterId(jobId)
    setStatusFilter(nextStatus)
    setActiveTab('candidates')
  }

  const runDownload = async (key: string, fn: () => Promise<void>) => {
    if (busyDownload) return
    setBusyDownload(key)
    setError(null)
    try {
      await fn()
    } catch (err) {
      setError(extractApiError(err))
    } finally {
      setBusyDownload(null)
    }
  }

  const selectedJobTitle =
    jobs.find((j) => j.id === jobFilterId)?.title ?? ''

  return (
    <div className="h-full overflow-y-auto bg-[#FAF9F7] p-4 sm:p-6">
      <div className="mx-auto max-w-6xl space-y-5">
        {/* Top Header */}
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 pb-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1 rounded-full border border-stone-200 bg-white px-2.5 py-0.5 text-[11px] font-medium text-stone-600">
                <ShieldCheck className="h-3 w-3 text-emerald-600" />
                {user?.workspace_name || 'Workspace'} · Zero Resume Retention
              </span>
            </div>
            <h1 className="mt-1.5 text-xl font-semibold tracking-tight text-stone-900">
              Hiring Dashboard
            </h1>
            <p className="text-xs text-stone-500">
              Every job, resume count, shortlist, rejection, interview progress, and scorecard export in one view.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void loadDashboard()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs font-medium text-stone-700 transition hover:bg-stone-100 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </button>

            <button
              type="button"
              onClick={() =>
                void runDownload('summary_excel', () =>
                  downloadTalentDashboardExcel(statusFilter, jobFilterId || undefined),
                )
              }
              disabled={Boolean(busyDownload) || !data || jobs.length === 0}
              className="inline-flex items-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs font-medium text-emerald-800 transition hover:bg-emerald-50 disabled:opacity-50"
            >
              {busyDownload === 'summary_excel' ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <FileSpreadsheet className="h-3.5 w-3.5" />
              )}
              Export Summary Excel
            </button>

            <button
              type="button"
              onClick={onCreateNewJob}
              className="inline-flex items-center gap-1.5 rounded-xl bg-stone-900 px-3.5 py-2 text-xs font-medium text-white transition hover:bg-stone-800"
            >
              <Plus className="h-3.5 w-3.5" />
              New Job &amp; Post to LinkedIn
            </button>
          </div>
        </header>

        {error && (
          <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
            <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
        )}

        {/* Workspace KPI Strip */}
        <section aria-label="Workspace KPIs" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <button
            type="button"
            onClick={() => {
              setJobFilterId('')
              setStatusFilter('all')
              setActiveTab('jobs')
            }}
            className="rounded-xl border border-stone-200 bg-white p-3.5 text-left shadow-2xs transition hover:border-stone-400"
          >
            <div className="flex items-center justify-between text-xs text-stone-500">
              <span>Active Jobs</span>
              <Briefcase className="h-3.5 w-3.5 text-stone-400" />
            </div>
            <div className="mt-1 text-2xl font-semibold tabular-nums text-stone-900">
              {kpis?.active_jobs ?? 0}
            </div>
            <div className="mt-1 text-[11px] text-stone-500">
              {kpis?.linkedin_posted_jobs ?? 0} posted on LinkedIn
            </div>
          </button>

          <button
            type="button"
            onClick={() => handleDrillDown('', 'all')}
            className="rounded-xl border border-stone-200 bg-white p-3.5 text-left shadow-2xs transition hover:border-stone-400"
          >
            <div className="flex items-center justify-between text-xs text-stone-500">
              <span>Total Resumes</span>
              <Users className="h-3.5 w-3.5 text-stone-400" />
            </div>
            <div className="mt-1 text-2xl font-semibold tabular-nums text-stone-900">
              {kpis?.total_resumes ?? 0}
            </div>
            <div className="mt-1 text-[11px] text-stone-500">
              Gmail · Outlook · Upload
            </div>
          </button>

          <button
            type="button"
            onClick={() => handleDrillDown('', 'shortlisted')}
            className="rounded-xl border border-emerald-200/80 bg-white p-3.5 text-left shadow-2xs transition hover:border-emerald-400"
          >
            <div className="text-xs font-medium text-emerald-700">Shortlisted</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums text-emerald-700">
              {kpis?.shortlisted ?? 0}
            </div>
            <div className="mt-1 text-[11px] text-stone-500">
              {shortlistRate}% conversion
            </div>
          </button>

          <button
            type="button"
            onClick={() => handleDrillDown('', 'pending')}
            className="rounded-xl border border-amber-200/80 bg-white p-3.5 text-left shadow-2xs transition hover:border-amber-400"
          >
            <div className="text-xs font-medium text-amber-800">Pending HR / Review</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums text-amber-800">
              {kpis?.pending ?? 0}
            </div>
            <div className="mt-1 text-[11px] text-stone-500">Click to triage</div>
          </button>

          <button
            type="button"
            onClick={() => handleDrillDown('', 'rejected')}
            className="rounded-xl border border-rose-200/80 bg-white p-3.5 text-left shadow-2xs transition hover:border-rose-400"
          >
            <div className="text-xs font-medium text-rose-700">Rejected</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums text-rose-700">
              {kpis?.rejected ?? 0}
            </div>
            <div className="mt-1 text-[11px] text-stone-500">Below threshold / HR</div>
          </button>

          <button
            type="button"
            onClick={() => handleDrillDown('', 'scheduled')}
            className="rounded-xl border border-stone-200 bg-white p-3.5 text-left shadow-2xs transition hover:border-sky-400"
          >
            <div className="text-xs text-stone-500">Interviews</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums text-stone-900">
              {kpis?.interviews_scheduled ?? 0} / {kpis?.interviews_done ?? 0}
            </div>
            <div className="mt-1 text-[11px] text-stone-500">Scheduled / Done</div>
          </button>
        </section>

        {/* Visual Hiring Funnel */}
        <section className="rounded-2xl border border-stone-200 bg-white p-4 shadow-2xs">
          <div className="flex flex-wrap items-center justify-between gap-2 pb-3">
            <div>
              <h2 className="text-sm font-semibold text-stone-900">Hiring Funnel Overview</h2>
              <p className="text-xs text-stone-500">
                Candidate breakdown across all {kpis?.total_jobs ?? 0} job(s)
              </p>
            </div>
            {(jobFilterId || statusFilter !== 'all') && (
              <button
                type="button"
                onClick={() => {
                  setJobFilterId('')
                  setStatusFilter('all')
                }}
                className="inline-flex items-center gap-1 rounded-full border border-stone-200 bg-[#FAF9F7] px-2.5 py-1 text-xs text-stone-700 hover:bg-stone-100"
              >
                <span>
                  Filter: {selectedJobTitle || 'All Jobs'} · {statusFilter}
                </span>
                <X className="h-3 w-3" />
              </button>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-4">
            <div className="space-y-1.5">
              <div className="flex justify-between text-xs text-stone-700">
                <span>Resumes Screened</span>
                <span className="font-semibold tabular-nums">
                  {kpis?.total_resumes ?? 0} ({(kpis?.total_resumes ?? 0) > 0 ? '100%' : '0%'})
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-stone-100">
                <div
                  className="h-full rounded-full bg-stone-800 transition-all"
                  style={{ width: (kpis?.total_resumes ?? 0) > 0 ? '100%' : '0%' }}
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <div className="flex justify-between text-xs text-stone-700">
                <span>Pending / Review</span>
                <span className="font-semibold tabular-nums">
                  {kpis?.pending ?? 0} ({pct(kpis?.pending ?? 0, kpis?.total_resumes ?? 0)}%)
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-stone-100">
                <div
                  className="h-full rounded-full bg-amber-500 transition-all"
                  style={{ width: `${pct(kpis?.pending ?? 0, kpis?.total_resumes ?? 0)}%` }}
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <div className="flex justify-between text-xs text-stone-700">
                <span>Shortlisted</span>
                <span className="font-semibold tabular-nums">
                  {kpis?.shortlisted ?? 0} ({pct(kpis?.shortlisted ?? 0, kpis?.total_resumes ?? 0)}%)
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-stone-100">
                <div
                  className="h-full rounded-full bg-emerald-600 transition-all"
                  style={{ width: `${pct(kpis?.shortlisted ?? 0, kpis?.total_resumes ?? 0)}%` }}
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <div className="flex justify-between text-xs text-stone-700">
                <span>Rejected</span>
                <span className="font-semibold tabular-nums">
                  {kpis?.rejected ?? 0} ({pct(kpis?.rejected ?? 0, kpis?.total_resumes ?? 0)}%)
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-stone-100">
                <div
                  className="h-full rounded-full bg-rose-600 transition-all"
                  style={{ width: `${pct(kpis?.rejected ?? 0, kpis?.total_resumes ?? 0)}%` }}
                />
              </div>
            </div>
          </div>
        </section>

        {/* Tabbed Every Job Table + Cross-Job Candidate Explorer */}
        <section className="overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-2xs">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 p-4">
            <div className="flex gap-1 overflow-x-auto whitespace-nowrap rounded-xl border border-stone-200 bg-[#FAF9F7] p-1">
              <button
                type="button"
                onClick={() => setActiveTab('jobs')}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  activeTab === 'jobs'
                    ? 'bg-stone-900 text-white shadow-2xs'
                    : 'text-stone-600 hover:text-stone-900'
                }`}
              >
                Every Job Summary ({filteredJobs.length})
              </button>
              <button
                type="button"
                onClick={() => setActiveTab('candidates')}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  activeTab === 'candidates'
                    ? 'bg-stone-900 text-white shadow-2xs'
                    : 'text-stone-600 hover:text-stone-900'
                }`}
              >
                All Resumes &amp; Decisions ({filteredCandidates.length})
              </button>
            </div>

            <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
              <div className="relative w-full sm:w-56">
                <Search className="pointer-events-none absolute top-2 left-2.5 h-3.5 w-3.5 text-stone-400" />
                <input
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search job, candidate, skill..."
                  className="w-full rounded-xl border border-stone-200 bg-[#FAF9F7] py-1.5 pr-3 pl-8 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                />
              </div>

              <select
                value={statusFilter}
                onChange={(e) => {
                  const val = e.target.value as DashboardStatusFilter
                  setStatusFilter(val)
                  if (val !== 'all') setActiveTab('candidates')
                }}
                aria-label="Filter decisions"
                className="rounded-xl border border-stone-200 bg-[#FAF9F7] px-2.5 py-1.5 text-xs text-stone-800 focus:outline-none"
              >
                <option value="all">All Decisions</option>
                <option value="shortlisted">Shortlisted Only</option>
                <option value="pending">Pending HR / Review</option>
                <option value="rejected">Rejected Only</option>
                <option value="scheduled">Interview Scheduled</option>
                <option value="done">Interview Done</option>
              </select>
            </div>
          </div>

          {loading ? (
            <div className="flex items-center justify-center py-16 text-xs text-stone-400">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Loading workspace dashboard...
            </div>
          ) : activeTab === 'jobs' ? (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-stone-200 bg-[#FAF9F7] text-stone-500">
                    <th className="px-4 py-3 font-medium">Job Role</th>
                    <th className="px-3 py-3 font-medium">LinkedIn</th>
                    <th className="px-3 py-3 text-right font-medium">Resumes</th>
                    <th className="px-3 py-3 text-right font-medium">Shortlisted</th>
                    <th className="px-3 py-3 text-right font-medium">Pending/Rev</th>
                    <th className="px-3 py-3 text-right font-medium">Rejected</th>
                    <th className="px-3 py-3 text-right font-medium">Avg Score</th>
                    <th className="px-3 py-3 font-medium">Interviews</th>
                    <th className="px-4 py-3 text-right font-medium">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {filteredJobs.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="px-4 py-12 text-center text-xs text-stone-400">
                        No jobs yet in this workspace. Click{' '}
                        <button
                          type="button"
                          onClick={onCreateNewJob}
                          className="font-medium text-stone-700 underline"
                        >
                          New Job &amp; Post to LinkedIn
                        </button>{' '}
                        to start.
                      </td>
                    </tr>
                  ) : (
                    filteredJobs.map((j) => (
                      <tr key={j.id} className="transition hover:bg-[#FAF9F7]">
                        <td className="px-4 py-3">
                          <button
                            type="button"
                            onClick={() => onOpenJob(j.id)}
                            className="text-left font-semibold text-stone-900 hover:text-sky-700 hover:underline"
                          >
                            {j.title}
                          </button>
                          <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-stone-500">
                            <span>{j.experience_range}</span>
                            {!j.is_active && (
                              <span className="rounded bg-stone-200 px-1.5 py-0.5 text-[10px]">
                                Archived
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-3 py-3">
                          {j.linkedin_post_url ? (
                            <a
                              href={j.linkedin_post_url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-[#0A66C2] ring-1 ring-sky-200 hover:bg-sky-100"
                            >
                              Posted
                              <ExternalLink className="h-2.5 w-2.5" />
                            </a>
                          ) : (
                            <span className="rounded-full bg-stone-100 px-2 py-0.5 text-[11px] text-stone-500">
                              Not Posted
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-3 text-right font-semibold tabular-nums text-stone-900">
                          <button
                            type="button"
                            onClick={() => handleDrillDown(j.id, 'all')}
                            className="hover:underline"
                          >
                            {j.resumes}
                          </button>
                        </td>
                        <td className="px-3 py-3 text-right">
                          <button
                            type="button"
                            onClick={() => handleDrillDown(j.id, 'shortlisted')}
                            className="rounded-md bg-emerald-50 px-2 py-0.5 font-semibold tabular-nums text-emerald-700 ring-1 ring-emerald-200 transition hover:bg-emerald-100"
                          >
                            {j.shortlisted}
                          </button>
                        </td>
                        <td className="px-3 py-3 text-right">
                          <button
                            type="button"
                            onClick={() => handleDrillDown(j.id, 'pending')}
                            className="rounded-md bg-amber-50 px-2 py-0.5 font-semibold tabular-nums text-amber-800 ring-1 ring-amber-200 transition hover:bg-amber-100"
                          >
                            {j.pending}
                          </button>
                        </td>
                        <td className="px-3 py-3 text-right">
                          <button
                            type="button"
                            onClick={() => handleDrillDown(j.id, 'rejected')}
                            className="rounded-md bg-rose-50 px-2 py-0.5 font-semibold tabular-nums text-rose-700 ring-1 ring-rose-200 transition hover:bg-rose-100"
                          >
                            {j.rejected}
                          </button>
                        </td>
                        <td className="px-3 py-3 text-right tabular-nums text-stone-800">
                          {j.avg_score}/100
                        </td>
                        <td className="px-3 py-3 text-[11px] tabular-nums text-stone-500">
                          {j.interviews_scheduled} sched · {j.interviews_done} done
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap space-x-1">
                          <button
                            type="button"
                            disabled={Boolean(busyDownload) || j.resumes === 0}
                            onClick={() =>
                              void runDownload(`xlsx_${j.id}`, () =>
                                downloadTalentJobExcel(j.id, 'all'),
                              )
                            }
                            className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2 py-1 text-[11px] font-medium text-emerald-800 hover:bg-emerald-50 disabled:opacity-45"
                            title="Download Excel"
                          >
                            {busyDownload === `xlsx_${j.id}` ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <FileSpreadsheet className="h-3 w-3" />
                            )}
                            Excel
                          </button>
                          <button
                            type="button"
                            disabled={Boolean(busyDownload) || j.resumes === 0}
                            onClick={() =>
                              void runDownload(`pdf_${j.id}`, () =>
                                downloadTalentJobPdf(j.id, 'all'),
                              )
                            }
                            className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2 py-1 text-[11px] font-medium text-stone-700 hover:bg-stone-100 disabled:opacity-45"
                            title="Download Scorecards PDF"
                          >
                            {busyDownload === `pdf_${j.id}` ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <FileText className="h-3 w-3" />
                            )}
                            PDF
                          </button>
                          <button
                            type="button"
                            onClick={() => onOpenJob(j.id)}
                            className="inline-flex items-center gap-0.5 rounded-lg bg-stone-900 px-2 py-1 text-[11px] font-medium text-white hover:bg-stone-800"
                          >
                            Open
                            <ArrowUpRight className="h-3 w-3" />
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-12">
              <div className="divide-y divide-stone-100 border-b border-stone-200 lg:col-span-7 lg:border-r lg:border-b-0">
                {filteredCandidates.length === 0 ? (
                  <div className="px-4 py-12 text-center text-xs text-stone-400">
                    No candidates match the selected filter.
                  </div>
                ) : (
                  filteredCandidates.map((cand) => {
                    const hrStatus = cand.evaluation?.hr_status ?? 'pending_approval'
                    const isSelected = activeCandidate?.id === cand.id
                    return (
                      <button
                        key={cand.id}
                        type="button"
                        onClick={() => setSelectedCandidateId(cand.id)}
                        className={`flex w-full items-start justify-between gap-3 p-3.5 text-left transition ${
                          isSelected ? 'bg-[#FAF9F7]' : 'hover:bg-stone-50'
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-xs font-semibold text-stone-900">
                              {cand.name}
                            </span>
                            {decisionPill(hrStatus)}
                          </div>
                          <div className="mt-0.5 text-[11px] text-stone-500">
                            {cand.job_title} · {cand.source_type.toUpperCase()} · Interview:{' '}
                            {cand.interview_display}
                          </div>
                          {cand.skills.length > 0 && (
                            <div className="mt-1.5 flex flex-wrap gap-1">
                              {cand.skills.slice(0, 6).map((skill) => (
                                <span
                                  key={skill}
                                  className="rounded bg-stone-100 px-1.5 py-0.5 text-[10px] text-stone-700"
                                >
                                  {skill}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                        <div className="shrink-0 text-right">
                          <div className="text-base font-bold tabular-nums text-stone-900">
                            {cand.evaluation?.overall_score ?? 0}
                          </div>
                          <div className="text-[10px] text-stone-400">/100</div>
                        </div>
                      </button>
                    )
                  })
                )}
              </div>

              <div className="space-y-3 bg-[#FAF9F7] p-4 lg:col-span-5">
                {!activeCandidate ? (
                  <div className="py-10 text-center text-xs text-stone-400">
                    Select a candidate to preview their 1-page Scorecard.
                  </div>
                ) : (
                  <>
                    <div className="flex items-start justify-between gap-2 border-b border-stone-200 pb-3">
                      <div>
                        <h3 className="text-sm font-semibold text-stone-900">
                          {activeCandidate.name}
                        </h3>
                        <div className="text-xs text-stone-500">
                          {activeCandidate.job_title} · {activeCandidate.source_type.toUpperCase()}
                        </div>
                        <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-stone-500">
                          {activeCandidate.email && <span>{activeCandidate.email}</span>}
                          {activeCandidate.phone && <span>{activeCandidate.phone}</span>}
                        </div>
                      </div>

                      <div className="flex shrink-0 gap-1.5">
                        <button
                          type="button"
                          disabled={Boolean(busyDownload)}
                          onClick={() =>
                            void runDownload(`cpdf_${activeCandidate.id}`, () =>
                              downloadCandidateScorecardPdf(activeCandidate.id),
                            )
                          }
                          className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-800 hover:bg-stone-100 disabled:opacity-50"
                        >
                          {busyDownload === `cpdf_${activeCandidate.id}` ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Download className="h-3.5 w-3.5" />
                          )}
                          Scorecard PDF
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            onOpenJob(activeCandidate.job_id, activeCandidate.id)
                          }
                          className="inline-flex items-center gap-1 rounded-lg bg-stone-900 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800"
                        >
                          Open
                          <ArrowUpRight className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    <div className="space-y-2.5 text-xs">
                      <div className="rounded-xl border border-stone-200 bg-white p-3">
                        <div className="font-medium text-stone-800">AI Evaluation Summary</div>
                        <p className="mt-1 leading-relaxed text-stone-600">
                          {activeCandidate.evaluation?.summary || 'No summary available yet.'}
                        </p>
                      </div>

                      <div className="rounded-xl border border-stone-200 bg-white p-3 space-y-1.5">
                        <div>
                          <span className="font-medium text-emerald-700">Matched Required: </span>
                          <span className="text-stone-700">
                            {activeCandidate.evaluation?.matched_required_skills.join(', ') || 'None'}
                          </span>
                        </div>
                        <div>
                          <span className="font-medium text-rose-700">Missing Required: </span>
                          <span className="text-stone-700">
                            {activeCandidate.evaluation?.missing_required_skills.join(', ') || 'None'}
                          </span>
                        </div>
                      </div>

                      <div className="rounded-xl border border-stone-200 bg-white p-3 space-y-1">
                        <div className="flex items-center gap-1.5 font-medium text-stone-800">
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                          HR &amp; Interview Notes
                        </div>
                        <p className="text-stone-600">
                          {activeCandidate.evaluation?.hr_notes || 'No HR notes recorded.'}
                        </p>
                        <p className="text-[11px] text-stone-500">
                          Call: {activeCandidate.stage?.call_status?.replace('_', ' ') ?? 'not yet called'} · Interview:{' '}
                          {activeCandidate.interview_display}
                        </p>
                      </div>
                    </div>
                  </>
                )}
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
