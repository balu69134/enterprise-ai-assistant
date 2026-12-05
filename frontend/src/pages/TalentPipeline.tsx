import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'
import {
  AlertTriangle,
  Archive,
  ArrowLeft,
  Bot,
  Briefcase,
  Calendar,
  CheckCircle2,
  Clock,
  Download,
  Edit3,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Loader2,
  Mail,
  MessageSquare,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  Share2,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  UserCheck,
  XCircle,
} from 'lucide-react'
import { CandidateStagePanel } from '../components/CandidateStagePanel'
import type {
  AuthStatusResponse,
  CandidateProfile,
  HRDecision,
  MailScanWindow,
  RecruitmentJob,
  RecruitmentJobPayload,
  TalentJobStats,
} from '../services/api'
import {
  CALL_STATUS_LABELS,
  archiveTalentJob,
  chatWithCandidates,
  createTalentJob,
  deleteTalentCandidate,
  deleteTalentJob,
  downloadCandidateScorecardPdf,
  downloadTalentJobExcel,
  downloadTalentJobPdf,
  draftJobLinkedInPost,
  extractApiError,
  getJobCandidates,
  listTalentJobs,
  publishJobToLinkedIn,
  reevaluateTalentJob,
  restoreTalentCandidate,
  submitCandidateDecision,
  syncTalentGmail,
  syncTalentOutlook,
  updateTalentJob,
  uploadTalentResumes,
} from '../services/api'

interface TalentPipelineProps {
  routeJobId: string | null
  routeCandidateId?: string | null
  routeFocus?: 'book' | null
  onNavigateJob: (jobId: string | null) => void
  onNavigateBookingRoute?: (jobId: string, candidateId: string) => void
  authStatus: AuthStatusResponse | null
  onOpenIntegrations: () => void
  onRefreshAll: () => Promise<void>
}

interface JobFormState {
  title: string
  description: string
  requiredSkillsText: string
  optionalSkillsText: string
  experienceRange: string
  minExperienceYears: string
  educationRequirement: string
  emailFilterQuery: string
  techWeight: number
  expWeight: number
  projWeight: number
  eduWeight: number
  shortlistThreshold: number
  reviewThreshold: number
  postToLinkedIn: boolean
  linkedinPostText: string
}

interface TalentChatMsg {
  id: string
  role: 'user' | 'assistant'
  content: string
}

let chatSeq = 0
function nextChatId(): string {
  chatSeq += 1
  return `tchat-${chatSeq}`
}

function defaultFormState(): JobFormState {
  return {
    title: '',
    description: '',
    requiredSkillsText: '',
    optionalSkillsText: '',
    experienceRange: '1-3 years',
    minExperienceYears: '1',
    educationRequirement: 'B.Tech or equivalent',
    emailFilterQuery: '',
    techWeight: 45,
    expWeight: 20,
    projWeight: 20,
    eduWeight: 15,
    shortlistThreshold: 75,
    reviewThreshold: 50,
    postToLinkedIn: false,
    linkedinPostText: '',
  }
}

function jobToFormState(job: RecruitmentJob): JobFormState {
  return {
    title: job.title,
    description: job.description,
    requiredSkillsText: job.required_skills.join(', '),
    optionalSkillsText: job.optional_skills.join(', '),
    experienceRange: job.experience_range,
    minExperienceYears: String(job.min_experience_years),
    educationRequirement: job.education_requirement,
    emailFilterQuery: job.email_filter_query,
    techWeight: job.weights.technical_skills ?? 45,
    expWeight: job.weights.experience ?? 20,
    projWeight: job.weights.projects ?? 20,
    eduWeight: job.weights.education ?? 15,
    shortlistThreshold: job.shortlist_threshold,
    reviewThreshold: job.review_threshold,
    postToLinkedIn: false,
    linkedinPostText: job.linkedin_post_text ?? '',
  }
}

function splitSkills(raw: string): string[] {
  return raw
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}

function decisionBadge(status: string) {
  if (status === 'shortlisted') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-200">
        <CheckCircle2 className="h-3 w-3" />
        Shortlisted
      </span>
    )
  }
  if (status === 'rejected') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 ring-1 ring-rose-200">
        <XCircle className="h-3 w-3" />
        Rejected
      </span>
    )
  }
  if (status === 'review_required') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 ring-1 ring-amber-200">
        <Clock className="h-3 w-3" />
        Review Required
      </span>
    )
  }
  if (status === 'deleted') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-stone-200/80 px-2 py-0.5 text-[11px] font-medium text-stone-700 ring-1 ring-stone-300">
        <Trash2 className="h-3 w-3" />
        Deleted
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-600 ring-1 ring-stone-200">
      <Clock className="h-3 w-3" />
      Pending HR
    </span>
  )
}

export function TalentPipeline({
  routeJobId,
  routeCandidateId = null,
  routeFocus = null,
  onNavigateJob,
  onNavigateBookingRoute,
  authStatus,
  onOpenIntegrations,
  onRefreshAll,
}: TalentPipelineProps) {
  const [jobs, setJobs] = useState<RecruitmentJob[]>([])
  const [jobTabFilter, setJobTabFilter] = useState<'active' | 'archived' | 'all'>('active')
  const [confirmDeleteJobId, setConfirmDeleteJobId] = useState<string | null>(null)
  const [jobActionBusyId, setJobActionBusyId] = useState<string | null>(null)
  const [activeJob, setActiveJob] = useState<RecruitmentJob | null>(null)
  const [jobStats, setJobStats] = useState<TalentJobStats | null>(null)
  const [candidates, setCandidates] = useState<CandidateProfile[]>([])
  const [selectedCandidateId, setSelectedCandidateId] = useState<string>('')
  const [compareIds, setCompareIds] = useState<string[]>([])
  const [statusFilter, setStatusFilter] = useState<string>('all')

  const [showJobForm, setShowJobForm] = useState(false)
  const [editingJobId, setEditingJobId] = useState<string | null>(null)
  const [form, setForm] = useState<JobFormState>(defaultFormState)

  const [loading, setLoading] = useState(true)
  const [savingJob, setSavingJob] = useState(false)
  const [draftingLinkedIn, setDraftingLinkedIn] = useState(false)
  const [publishingLinkedInJobId, setPublishingLinkedInJobId] = useState<string | null>(null)
  const [syncingProvider, setSyncingProvider] = useState<'gmail' | 'outlook' | null>(null)
  const [scanWindow, setScanWindow] = useState<MailScanWindow>('7d')
  const [customStartDate, setCustomStartDate] = useState('')
  const [customEndDate, setCustomEndDate] = useState('')
  const [uploading, setUploading] = useState(false)
  const [reevaluating, setReevaluating] = useState(false)
  const [exportingType, setExportingType] = useState<
    'excel' | 'pdf' | 'candidate_pdf' | null
  >(null)
  const [deciding, setDeciding] = useState(false)
  const [hrNotes, setHrNotes] = useState('')
  const [banner, setBanner] = useState<{
    type: 'success' | 'error'
    text: string
  } | null>(null)

  const [chatOpen, setChatOpen] = useState(false)
  const [chatInput, setChatInput] = useState('')
  const [chatSending, setChatSending] = useState(false)
  const [chatMessages, setChatMessages] = useState<TalentChatMsg[]>([])

  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const activeJobId = routeJobId ?? ''
  const gmailStatus = authStatus?.providers.gmail
  const outlookStatus = authStatus?.providers.outlook
  const linkedinStatus = authStatus?.providers.linkedin
  const weightSum =
    form.techWeight + form.expWeight + form.projWeight + form.eduWeight

  const loadJobDetails = async (jobId: string) => {
    if (!jobId) {
      setActiveJob(null)
      setJobStats(null)
      setCandidates([])
      return
    }
    try {
      const data = await getJobCandidates(jobId)
      setActiveJob(data.job)
      setJobStats(data.stats)
      setCandidates(data.candidates)
      setSelectedCandidateId((prev) =>
        data.candidates.some((c) => c.id === prev)
          ? prev
          : (data.candidates[0]?.id ?? ''),
      )
    } catch (err) {
      setActiveJob(null)
      setJobStats(null)
      setCandidates([])
      setBanner({ type: 'error', text: extractApiError(err) })
    }
  }

  useEffect(() => {
    let active = true
    Promise.resolve()
      .then(() => {
        if (!active) return null
        setLoading(true)
        setSelectedCandidateId('')
        setCompareIds([])
        setStatusFilter('all')
        setHrNotes('')
        setChatMessages([])
        setChatOpen(false)
        setShowJobForm(false)
        setConfirmDeleteJobId(null)
        return listTalentJobs()
      })
      .then((jobList) => {
        if (!active || !jobList) return null
        setJobs(jobList)
        if (!routeJobId) {
          setActiveJob(null)
          setJobStats(null)
          setCandidates([])
          if (jobList.length === 0) {
            setEditingJobId(null)
            setForm(defaultFormState())
            setShowJobForm(true)
          }
          return null
        }
        return getJobCandidates(routeJobId).then((details) => {
          if (!active) return
          setActiveJob(details.job)
          setJobStats(details.stats)
          setCandidates(details.candidates)
          const preferred =
            routeCandidateId &&
              details.candidates.some((c) => c.id === routeCandidateId)
              ? routeCandidateId
              : (details.candidates[0]?.id ?? '')
          setSelectedCandidateId(preferred)
        })
      })
      .catch((err) => {
        if (active) {
          setActiveJob(null)
          setJobStats(null)
          setCandidates([])
          setBanner({ type: 'error', text: extractApiError(err) })
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => {
      active = false
    }
  }, [routeJobId, routeCandidateId])

  const handleOpenCreateJob = () => {
    setEditingJobId(null)
    setForm(defaultFormState())
    setShowJobForm(true)
  }

  const handleOpenEditJob = (targetJob?: RecruitmentJob | null) => {
    const target = targetJob ?? activeJob
    if (!target) return
    setEditingJobId(target.id)
    setForm(jobToFormState(target))
    setShowJobForm(true)
  }

  const handleArchiveJob = async (job: RecruitmentJob) => {
    if (jobActionBusyId) return
    setJobActionBusyId(job.id)
    setBanner(null)
    try {
      const updated = await archiveTalentJob(job.id, job.is_active)
      const updatedJobs = await listTalentJobs()
      setJobs(updatedJobs)
      if (activeJob?.id === job.id) {
        setActiveJob(updated)
      }
      setBanner({
        type: 'success',
        text: updated.is_active
          ? `Restored "${updated.title}" to Active jobs.`
          : `Archived "${updated.title}". All candidates & evaluations were preserved.`,
      })
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setJobActionBusyId(null)
    }
  }

  const handleConfirmDeleteJob = async (job: RecruitmentJob) => {
    if (jobActionBusyId) return
    setJobActionBusyId(job.id)
    setBanner(null)
    try {
      await deleteTalentJob(job.id)
      const updatedJobs = await listTalentJobs()
      setJobs(updatedJobs)
      setConfirmDeleteJobId(null)
      await onRefreshAll()
      if (routeJobId === job.id) {
        onNavigateJob(null)
      }
      setBanner({
        type: 'success',
        text: `Permanently deleted "${job.title}".`,
      })
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setJobActionBusyId(null)
    }
  }

  const handleSaveJob = async (e: FormEvent) => {
    e.preventDefault()
    if (weightSum !== 100) {
      setBanner({
        type: 'error',
        text: `Evaluation weights must sum to 100% (currently ${weightSum}%).`,
      })
      return
    }
    const payload: RecruitmentJobPayload = {
      title: form.title.trim(),
      description: form.description.trim(),
      required_skills: splitSkills(form.requiredSkillsText),
      optional_skills: splitSkills(form.optionalSkillsText),
      experience_range: form.experienceRange.trim() || '1-3 years',
      min_experience_years: Number(form.minExperienceYears) || 0,
      education_requirement:
        form.educationRequirement.trim() || 'B.Tech or equivalent',
      email_filter_query: form.emailFilterQuery.trim(),
      weights: {
        technical_skills: form.techWeight,
        experience: form.expWeight,
        projects: form.projWeight,
        education: form.eduWeight,
      },
      shortlist_threshold: form.shortlistThreshold,
      review_threshold: form.reviewThreshold,
      post_to_linkedin: !editingJobId && form.postToLinkedIn,
      linkedin_post_text: form.linkedinPostText.trim() || undefined,
    }
    setSavingJob(true)
    setBanner(null)
    try {
      const isEdit = Boolean(editingJobId)
      const saved = editingJobId
        ? await updateTalentJob(editingJobId, payload)
        : await createTalentJob(payload)
      const updatedJobs = await listTalentJobs()
      setJobs(updatedJobs)
      setShowJobForm(false)
      setEditingJobId(null)
      if (!isEdit || routeJobId !== saved.id) {
        onNavigateJob(saved.id)
      } else {
        await loadJobDetails(saved.id)
      }
      if (!isEdit && saved.linkedin_posted) {
        setBanner({
          type: 'success',
          text: `Created "${saved.title}" and published hiring post to LinkedIn.`,
        })
      } else if (!isEdit && saved.linkedin_error) {
        setBanner({
          type: 'error',
          text: `Created "${saved.title}", but LinkedIn post failed: ${saved.linkedin_error}`,
        })
      } else {
        setBanner({
          type: 'success',
          text: isEdit
            ? `Updated "${saved.title}". Click "Re-evaluate" if you changed required skills or weights.`
            : `Created independent job "${saved.title}" (${saved.id}). Scan Gmail/Outlook or upload resumes next.`,
        })
      }
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setSavingJob(false)
    }
  }

  const handleDraftLinkedInPost = async () => {
    if (draftingLinkedIn) return
    if (!form.title.trim()) {
      setBanner({ type: 'error', text: 'Enter a Job Title before drafting the LinkedIn post.' })
      return
    }
    setDraftingLinkedIn(true)
    setBanner(null)
    try {
      const reqSkills = splitSkills(form.requiredSkillsText)
      const res = await draftJobLinkedInPost({
        title: form.title.trim(),
        description: form.description.trim(),
        required_skills: reqSkills.length > 0 ? reqSkills : ['Engineering'],
        optional_skills: splitSkills(form.optionalSkillsText),
        experience_range: form.experienceRange.trim() || '1-3 years',
        min_experience_years: Number(form.minExperienceYears) || 0,
        education_requirement: form.educationRequirement.trim() || 'B.Tech or equivalent',
        email_filter_query: form.emailFilterQuery.trim(),
        weights: {
          technical_skills: form.techWeight,
          experience: form.expWeight,
          projects: form.projWeight,
          education: form.eduWeight,
        },
        shortlist_threshold: form.shortlistThreshold,
        review_threshold: form.reviewThreshold,
      })
      setForm((prev) => ({ ...prev, postToLinkedIn: true, linkedinPostText: res.text }))
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setDraftingLinkedIn(false)
    }
  }

  const handlePublishJobLinkedIn = async (jobId: string, customText?: string) => {
    if (publishingLinkedInJobId) return
    if (!linkedinStatus?.connected) {
      onOpenIntegrations()
      return
    }
    setPublishingLinkedInJobId(jobId)
    setBanner(null)
    try {
      const updated = await publishJobToLinkedIn(jobId, customText)
      setJobs((prev) => prev.map((j) => (j.id === updated.id ? { ...j, ...updated } : j)))
      if (activeJob?.id === updated.id) {
        setActiveJob(updated)
      }
      setBanner({
        type: 'success',
        text: `Published "${updated.title}" hiring post to LinkedIn.`,
      })
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setPublishingLinkedInJobId(null)
    }
  }

  const handleSyncMailbox = async (provider: 'gmail' | 'outlook') => {
    if (!activeJobId || syncingProvider) return
    if (scanWindow === 'custom' && !customStartDate && !customEndDate) {
      setBanner({
        type: 'error',
        text: 'Select a From or To date for Custom dates before scanning.',
      })
      return
    }
    if (
      scanWindow === 'custom' &&
      customStartDate &&
      customEndDate &&
      customStartDate > customEndDate
    ) {
      setBanner({
        type: 'error',
        text: 'From date cannot be after To date.',
      })
      return
    }
    setSyncingProvider(provider)
    setBanner(null)
    try {
      const scanOpts = {
        limit: scanWindow === '30d' || scanWindow === 'custom' ? 50 : 25,
        window: scanWindow,
        startDate: scanWindow === 'custom' ? customStartDate || undefined : undefined,
        endDate: scanWindow === 'custom' ? customEndDate || undefined : undefined,
        tzOffsetMinutes: new Date().getTimezoneOffset(),
      }
      const res =
        provider === 'outlook'
          ? await syncTalentOutlook(activeJobId, scanOpts)
          : await syncTalentGmail(activeJobId, scanOpts)
      await loadJobDetails(activeJobId)
      const updatedJobs = await listTalentJobs()
      setJobs(updatedJobs)
      await onRefreshAll()
      const label = provider === 'outlook' ? 'Outlook' : 'Gmail'
      const windowLabel =
        scanWindow === '1d'
          ? 'Last 24h'
          : scanWindow === '7d'
            ? 'Last 7 days'
            : scanWindow === '30d'
              ? 'Last 30 days'
              : `Custom (${customStartDate || '…'} to ${customEndDate || '…'})`
      const errSuffix =
        res.errors && res.errors.length > 0
          ? ` Errors: ${res.errors.join(' | ')}`
          : ''
      setBanner({
        type: res.errors?.length && res.imported === 0 ? 'error' : 'success',
        text: `Scanned ${res.messages_scanned ?? 0} ${label} email(s) [${windowLabel}]: ${res.imported} candidate(s) extracted & evaluated, ${res.duplicates_skipped} duplicate(s) skipped.${errSuffix}`,
      })
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setSyncingProvider(null)
    }
  }

  const handleUploadResumes = async (e: ChangeEvent<HTMLInputElement>) => {
    const selectedFiles = Array.from(e.target.files ?? [])
    e.target.value = ''
    if (!activeJobId || selectedFiles.length === 0) return
    setUploading(true)
    setBanner(null)
    try {
      const res = await uploadTalentResumes(activeJobId, selectedFiles)
      await loadJobDetails(activeJobId)
      const updatedJobs = await listTalentJobs()
      setJobs(updatedJobs)
      await onRefreshAll()
      const dupNote =
        res.duplicates_skipped > 0 && res.imported === 0
          ? ' (already exists in this job)'
          : ''
      const errNote =
        res.errors && res.errors.length > 0
          ? ` Errors: ${res.errors.join(' | ')}`
          : ''
      setBanner({
        type: res.errors.length > 0 && res.imported === 0 ? 'error' : 'success',
        text: `Processed ${selectedFiles.length} resume(s): ${res.imported} evaluated, ${res.duplicates_skipped} duplicate(s) skipped${dupNote}.${errNote}`,
      })
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setUploading(false)
    }
  }

  const handleReevaluate = async () => {
    if (!activeJobId || reevaluating) return
    setReevaluating(true)
    setBanner(null)
    try {
      const res = await reevaluateTalentJob(activeJobId)
      await loadJobDetails(activeJobId)
      setBanner({
        type: 'success',
        text: `Re-evaluated ${res.reevaluated} candidate(s) against the current rubric.`,
      })
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setReevaluating(false)
    }
  }

  const handleExport = async (kind: 'excel' | 'pdf' | 'candidate_pdf') => {
    if (!activeJobId || exportingType) return
    if (kind === 'candidate_pdf' && !selectedCandidate) return
    setExportingType(kind)
    setBanner(null)
    try {
      if (kind === 'excel') {
        await downloadTalentJobExcel(activeJobId, statusFilter)
      } else if (kind === 'pdf') {
        await downloadTalentJobPdf(activeJobId, statusFilter)
      } else if (selectedCandidate) {
        await downloadCandidateScorecardPdf(selectedCandidate.id)
      }
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setExportingType(null)
    }
  }

  const handleHrDecision = async (decision: HRDecision) => {
    if (!selectedCandidate || deciding) return
    setDeciding(true)
    setBanner(null)
    try {
      const updated = await submitCandidateDecision(
        selectedCandidate.id,
        decision,
        hrNotes,
      )
      setCandidates((prev) =>
        prev.map((c) => (c.id === updated.id ? updated : c)),
      )
      await loadJobDetails(activeJobId)
      setHrNotes('')
      setBanner({
        type: 'success',
        text: `Recorded HR decision (${decision.replace('_', ' ')}) for ${updated.name}.`,
      })
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setDeciding(false)
    }
  }

  const handleDeleteCandidate = async (
    candidateId: string,
    permanent = false,
  ) => {
    if (deciding) return
    setDeciding(true)
    setBanner(null)
    try {
      await deleteTalentCandidate(candidateId, permanent)
      setCompareIds((prev) => prev.filter((id) => id !== candidateId))
      await loadJobDetails(activeJobId)
      await onRefreshAll()
      setBanner({
        type: 'success',
        text: permanent
          ? 'Candidate permanently deleted.'
          : 'Candidate moved to Deleted.',
      })
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setDeciding(false)
    }
  }

  const handleRestoreCandidate = async (candidateId: string) => {
    if (deciding) return
    setDeciding(true)
    setBanner(null)
    try {
      const restored = await restoreTalentCandidate(candidateId)
      await loadJobDetails(activeJobId)
      setBanner({
        type: 'success',
        text: `Restored ${restored.name} to Pending HR.`,
      })
    } catch (err) {
      setBanner({ type: 'error', text: extractApiError(err) })
    } finally {
      setDeciding(false)
    }
  }

  const filteredCandidates = candidates.filter((cand) => {
    const hrStatus = cand.evaluation?.hr_status ?? 'pending_approval'
    if (statusFilter === 'all') return hrStatus !== 'deleted'
    return hrStatus === statusFilter
  })

  const selectedCandidate =
    filteredCandidates.find((c) => c.id === selectedCandidateId) ??
    filteredCandidates[0] ??
    null

  const activeChatCandidateIds =
    compareIds.length >= 2
      ? compareIds
      : selectedCandidate
        ? [selectedCandidate.id]
        : []

  const toggleCompareCandidate = (candId: string) => {
    setCompareIds((prev) =>
      prev.includes(candId)
        ? prev.filter((id) => id !== candId)
        : [...prev, candId],
    )
  }

  const sendCandidatePrompt = async (promptText: string) => {
    const trimmed = promptText.trim()
    if (!trimmed || !activeJobId || activeChatCandidateIds.length === 0 || chatSending) {
      return
    }
    const userMsg: TalentChatMsg = {
      id: nextChatId(),
      role: 'user',
      content: trimmed,
    }
    const nextHistory = [...chatMessages, userMsg]
    setChatMessages(nextHistory)
    setChatInput('')
    setChatOpen(true)
    setChatSending(true)
    try {
      const res = await chatWithCandidates(activeJobId, {
        question: trimmed,
        candidateIds: activeChatCandidateIds,
        history: chatMessages.map((m) => ({
          role: m.role,
          content: m.content,
        })),
      })
      setChatMessages((prev) => [
        ...prev,
        {
          id: nextChatId(),
          role: 'assistant',
          content: res.answer,
        },
      ])
    } catch (err) {
      setChatMessages((prev) => [
        ...prev,
        {
          id: nextChatId(),
          role: 'assistant',
          content: `Error: ${extractApiError(err)}`,
        },
      ])
    } finally {
      setChatSending(false)
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto bg-white">
      {/* Header */}
      <div className="border-b border-stone-200/80 bg-[#FAF9F7] px-6 py-3.5">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            {routeJobId && (
              <button
                type="button"
                onClick={() => onNavigateJob(null)}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 transition hover:bg-stone-100"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                My Jobs
              </button>
            )}
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-stone-200 bg-white text-stone-800 shadow-2xs">
              <Briefcase className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-base font-semibold text-stone-900">
                {routeJobId ? activeJob?.title || 'Job Dashboard' : 'My Jobs'}
              </h1>
              {!routeJobId && (
                <p className="text-xs text-stone-500">
                  Manage hiring pipelines, evaluations, and interviews per role
                </p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {routeJobId && jobs.length > 0 && (
              <select
                value={activeJobId}
                onChange={(e) => onNavigateJob(e.target.value)}
                className="rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-800 focus:border-stone-400 focus:outline-none"
                aria-label="Switch HR Job"
              >
                {jobs.map((job) => (
                  <option key={job.id} value={job.id}>
                    {job.title}
                    {job.is_active ? '' : ' (Archived)'}
                  </option>
                ))}
              </select>
            )}

            {routeJobId && activeJob && (
              <button
                type="button"
                onClick={() => handleOpenEditJob(activeJob)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 transition hover:bg-stone-100"
              >
                <Edit3 className="h-3.5 w-3.5" />
                Edit Skills & Weights
              </button>
            )}

            <button
              type="button"
              onClick={handleOpenCreateJob}
              className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-stone-800"
            >
              <Plus className="h-3.5 w-3.5" />
              New Job
            </button>
          </div>
        </div>
      </div>

      <div className="mx-auto w-full max-w-6xl space-y-5 px-6 py-5">
        {banner && (
          <div
            className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs ${banner.type === 'success'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                : 'border-rose-200 bg-rose-50 text-rose-800'
              }`}
          >
            <div className="flex items-center gap-2">
              {banner.type === 'success' ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
              )}
              <span>{banner.text}</span>
            </div>
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="text-stone-500 hover:text-stone-800"
            >
              ×
            </button>
          </div>
        )}

        {/* Step 1: HR Job & Required Skills Setup Form */}
        {showJobForm && (
          <form
            onSubmit={handleSaveJob}
            className="rounded-2xl border border-stone-200 bg-[#FAF9F7] p-5 shadow-2xs"
          >
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-semibold text-stone-900">
                  Step 1 · HR Job Setup & Rubric Weights
                </h2>
                <p className="text-xs text-stone-500">
                  Enter required skills, optional skills, and scoring weights (must total 100%) before scanning resumes.
                </p>
              </div>
              {jobs.length > 0 && (
                <button
                  type="button"
                  onClick={() => setShowJobForm(false)}
                  className="rounded-lg border border-stone-200 bg-white px-2.5 py-1 text-xs text-stone-600 hover:bg-stone-100"
                >
                  Cancel
                </button>
              )}
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">
                  Job Title
                </label>
                <input
                  required
                  value={form.title}
                  onChange={(e) => setForm({ ...form, title: e.target.value })}
                  placeholder="AI Engineer"
                  className="w-full rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">
                  Education Requirement
                </label>
                <input
                  value={form.educationRequirement}
                  onChange={(e) =>
                    setForm({ ...form, educationRequirement: e.target.value })
                  }
                  placeholder="B.Tech or equivalent"
                  className="w-full rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">
                  Required Skills (comma-separated)
                </label>
                <input
                  required
                  value={form.requiredSkillsText}
                  onChange={(e) =>
                    setForm({ ...form, requiredSkillsText: e.target.value })
                  }
                  placeholder="Python, LLMs, RAG, FastAPI"
                  className="w-full rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">
                  Optional Skills (comma-separated)
                </label>
                <input
                  value={form.optionalSkillsText}
                  onChange={(e) =>
                    setForm({ ...form, optionalSkillsText: e.target.value })
                  }
                  placeholder="LangChain, Vector DB, AWS"
                  className="w-full rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">
                  Experience Range & Minimum Years
                </label>
                <div className="flex gap-2">
                  <input
                    value={form.experienceRange}
                    onChange={(e) =>
                      setForm({ ...form, experienceRange: e.target.value })
                    }
                    placeholder="1-3 years"
                    className="flex-1 rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                  />
                  <input
                    type="number"
                    min={0}
                    max={40}
                    step={0.5}
                    value={form.minExperienceYears}
                    onChange={(e) =>
                      setForm({ ...form, minExperienceYears: e.target.value })
                    }
                    className="w-20 rounded-lg border border-stone-200 bg-white px-2.5 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                    title="Minimum years"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">
                  Gmail Search Filter (optional)
                </label>
                <input
                  value={form.emailFilterQuery}
                  onChange={(e) =>
                    setForm({ ...form, emailFilterQuery: e.target.value })
                  }
                  placeholder='e.g. subject:"AI Engineer" OR label:Hiring'
                  className="w-full rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                />
              </div>
            </div>

            <div className="mt-4">
              <label className="mb-1 block text-xs font-medium text-stone-700">
                Job Description
              </label>
              <textarea
                rows={2}
                value={form.description}
                onChange={(e) =>
                  setForm({ ...form, description: e.target.value })
                }
                className="w-full rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
              />
            </div>

            <div className="mt-4 rounded-xl border border-stone-200 bg-white p-3.5">
              <div className="mb-2 flex items-center justify-between text-xs font-medium text-stone-800">
                <span>Evaluation Weights</span>
                <span
                  className={
                    weightSum === 100
                      ? 'text-emerald-700'
                      : 'font-semibold text-rose-600'
                  }
                >
                  Total: {weightSum} / 100
                </span>
              </div>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <label className="text-[11px] text-stone-600">
                  Technical Skills
                  <input
                    type="number"
                    min={5}
                    max={90}
                    value={form.techWeight}
                    onChange={(e) =>
                      setForm({ ...form, techWeight: Number(e.target.value) || 0 })
                    }
                    className="mt-1 w-full rounded-lg border border-stone-200 px-2.5 py-1.5 text-xs text-stone-900"
                  />
                </label>
                <label className="text-[11px] text-stone-600">
                  Experience
                  <input
                    type="number"
                    min={0}
                    max={80}
                    value={form.expWeight}
                    onChange={(e) =>
                      setForm({ ...form, expWeight: Number(e.target.value) || 0 })
                    }
                    className="mt-1 w-full rounded-lg border border-stone-200 px-2.5 py-1.5 text-xs text-stone-900"
                  />
                </label>
                <label className="text-[11px] text-stone-600">
                  Projects
                  <input
                    type="number"
                    min={0}
                    max={80}
                    value={form.projWeight}
                    onChange={(e) =>
                      setForm({ ...form, projWeight: Number(e.target.value) || 0 })
                    }
                    className="mt-1 w-full rounded-lg border border-stone-200 px-2.5 py-1.5 text-xs text-stone-900"
                  />
                </label>
                <label className="text-[11px] text-stone-600">
                  Education
                  <input
                    type="number"
                    min={0}
                    max={80}
                    value={form.eduWeight}
                    onChange={(e) =>
                      setForm({ ...form, eduWeight: Number(e.target.value) || 0 })
                    }
                    className="mt-1 w-full rounded-lg border border-stone-200 px-2.5 py-1.5 text-xs text-stone-900"
                  />
                </label>
              </div>
            </div>

            {!editingJobId && (
              <div className="mt-4 rounded-xl border border-stone-200 bg-white p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-stone-800">
                    <input
                      type="checkbox"
                      checked={form.postToLinkedIn}
                      onChange={(e) =>
                        setForm({ ...form, postToLinkedIn: e.target.checked })
                      }
                      className="h-3.5 w-3.5 rounded border-stone-300 text-[#0A66C2]"
                    />
                    <Share2 className="h-3.5 w-3.5 text-[#0A66C2]" />
                    Also publish hiring post to LinkedIn when saving
                  </label>

                  <div className="flex items-center gap-2">
                    {!linkedinStatus?.connected && (
                      <button
                        type="button"
                        onClick={onOpenIntegrations}
                        className="rounded-md border border-sky-200 bg-sky-50 px-2 py-1 text-[11px] font-medium text-[#0A66C2] transition hover:bg-sky-100"
                      >
                        Connect LinkedIn
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => void handleDraftLinkedInPost()}
                      disabled={draftingLinkedIn}
                      className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-[#FAF9F7] px-2.5 py-1 text-[11px] font-medium text-stone-700 transition hover:bg-stone-100 disabled:opacity-50"
                    >
                      {draftingLinkedIn ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Sparkles className="h-3 w-3 text-[#0A66C2]" />
                      )}
                      AI Draft Post
                    </button>
                  </div>
                </div>

                {(form.postToLinkedIn || form.linkedinPostText) && (
                  <div className="mt-2.5">
                    <textarea
                      rows={4}
                      value={form.linkedinPostText}
                      onChange={(e) =>
                        setForm({ ...form, linkedinPostText: e.target.value })
                      }
                      placeholder="Optional custom LinkedIn hiring post text (leave blank to auto-format from job description)..."
                      className="w-full rounded-lg border border-stone-200 bg-[#FAF9F7] px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                    />
                  </div>
                )}
              </div>
            )}

            <div className="mt-4 flex justify-end gap-2">
              <button
                type="submit"
                disabled={savingJob || weightSum !== 100}
                className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-50"
              >
                {savingJob && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {editingJobId ? 'Save Job Changes' : 'Save & Start Pipeline'}
              </button>
            </div>
          </form>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-16 text-xs text-stone-400">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            Loading Email AI Talent workspace...
          </div>
        ) : !routeJobId ? (
          /* Centralized My Jobs Page (/jobs) */
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex gap-1.5">
                {(
                  [
                    ['active', `Active (${jobs.filter((j) => j.is_active).length})`],
                    ['archived', `Archived (${jobs.filter((j) => !j.is_active).length})`],
                    ['all', `All (${jobs.length})`],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setJobTabFilter(key)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${jobTabFilter === key
                        ? 'bg-stone-900 text-white'
                        : 'bg-stone-100 text-stone-600 hover:bg-stone-200'
                      }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <span className="text-xs text-stone-500">
                Each job maintains an isolated dashboard, URL, skills rubric, and candidate history.
              </span>
            </div>

            {jobs.filter((j) =>
              jobTabFilter === 'active'
                ? j.is_active
                : jobTabFilter === 'archived'
                  ? !j.is_active
                  : true,
            ).length === 0 ? (
              <div className="rounded-2xl border border-dashed border-stone-200 bg-[#FAF9F7] px-6 py-12 text-center text-xs text-stone-500">
                No jobs in this view. Click <strong>+ New Job</strong> above to create an independent hiring pipeline.
              </div>
            ) : (
              <div className="grid gap-4 md:grid-cols-2">
                {jobs
                  .filter((j) =>
                    jobTabFilter === 'active'
                      ? j.is_active
                      : jobTabFilter === 'archived'
                        ? !j.is_active
                        : true,
                  )
                  .map((job) => {
                    const stats = job.stats
                    const isConfirmingDelete = confirmDeleteJobId === job.id
                    const isBusy = jobActionBusyId === job.id

                    return (
                      <div
                        key={job.id}
                        className="flex flex-col justify-between rounded-2xl border border-stone-200 bg-white p-5 shadow-2xs transition hover:border-stone-300"
                      >
                        <div>
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <div className="flex flex-wrap items-center gap-2">
                                <h3 className="text-sm font-semibold text-stone-900">
                                  {job.title}
                                </h3>
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${job.is_active
                                      ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                                      : 'bg-stone-100 text-stone-600 ring-1 ring-stone-200'
                                    }`}
                                >
                                  {job.is_active ? 'Active' : 'Archived'}
                                </span>
                                {job.linkedin_post_url && (
                                  <a
                                    href={job.linkedin_post_url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="inline-flex items-center gap-1 rounded-full bg-sky-50 px-2 py-0.5 text-[10px] font-medium text-[#0A66C2] ring-1 ring-sky-200 hover:bg-sky-100"
                                  >
                                    LinkedIn
                                    <ExternalLink className="h-2.5 w-2.5" />
                                  </a>
                                )}
                              </div>
                              <div className="mt-1 font-mono text-[10px] text-stone-400">
                                /jobs/{job.id}
                              </div>
                            </div>
                            <span className="rounded-md bg-[#FAF9F7] px-2 py-1 text-[11px] text-stone-600">
                              {job.experience_range}
                            </span>
                          </div>

                          <div className="mt-3 flex flex-wrap gap-1.5">
                            {job.required_skills.map((skill) => (
                              <span
                                key={skill}
                                className="rounded-md bg-stone-900 px-2 py-0.5 text-[11px] font-medium text-white"
                              >
                                {skill}
                              </span>
                            ))}
                            {job.optional_skills.map((skill) => (
                              <span
                                key={skill}
                                className="rounded-md border border-stone-200 bg-[#FAF9F7] px-2 py-0.5 text-[11px] text-stone-600"
                              >
                                +{skill}
                              </span>
                            ))}
                          </div>

                          {stats && (
                            <div className="mt-4 grid grid-cols-5 gap-1.5 rounded-xl bg-[#FAF9F7] p-2.5 text-center">
                              <div>
                                <div className="text-[10px] text-stone-500">Total</div>
                                <div className="text-xs font-semibold text-stone-900">
                                  {stats.total_candidates}
                                </div>
                              </div>
                              <div>
                                <div className="text-[10px] text-stone-500">Pending</div>
                                <div className="text-xs font-semibold text-stone-900">
                                  {stats.pending_approval}
                                </div>
                              </div>
                              <div>
                                <div className="text-[10px] text-emerald-700">Shortlist</div>
                                <div className="text-xs font-semibold text-emerald-800">
                                  {stats.shortlisted}
                                </div>
                              </div>
                              <div>
                                <div className="text-[10px] text-amber-700">Review</div>
                                <div className="text-xs font-semibold text-amber-800">
                                  {stats.review_required}
                                </div>
                              </div>
                              <div>
                                <div className="text-[10px] text-rose-700">Rejected</div>
                                <div className="text-xs font-semibold text-rose-800">
                                  {stats.rejected}
                                </div>
                              </div>
                            </div>
                          )}
                        </div>

                        <div className="mt-4 border-t border-stone-100 pt-3">
                          {isConfirmingDelete ? (
                            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900">
                              <span>
                                Delete <strong>{job.title}</strong> and its candidates?
                              </span>
                              <div className="flex gap-1.5">
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => setConfirmDeleteJobId(null)}
                                  className="rounded border border-stone-300 bg-white px-2.5 py-1 text-[11px] text-stone-700 hover:bg-stone-100"
                                >
                                  Cancel
                                </button>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => void handleConfirmDeleteJob(job)}
                                  className="rounded bg-rose-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-rose-700 disabled:opacity-50"
                                >
                                  Confirm Delete
                                </button>
                              </div>
                            </div>
                          ) : (
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <button
                                type="button"
                                onClick={() => onNavigateJob(job.id)}
                                className="rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-stone-800"
                              >
                                Open Dashboard
                              </button>
                              <div className="flex items-center gap-1.5">
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => handleOpenEditJob(job)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs text-stone-700 hover:bg-stone-100"
                                >
                                  <Edit3 className="h-3 w-3" />
                                  Edit
                                </button>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => void handleArchiveJob(job)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs text-stone-700 hover:bg-stone-100"
                                >
                                  <Archive className="h-3 w-3" />
                                  {job.is_active ? 'Archive' : 'Restore'}
                                </button>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => setConfirmDeleteJobId(job.id)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs text-rose-600 hover:border-rose-200 hover:bg-rose-50"
                                >
                                  <Trash2 className="h-3 w-3" />
                                  Delete
                                </button>
                              </div>
                            </div>
                          )}
                        </div>
                      </div>
                    )
                  })}
              </div>
            )}
          </div>
        ) : activeJob ? (
          <>
            {/* Active Job Summary + Step 2-4 Actions + Eval Stats */}
            <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-2xs">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-sm font-semibold text-stone-900">
                      {activeJob.title}
                    </h2>
                    <span className="rounded-md bg-stone-100 px-2 py-0.5 text-[11px] text-stone-600">
                      {activeJob.experience_range}
                    </span>
                    <span className="rounded-md bg-stone-100 px-2 py-0.5 text-[11px] text-stone-600">
                      {activeJob.education_requirement}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {activeJob.required_skills.map((skill) => (
                      <span
                        key={skill}
                        className="rounded-md bg-stone-900 px-2 py-0.5 text-[11px] font-medium text-white"
                      >
                        {skill}
                      </span>
                    ))}
                    {activeJob.optional_skills.map((skill) => (
                      <span
                        key={skill}
                        className="rounded-md border border-stone-200 bg-[#FAF9F7] px-2 py-0.5 text-[11px] text-stone-600"
                      >
                        +{skill}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Step 2 / Step 3 / Date Filter / Re-eval Action Bar */}
                <div className="flex flex-wrap items-center gap-2">
                  <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-stone-200 bg-[#FAF9F7] px-2 py-1">
                    <Calendar className="h-3.5 w-3.5 text-stone-500" />
                    <select
                      value={scanWindow}
                      onChange={(e) =>
                        setScanWindow(e.target.value as MailScanWindow)
                      }
                      aria-label="Email scan date filter"
                      className="cursor-pointer bg-transparent text-xs font-medium text-stone-700 focus:outline-none"
                    >
                      <option value="1d">Last 24 hours</option>
                      <option value="7d">Last 7 days</option>
                      <option value="30d">Last 30 days</option>
                      <option value="custom">Custom dates</option>
                    </select>

                    {scanWindow === 'custom' && (
                      <>
                        <input
                          type="date"
                          value={customStartDate}
                          onChange={(e) => setCustomStartDate(e.target.value)}
                          aria-label="From date"
                          className="rounded border border-stone-200 bg-white px-1.5 py-0.5 text-[11px] text-stone-800 focus:outline-none"
                        />
                        <span className="text-[11px] text-stone-400">to</span>
                        <input
                          type="date"
                          value={customEndDate}
                          onChange={(e) => setCustomEndDate(e.target.value)}
                          aria-label="To date"
                          className="rounded border border-stone-200 bg-white px-1.5 py-0.5 text-[11px] text-stone-800 focus:outline-none"
                        />
                      </>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={() =>
                      gmailStatus?.connected
                        ? void handleSyncMailbox('gmail')
                        : onOpenIntegrations()
                    }
                    disabled={Boolean(syncingProvider)}
                    title={
                      gmailStatus?.connected
                        ? 'Scan connected Gmail mailbox for PDF/DOCX/scanned resumes'
                        : 'Open Connected Apps to connect Gmail'
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-stone-800 disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    {syncingProvider === 'gmail' ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Mail className="h-3.5 w-3.5" />
                    )}
                    {syncingProvider === 'gmail'
                      ? 'Scanning Gmail...'
                      : 'Scan Gmail Resumes'}
                  </button>

                  <button
                    type="button"
                    onClick={() =>
                      outlookStatus?.connected
                        ? void handleSyncMailbox('outlook')
                        : onOpenIntegrations()
                    }
                    disabled={Boolean(syncingProvider)}
                    title={
                      outlookStatus?.connected
                        ? 'Scan connected Outlook mailbox for PDF/DOCX/scanned resumes'
                        : 'Open Connected Apps to connect Outlook'
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#0078D4] px-3 py-1.5 text-xs font-medium text-white transition hover:bg-[#106EBE] disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    {syncingProvider === 'outlook' ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Mail className="h-3.5 w-3.5" />
                    )}
                    {syncingProvider === 'outlook'
                      ? 'Scanning Outlook...'
                      : 'Scan Outlook Resumes'}
                  </button>

                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept=".pdf,.docx,.txt,.md,.png,.jpg,.jpeg,.webp"
                    onChange={(e) => void handleUploadResumes(e)}
                    className="hidden"
                  />
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={uploading}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-800 transition hover:bg-stone-100 disabled:opacity-50"
                  >
                    {uploading ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Upload className="h-3.5 w-3.5" />
                    )}
                    {uploading ? 'Extracting & Scoring...' : 'Upload Resumes'}
                  </button>

                    {activeJob.linkedin_post_url ? (
                      <a
                        href={activeJob.linkedin_post_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1.5 rounded-lg border border-sky-200 bg-sky-50 px-2.5 py-1.5 text-xs font-medium text-[#0A66C2] transition hover:bg-sky-100"
                      >
                        <Share2 className="h-3.5 w-3.5" />
                        Posted on LinkedIn
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    ) : (
                      <button
                        type="button"
                        onClick={() => void handlePublishJobLinkedIn(activeJob.id)}
                        disabled={publishingLinkedInJobId === activeJob.id}
                        title={
                          linkedinStatus?.connected
                            ? 'Publish hiring post for this job on LinkedIn'
                            : 'Open Connected Apps to connect LinkedIn'
                        }
                        className="inline-flex items-center gap-1.5 rounded-lg bg-[#0A66C2] px-3 py-1.5 text-xs font-medium text-white transition hover:bg-[#004182] disabled:opacity-50"
                      >
                        {publishingLinkedInJobId === activeJob.id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Share2 className="h-3.5 w-3.5" />
                        )}
                        {publishingLinkedInJobId === activeJob.id
                          ? 'Posting...'
                          : 'Post to LinkedIn'}
                      </button>
                    )}

                    {candidates.length > 0 && (
                    <>
                      <button
                        type="button"
                        onClick={() => void handleReevaluate()}
                        disabled={reevaluating}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 transition hover:bg-stone-100 disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3.5 w-3.5 ${reevaluating ? 'animate-spin' : ''}`}
                        />
                        Re-evaluate
                      </button>

                      <button
                        type="button"
                        onClick={() => void handleExport('excel')}
                        disabled={Boolean(exportingType) || filteredCandidates.length === 0}
                        title="Download filtered candidates, scores, and interview notes as Excel (.xlsx)"
                        className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs font-medium text-emerald-800 transition hover:bg-emerald-50 disabled:opacity-50"
                      >
                        {exportingType === 'excel' ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <FileSpreadsheet className="h-3.5 w-3.5" />
                        )}
                        Export Excel
                      </button>

                      <button
                        type="button"
                        onClick={() => void handleExport('pdf')}
                        disabled={Boolean(exportingType) || filteredCandidates.length === 0}
                        title="Download 1-page Candidate Scorecard PDF dossiers for current filter"
                        className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-800 transition hover:bg-stone-100 disabled:opacity-50"
                      >
                        {exportingType === 'pdf' ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <FileText className="h-3.5 w-3.5" />
                        )}
                        Scorecards PDF
                      </button>
                    </>
                  )}
                </div>
              </div>

              {/* Pipeline Metrics & Evals Agreement */}
              {jobStats && (
                <div className="mt-4 grid grid-cols-2 gap-2 border-t border-stone-100 pt-3 sm:grid-cols-7">
                  <div className="rounded-lg bg-[#FAF9F7] px-3 py-2">
                    <div className="text-[11px] text-stone-500">Total</div>
                    <div className="text-sm font-semibold text-stone-900">
                      {jobStats.total_candidates}
                    </div>
                  </div>
                  <div className="rounded-lg bg-[#FAF9F7] px-3 py-2">
                    <div className="text-[11px] text-stone-500">Pending HR</div>
                    <div className="text-sm font-semibold text-stone-900">
                      {jobStats.pending_approval}
                    </div>
                  </div>
                  <div className="rounded-lg bg-emerald-50/70 px-3 py-2">
                    <div className="text-[11px] text-emerald-700">Shortlisted</div>
                    <div className="text-sm font-semibold text-emerald-900">
                      {jobStats.shortlisted}
                    </div>
                  </div>
                  <div className="rounded-lg bg-amber-50/70 px-3 py-2">
                    <div className="text-[11px] text-amber-800">Review</div>
                    <div className="text-sm font-semibold text-amber-900">
                      {jobStats.review_required}
                    </div>
                  </div>
                  <div className="rounded-lg bg-rose-50/70 px-3 py-2">
                    <div className="text-[11px] text-rose-700">Rejected</div>
                    <div className="text-sm font-semibold text-rose-900">
                      {jobStats.rejected}
                    </div>
                  </div>
                  <div className="rounded-lg bg-stone-100/80 px-3 py-2">
                    <div className="text-[11px] text-stone-600">Deleted</div>
                    <div className="text-sm font-semibold text-stone-800">
                      {jobStats.deleted ?? 0}
                    </div>
                  </div>
                  <div className="rounded-lg bg-[#FAF9F7] px-3 py-2">
                    <div className="text-[11px] text-stone-500">AI-HR Agreement</div>
                    <div className="text-sm font-semibold text-stone-900">
                      {jobStats.ai_human_agreement_rate !== null
                        ? `${jobStats.ai_human_agreement_rate}%`
                        : '—'}
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* Step 4 & 5: Candidates Queue + Rubric Detail + Approval Gate */}
            <div className="grid gap-5 lg:grid-cols-12">
              {/* Candidate Queue */}
              <div className="space-y-3 lg:col-span-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap gap-1">
                    {(
                      [
                        ['all', 'All'],
                        ['pending_approval', 'Pending HR'],
                        ['shortlisted', 'Shortlisted'],
                        ['review_required', 'Review'],
                        ['rejected', 'Rejected'],
                        ['deleted', 'Deleted'],
                      ] as const
                    ).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setStatusFilter(key)}
                        className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${statusFilter === key
                            ? 'bg-stone-900 text-white'
                            : 'bg-stone-100 text-stone-600 hover:bg-stone-200'
                          }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>

                  {compareIds.length >= 2 && (
                    <button
                      type="button"
                      onClick={() => {
                        setChatOpen(true)
                        void sendCandidatePrompt(
                          'Compare the selected candidates side-by-side on required skills, hands-on projects, risks, and recommend interview priority.',
                        )
                      }}
                      className="inline-flex items-center gap-1 rounded-lg bg-stone-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-stone-800"
                    >
                      <Sparkles className="h-3 w-3" />
                      Compare ({compareIds.length})
                    </button>
                  )}
                </div>

                {filteredCandidates.length === 0 ? (
                  <div className="rounded-2xl border border-dashed border-stone-200 bg-[#FAF9F7] px-5 py-10 text-center text-xs text-stone-500">
                    No candidates yet. Click <strong>Scan Gmail Resumes</strong> or{' '}
                    <strong>Upload Resumes</strong> (PDF, DOCX, or scanned PDF/image) to run OCR & Rubric Evals.
                  </div>
                ) : (
                  <div className="space-y-2">
                    {filteredCandidates.map((cand) => {
                      const isActive = selectedCandidate?.id === cand.id
                      const ev = cand.evaluation
                      return (
                        <div
                          key={cand.id}
                          onClick={() => {
                            setSelectedCandidateId(cand.id)
                            setHrNotes(ev?.hr_notes ?? '')
                          }}
                          className={`cursor-pointer rounded-xl border p-3.5 transition ${isActive
                              ? 'border-stone-900 bg-[#FAF9F7] shadow-2xs'
                              : 'border-stone-200 bg-white hover:border-stone-300'
                            }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="flex min-w-0 items-start gap-2.5">
                              <input
                                type="checkbox"
                                checked={compareIds.includes(cand.id)}
                                onClick={(e) => e.stopPropagation()}
                                onChange={() => toggleCompareCandidate(cand.id)}
                                title="Select to compare candidates"
                                className="mt-1 h-3.5 w-3.5 rounded border-stone-300"
                              />
                              <div className="min-w-0">
                                <div className="flex items-center gap-1.5">
                                  <span className="truncate text-sm font-semibold text-stone-900">
                                    {cand.name}
                                  </span>
                                  {cand.ocr_used && (
                                    <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-indigo-700">
                                      OCR
                                    </span>
                                  )}
                                </div>
                                <div className="truncate text-[11px] text-stone-500">
                                  {cand.email ||
                                    (cand.experience_years != null
                                      ? `${cand.experience_years} yrs experience`
                                      : 'Extracted candidate profile')}
                                </div>
                              </div>
                            </div>

                            <div className="shrink-0 text-right">
                              <div className="text-sm font-bold text-stone-900">
                                {ev ? `${ev.overall_score}/100` : '—'}
                              </div>
                              <div className="text-[10px] text-stone-400">
                                {cand.source_type === 'gmail'
                                  ? 'Gmail'
                                  : cand.source_type === 'outlook'
                                    ? 'Outlook'
                                    : 'Upload'}
                              </div>
                            </div>
                          </div>

                          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {decisionBadge(ev?.hr_status ?? 'pending_approval')}
                              {cand.stage && cand.stage.call_status !== 'not_yet_called' && (
                                <span className="rounded-full bg-sky-50 px-2 py-0.5 text-[10px] font-medium text-sky-800 ring-1 ring-sky-200">
                                  {CALL_STATUS_LABELS[cand.stage.call_status]}
                                </span>
                              )}
                              {(() => {
                                const ist = cand.stage?.interview_status ?? 'not_scheduled'
                                if (ist === 'completed') {
                                  return (
                                    <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-medium text-emerald-700 ring-1 ring-emerald-200">
                                      Interview: Done
                                    </span>
                                  )
                                }
                                if (
                                  ist === 'invitation_sent' ||
                                  ist === 'confirmed' ||
                                  ist === 'rescheduled'
                                ) {
                                  return (
                                    <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-medium text-indigo-800 ring-1 ring-indigo-200">
                                      Interview: Scheduled
                                    </span>
                                  )
                                }
                                if (ist === 'cancelled') {
                                  return (
                                    <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-medium text-rose-700 ring-1 ring-rose-200">
                                      Interview: Cancelled
                                    </span>
                                  )
                                }
                                return (
                                  <span className="rounded-full bg-stone-100 px-2 py-0.5 text-[10px] font-medium text-stone-600 ring-1 ring-stone-200">
                                    Interview: Not Yet
                                  </span>
                                )
                              })()}
                            </div>
                            <div className="flex items-center gap-2">
                              {ev && (
                                <span className="text-[11px] text-stone-500">
                                  AI suggests:{' '}
                                  <strong className="text-stone-700">
                                    {ev.ai_recommendation.replace('_', ' ')}
                                  </strong>
                                </span>
                              )}
                              <button
                                type="button"
                                disabled={deciding}
                                onClick={(e) => {
                                  e.stopPropagation()
                                  void handleDeleteCandidate(
                                    cand.id,
                                    ev?.hr_status === 'deleted',
                                  )
                                }}
                                title={
                                  ev?.hr_status === 'deleted'
                                    ? 'Delete permanently'
                                    : 'Move to Deleted'
                                }
                                className="rounded p-1 text-stone-400 transition hover:bg-rose-50 hover:text-rose-600 disabled:opacity-40"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>

              {/* Candidate Detail: Rubric Breakdown + HR Approval + Candidate AI Chat */}
              <div className="space-y-4 lg:col-span-7">
                {!selectedCandidate ? (
                  <div className="rounded-2xl border border-stone-200 bg-[#FAF9F7] px-6 py-14 text-center text-xs text-stone-400">
                    Select a candidate to inspect extracted skills, weighted rubric scores, resume evidence, and approve or discuss.
                  </div>
                ) : (
                  <>
                    <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-2xs">
                      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-stone-100 pb-4">
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <h3 className="text-base font-semibold text-stone-900">
                              {selectedCandidate.name}
                            </h3>
                            {decisionBadge(
                              selectedCandidate.evaluation?.hr_status ??
                              'pending_approval',
                            )}
                            {selectedCandidate.evaluation?.groundedness_passed && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2 py-0.5 text-[11px] text-stone-600">
                                <ShieldCheck className="h-3 w-3 text-emerald-600" />
                                Grounded
                              </span>
                            )}
                          </div>
                          <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-stone-500">
                            {selectedCandidate.email && (
                              <span>{selectedCandidate.email}</span>
                            )}
                            {selectedCandidate.phone && (
                              <span>{selectedCandidate.phone}</span>
                            )}
                          </div>
                        </div>

                        <div className="flex items-center gap-3">
                          <div className="text-right">
                            <div className="text-2xl font-bold text-stone-900">
                              {selectedCandidate.evaluation?.overall_score ?? 0}
                              <span className="text-sm font-normal text-stone-400">
                                /100
                              </span>
                            </div>
                            <div className="text-[11px] text-stone-500">
                              AI:{' '}
                              {(
                                selectedCandidate.evaluation?.ai_recommendation ??
                                'review_required'
                              ).replace('_', ' ')}
                            </div>
                          </div>

                          <button
                            type="button"
                            onClick={() => void handleExport('candidate_pdf')}
                            disabled={Boolean(exportingType)}
                            title="Download 1-page Candidate Scorecard PDF"
                            className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-2.5 py-2 text-xs font-medium text-stone-700 transition hover:bg-stone-100 disabled:opacity-50"
                          >
                            {exportingType === 'candidate_pdf' ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Download className="h-3.5 w-3.5" />
                            )}
                            Scorecard PDF
                          </button>

                          <button
                            type="button"
                            onClick={() => setChatOpen((prev) => !prev)}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-3 py-2 text-xs font-medium text-white transition hover:bg-stone-800"
                          >
                            <MessageSquare className="h-3.5 w-3.5" />
                            Discuss Candidate
                          </button>
                        </div>
                      </div>

                      {selectedCandidate.evaluation?.summary && (
                        <p className="mt-3 text-xs leading-relaxed text-stone-700">
                          {selectedCandidate.evaluation.summary}
                        </p>
                      )}

                      {/* Required Skills Coverage */}
                      {selectedCandidate.evaluation && (
                        <div className="mt-3 flex flex-wrap gap-1.5">
                          {selectedCandidate.evaluation.matched_required_skills.map(
                            (skill) => (
                              <span
                                key={`hit-${skill}`}
                                className="rounded-md bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800 ring-1 ring-emerald-200"
                              >
                                ✓ {skill}
                              </span>
                            ),
                          )}
                          {selectedCandidate.evaluation.missing_required_skills.map(
                            (skill) => (
                              <span
                                key={`miss-${skill}`}
                                className="rounded-md bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 ring-1 ring-rose-200"
                              >
                                ✗ Missing: {skill}
                              </span>
                            ),
                          )}
                        </div>
                      )}

                      {/* Step 4: Weighted Rubric Breakdown Table */}
                      {selectedCandidate.evaluation && (
                        <div className="mt-4 overflow-hidden rounded-xl border border-stone-200">
                          <table className="w-full text-left text-xs">
                            <thead className="bg-[#FAF9F7] text-[11px] font-medium text-stone-600">
                              <tr>
                                <th className="px-3 py-2">Evaluation Criteria</th>
                                <th className="px-3 py-2">Score</th>
                                <th className="px-3 py-2">Supporting Evidence</th>
                                <th className="px-3 py-2">Missing / Gap</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-stone-100">
                              {selectedCandidate.evaluation.criteria_breakdown.map(
                                (row) => (
                                  <tr key={row.criterion}>
                                    <td className="px-3 py-2 font-medium text-stone-900">
                                      {row.criterion}
                                    </td>
                                    <td className="px-3 py-2 font-mono font-semibold text-stone-900 whitespace-nowrap">
                                      {row.score}/{row.max_score}
                                    </td>
                                    <td className="px-3 py-2 text-stone-600">
                                      {row.evidence}
                                    </td>
                                    <td className="px-3 py-2 text-stone-500">
                                      {row.missing}
                                    </td>
                                  </tr>
                                ),
                              )}
                            </tbody>
                          </table>
                        </div>
                      )}

                      {/* Extracted Profile Highlights */}
                      <div className="mt-4 grid gap-3 rounded-xl bg-[#FAF9F7] p-3.5 text-xs md:grid-cols-2">
                        <div>
                          <div className="font-medium text-stone-800">
                            Experience ({selectedCandidate.experience_years ?? 'N/A'} yrs)
                          </div>
                          <p className="mt-1 text-stone-600">
                            {selectedCandidate.experience_summary || 'Not specified'}
                          </p>
                        </div>
                        <div>
                          <div className="font-medium text-stone-800">
                            Education & Projects
                          </div>
                          <ul className="mt-1 space-y-1 text-stone-600">
                            {selectedCandidate.education.slice(0, 2).map((edu) => (
                              <li key={edu}>• {edu}</li>
                            ))}
                            {selectedCandidate.projects.slice(0, 2).map((proj) => (
                              <li key={proj}>• {proj}</li>
                            ))}
                          </ul>
                        </div>
                      </div>

                      {/* Step 5: Mandatory HR Approval Gate */}
                      <div className="mt-4 rounded-xl border border-stone-200 bg-[#FAF9F7] p-3.5">
                        <div className="mb-2 flex items-center justify-between text-xs">
                          <span className="inline-flex items-center gap-1.5 font-semibold text-stone-900">
                            <UserCheck className="h-3.5 w-3.5 text-stone-700" />
                            Step 5 · HR Approval Gate
                          </span>
                          <span className="text-[11px] text-stone-500">
                            AI recommends only — HR sets final decision
                          </span>
                        </div>

                        <div className="flex flex-wrap items-center gap-2">
                          <input
                            value={hrNotes}
                            onChange={(e) => setHrNotes(e.target.value)}
                            placeholder="Optional HR review notes..."
                            className="min-w-[200px] flex-1 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                          />
                          <button
                            type="button"
                            disabled={deciding}
                            onClick={() => void handleHrDecision('shortlisted')}
                            className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-emerald-700 disabled:opacity-50"
                          >
                            Approve Shortlist
                          </button>
                          <button
                            type="button"
                            disabled={deciding}
                            onClick={() =>
                              void handleHrDecision('review_required')
                            }
                            className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900 transition hover:bg-amber-100 disabled:opacity-50"
                          >
                            Request Review
                          </button>
                          <button
                            type="button"
                            disabled={deciding}
                            onClick={() => void handleHrDecision('rejected')}
                            className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
                          >
                            Reject
                          </button>
                          {selectedCandidate.evaluation?.hr_status === 'deleted' ? (
                            <>
                              <button
                                type="button"
                                disabled={deciding}
                                onClick={() =>
                                  void handleRestoreCandidate(selectedCandidate.id)
                                }
                                className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-800 transition hover:bg-stone-100 disabled:opacity-50"
                              >
                                <RotateCcw className="h-3 w-3" />
                                Restore
                              </button>
                              <button
                                type="button"
                                disabled={deciding}
                                onClick={() =>
                                  void handleDeleteCandidate(
                                    selectedCandidate.id,
                                    true,
                                  )
                                }
                                className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-rose-700 disabled:opacity-50"
                              >
                                <Trash2 className="h-3 w-3" />
                                Delete Forever
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              disabled={deciding}
                              onClick={() =>
                                void handleDeleteCandidate(
                                  selectedCandidate.id,
                                  false,
                                )
                              }
                              className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-600 transition hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
                            >
                              <Trash2 className="h-3 w-3" />
                              Delete
                            </button>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Step 5b & 5c: Calling Status, Google Meet Scheduling & Activity History */}
                    <CandidateStagePanel
                      key={`${selectedCandidate.id}:${selectedCandidate.stage?.updated_at ?? ''}:${selectedCandidate.evaluation?.hr_status ?? ''}`}
                      candidate={selectedCandidate}
                      jobTitle={activeJob?.title}
                      focusBook={routeFocus === 'book'}
                      onOpenBookingRoute={
                        onNavigateBookingRoute
                          ? () =>
                            onNavigateBookingRoute(
                              selectedCandidate.job_id,
                              selectedCandidate.id,
                            )
                          : undefined
                      }
                      onCandidateUpdated={(updated) => {
                        setCandidates((prev) =>
                          prev.map((c) => (c.id === updated.id ? updated : c)),
                        )
                      }}
                      onFeedback={(msg) => setBanner(msg)}
                    />

                    {/* Step 6: Candidate AI Conversation */}
                    {chatOpen && (
                      <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-2xs">
                        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-2.5">
                          <div className="flex items-center gap-2 text-xs font-semibold text-stone-900">
                            <Bot className="h-4 w-4 text-stone-700" />
                            Step 6 · Candidate AI Conversation (
                            {compareIds.length >= 2
                              ? `Comparing ${compareIds.length} candidates`
                              : selectedCandidate.name}
                            )
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {[
                              'Generate 5 targeted interview questions focusing on their projects and skill gaps.',
                              'Summarize strengths, missing skills, and interview assessment rubric.',
                              'Suggest a practical 45-minute technical coding/system exercise.',
                            ].map((q, idx) => (
                              <button
                                key={idx}
                                type="button"
                                onClick={() => void sendCandidatePrompt(q)}
                                disabled={chatSending}
                                className="rounded-lg border border-stone-200 bg-[#FAF9F7] px-2.5 py-1 text-[11px] text-stone-700 hover:bg-stone-100 disabled:opacity-50"
                              >
                                {idx === 0
                                  ? 'Interview Questions'
                                  : idx === 1
                                    ? 'Gaps & Assessment'
                                    : 'Practical Exercise'}
                              </button>
                            ))}
                          </div>
                        </div>

                        {chatMessages.length > 0 && (
                          <div className="mb-3 max-h-72 space-y-2.5 overflow-y-auto pr-1">
                            {chatMessages.map((msg) => (
                              <div
                                key={msg.id}
                                className={`rounded-xl px-3.5 py-2.5 text-xs whitespace-pre-wrap ${msg.role === 'user'
                                    ? 'ml-10 bg-stone-900 text-white'
                                    : 'mr-6 border border-stone-200 bg-[#FAF9F7] text-stone-800'
                                  }`}
                              >
                                {msg.content}
                              </div>
                            ))}
                          </div>
                        )}

                        <form
                          onSubmit={(e) => {
                            e.preventDefault()
                            void sendCandidatePrompt(chatInput)
                          }}
                          className="flex gap-2"
                        >
                          <input
                            value={chatInput}
                            onChange={(e) => setChatInput(e.target.value)}
                            placeholder={`Ask about ${selectedCandidate.name}'s resume, gaps, or interview plan...`}
                            disabled={chatSending}
                            className="flex-1 rounded-lg border border-stone-200 px-3 py-2 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
                          />
                          <button
                            type="submit"
                            disabled={chatSending || !chatInput.trim()}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-3.5 py-2 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-50"
                          >
                            {chatSending ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Send className="h-3.5 w-3.5" />
                            )}
                            Ask
                          </button>
                        </form>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          </>
        ) : (
          <div className="rounded-2xl border border-stone-200 bg-[#FAF9F7] px-6 py-12 text-center text-xs text-stone-500">
            Job not found.{' '}
            <button
              type="button"
              onClick={() => onNavigateJob(null)}
              className="font-medium text-stone-900 underline hover:text-stone-700"
            >
              Return to My Jobs
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
