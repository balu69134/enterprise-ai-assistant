import { useEffect, useRef, useState } from 'react'
import {
  Bell,
  Calendar,
  CalendarDays,
  Clock,
  ExternalLink,
  History,
  Link2,
  Loader2,
  Mail,
  PhoneCall,
  Users,
  Video,
} from 'lucide-react'
import type {
  CallStatus,
  CandidateProfile,
  InterviewStatus,
} from '../services/api'
import {
  CALL_STATUS_LABELS,
  INTERVIEW_STATUS_LABELS,
  bookCandidateCalendarInterview,
  extractApiError,
  updateCandidateCallStatus,
  updateCandidateInterviewStatus,
} from '../services/api'

interface CandidateStagePanelProps {
  candidate: CandidateProfile
  jobTitle?: string
  focusBook?: boolean
  onOpenBookingRoute?: () => void
  onCandidateUpdated: (updated: CandidateProfile) => void
  onFeedback: (msg: { type: 'success' | 'error'; text: string }) => void
}

const GOOGLE_CALENDAR_HOME_URL = 'https://calendar.google.com/calendar/u/0/r'

function formatUtcCompact(date: Date): string {
  return date.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z')
}

function buildGoogleCalendarComposeUrl(params: {
  candidateName: string
  jobTitle?: string
  candidateEmail?: string
  interviewerEmails: string[]
  startLocal?: string
  durationMinutes: number
  notes?: string
  meetUrl?: string | null
}): string {
  const query = new URLSearchParams()
  query.set('action', 'TEMPLATE')
  query.set(
    'text',
    `Interview: ${params.candidateName}${params.jobTitle ? ` — ${params.jobTitle}` : ''}`,
  )
  const details: string[] = [
    `Candidate interview${params.jobTitle ? ` for ${params.jobTitle}` : ''}.`,
  ]
  if (params.meetUrl) details.push(`Google Meet: ${params.meetUrl}`)
  if (params.notes?.trim()) details.push(`Notes: ${params.notes.trim()}`)
  query.set('details', details.join('\n'))

  const guests = Array.from(
    new Set(
      [params.candidateEmail?.trim(), ...params.interviewerEmails].filter(
        (v): v is string => Boolean(v && v.includes('@')),
      ),
    ),
  )
  if (guests.length > 0) {
    query.set('add', guests.join(','))
  }

  if (params.startLocal) {
    const start = new Date(params.startLocal)
    if (!Number.isNaN(start.getTime())) {
      const end = new Date(start.getTime() + params.durationMinutes * 60_000)
      query.set('dates', `${formatUtcCompact(start)}/${formatUtcCompact(end)}`)
    }
  }
  return `https://calendar.google.com/calendar/render?${query.toString()}`
}

function toDatetimeLocalValue(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function toIsoWithOffset(localVal: string): string {
  const d = new Date(localVal)
  return Number.isNaN(d.getTime()) ? localVal : d.toISOString()
}

export function CandidateStagePanel({
  candidate,
  jobTitle,
  focusBook = false,
  onOpenBookingRoute,
  onCandidateUpdated,
  onFeedback,
}: CandidateStagePanelProps) {
  const stage = candidate.stage
  const hrStatus = candidate.evaluation?.hr_status ?? 'pending_approval'
  const activities = candidate.activities ?? []
  const step5cRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (focusBook && step5cRef.current) {
      step5cRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }, [focusBook, candidate.id])

  // Step 5b: HR Calling Stage state
  const [callStatus, setCallStatus] = useState<CallStatus>(
    stage?.call_status ?? 'not_yet_called',
  )
  const [calledAtLocal, setCalledAtLocal] = useState(() =>
    toDatetimeLocalValue(stage?.called_at),
  )
  const [callerName, setCallerName] = useState(stage?.caller_name ?? '')
  const [callNotes, setCallNotes] = useState(stage?.call_notes ?? '')
  const [savingCall, setSavingCall] = useState(false)

  // Step 5c: Google Meet Scheduling & Interview Status state
  const [interviewDate, setInterviewDate] = useState(() => {
    const local = toDatetimeLocalValue(stage?.scheduled_start)
    return local ? local.split('T')[0] : ''
  })
  const [interviewTime, setInterviewTime] = useState(() => {
    const local = toDatetimeLocalValue(stage?.scheduled_start)
    return local ? local.split('T')[1] : '10:00'
  })
  const interviewStartLocal =
    interviewDate && interviewTime ? `${interviewDate}T${interviewTime}` : ''
  const [durationMinutes, setDurationMinutes] = useState(45)
  const [interviewerEmailsText, setInterviewerEmailsText] = useState(
    (stage?.interviewer_emails ?? []).join(', '),
  )
  const [candidateEmail, setCandidateEmail] = useState(candidate.email ?? '')
  const [meetNotes, setMeetNotes] = useState('')
  const [scheduling, setScheduling] = useState(false)

  const [interviewStatus, setInterviewStatus] = useState<InterviewStatus>(
    stage?.interview_status ?? 'not_scheduled',
  )
  const [savingInterviewStatus, setSavingInterviewStatus] = useState(false)

  const persistedCallStatus = stage?.call_status ?? 'not_yet_called'
  const canScheduleMeet =
    hrStatus === 'shortlisted' && persistedCallStatus === 'called'

  const interviewerList = interviewerEmailsText
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)

  const handleSaveCall = async () => {
    if (savingCall) return
    setSavingCall(true)
    try {
      const updated = await updateCandidateCallStatus(candidate.id, {
        call_status: callStatus,
        called_at: calledAtLocal ? toIsoWithOffset(calledAtLocal) : null,
        call_notes: callNotes || null,
        caller_name: callerName || null,
      })
      onCandidateUpdated(updated)
      onFeedback({
        type: 'success',
        text: `Calling status updated to "${CALL_STATUS_LABELS[callStatus]}" for ${candidate.name}.`,
      })
    } catch (err) {
      onFeedback({ type: 'error', text: extractApiError(err) })
    } finally {
      setSavingCall(false)
    }
  }

  const handleScheduleMeet = async () => {
    if (!interviewStartLocal || scheduling) {
      if (!interviewStartLocal) {
        onFeedback({
          type: 'error',
          text: 'Select an interview date and time first.',
        })
      }
      return
    }
    setScheduling(true)
    try {
      const updated = await bookCandidateCalendarInterview(candidate.id, {
        start_time: toIsoWithOffset(interviewStartLocal),
        duration_minutes: durationMinutes,
        interviewer_emails: interviewerList,
        candidate_email: candidateEmail || null,
        notes: meetNotes || null,
      })
      onCandidateUpdated(updated)
      setInterviewStatus(updated.stage?.interview_status ?? 'invitation_sent')
      onFeedback({
        type: 'success',
        text: `Google Meet scheduled & Gmail invitation sent to ${candidateEmail || candidate.email}.`,
      })
    } catch (err) {
      onFeedback({ type: 'error', text: extractApiError(err) })
    } finally {
      setScheduling(false)
    }
  }

  const googleCalendarBookingUrl = buildGoogleCalendarComposeUrl({
    candidateName: candidate.name,
    jobTitle,
    candidateEmail: candidateEmail || candidate.email || undefined,
    interviewerEmails: interviewerList,
    startLocal: interviewStartLocal || stage?.scheduled_start || undefined,
    durationMinutes,
    notes: meetNotes,
    meetUrl: stage?.meet_url,
  })

  const handleUpdateInterviewStatus = async (
    targetStatus: InterviewStatus = interviewStatus,
  ) => {
    if (savingInterviewStatus) return
    setSavingInterviewStatus(true)
    try {
      const updated = await updateCandidateInterviewStatus(candidate.id, {
        interview_status: targetStatus,
      })
      setInterviewStatus(targetStatus)
      onCandidateUpdated(updated)
      onFeedback({
        type: 'success',
        text: `Interview status updated to "${INTERVIEW_STATUS_LABELS[targetStatus]}".`,
      })
    } catch (err) {
      onFeedback({ type: 'error', text: extractApiError(err) })
    } finally {
      setSavingInterviewStatus(false)
    }
  }

  return (
    <div className="space-y-4">
      {/* Step 5b: Candidate Calling Status */}
      <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-2xs">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold text-stone-900">
            <PhoneCall className="h-3.5 w-3.5 text-stone-700" />
            Step 5b · HR Calling Stage
          </div>
          <span className="rounded-full bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-700">
            Current: {CALL_STATUS_LABELS[persistedCallStatus]}
          </span>
        </div>

        <div className="grid gap-3 md:grid-cols-3">
          <label className="text-[11px] text-stone-600">
            Calling Status
            <select
              value={callStatus}
              onChange={(e) => setCallStatus(e.target.value as CallStatus)}
              className="mt-1 w-full rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
            >
              {(Object.keys(CALL_STATUS_LABELS) as CallStatus[]).map((key) => (
                <option key={key} value={key}>
                  {CALL_STATUS_LABELS[key]}
                </option>
              ))}
            </select>
          </label>

          <label className="text-[11px] text-stone-600">
            Call Date & Time
            <input
              type="datetime-local"
              value={calledAtLocal}
              onChange={(e) => setCalledAtLocal(e.target.value)}
              className="mt-1 w-full rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
            />
          </label>

          <label className="text-[11px] text-stone-600">
            HR Responsible
            <input
              value={callerName}
              onChange={(e) => setCallerName(e.target.value)}
              placeholder="e.g. Priya (HR)"
              className="mt-1 w-full rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
            />
          </label>
        </div>

        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <input
            value={callNotes}
            onChange={(e) => setCallNotes(e.target.value)}
            placeholder="Call notes (notice period, salary expectation, availability)..."
            className="min-w-[220px] flex-1 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:outline-none"
          />
          <button
            type="button"
            disabled={savingCall}
            onClick={() => void handleSaveCall()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-50"
          >
            {savingCall && <Loader2 className="h-3 w-3 animate-spin" />}
            Save Call Update
          </button>
        </div>
      </div>

      {/* Step 5c: Redesigned Interview Management (Google Meet Integration) */}
      <div
        ref={step5cRef}
        className={`rounded-2xl border bg-white p-5 shadow-2xs ${
          focusBook ? 'border-blue-400 ring-2 ring-blue-100' : 'border-stone-200'
        }`}
      >
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-stone-100 pb-3.5">
          <div>
            <div className="text-[10px] font-semibold tracking-wider text-stone-400 uppercase">
              Step 5C · Google Meet Integration
            </div>
            <h3 className="mt-0.5 flex items-center gap-2 text-sm font-semibold text-stone-900">
              <Video className="h-4 w-4 text-stone-700" />
              Interview Management
            </h3>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                stage?.interview_status && stage.interview_status !== 'not_scheduled'
                  ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                  : 'bg-stone-100 text-stone-700'
              }`}
            >
              {INTERVIEW_STATUS_LABELS[stage?.interview_status ?? 'not_scheduled']}
            </span>
            <a
              href={stage?.calendar_event_url || googleCalendarBookingUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-blue-700 transition hover:bg-blue-100"
            >
              <CalendarDays className="h-3 w-3" />
              Open Google Calendar
              <ExternalLink className="h-2.5 w-2.5" />
            </a>
            {onOpenBookingRoute && !focusBook && (
              <button
                type="button"
                onClick={onOpenBookingRoute}
                className="inline-flex items-center gap-1 rounded-full border border-stone-200 bg-white px-2.5 py-0.5 text-[11px] font-medium text-stone-700 transition hover:bg-stone-100"
              >
                <Link2 className="h-3 w-3" />
                Booking Route
              </button>
            )}
          </div>
        </div>

        {/* Selected Candidate Banner */}
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-stone-200 bg-[#FAF9F7] px-3.5 py-2.5">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-stone-900">
                {candidate.name}
              </span>
              <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-medium text-emerald-700 ring-1 ring-emerald-200">
                Selected
              </span>
            </div>
            <div className="mt-0.5 text-xs text-stone-500">
              {jobTitle ? `${jobTitle} · ` : ''}
              {hrStatus === 'shortlisted'
                ? 'Shortlisted Candidate'
                : hrStatus.replace('_', ' ')}
            </div>
          </div>
          <div className="text-right">
            <div className="text-[10px] font-semibold tracking-wider text-stone-400 uppercase">
              Candidate Email
            </div>
            <div className="mt-0.5 text-xs font-medium text-stone-800">
              {candidateEmail || candidate.email || 'Not provided'}
            </div>
          </div>
        </div>

        {persistedCallStatus === 'not_interested' ? (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
            Scheduling blocked: candidate is marked <strong>Not Interested</strong>.
          </div>
        ) : !canScheduleMeet ? (
          <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
            {hrStatus !== 'shortlisted'
              ? 'Approve candidate as Shortlisted first, then mark Calling Status as Called to unlock Google Meet scheduling.'
              : 'Update HR Calling Status to "Called" (and save) above to enable Google Meet scheduling.'}
          </div>
        ) : (
          <div className="space-y-4">
            {/* 1. Schedule interview */}
            <div className="rounded-xl border border-stone-200 bg-white p-3.5">
              <div className="mb-2.5">
                <div className="text-xs font-semibold text-stone-900">
                  1. Schedule interview
                </div>
                <div className="text-[11px] text-stone-500">
                  Select your preferred date and interview time.
                </div>
              </div>

              <div className="grid gap-3 md:grid-cols-3">
                <label className="text-[11px] font-medium text-stone-600">
                  Interview date
                  <input
                    type="date"
                    value={interviewDate}
                    onChange={(e) => setInterviewDate(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-stone-200 bg-[#FAF9F7] px-2.5 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:bg-white focus:outline-none"
                  />
                </label>

                <label className="text-[11px] font-medium text-stone-600">
                  Interview time
                  <input
                    type="time"
                    value={interviewTime}
                    onChange={(e) => setInterviewTime(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-stone-200 bg-[#FAF9F7] px-2.5 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:bg-white focus:outline-none"
                  />
                </label>

                <div className="text-[11px] font-medium text-stone-600">
                  <div>Interview duration</div>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {[30, 45, 60, 90].map((mins) => (
                      <button
                        key={mins}
                        type="button"
                        onClick={() => setDurationMinutes(mins)}
                        className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                          durationMinutes === mins
                            ? 'bg-stone-900 text-white'
                            : 'border border-stone-200 bg-[#FAF9F7] text-stone-700 hover:bg-stone-100'
                        }`}
                      >
                        {mins} min
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            </div>

            {/* 2. Participants */}
            <div className="rounded-xl border border-stone-200 bg-white p-3.5">
              <div className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold text-stone-900">
                <Users className="h-3.5 w-3.5 text-stone-600" />
                2. Participants
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <label className="text-[11px] font-medium text-stone-600">
                  Candidate email
                  <input
                    type="email"
                    value={candidateEmail}
                    onChange={(e) => setCandidateEmail(e.target.value)}
                    placeholder="candidate@example.com"
                    className="mt-1 w-full rounded-lg border border-stone-200 bg-[#FAF9F7] px-2.5 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:bg-white focus:outline-none"
                  />
                </label>

                <label className="text-[11px] font-medium text-stone-600">
                  Interviewer email(s)
                  <input
                    value={interviewerEmailsText}
                    onChange={(e) => setInterviewerEmailsText(e.target.value)}
                    placeholder="lead@company.com, cto@company.com"
                    className="mt-1 w-full rounded-lg border border-stone-200 bg-[#FAF9F7] px-2.5 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:bg-white focus:outline-none"
                  />
                </label>
              </div>
              <input
                value={meetNotes}
                onChange={(e) => setMeetNotes(e.target.value)}
                placeholder="Optional interview agenda / panel notes included in invite..."
                className="mt-2.5 w-full rounded-lg border border-stone-200 bg-[#FAF9F7] px-3 py-1.5 text-xs text-stone-900 focus:border-stone-400 focus:bg-white focus:outline-none"
              />
            </div>

            {/* 3. Confirm interview */}
            <div className="rounded-xl border border-stone-200 bg-[#FAF9F7] p-3.5">
              <div className="mb-2.5 text-xs font-semibold text-stone-900">
                3. Confirm interview
              </div>
              <div className="mb-3 grid gap-2 sm:grid-cols-3">
                <div className="flex items-center gap-2 rounded-lg border border-stone-200 bg-white px-2.5 py-2 text-[11px] text-stone-700">
                  <Video className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
                  <span>Google Meet automatic link generation</span>
                </div>
                <div className="flex items-center gap-2 rounded-lg border border-stone-200 bg-white px-2.5 py-2 text-[11px] text-stone-700">
                  <Mail className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                  <span>Automatic candidate email invitation</span>
                </div>
                <div className="flex items-center gap-2 rounded-lg border border-stone-200 bg-white px-2.5 py-2 text-[11px] text-stone-700">
                  <Bell className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                  <span>Interview reminders</span>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={scheduling}
                  onClick={() => void handleScheduleMeet()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-50"
                >
                  {scheduling ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Video className="h-3.5 w-3.5" />
                  )}
                  {stage?.calendar_event_id
                    ? 'Reschedule Google Meet & Send Invite'
                    : 'Schedule Google Meet & Send Invite'}
                </button>

                <a
                  href={googleCalendarBookingUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-white px-3.5 py-2 text-xs font-medium text-blue-700 transition hover:bg-blue-50"
                >
                  <Calendar className="h-3.5 w-3.5" />
                  Book in Google Calendar
                  <ExternalLink className="h-3 w-3" />
                </a>
              </div>
            </div>
          </div>
        )}

        {/* Saved Meet Link & Interview Status Column (Scheduled / Done / Not Yet) */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-stone-200 bg-[#FAF9F7] px-3.5 py-2.5 text-xs">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              {stage?.meet_url ? (
                <a
                  href={stage.meet_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 font-medium text-indigo-700 underline hover:text-indigo-900"
                >
                  <Video className="h-3.5 w-3.5" />
                  {stage.meet_url}
                  <ExternalLink className="h-3 w-3" />
                </a>
              ) : (
                <span className="text-[11px] font-medium text-stone-600">
                  Interview Status
                </span>
              )}
              {(stage?.calendar_event_url || stage?.calendar_event_id) && (
                <a
                  href={stage?.calendar_event_url || GOOGLE_CALENDAR_HOME_URL}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-white px-2 py-0.5 text-[11px] font-medium text-blue-700 hover:bg-blue-50"
                >
                  <CalendarDays className="h-3 w-3" />
                  Open Event in Google Calendar
                  <ExternalLink className="h-2.5 w-2.5" />
                </a>
              )}
            </div>
            {stage?.scheduled_start && (
              <div className="text-[11px] text-stone-500">
                Scheduled: {new Date(stage.scheduled_start).toLocaleString()}
                {stage.calendar_event_id ? ` · Event: ${stage.calendar_event_id}` : ''}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-stone-200 bg-white p-0.5">
              {(
                [
                  {
                    label: 'Scheduled',
                    value: 'confirmed' as InterviewStatus,
                    active:
                      interviewStatus === 'invitation_sent' ||
                      interviewStatus === 'confirmed' ||
                      interviewStatus === 'rescheduled',
                  },
                  {
                    label: 'Done',
                    value: 'completed' as InterviewStatus,
                    active: interviewStatus === 'completed',
                  },
                  {
                    label: 'Not Yet',
                    value: 'not_scheduled' as InterviewStatus,
                    active: interviewStatus === 'not_scheduled',
                  },
                ] as const
              ).map((item) => (
                <button
                  key={item.label}
                  type="button"
                  disabled={savingInterviewStatus}
                  onClick={() => void handleUpdateInterviewStatus(item.value)}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition disabled:opacity-50 ${
                    item.active
                      ? item.label === 'Done'
                        ? 'bg-emerald-600 text-white'
                        : item.label === 'Scheduled'
                          ? 'bg-indigo-600 text-white'
                          : 'bg-stone-900 text-white'
                      : 'text-stone-600 hover:bg-stone-100'
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Candidate Activity History */}
      <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-2xs">
        <div className="mb-2.5 flex items-center gap-2 text-xs font-semibold text-stone-900">
          <History className="h-3.5 w-3.5 text-stone-700" />
          Activity History ({activities.length})
        </div>
        {activities.length === 0 ? (
          <div className="text-xs text-stone-400">
            No HR calling or interview activities logged yet.
          </div>
        ) : (
          <div className="max-h-48 space-y-2 overflow-y-auto pr-1">
            {activities.map((act) => (
              <div
                key={act.id}
                className="flex items-start justify-between gap-3 rounded-lg bg-[#FAF9F7] px-3 py-2 text-xs"
              >
                <div className="space-y-0.5">
                  <div className="text-stone-800">{act.summary}</div>
                  <div className="font-mono text-[10px] text-stone-400">
                    {act.activity_type} · job:{act.job_id}
                  </div>
                </div>
                <div className="shrink-0 text-right text-[10px] text-stone-400">
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-2.5 w-2.5" />
                    {act.created_at
                      ? new Date(act.created_at).toLocaleString()
                      : ''}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
