import axios from 'axios'

const DEFAULT_API_BASE_URL =
  typeof window !== 'undefined' && window.location.hostname
    ? `http://${window.location.hostname}:8000`
    : 'http://127.0.0.1:8000'

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? DEFAULT_API_BASE_URL

const SESSION_TOKEN_STORAGE_KEY = 'ea_session_token'

function getStoredSessionToken(): string | null {
  if (typeof window === 'undefined') return null
  try {
    return window.sessionStorage.getItem(SESSION_TOKEN_STORAGE_KEY)
  } catch {
    return null
  }
}

function setStoredSessionToken(token?: string | null): void {
  if (typeof window === 'undefined') return
  try {
    if (token) {
      window.sessionStorage.setItem(SESSION_TOKEN_STORAGE_KEY, token)
    } else {
      window.sessionStorage.removeItem(SESSION_TOKEN_STORAGE_KEY)
    }
  } catch {
    // Ignore storage errors in restricted browser contexts.
  }
}

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000,
  withCredentials: true,
})

apiClient.interceptors.request.use((config) => {
  const token = getStoredSessionToken()
  if (token) {
    config.headers.set('Authorization', `Bearer ${token}`)
  }
  return config
})

export type OAuthProviderId =
  | 'gmail'
  | 'google_calendar'
  | 'outlook'
  | 'slack'
  | 'github'
  | 'notion'
  | 'google_drive'
  | 'linkedin'


export interface OAuthProviderStatus {
  label: string
  configured: boolean
  connected: boolean
  account_label: string | null
  last_synced_at: string | null
  synced_items_count: number
  last_error?: string | null
}

export interface WorkspaceUser {
  id: string
  organization_id: string
  workspace_name?: string | null
  email: string | null
  display_name: string | null
  role?: string
  has_password?: boolean
}

export interface AuthStatusResponse {
  authenticated?: boolean
  session_token?: string
  user: WorkspaceUser | null
  providers: Record<OAuthProviderId, OAuthProviderStatus>
}

export type AiProviderId = 'ollama' | 'gemini'

export interface HealthStatus {
  status: string
  app: string
  version: string
  ai_provider?: AiProviderId
  chat_model?: string
  gemini_model: string
  embedding_model: string
  embedding_dim?: number
  hybrid_search_enabled: boolean
  api_key_configured: boolean
  gemini_configured?: boolean
  ollama?: {
    reachable: boolean
    base_url: string
    models: string[]
    chat_model_ready: boolean
    embed_model_ready: boolean
    error?: string
  } | null
  infrastructure?: {
    postgres: boolean
    redis: boolean
    database_target?: 'supabase' | 'local'
    postgres_error?: string | null
  }
  indexed_chunks: number
  indexed_files: string[]
  source_counts: Record<string, number>
}

export interface SourceCitation {
  file_name: string
  source_type: string
  source_url?: string | null
  score: number | null
  page_label: string | null
  excerpt: string
}

export interface QueryResult {
  question: string
  answer: string
  retrieval_mode: string
  sources: SourceCitation[]
}

export interface IngestionResult {
  status: string
  documents_loaded: number
  total_chunks_in_store: number
  files: string[]
  skipped_files: string[]
  message: string
}

export interface IndexStats {
  collection_name: string
  total_chunks: number
  indexed_files: string[]
  source_counts: Record<string, number>
}

export interface DocumentsResponse {
  documents_dir: string
  files_on_disk: string[]
  index_stats: IndexStats
}

export interface UploadResponse {
  status: string
  saved_files: string[]
  ingestion?: IngestionResult
}

export type MentionType = 'document' | 'platform' | 'project' | 'user'

export interface MentionReference {
  id: string
  type: MentionType
  label: string
  source_platform?: string | null
}

export interface MentionEntity extends MentionReference {
  subtitle: string
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  timestamp: string
  mentions?: MentionReference[]
  sources?: SourceCitation[]
  isError?: boolean
  isStreaming?: boolean
}

export function extractStatusCode(error: unknown): number {
  if (axios.isAxiosError(error)) {
    if (error.response?.status) return error.response.status
    if (error.code === 'ERR_NETWORK') return 503
  }
  return 500
}

export function extractApiError(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (error.response?.status) return String(error.response.status)
    if (error.code === 'ERR_NETWORK') return '503'
    return '500'
  }
  if (error instanceof Error) return error.message
  return '500'
}

export async function registerWorkspace(payload: {
  email: string
  password: string
  display_name?: string
  workspace_name?: string
}): Promise<AuthStatusResponse> {
  const { data } = await apiClient.post<AuthStatusResponse>('/auth/register', payload)
  if (data.session_token) setStoredSessionToken(data.session_token)
  return data
}

export async function loginWorkspace(payload: {
  email: string
  password: string
}): Promise<AuthStatusResponse> {
  const { data } = await apiClient.post<AuthStatusResponse>('/auth/login', payload)
  if (data.session_token) setStoredSessionToken(data.session_token)
  return data
}

export async function claimWorkspace(payload: {
  email: string
  password: string
  display_name?: string
  workspace_name?: string
}): Promise<AuthStatusResponse> {
  const { data } = await apiClient.post<AuthStatusResponse>('/auth/claim', payload)
  return data
}

export async function logoutWorkspace(): Promise<void> {
  try {
    await apiClient.post('/auth/logout')
  } finally {
    setStoredSessionToken(null)
  }
}

export async function getHealth(): Promise<HealthStatus> {
  const { data } = await apiClient.get<HealthStatus>('/health')
  return data
}

export async function setAiProvider(
  provider: AiProviderId,
): Promise<{
  ai_provider: AiProviderId
  chat_model: string
  embedding_model: string
  gemini_configured: boolean
}> {
  const { data } = await apiClient.post<{
    ai_provider: AiProviderId
    chat_model: string
    embedding_model: string
    gemini_configured: boolean
  }>('/ai/provider', { provider })
  return data
}

export async function getAuthStatus(): Promise<AuthStatusResponse> {
  const { data } = await apiClient.get<AuthStatusResponse>('/auth/me')
  return data
}

export function getOAuthStartUrl(provider: OAuthProviderId): string {
  const token = getStoredSessionToken()
  const base = `${API_BASE_URL}/auth/oauth/${provider}/start`
  return token ? `${base}?session_token=${encodeURIComponent(token)}` : base
}

export async function disconnectProvider(
  provider: OAuthProviderId,
): Promise<AuthStatusResponse> {
  const { data } = await apiClient.delete<AuthStatusResponse>(
    `/auth/oauth/${provider}`,
  )
  return data
}

export async function syncConnector(
  provider: OAuthProviderId,
  limit?: number,
): Promise<IngestionResult> {
  const { data } = await apiClient.post<IngestionResult>(
    `/connectors/${provider}/sync`,
    limit !== undefined ? { limit } : {},
  )
  return data
}

export async function getDocuments(): Promise<DocumentsResponse> {
  const { data } = await apiClient.get<DocumentsResponse>('/documents')
  return data
}

export async function uploadDocuments(
  files: File[],
  autoIngest = true,
): Promise<UploadResponse> {
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file)
  }
  const { data } = await apiClient.post<UploadResponse>(
    '/documents/upload',
    formData,
    {
      params: { auto_ingest: autoIngest },
    },
  )
  return data
}

export async function triggerIngestion(reset = false): Promise<IngestionResult> {
  const { data } = await apiClient.post<IngestionResult>('/ingest', { reset })
  return data
}

export async function searchMentions(
  query: string,
  limit = 12,
): Promise<MentionEntity[]> {
  const { data } = await apiClient.get<MentionEntity[]>('/mentions/search', {
    params: { q: query, limit },
  })
  return data
}

export async function queryAssistant(
  question: string,
  topK?: number,
  fileName?: string,
  sourceType?: string,
  hybrid = true,
  mentions: MentionReference[] = [],
): Promise<QueryResult> {
  const payload: {
    question: string
    top_k?: number
    file_name?: string
    source_type?: string
    mentions?: MentionReference[]
    hybrid: boolean
  } = { question, hybrid }
  if (topK !== undefined) payload.top_k = topK
  if (fileName) payload.file_name = fileName
  if (sourceType) payload.source_type = sourceType
  if (mentions.length > 0) payload.mentions = mentions

  const { data } = await apiClient.post<QueryResult>('/query', payload)
  return data
}

export interface StreamQueryParams {
  question: string
  topK?: number
  fileName?: string
  sourceType?: string
  mentions?: MentionReference[]
  hybrid?: boolean
  signal?: AbortSignal
  onToken: (delta: string) => void
  onDone?: (payload: {
    answer: string
    retrieval_mode: string
    sources: SourceCitation[]
  }) => void
}

export async function streamQueryAssistant({
  question,
  topK,
  fileName,
  sourceType,
  mentions = [],
  hybrid = true,
  signal,
  onToken,
  onDone,
}: StreamQueryParams): Promise<void> {
  const payload: {
    question: string
    top_k?: number
    file_name?: string
    source_type?: string
    mentions?: MentionReference[]
    hybrid: boolean
  } = { question, hybrid }
  if (topK !== undefined) payload.top_k = topK
  if (fileName) payload.file_name = fileName
  if (sourceType) payload.source_type = sourceType
  if (mentions.length > 0) payload.mentions = mentions

  const token = getStoredSessionToken()
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`

  const resp = await fetch(`${API_BASE_URL}/query/stream`, {
    method: 'POST',
    headers,
    credentials: 'include',
    body: JSON.stringify(payload),
    signal,
  })

  if (!resp.ok) {
    let detail = String(resp.status)
    try {
      const errData = (await resp.json()) as { detail?: string }
      if (errData?.detail) detail = errData.detail
    } catch {
      // Keep status code fallback when error body isn't JSON
    }
    throw new Error(detail)
  }

  if (!resp.body) {
    throw new Error('Streaming response body is unavailable.')
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  while (true) {
    const { value, done } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const frames = buffer.split('\n\n')
    buffer = frames.pop() ?? ''

    for (const frame of frames) {
      if (!frame.trim()) continue
      let eventName = 'message'
      const dataLines: string[] = []

      for (const line of frame.split(/\r?\n/)) {
        if (line.startsWith('event:')) {
          eventName = line.slice(6).trim()
        } else if (line.startsWith('data:')) {
          dataLines.push(line.slice(5).trim())
        }
      }

      if (dataLines.length === 0) continue
      const parsed = JSON.parse(dataLines.join('\n')) as {
        delta?: string
        answer?: string
        retrieval_mode?: string
        sources?: SourceCitation[]
        detail?: string
      }

      if (eventName === 'token' && parsed.delta) {
        onToken(parsed.delta)
      } else if (eventName === 'done') {
        onDone?.({
          answer: parsed.answer ?? '',
          retrieval_mode: parsed.retrieval_mode ?? 'hybrid',
          sources: parsed.sources ?? [],
        })
      } else if (eventName === 'error') {
        throw new Error(parsed.detail ?? 'Streaming generation failed.')
      }
    }
  }
}

export type HRDecision = 'shortlisted' | 'review_required' | 'rejected'

export interface RubricWeights {
  technical_skills: number
  experience: number
  projects: number
  education: number
}

export interface TalentJobStats {
  total_candidates: number
  evaluated: number
  pending_approval: number
  shortlisted: number
  review_required: number
  rejected: number
  deleted?: number
  average_score: number
  reviewed_count: number
  ai_human_agreement_rate: number | null
}

export interface RecruitmentJob {
  id: string
  title: string
  description: string
  required_skills: string[]
  optional_skills: string[]
  experience_range: string
  min_experience_years: number
  education_requirement: string
  email_filter_query: string
  weights: RubricWeights
  shortlist_threshold: number
  review_threshold: number
  linkedin_post_urn?: string | null
  linkedin_post_url?: string | null
  linkedin_post_text?: string | null
  linkedin_posted_at?: string | null
  linkedin_posted?: boolean
  linkedin_error?: string | null
  is_active: boolean
  created_at: string | null
  updated_at: string | null
  stats?: TalentJobStats
}

export interface RecruitmentJobPayload {
  title: string
  description: string
  required_skills: string[]
  optional_skills: string[]
  experience_range: string
  min_experience_years: number
  education_requirement: string
  email_filter_query: string
  weights: RubricWeights
  shortlist_threshold: number
  review_threshold: number
  post_to_linkedin?: boolean
  linkedin_post_text?: string
}

export interface CriteriaBreakdownRow {
  criterion: string
  score: number
  max_score: number
  evidence: string
  missing: string
}

export interface CandidateEvaluation {
  id: string
  overall_score: number
  ai_recommendation: HRDecision
  criteria_breakdown: CriteriaBreakdownRow[]
  matched_required_skills: string[]
  missing_required_skills: string[]
  matched_optional_skills: string[]
  summary: string
  groundedness_passed: boolean
  hr_status: 'pending_approval' | HRDecision | 'deleted'
  hr_notes: string | null
  reviewed_by: string | null
  reviewed_at: string | null
  evaluated_at: string | null
}

export type CallStatus =
  | 'not_yet_called'
  | 'called'
  | 'no_answer'
  | 'call_back_required'
  | 'not_interested'

export type InterviewStatus =
  | 'not_scheduled'
  | 'invitation_sent'
  | 'confirmed'
  | 'rescheduled'
  | 'completed'
  | 'cancelled'

export const CALL_STATUS_LABELS: Record<CallStatus, string> = {
  not_yet_called: 'Not Yet Called',
  called: 'Called',
  no_answer: 'No Answer',
  call_back_required: 'Call Back Required',
  not_interested: 'Not Interested',
}

export const INTERVIEW_STATUS_LABELS: Record<InterviewStatus, string> = {
  not_scheduled: 'Not Scheduled',
  invitation_sent: 'Invitation Sent',
  confirmed: 'Confirmed',
  rescheduled: 'Rescheduled',
  completed: 'Completed',
  cancelled: 'Cancelled',
}

export interface CandidateStage {
  call_status: CallStatus
  called_at: string | null
  call_notes: string | null
  caller_name: string | null
  caller_user_id: string | null
  interview_status: InterviewStatus
  scheduled_start: string | null
  scheduled_end: string | null
  interviewer_emails: string[]
  meet_url: string | null
  calendar_event_id: string | null
  calendar_event_url: string | null
  gmail_message_id: string | null
  updated_at: string | null
}

export interface CandidateActivity {
  id: string
  job_id: string
  candidate_id: string
  actor_user_id: string | null
  actor_name: string | null
  activity_type: string
  summary: string
  metadata: Record<string, unknown>
  created_at: string | null
}

export interface AvailabilityCheckResponse {
  available: boolean
  start_time: string
  end_time: string
  checked_calendars: string[]
  busy_slots: Array<{ calendar: string; start: string; end: string }>
}

export interface CalendarEventSummary {
  id: string
  summary: string
  status: string
  start: string | null
  end: string | null
  html_link: string
  meet_url: string | null
  attendees: string[]
}

export interface CalendarEventsResponse {
  events: CalendarEventSummary[]
  calendar_home_url: string
  account_email: string | null
  time_min: string
  time_max: string
}

export interface CandidateBookingLinkResponse {
  candidate_id: string
  job_id: string
  hr_status: string
  call_status: CallStatus
  interview_status: InterviewStatus
  booking_url: string
  calendar_home_url: string
  event_url: string | null
  meet_url: string | null
}

export interface CandidateProfile {
  id: string
  job_id: string
  source_type: string
  source_sender: string | null
  source_subject?: string | null
  resume_filename?: string | null
  ocr_used: boolean
  pipeline_stage: string
  name: string
  email: string | null
  phone: string | null
  skills: string[]
  experience_years: number | null
  experience_summary: string
  education: string[]
  projects: string[]
  certifications: string[]
  resume_excerpt: string
  created_at: string | null
  evaluation: CandidateEvaluation | null
  stage?: CandidateStage
  activities?: CandidateActivity[]
}

export interface JobCandidatesResponse {
  job: RecruitmentJob
  stats: TalentJobStats
  candidates: CandidateProfile[]
}

export interface TalentSyncResponse {
  status: string
  messages_scanned?: number
  imported: number
  duplicates_skipped: number
  errors: string[]
  candidates: CandidateProfile[]
}

export async function listTalentJobs(): Promise<RecruitmentJob[]> {
  const { data } = await apiClient.get<RecruitmentJob[]>('/talent/jobs')
  return data
}

export async function createTalentJob(
  payload: RecruitmentJobPayload,
): Promise<RecruitmentJob> {
  const { data } = await apiClient.post<RecruitmentJob>('/talent/jobs', payload)
  return data
}

export async function updateTalentJob(
  jobId: string,
  payload: RecruitmentJobPayload,
): Promise<RecruitmentJob> {
  const { data } = await apiClient.put<RecruitmentJob>(
    `/talent/jobs/${jobId}`,
    payload,
  )
  return data
}

export async function draftJobLinkedInPost(
  payload: RecruitmentJobPayload,
): Promise<{ text: string; source: string }> {
  const { data } = await apiClient.post<{ text: string; source: string }>(
    '/talent/jobs/linkedin-draft',
    payload,
  )
  return data
}

export async function publishJobToLinkedIn(
  jobId: string,
  text?: string,
): Promise<RecruitmentJob> {
  const { data } = await apiClient.post<RecruitmentJob>(
    `/talent/jobs/${jobId}/publish-linkedin`,
    { text: text ?? null },
  )
  return data
}

export async function archiveTalentJob(
  jobId: string,
  archived = true,
): Promise<RecruitmentJob> {
  const { data } = await apiClient.post<RecruitmentJob>(
    `/talent/jobs/${jobId}/archive`,
    null,
    { params: { archived } },
  )
  return data
}

export async function deleteTalentJob(
  jobId: string,
): Promise<{ status: string; id: string }> {
  const { data } = await apiClient.delete<{ status: string; id: string }>(
    `/talent/jobs/${jobId}`,
  )
  return data
}

export async function getJobCandidates(
  jobId: string,
): Promise<JobCandidatesResponse> {
  const { data } = await apiClient.get<JobCandidatesResponse>(
    `/talent/jobs/${jobId}/candidates`,
  )
  return data
}

export type MailScanWindow = '1d' | '7d' | '30d' | 'custom'

export interface MailScanOptions {
  limit?: number
  window?: MailScanWindow
  startDate?: string
  endDate?: string
  tzOffsetMinutes?: number
}

async function syncTalentMailbox(
  provider: 'gmail' | 'outlook',
  jobId: string,
  options: MailScanOptions = {},
): Promise<TalentSyncResponse> {
  const win = options.window ?? '7d'
  const params: Record<string, string | number> = {
    limit: options.limit ?? (win === '30d' || win === 'custom' ? 50 : 25),
    window: win,
    tz_offset_minutes:
      options.tzOffsetMinutes ?? new Date().getTimezoneOffset(),
  }
  if (options.startDate) params.start_date = options.startDate
  if (options.endDate) params.end_date = options.endDate

  const endpoint =
    provider === 'outlook'
      ? `/talent/jobs/${jobId}/sync-outlook`
      : `/talent/jobs/${jobId}/sync-gmail`
  const { data } = await apiClient.post<TalentSyncResponse>(
    endpoint,
    null,
    { params },
  )
  return data
}

export async function syncTalentGmail(
  jobId: string,
  options: MailScanOptions = {},
): Promise<TalentSyncResponse> {
  return syncTalentMailbox('gmail', jobId, options)
}

export async function syncTalentOutlook(
  jobId: string,
  options: MailScanOptions = {},
): Promise<TalentSyncResponse> {
  return syncTalentMailbox('outlook', jobId, options)
}

export async function uploadTalentResumes(
  jobId: string,
  files: File[],
): Promise<TalentSyncResponse> {
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file)
  }
  const { data } = await apiClient.post<TalentSyncResponse>(
    `/talent/jobs/${jobId}/upload`,
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' },
    },
  )
  return data
}

export async function reevaluateTalentJob(
  jobId: string,
): Promise<{ status: string; reevaluated: number }> {
  const { data } = await apiClient.post<{ status: string; reevaluated: number }>(
    `/talent/jobs/${jobId}/reevaluate`,
  )
  return data
}

export async function submitCandidateDecision(
  candidateId: string,
  decision: HRDecision,
  notes?: string,
): Promise<CandidateProfile> {
  const { data } = await apiClient.post<CandidateProfile>(
    `/talent/candidates/${candidateId}/decision`,
    { decision, notes: notes ?? null },
  )
  return data
}

export async function deleteTalentCandidate(
  candidateId: string,
  permanent = false,
): Promise<{ status?: string; id?: string }> {
  const { data } = await apiClient.delete<{ status?: string; id?: string }>(
    `/talent/candidates/${candidateId}`,
    { params: { permanent } },
  )
  return data
}

export async function restoreTalentCandidate(
  candidateId: string,
): Promise<CandidateProfile> {
  const { data } = await apiClient.post<CandidateProfile>(
    `/talent/candidates/${candidateId}/restore`,
  )
  return data
}

export async function updateCandidateCallStatus(
  candidateId: string,
  payload: {
    call_status: CallStatus
    called_at?: string | null
    call_notes?: string | null
    caller_name?: string | null
  },
): Promise<CandidateProfile> {
  const { data } = await apiClient.post<CandidateProfile>(
    `/talent/candidates/${candidateId}/call`,
    payload,
  )
  return data
}

export async function checkCandidateAvailability(
  candidateId: string,
  payload: {
    start_time: string
    duration_minutes: number
    interviewer_emails: string[]
  },
): Promise<AvailabilityCheckResponse> {
  const { data } = await apiClient.post<AvailabilityCheckResponse>(
    `/talent/candidates/${candidateId}/check-availability`,
    payload,
  )
  return data
}

export async function scheduleCandidateInterview(
  candidateId: string,
  payload: {
    start_time: string
    duration_minutes: number
    interviewer_emails: string[]
    candidate_email?: string | null
    notes?: string | null
  },
): Promise<CandidateProfile> {
  const { data } = await apiClient.post<CandidateProfile>(
    `/talent/candidates/${candidateId}/schedule-interview`,
    payload,
  )
  return data
}

export async function getCalendarEvents(params?: {
  time_min?: string
  time_max?: string
  max_results?: number
}): Promise<CalendarEventsResponse> {
  const { data } = await apiClient.get<CalendarEventsResponse>(
    '/talent/calendar/events',
    { params },
  )
  return data
}

export async function getCandidateBookingLink(
  candidateId: string,
  params?: {
    start_time?: string
    duration_minutes?: number
    interviewer_emails?: string
    notes?: string
  },
): Promise<CandidateBookingLinkResponse> {
  const { data } = await apiClient.get<CandidateBookingLinkResponse>(
    `/talent/calendar/candidates/${candidateId}/booking-link`,
    { params },
  )
  return data
}

export async function bookCandidateCalendarInterview(
  candidateId: string,
  payload: {
    start_time: string
    duration_minutes: number
    interviewer_emails: string[]
    candidate_email?: string | null
    notes?: string | null
  },
): Promise<CandidateProfile> {
  const { data } = await apiClient.post<CandidateProfile>(
    `/talent/calendar/candidates/${candidateId}/book`,
    payload,
  )
  return data
}

export async function updateCandidateInterviewStatus(
  candidateId: string,
  payload: {
    interview_status: InterviewStatus
    notes?: string | null
  },
): Promise<CandidateProfile> {
  const { data } = await apiClient.post<CandidateProfile>(
    `/talent/candidates/${candidateId}/interview-status`,
    payload,
  )
  return data
}

export async function chatWithCandidates(
  jobId: string,
  params: {
    question: string
    candidateIds: string[]
    history: Array<{ role: string; content: string }>
  },
): Promise<{ answer: string; candidates_used: Array<{ id: string; name: string }> }> {
  const { data } = await apiClient.post<{
    answer: string
    candidates_used: Array<{ id: string; name: string }>
  }>(`/talent/jobs/${jobId}/chat`, {
    question: params.question,
    candidate_ids: params.candidateIds,
    history: params.history,
  })
  return data
}

async function triggerBlobDownload(
  url: string,
  fallbackFilename: string,
  params?: Record<string, string>,
): Promise<void> {
  const response = await apiClient.get<Blob>(url, {
    params,
    responseType: 'blob',
  })
  const disposition = String(response.headers?.['content-disposition'] ?? '')
  const match = /filename="?([^";\n]+)"?/i.exec(disposition)
  const filename = match?.[1]?.trim() || fallbackFilename

  const blobUrl = window.URL.createObjectURL(response.data)
  try {
    const link = document.createElement('a')
    link.href = blobUrl
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
  } finally {
    window.URL.revokeObjectURL(blobUrl)
  }
}

export async function downloadTalentJobExcel(
  jobId: string,
  statusFilter = 'all',
): Promise<void> {
  await triggerBlobDownload(`/talent/jobs/${jobId}/export/excel`, 'candidates.xlsx', {
    status_filter: statusFilter,
  })
}

export async function downloadTalentJobPdf(
  jobId: string,
  statusFilter = 'all',
): Promise<void> {
  await triggerBlobDownload(`/talent/jobs/${jobId}/export/pdf`, 'scorecards.pdf', {
    status_filter: statusFilter,
  })
}

export async function downloadCandidateScorecardPdf(
  candidateId: string,
): Promise<void> {
  await triggerBlobDownload(
    `/talent/candidates/${candidateId}/export/pdf`,
    'candidate_scorecard.pdf',
  )
}

export interface TalentDashboardKPIs {
  total_jobs: number
  active_jobs: number
  archived_jobs: number
  linkedin_posted_jobs: number
  total_resumes: number
  shortlisted: number
  pending: number
  rejected: number
  deleted: number
  interviews_scheduled: number
  interviews_done: number
}

export interface TalentDashboardJobRow {
  id: string
  title: string
  experience_range: string
  is_active: boolean
  linkedin_post_url?: string | null
  linkedin_posted_at?: string | null
  resumes: number
  shortlisted: number
  pending: number
  rejected: number
  avg_score: number
  interviews_scheduled: number
  interviews_done: number
  created_at: string | null
}

export interface TalentDashboardCandidate extends CandidateProfile {
  job_title: string
  interview_display: string
}

export interface TalentDashboardResponse {
  kpis: TalentDashboardKPIs
  jobs: TalentDashboardJobRow[]
  candidates: TalentDashboardCandidate[]
}

export async function getTalentDashboard(): Promise<TalentDashboardResponse> {
  const { data } = await apiClient.get<TalentDashboardResponse>('/talent/dashboard')
  return data
}

export async function downloadTalentDashboardExcel(
  statusFilter = 'all',
  jobId?: string,
): Promise<void> {
  const params: Record<string, string> = { status_filter: statusFilter }
  if (jobId) params.job_id = jobId
  await triggerBlobDownload(
    '/talent/dashboard/export/excel',
    'hiring_dashboard_summary.xlsx',
    params,
  )
}
