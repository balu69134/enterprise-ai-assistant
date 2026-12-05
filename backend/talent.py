"""End-to-end Email AI Talent pipeline: Job Setup, Gmail Ingestion, Gemini OCR, Rubric Evals, HR Approval, and Candidate AI Chat."""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import re
import secrets
import sys
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.ai_provider import (
    generate_json,
    generate_text,
    is_ai_configured,
)
from backend.config import settings
from backend.connectors.gmail.auth import build_google_credentials
from backend.connectors.gmail.client import _collect_attachment_parts
from backend.connectors.linkedin import publish_linkedin_member_post
from backend.connectors.outlook.auth import get_valid_outlook_token
from backend.connectors.outlook.client import fetch_outlook_messages
from backend.database import (
    CandidateActivity,
    CandidateEvaluation,
    CandidateProfile,
    CandidateStage,
    DocumentRecord,
    RecruitmentJob,
    find_oauth_connection_for_org,
    get_db,
    get_oauth_connection,
    init_db,
    utc_now,
)
from backend.parsers import extract_text_pages_from_bytes

RESUME_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".png", ".jpg", ".jpeg", ".webp"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

HRDecision = Literal["shortlisted", "review_required", "rejected"]
CallStatus = Literal[
    "not_yet_called",
    "called",
    "no_answer",
    "call_back_required",
    "not_interested",
]
InterviewStatus = Literal[
    "not_scheduled",
    "invitation_sent",
    "confirmed",
    "rescheduled",
    "completed",
    "cancelled",
]


class RubricWeights(BaseModel):
    technical_skills: int = Field(default=45, ge=5, le=90)
    experience: int = Field(default=20, ge=0, le=80)
    projects: int = Field(default=20, ge=0, le=80)
    education: int = Field(default=15, ge=0, le=80)


class RecruitmentJobPayload(BaseModel):
    title: str = Field(..., min_length=2, max_length=255)
    description: str = ""
    required_skills: list[str] = Field(default_factory=list)
    optional_skills: list[str] = Field(default_factory=list)
    experience_range: str = "1-3 years"
    min_experience_years: float = Field(default=1.0, ge=0.0, le=50.0)
    education_requirement: str = "B.Tech or equivalent"
    email_filter_query: str = ""
    weights: RubricWeights = Field(default_factory=RubricWeights)
    shortlist_threshold: int = Field(default=75, ge=1, le=100)
    review_threshold: int = Field(default=50, ge=0, le=99)
    post_to_linkedin: bool = False
    linkedin_post_text: str | None = None


class LinkedInPostPayload(BaseModel):
    text: str | None = None


class HRApprovalPayload(BaseModel):
    decision: HRDecision
    notes: str | None = None


class CandidateChatPayload(BaseModel):
    question: str = Field(..., min_length=1)
    candidate_ids: list[str] = Field(default_factory=list)
    history: list[dict[str, str]] = Field(default_factory=list)


class CallUpdatePayload(BaseModel):
    call_status: CallStatus
    called_at: str | None = None
    call_notes: str | None = None
    caller_name: str | None = None


class AvailabilityCheckPayload(BaseModel):
    start_time: str = Field(..., min_length=10)
    duration_minutes: int = Field(default=45, ge=15, le=240)
    interviewer_emails: list[str] = Field(default_factory=list)


class ScheduleInterviewPayload(BaseModel):
    start_time: str = Field(..., min_length=10)
    duration_minutes: int = Field(default=45, ge=15, le=240)
    interviewer_emails: list[str] = Field(default_factory=list)
    candidate_email: str | None = None
    notes: str | None = None


class InterviewStatusPayload(BaseModel):
    interview_status: InterviewStatus
    notes: str | None = None


def _clean_skill_list(skills: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in skills:
        item = raw.strip()
        if not item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(item)
    return cleaned


def _validate_weights(weights: RubricWeights) -> dict[str, int]:
    total = (
        weights.technical_skills
        + weights.experience
        + weights.projects
        + weights.education
    )
    if total != 100:
        raise ValueError(
            f"Evaluation weights must total 100 (currently {total})."
        )
    return {
        "technical_skills": weights.technical_skills,
        "experience": weights.experience,
        "projects": weights.projects,
        "education": weights.education,
    }


def _ai_configured() -> bool:
    return is_ai_configured(settings)


def _call_ai_json(
    prompt: str,
    inline_bytes: bytes | None = None,
    mime_type: str | None = None,
) -> dict[str, Any]:
    return generate_json(settings, prompt, inline_bytes=inline_bytes, mime_type=mime_type)


def _call_ai_text(system_instruction: str, user_prompt: str) -> str:
    return generate_text(settings, system_instruction, user_prompt)


def _serialize_job(job: RecruitmentJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "title": job.title,
        "description": job.description,
        "required_skills": job.required_skills or [],
        "optional_skills": job.optional_skills or [],
        "experience_range": job.experience_range,
        "min_experience_years": job.min_experience_years,
        "education_requirement": job.education_requirement,
        "email_filter_query": job.email_filter_query,
        "weights": job.weights_json or {},
        "shortlist_threshold": job.shortlist_threshold,
        "review_threshold": job.review_threshold,
        "linkedin_post_urn": job.linkedin_post_urn,
        "linkedin_post_url": job.linkedin_post_url,
        "linkedin_post_text": job.linkedin_post_text,
        "linkedin_posted_at": job.linkedin_posted_at.isoformat() if job.linkedin_posted_at else None,
        "is_active": job.is_active,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }


def _serialize_stage(stage: CandidateStage | None) -> dict[str, Any]:
    if not stage:
        return {
            "call_status": "not_yet_called",
            "called_at": None,
            "call_notes": None,
            "caller_name": None,
            "caller_user_id": None,
            "interview_status": "not_scheduled",
            "scheduled_start": None,
            "scheduled_end": None,
            "interviewer_emails": [],
            "meet_url": None,
            "calendar_event_id": None,
            "calendar_event_url": None,
            "gmail_message_id": None,
            "updated_at": None,
        }
    return {
        "call_status": stage.call_status,
        "called_at": stage.called_at.isoformat() if stage.called_at else None,
        "call_notes": stage.call_notes,
        "caller_name": stage.caller_name,
        "caller_user_id": stage.caller_user_id,
        "interview_status": stage.interview_status,
        "scheduled_start": stage.scheduled_start.isoformat() if stage.scheduled_start else None,
        "scheduled_end": stage.scheduled_end.isoformat() if stage.scheduled_end else None,
        "interviewer_emails": stage.interviewer_emails or [],
        "meet_url": stage.meet_url,
        "calendar_event_id": stage.calendar_event_id,
        "calendar_event_url": stage.calendar_event_url,
        "gmail_message_id": stage.gmail_message_id,
        "updated_at": stage.updated_at.isoformat() if stage.updated_at else None,
    }


def _serialize_activity(act: CandidateActivity) -> dict[str, Any]:
    return {
        "id": act.id,
        "job_id": act.job_id,
        "candidate_id": act.candidate_id,
        "actor_user_id": act.actor_user_id,
        "actor_name": act.actor_name,
        "activity_type": act.activity_type,
        "summary": act.summary,
        "metadata": act.metadata_json or {},
        "created_at": act.created_at.isoformat() if act.created_at else None,
    }


def _log_candidate_activity(
    db,
    organization_id: str,
    job_id: str,
    candidate_id: str,
    actor_user_id: str | None,
    actor_name: str | None,
    activity_type: str,
    summary: str,
    metadata: dict[str, Any] | None = None,
) -> CandidateActivity:
    act = CandidateActivity(
        id=f"act_{secrets.token_hex(8)}",
        organization_id=organization_id,
        job_id=job_id,
        candidate_id=candidate_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name or actor_user_id,
        activity_type=activity_type,
        summary=summary,
        metadata_json=metadata or {},
    )
    db.add(act)
    return act


def _serialize_candidate(
    cand: CandidateProfile,
    ev: CandidateEvaluation | None,
    stage: CandidateStage | None = None,
    activities: list[CandidateActivity] | None = None,
) -> dict[str, Any]:
    return {
        "id": cand.id,
        "job_id": cand.job_id,
        "source_type": cand.source_type,
        "source_sender": cand.source_sender,
        "source_subject": None,
        "resume_filename": None,
        "ocr_used": cand.ocr_used,
        "pipeline_stage": cand.pipeline_stage,
        "name": cand.name,
        "email": cand.email,
        "phone": cand.phone,
        "skills": cand.skills or [],
        "experience_years": cand.experience_years,
        "experience_summary": cand.experience_summary,
        "education": cand.education or [],
        "projects": cand.projects or [],
        "certifications": cand.certifications or [],
        "resume_excerpt": "",
        "created_at": cand.created_at.isoformat() if cand.created_at else None,
        "evaluation": {
            "id": ev.id,
            "overall_score": ev.overall_score,
            "ai_recommendation": ev.ai_recommendation,
            "criteria_breakdown": ev.criteria_breakdown or [],
            "matched_required_skills": ev.matched_required_skills or [],
            "missing_required_skills": ev.missing_required_skills or [],
            "matched_optional_skills": ev.matched_optional_skills or [],
            "summary": ev.summary,
            "groundedness_passed": ev.groundedness_passed,
            "hr_status": ev.hr_status,
            "hr_notes": ev.hr_notes,
            "reviewed_by": ev.reviewed_by,
            "reviewed_at": ev.reviewed_at.isoformat() if ev.reviewed_at else None,
            "evaluated_at": ev.evaluated_at.isoformat() if ev.evaluated_at else None,
        }
        if ev
        else None,
        "stage": _serialize_stage(stage),
        "activities": [_serialize_activity(a) for a in (activities or [])],
    }


def create_job(
    organization_id: str,
    user_id: str,
    payload: RecruitmentJobPayload,
) -> dict[str, Any]:
    """Step 1: Create an HR job opening with required skills and rubric weights."""
    init_db()
    if payload.review_threshold >= payload.shortlist_threshold:
        raise ValueError("Review threshold must be lower than shortlist threshold.")
    weights = _validate_weights(payload.weights)
    req_skills = _clean_skill_list(payload.required_skills)
    opt_skills = _clean_skill_list(payload.optional_skills)
    if not req_skills:
        raise ValueError("Enter at least one required skill before saving the job.")

    job = RecruitmentJob(
        id=f"job_{secrets.token_hex(8)}",
        organization_id=organization_id,
        created_by=user_id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        required_skills=req_skills,
        optional_skills=opt_skills,
        experience_range=payload.experience_range.strip() or "1-3 years",
        min_experience_years=payload.min_experience_years,
        education_requirement=payload.education_requirement.strip() or "B.Tech or equivalent",
        email_filter_query=payload.email_filter_query.strip(),
        weights_json=weights,
        shortlist_threshold=payload.shortlist_threshold,
        review_threshold=payload.review_threshold,
        is_active=True,
    )
    with get_db() as db:
        db.add(job)
        db.flush()
        created = _serialize_job(job)

    if payload.post_to_linkedin:
        try:
            created = publish_job_to_linkedin(
                organization_id=organization_id,
                user_id=user_id,
                job_id=created["id"],
                custom_text=payload.linkedin_post_text,
            )
            created["linkedin_posted"] = True
            created["linkedin_error"] = None
        except Exception as exc:
            created["linkedin_posted"] = False
            created["linkedin_error"] = str(exc)
    return created


def build_default_linkedin_post_text(
    title: str,
    description: str = "",
    required_skills: list[str] | None = None,
    optional_skills: list[str] | None = None,
    experience_range: str = "1-3 years",
    education_requirement: str = "",
) -> str:
    """Create a clean structured LinkedIn hiring post fallback template."""
    req = _clean_skill_list(required_skills or [])
    opt = _clean_skill_list(optional_skills or [])
    lines = [
        f"We're hiring: {title.strip()}",
        "",
    ]
    if description.strip():
        lines.append(description.strip()[:600])
        lines.append("")
    lines.append(f"Experience: {experience_range.strip() or '1-3 years'}")
    if education_requirement.strip():
        lines.append(f"Education: {education_requirement.strip()}")
    if req:
        lines.append(f"Key Skills: {', '.join(req)}")
    if opt:
        lines.append(f"Nice to Have: {', '.join(opt)}")
    lines.extend(
        [
            "",
            "Interested or know someone great? Comment below or send your resume directly!",
            "#Hiring #TechJobs #Careers #Recruitment",
        ]
    )
    return "\n".join(lines).strip()


def draft_linkedin_job_post(
    payload: RecruitmentJobPayload,
    use_ai: bool = True,
) -> dict[str, str]:
    """Generate a ready-to-publish LinkedIn hiring announcement from a job description."""
    fallback = build_default_linkedin_post_text(
        title=payload.title,
        description=payload.description,
        required_skills=payload.required_skills,
        optional_skills=payload.optional_skills,
        experience_range=payload.experience_range,
        education_requirement=payload.education_requirement,
    )
    if not use_ai or not is_ai_configured(settings):
        return {"text": fallback, "source": "template"}

    prompt = (
        "Write an engaging, concise LinkedIn hiring post for the job opening below.\n"
        "Include role title, short summary, experience, top required skills, nice-to-have skills, "
        "a clear call-to-action to apply, and 4 relevant hashtags. Plain text only (no markdown fences), max 1500 characters.\n\n"
        f"Role: {payload.title}\n"
        f"Experience: {payload.experience_range} ({payload.min_experience_years}+ yrs)\n"
        f"Education: {payload.education_requirement}\n"
        f"Required Skills: {', '.join(_clean_skill_list(payload.required_skills))}\n"
        f"Optional Skills: {', '.join(_clean_skill_list(payload.optional_skills)) or 'None'}\n"
        f"Description: {payload.description}\n"
    )
    try:
        generated = _call_ai_text(
            "You write crisp, authentic LinkedIn recruiting announcements for engineering and enterprise teams.",
            prompt,
        ).strip()
        if generated:
            return {"text": generated[:2800], "source": settings.active_ai_provider}
    except Exception:
        pass
    return {"text": fallback, "source": "template"}


def publish_job_to_linkedin(
    organization_id: str,
    user_id: str | None,
    job_id: str,
    custom_text: str | None = None,
) -> dict[str, Any]:
    """Publish a job announcement to the connected LinkedIn account and persist URN/URL."""
    init_db()
    conn = get_oauth_connection(user_id, "linkedin") if user_id else None
    if not conn:
        conn = find_oauth_connection_for_org(organization_id, "linkedin")
    if not conn or not conn.get("access_token"):
        raise ValueError(
            "LinkedIn is not connected. Open Connected Apps and connect LinkedIn first."
        )

    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")
        post_text = (custom_text or "").strip() or build_default_linkedin_post_text(
            title=job.title,
            description=job.description,
            required_skills=job.required_skills or [],
            optional_skills=job.optional_skills or [],
            experience_range=job.experience_range,
            education_requirement=job.education_requirement,
        )

    published = publish_linkedin_member_post(conn["access_token"], post_text)

    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")
        job.linkedin_post_urn = published["post_urn"]
        job.linkedin_post_url = published["post_url"]
        job.linkedin_post_text = post_text
        job.linkedin_posted_at = utc_now()
        job.updated_at = utc_now()
        db.flush()
        return _serialize_job(job)


def update_job(
    organization_id: str,
    job_id: str,
    payload: RecruitmentJobPayload,
) -> dict[str, Any]:
    """Update HR job setup and rubric weights."""
    init_db()
    if payload.review_threshold >= payload.shortlist_threshold:
        raise ValueError("Review threshold must be lower than shortlist threshold.")
    weights = _validate_weights(payload.weights)
    req_skills = _clean_skill_list(payload.required_skills)
    opt_skills = _clean_skill_list(payload.optional_skills)
    if not req_skills:
        raise ValueError("Enter at least one required skill.")

    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")
        job.title = payload.title.strip()
        job.description = payload.description.strip()
        job.required_skills = req_skills
        job.optional_skills = opt_skills
        job.experience_range = payload.experience_range.strip() or "1-3 years"
        job.min_experience_years = payload.min_experience_years
        job.education_requirement = payload.education_requirement.strip() or "B.Tech or equivalent"
        job.email_filter_query = payload.email_filter_query.strip()
        job.weights_json = weights
        job.shortlist_threshold = payload.shortlist_threshold
        job.review_threshold = payload.review_threshold
        job.updated_at = utc_now()
        db.flush()
        return _serialize_job(job)


def list_jobs(
    organization_id: str,
    include_archived: bool = True,
) -> list[dict[str, Any]]:
    """Return HR jobs ordered newest first with independent per-job candidate stats."""
    init_db()
    with get_db() as db:
        query = db.query(RecruitmentJob).filter(
            RecruitmentJob.organization_id == organization_id
        )
        if not include_archived:
            query = query.filter(RecruitmentJob.is_active.is_(True))
        jobs = query.order_by(RecruitmentJob.created_at.desc()).all()
        items: list[dict[str, Any]] = []
        for job in jobs:
            data = _serialize_job(job)
            evals = (
                db.query(CandidateEvaluation)
                .filter(CandidateEvaluation.job_id == job.id)
                .all()
            )
            cand_count = (
                db.query(CandidateProfile.id)
                .filter(CandidateProfile.job_id == job.id)
                .count()
            )
            data["stats"] = _compute_job_stats(cand_count, evals)
            items.append(data)
        return items


def set_job_archive_state(
    organization_id: str,
    job_id: str,
    archived: bool,
) -> dict[str, Any]:
    """Archive or restore a job without deleting any candidates or evaluation history."""
    init_db()
    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")
        job.is_active = not archived
        job.updated_at = utc_now()
        db.flush()
        data = _serialize_job(job)
        evals = (
            db.query(CandidateEvaluation)
            .filter(CandidateEvaluation.job_id == job.id)
            .all()
        )
        cand_count = (
            db.query(CandidateProfile.id)
            .filter(CandidateProfile.job_id == job.id)
            .count()
        )
        data["stats"] = _compute_job_stats(cand_count, evals)
        return data


def delete_job(
    organization_id: str,
    job_id: str,
) -> dict[str, Any]:
    """Permanently delete a specific job and its scoped candidate/RAG records."""
    init_db()
    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")
        rag_docs = (
            db.query(DocumentRecord)
            .filter(
                DocumentRecord.organization_id == organization_id,
                DocumentRecord.source_document_id.like(f"talent:{job.id}:%"),
            )
            .all()
        )
        for doc in rag_docs:
            db.delete(doc)
        db.delete(job)
        db.flush()
    return {"status": "deleted", "id": job_id}


def _compute_job_stats(
    candidate_count: int,
    evals: list[CandidateEvaluation],
) -> dict[str, Any]:
    deleted = sum(1 for e in evals if e.hr_status == "deleted")
    active_evals = [e for e in evals if e.hr_status != "deleted"]
    shortlisted = sum(1 for e in active_evals if e.hr_status == "shortlisted")
    review_required = sum(1 for e in active_evals if e.hr_status == "review_required")
    rejected = sum(1 for e in active_evals if e.hr_status == "rejected")
    pending = sum(1 for e in active_evals if e.hr_status == "pending_approval")
    reviewed = [
        e
        for e in active_evals
        if e.hr_status in {"shortlisted", "review_required", "rejected"}
    ]
    agreements = sum(1 for e in reviewed if e.hr_status == e.ai_recommendation)
    avg_score = (
        round(sum(e.overall_score for e in active_evals) / len(active_evals))
        if active_evals
        else 0
    )
    return {
        "total_candidates": max(0, candidate_count - deleted),
        "evaluated": len(active_evals),
        "pending_approval": pending,
        "shortlisted": shortlisted,
        "review_required": review_required,
        "rejected": rejected,
        "deleted": deleted,
        "average_score": avg_score,
        "reviewed_count": len(reviewed),
        "ai_human_agreement_rate": (
            round((agreements / len(reviewed)) * 100) if reviewed else None
        ),
    }


def list_candidates_for_job(organization_id: str, job_id: str) -> dict[str, Any]:
    """List job setup, candidates sorted by score, and Eval agreement summary."""
    init_db()
    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")

        cands = (
            db.query(CandidateProfile)
            .filter(
                CandidateProfile.job_id == job.id,
                CandidateProfile.organization_id == organization_id,
            )
            .order_by(CandidateProfile.created_at.desc())
            .all()
        )
        eval_rows = (
            db.query(CandidateEvaluation)
            .filter(
                CandidateEvaluation.job_id == job.id,
                CandidateEvaluation.organization_id == organization_id,
            )
            .all()
        )
        eval_by_cand = {e.candidate_id: e for e in eval_rows}
        stage_rows = (
            db.query(CandidateStage)
            .filter(
                CandidateStage.job_id == job.id,
                CandidateStage.organization_id == organization_id,
            )
            .all()
        )
        stage_by_cand = {s.candidate_id: s for s in stage_rows}
        act_rows = (
            db.query(CandidateActivity)
            .filter(
                CandidateActivity.job_id == job.id,
                CandidateActivity.organization_id == organization_id,
            )
            .order_by(CandidateActivity.created_at.desc())
            .all()
        )
        acts_by_cand: dict[str, list[CandidateActivity]] = {}
        for act in act_rows:
            acts_by_cand.setdefault(act.candidate_id, []).append(act)

        serialized = [
            _serialize_candidate(
                c,
                eval_by_cand.get(c.id),
                stage_by_cand.get(c.id),
                acts_by_cand.get(c.id, []),
            )
            for c in cands
        ]
        serialized.sort(
            key=lambda item: (item["evaluation"] or {}).get("overall_score", -1),
            reverse=True,
        )
        return {
            "job": _serialize_job(job),
            "stats": _compute_job_stats(len(cands), eval_rows),
            "candidates": serialized,
        }


def _fallback_extract_profile(filename: str, text: str) -> dict[str, Any]:
    email_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    phone_match = re.search(r"(?:\+?\d[\d\s\-()]{8,16}\d)", text)
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    fallback_name = Path(filename).stem.replace("_", " ").replace("-", " ").title()
    return {
        "name": first_line[:80] if 2 <= len(first_line.split()) <= 5 else fallback_name,
        "email": email_match.group(0) if email_match else None,
        "phone": phone_match.group(0).strip() if phone_match else None,
        "skills": [],
        "experience_years": None,
        "experience_summary": text[:500],
        "education": [],
        "projects": [],
        "certifications": [],
    }


def _extract_resume_and_profile(filename: str, raw_bytes: bytes) -> tuple[str, bool, dict[str, Any]]:
    """Step 3: Extract text from PDF/DOCX or run Gemini multimodal OCR on scanned files."""
    ext = Path(filename).suffix.lower()
    extracted_text = ""
    ocr_used = False

    if ext not in IMAGE_EXTENSIONS:
        try:
            pages = extract_text_pages_from_bytes(filename, raw_bytes)
            extracted_text = "\n\n".join(text for text, _ in pages if text).strip()
        except Exception:
            extracted_text = ""

    needs_ocr = ext in IMAGE_EXTENSIONS or (ext == ".pdf" and len(extracted_text) < 80)

    if needs_ocr and _ai_configured():
        ocr_used = True
        mime_type = (
            mimetypes.guess_type(filename)[0]
            or ("application/pdf" if ext == ".pdf" else "image/png")
        )
        prompt = (
            "Perform accurate OCR on this resume document and return strictly valid JSON with keys: "
            '"ocr_text" (full plain text transcription of the resume), '
            '"name" (candidate full name), '
            '"email" (email or null), '
            '"phone" (phone number or null), '
            '"skills" (array of concise technical skill strings), '
            '"experience_years" (number of total years of work experience or null), '
            '"experience_summary" (2-3 sentence summary of roles & companies), '
            '"education" (array of degree/university strings), '
            '"projects" (array of concise project summaries), '
            '"certifications" (array of certifications).'
        )
        parsed = _call_ai_json(prompt, inline_bytes=raw_bytes, mime_type=mime_type)
        full_text = str(parsed.get("ocr_text") or "").strip() or extracted_text
        return full_text, ocr_used, parsed

    if not extracted_text:
        raise ValueError(
            f"Could not extract readable text from '{filename}'. Upload a text-based PDF/DOCX/TXT resume."
        )

    if _ai_configured():
        prompt = (
            "Extract structured candidate information strictly from the resume text below. "
            "Do not invent skills or experience not present in the resume. Return strictly valid JSON with keys: "
            '"name", "email", "phone", "skills" (array of strings), '
            '"experience_years" (number or null), "experience_summary" (string), '
            '"education" (array of strings), "projects" (array of strings), "certifications" (array of strings).\n\n'
            f"RESUME TEXT ({filename}):\n{extracted_text[:28000]}"
        )
        try:
            parsed = _call_ai_json(prompt)
            return extracted_text, ocr_used, parsed
        except Exception:
            return extracted_text, ocr_used, _fallback_extract_profile(filename, extracted_text)

    return extracted_text, ocr_used, _fallback_extract_profile(filename, extracted_text)


def _build_rubric_slots(job: RecruitmentJob) -> list[dict[str, Any]]:
    """Build explicit evaluation slots summing exactly to 100 based on HR setup."""
    weights = job.weights_json or {
        "technical_skills": 45,
        "experience": 20,
        "projects": 20,
        "education": 15,
    }
    tech_total = int(weights.get("technical_skills", 45))
    exp_weight = int(weights.get("experience", 20))
    proj_weight = int(weights.get("projects", 20))
    edu_weight = int(weights.get("education", 15))

    req_skills = [s.strip() for s in (job.required_skills or []) if s.strip()]
    opt_skills = [s.strip() for s in (job.optional_skills or []) if s.strip()]

    slots: list[dict[str, Any]] = []
    if req_skills and tech_total > 0:
        skill_groups = list(req_skills)
        if opt_skills and tech_total >= (len(req_skills) + 1) * 3:
            skill_groups.append("Optional Skills (" + ", ".join(opt_skills[:4]) + ")")
        base = tech_total // len(skill_groups)
        rem = tech_total % len(skill_groups)
        for idx, label in enumerate(skill_groups):
            pts = base + (1 if idx < rem else 0)
            if pts > 0:
                slots.append(
                    {
                        "criterion": label,
                        "max_score": pts,
                        "target": f"Proficiency and evidence for {label}",
                    }
                )
    elif tech_total > 0:
        slots.append(
            {
                "criterion": "Technical Skills",
                "max_score": tech_total,
                "target": ", ".join(req_skills + opt_skills) or "Role technical skills",
            }
        )

    if exp_weight > 0:
        slots.append(
            {
                "criterion": "Experience",
                "max_score": exp_weight,
                "target": f"Target {job.experience_range} ({job.min_experience_years}+ years)",
            }
        )
    if proj_weight > 0:
        slots.append(
            {
                "criterion": "Projects",
                "max_score": proj_weight,
                "target": "Relevant hands-on projects matching job responsibilities",
            }
        )
    if edu_weight > 0:
        slots.append(
            {
                "criterion": "Education",
                "max_score": edu_weight,
                "target": job.education_requirement,
            }
        )
    return slots


def _verify_groundedness(
    breakdown: list[dict[str, Any]],
    matched_skills: list[str],
    resume_text: str,
) -> tuple[bool, list[str]]:
    """Lightweight anti-hallucination eval checking claims appear in resume text."""
    lowered_text = resume_text.lower()
    verified_skills: list[str] = []
    for skill in matched_skills:
        tokens = [t for t in re.split(r"[\s/,+]+", skill.lower()) if len(t) >= 2]
        if any(tok in lowered_text for tok in tokens) or skill.lower() in lowered_text:
            verified_skills.append(skill)

    evidence_present = all(
        bool(str(row.get("evidence") or "").strip())
        for row in breakdown
        if int(row.get("score", 0)) > 0
    )
    return evidence_present, verified_skills


def _extracted_profile_corpus(cand: CandidateProfile) -> str:
    """Build grounded evaluation/chat text strictly from retained extracted candidate fields."""
    parts = [
        f"Name: {cand.name}",
        f"Skills: {', '.join(cand.skills or [])}" if cand.skills else "",
        f"Experience ({cand.experience_years} yrs): {cand.experience_summary}"
        if cand.experience_summary or cand.experience_years is not None
        else "",
        f"Education: {'; '.join(cand.education or [])}" if cand.education else "",
        f"Projects: {'; '.join(cand.projects or [])}" if cand.projects else "",
        f"Certifications: {'; '.join(cand.certifications or [])}" if cand.certifications else "",
    ]
    return "\n".join(p for p in parts if p)


def _heuristic_rubric_eval(
    job: RecruitmentJob,
    cand: CandidateProfile,
    slots: list[dict[str, Any]],
    fallback_reason: str | None = None,
    corpus_text: str | None = None,
) -> tuple[list[dict[str, Any]], list[str], list[str], str]:
    """Deterministic fallback evaluator when AI provider is unconfigured or unavailable."""
    req_skills = job.required_skills or []
    opt_skills = job.optional_skills or []
    lower_resume = (corpus_text or _extracted_profile_corpus(cand)).lower()
    breakdown: list[dict[str, Any]] = []

    for slot in slots:
        crit = slot["criterion"]
        max_pts = int(slot["max_score"])
        tokens = [t for t in re.split(r"[\s/,+()]+", crit.lower()) if len(t) >= 2]
        hit = crit.lower() in lower_resume or any(tok in lower_resume for tok in tokens)
        score = round(max_pts * 0.85) if hit else round(max_pts * 0.35)
        breakdown.append(
            {
                "criterion": crit,
                "score": score,
                "max_score": max_pts,
                "evidence": (
                    f"Matched '{crit}' in extracted candidate profile"
                    if hit
                    else "Not explicitly matched via deterministic keyword pass"
                ),
                "missing": "None" if hit else f"Missing explicit evidence for {crit}",
            }
        )
    matched_req = [s for s in req_skills if s.lower() in lower_resume]
    matched_opt = [s for s in opt_skills if s.lower() in lower_resume]
    suffix = f" ({fallback_reason})" if fallback_reason else ""
    summary = f"Evaluated {cand.name} against {job.title} rubric.{suffix}"
    return breakdown, matched_req, matched_opt, summary


def _evaluate_candidate_row(
    job: RecruitmentJob,
    cand: CandidateProfile,
    transient_resume_text: str | None = None,
) -> CandidateEvaluation:
    """Step 4: Score a candidate profile against HR rubric weights with evidence citations."""
    slots = _build_rubric_slots(job)
    req_skills = job.required_skills or []
    opt_skills = job.optional_skills or []
    eval_corpus = (transient_resume_text or "").strip() or _extracted_profile_corpus(cand)

    breakdown: list[dict[str, Any]] = []
    matched_req: list[str] = []
    missing_req: list[str] = []
    matched_opt: list[str] = []
    summary = ""

    if _ai_configured():
        prompt = (
            "You are a strict AI recruitment rubric evaluator. Evaluate the candidate ONLY using facts "
            "explicitly present in the extracted profile and document context below. Never invent skills or experience.\n\n"
            f"JOB TITLE: {job.title}\n"
            f"JOB DESCRIPTION: {job.description or 'N/A'}\n"
            f"REQUIRED SKILLS: {', '.join(req_skills)}\n"
            f"OPTIONAL SKILLS: {', '.join(opt_skills)}\n"
            f"EXPERIENCE REQUIREMENT: {job.experience_range}\n"
            f"EDUCATION REQUIREMENT: {job.education_requirement}\n\n"
            "RUBRIC SLOTS TO SCORE (return one item per slot in exact order, keeping criterion and max_score identical):\n"
            f"{json.dumps(slots, indent=2)}\n\n"
            "EXTRACTED PROFILE:\n"
            f"{json.dumps({'name': cand.name, 'skills': cand.skills, 'experience_years': cand.experience_years, 'experience_summary': cand.experience_summary, 'education': cand.education, 'projects': cand.projects, 'certifications': cand.certifications}, indent=2)}\n\n"
            f"EXTRACTED DOCUMENT CONTEXT:\n{eval_corpus[:24000]}\n\n"
            "Return strictly valid JSON with keys:\n"
            '- "criteria_breakdown": array of {"criterion": str, "score": int, "max_score": int, "evidence": str, "missing": str}\n'
            '- "matched_required_skills": array of strings from REQUIRED SKILLS found in candidate profile\n'
            '- "missing_required_skills": array of strings from REQUIRED SKILLS not evidenced\n'
            '- "matched_optional_skills": array of strings from OPTIONAL SKILLS found\n'
            '- "summary": concise 2-sentence assessment highlighting strengths and missing requirements.'
        )
        try:
            raw_eval = _call_ai_json(prompt)
            raw_rows = raw_eval.get("criteria_breakdown") or []
            by_name = {
                str(r.get("criterion", "")).strip().lower(): r for r in raw_rows if isinstance(r, dict)
            }
            for idx, slot in enumerate(slots):
                matched_row = (
                    raw_rows[idx]
                    if idx < len(raw_rows) and isinstance(raw_rows[idx], dict)
                    else by_name.get(slot["criterion"].lower(), {})
                )
                max_pts = int(slot["max_score"])
                try:
                    score = int(round(float(matched_row.get("score", 0))))
                except (TypeError, ValueError):
                    score = 0
                score = max(0, min(max_pts, score))
                breakdown.append(
                    {
                        "criterion": slot["criterion"],
                        "score": score,
                        "max_score": max_pts,
                        "evidence": str(matched_row.get("evidence") or "Not explicitly cited").strip(),
                        "missing": str(matched_row.get("missing") or "None").strip(),
                    }
                )
            matched_req = _clean_skill_list([str(s) for s in (raw_eval.get("matched_required_skills") or [])])
            matched_opt = _clean_skill_list([str(s) for s in (raw_eval.get("matched_optional_skills") or [])])
            summary = str(raw_eval.get("summary") or "").strip()
        except Exception:
            breakdown, matched_req, matched_opt, summary = _heuristic_rubric_eval(
                job,
                cand,
                slots,
                fallback_reason="deterministic rubric fallback used after AI provider error",
                corpus_text=eval_corpus,
            )
    else:
        breakdown, matched_req, matched_opt, summary = _heuristic_rubric_eval(
            job, cand, slots, corpus_text=eval_corpus
        )

    groundedness_ok, verified_req = _verify_groundedness(breakdown, matched_req, eval_corpus)
    matched_set = {s.lower() for s in verified_req}
    missing_req = [s for s in req_skills if s.lower() not in matched_set]
    overall_score = max(0, min(100, sum(int(row["score"]) for row in breakdown)))

    if overall_score >= job.shortlist_threshold:
        ai_rec = "shortlisted"
    elif overall_score >= job.review_threshold:
        ai_rec = "review_required"
    else:
        ai_rec = "rejected"

    cand.pipeline_stage = "evaluated"
    cand.updated_at = utc_now()

    return CandidateEvaluation(
        id=f"eval_{secrets.token_hex(8)}",
        organization_id=cand.organization_id,
        job_id=job.id,
        candidate_id=cand.id,
        overall_score=overall_score,
        ai_recommendation=ai_rec,
        criteria_breakdown=breakdown,
        matched_required_skills=verified_req,
        missing_required_skills=missing_req,
        matched_optional_skills=matched_opt,
        summary=summary,
        groundedness_passed=groundedness_ok,
        hr_status="pending_approval",
    )


def _persist_candidate_and_evaluate(
    db,
    job: RecruitmentJob,
    user_id: str,
    source_type: str,
    filename: str,
    raw_bytes: bytes,
    source_message_id: str | None = None,
    source_sender: str | None = None,
    source_subject: str | None = None,
) -> tuple[CandidateProfile, CandidateEvaluation, bool]:
    """Deduplicate, extract/OCR, save candidate, index into pgvector, and evaluate."""
    content_hash = hashlib.sha256(raw_bytes).hexdigest()
    existing = (
        db.query(CandidateProfile)
        .filter(
            CandidateProfile.job_id == job.id,
            CandidateProfile.content_hash == content_hash,
        )
        .one_or_none()
    )
    if existing:
        existing_eval = (
            db.query(CandidateEvaluation)
            .filter(
                CandidateEvaluation.job_id == job.id,
                CandidateEvaluation.candidate_id == existing.id,
            )
            .one_or_none()
        )
        if not existing_eval:
            existing_eval = _evaluate_candidate_row(job, existing)
            db.add(existing_eval)
            db.flush()
            return existing, existing_eval, True

        # If a candidate was previously soft-deleted (hr_status == "deleted"),
        # re-uploading or re-scanning their file restores & re-evaluates extracted info only.
        if existing_eval.hr_status == "deleted":
            temp_text, _, fresh_profile = _extract_resume_and_profile(filename, raw_bytes)
            try:
                existing.name = str(fresh_profile.get("name") or existing.name or "Candidate").strip()[:255]
                if fresh_profile.get("email"):
                    existing.email = str(fresh_profile.get("email")).strip()[:255]
                if fresh_profile.get("phone"):
                    existing.phone = str(fresh_profile.get("phone")).strip()[:64]
                if fresh_profile.get("skills"):
                    existing.skills = [str(s).strip() for s in fresh_profile["skills"] if str(s).strip()]
                if fresh_profile.get("experience_summary"):
                    existing.experience_summary = str(fresh_profile["experience_summary"]).strip()
                if fresh_profile.get("education"):
                    existing.education = [str(e).strip() for e in fresh_profile["education"] if str(e).strip()]
                if fresh_profile.get("projects"):
                    existing.projects = [str(p).strip() for p in fresh_profile["projects"] if str(p).strip()]
                if fresh_profile.get("certifications"):
                    existing.certifications = [str(c).strip() for c in fresh_profile["certifications"] if str(c).strip()]

                refreshed_eval = _evaluate_candidate_row(job, existing, transient_resume_text=temp_text)
                existing_eval.overall_score = refreshed_eval.overall_score
                existing_eval.ai_recommendation = refreshed_eval.ai_recommendation
                existing_eval.criteria_breakdown = refreshed_eval.criteria_breakdown
                existing_eval.matched_required_skills = refreshed_eval.matched_required_skills
                existing_eval.missing_required_skills = refreshed_eval.missing_required_skills
                existing_eval.matched_optional_skills = refreshed_eval.matched_optional_skills
                existing_eval.summary = refreshed_eval.summary
                existing_eval.groundedness_passed = refreshed_eval.groundedness_passed
                existing_eval.hr_status = "pending_approval"
                existing_eval.hr_notes = None
                existing_eval.reviewed_by = None
                existing_eval.reviewed_at = None
                existing_eval.evaluated_at = utc_now()
                existing_eval.updated_at = utc_now()
                existing.source_type = source_type
                existing.source_subject = None
                existing.resume_filename = ""
                existing.resume_text = ""
                existing.updated_at = utc_now()
                _log_candidate_activity(
                    db=db,
                    organization_id=job.organization_id,
                    job_id=job.id,
                    candidate_id=existing.id,
                    actor_user_id=user_id,
                    actor_name=user_id,
                    activity_type="candidate_restored",
                    summary=f"Restored and re-evaluated candidate profile via {source_type} (temporary document discarded).",
                    metadata={"source_type": source_type},
                )
                db.flush()
                return existing, existing_eval, True
            finally:
                temp_text = ""
                raw_bytes = b""

        return existing, existing_eval, False

    resume_text = ""
    try:
        resume_text, ocr_used, profile = _extract_resume_and_profile(filename, raw_bytes)
        try:
            exp_years = (
                float(profile["experience_years"])
                if profile.get("experience_years") is not None
                else None
            )
        except (TypeError, ValueError):
            exp_years = None

        cand = CandidateProfile(
            id=f"cand_{secrets.token_hex(8)}",
            organization_id=job.organization_id,
            job_id=job.id,
            owner_id=user_id,
            source_type=source_type,
            source_message_id=source_message_id,
            source_sender=source_sender,
            source_subject=None,
            resume_filename="",
            content_hash=content_hash,
            ocr_used=ocr_used,
            pipeline_stage="extracted",
            name=str(profile.get("name") or "Unknown Candidate").strip()[:255],
            email=str(profile.get("email")).strip()[:255] if profile.get("email") else None,
            phone=str(profile.get("phone")).strip()[:64] if profile.get("phone") else None,
            skills=[str(s).strip() for s in (profile.get("skills") or []) if str(s).strip()],
            experience_years=exp_years,
            experience_summary=str(profile.get("experience_summary") or "").strip(),
            education=[str(e).strip() for e in (profile.get("education") or []) if str(e).strip()],
            projects=[str(p).strip() for p in (profile.get("projects") or []) if str(p).strip()],
            certifications=[str(c).strip() for c in (profile.get("certifications") or []) if str(c).strip()],
            resume_text="",
        )
        db.add(cand)
        db.flush()

        ev = _evaluate_candidate_row(job, cand, transient_resume_text=resume_text)
        db.add(ev)
        db.flush()
        return cand, ev, True
    finally:
        # Never retain original resume text or file bytes after extraction & evaluation.
        resume_text = ""
        raw_bytes = b""


def ingest_resume_upload_for_job(
    organization_id: str,
    user_id: str,
    job_id: str,
    filename: str,
    raw_bytes: bytes,
) -> dict[str, Any]:
    """Step 2b: Temporarily process resume, extract/evaluate info, and discard original file."""
    init_db()
    ext = Path(filename).suffix.lower()
    if ext not in RESUME_EXTENSIONS:
        raise ValueError(
            f"Unsupported resume file '{filename}'. Supported: PDF, DOCX, TXT, PNG, JPG."
        )

    try:
        with get_db() as db:
            job = (
                db.query(RecruitmentJob)
                .filter(
                    RecruitmentJob.id == job_id,
                    RecruitmentJob.organization_id == organization_id,
                )
                .one_or_none()
            )
            if not job:
                raise LookupError("Job not found.")

            cand, ev, created = _persist_candidate_and_evaluate(
                db=db,
                job=job,
                user_id=user_id,
                source_type="upload",
                filename=filename,
                raw_bytes=raw_bytes,
                source_subject=None,
            )
            cand_data = _serialize_candidate(cand, ev)
        return {"created": created, "candidate": cand_data}
    finally:
        raw_bytes = b""


_NON_RESUME_KEYWORDS = (
    "invoice",
    "ticket",
    "receipt",
    "tax",
    "pitch deck",
    "pitch_deck",
    "newsletter",
    "partnership",
    "assignment",
)


def _looks_like_resume_email_attachment(
    filename: str,
    subject: str,
    raw_bytes: bytes,
    custom_filter: bool = False,
) -> bool:
    """Filter out newsletter icons, invoices, tickets, and unrelated non-resume files."""
    ext = Path(filename).suffix.lower()
    if ext not in RESUME_EXTENSIONS:
        return False

    lower_name = filename.lower()
    lower_subj = subject.lower()

    # Skip small/icon images (social footer icons in newsletters)
    if ext in IMAGE_EXTENSIONS:
        if len(raw_bytes) < 25_000:
            return False
        if not any(kw in lower_name or kw in lower_subj for kw in ("resume", "cv", "candidate", "application")):
            return False

    if not custom_filter:
        if any(bad in lower_name or bad in lower_subj for bad in _NON_RESUME_KEYWORDS):
            if not any(good in lower_name or good in lower_subj for good in ("resume", "cv", "curriculum vitae")):
                return False

    return True


def _process_email_batch(
    organization_id: str,
    user_id: str,
    job_id: str,
    source_type: str,
    items: list[dict[str, Any]],
    custom_filter: bool = False,
) -> dict[str, Any]:
    """Persist email resume attachments, run OCR/Rubric Evals, and index into pgvector."""
    imported = 0
    duplicates = 0
    errors: list[str] = []
    created_candidates: list[dict[str, Any]] = []

    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")

        for msg in items:
            msg_id = msg.get("id")
            sender = str(msg.get("sender") or "")[:255]
            subject = str(msg.get("subject") or "(No Subject)")[:512]
            for att in msg.get("attachments") or []:
                att_name = att["filename"]
                raw_bytes = att["bytes"]
                att["bytes"] = b""
                if not _looks_like_resume_email_attachment(
                    att_name, subject, raw_bytes, custom_filter=custom_filter
                ):
                    raw_bytes = b""
                    continue
                try:
                    with db.begin_nested():
                        cand, ev, created = _persist_candidate_and_evaluate(
                            db=db,
                            job=job,
                            user_id=user_id,
                            source_type=source_type,
                            filename=att_name,
                            raw_bytes=raw_bytes,
                            source_message_id=msg_id,
                            source_sender=sender,
                            source_subject=None,
                        )
                    if created:
                        imported += 1
                        created_candidates.append(_serialize_candidate(cand, ev))
                    else:
                        duplicates += 1
                except Exception as exc:
                    errors.append(f"{att_name}: {exc}")
                finally:
                    raw_bytes = b""

    return {
        "status": "ok",
        "messages_scanned": len(items),
        "imported": imported,
        "duplicates_skipped": duplicates,
        "errors": errors,
        "candidates": created_candidates,
    }


def _resolve_date_bounds(
    window: str = "7d",
    start_date: str | None = None,
    end_date: str | None = None,
    tz_offset_minutes: int | None = None,
) -> tuple[str, str | None, str | None]:
    """Build exact Gmail epoch date query and ISO UTC bounds for 1d/7d/30d/custom filters.

    `tz_offset_minutes` matches JS `Date.prototype.getTimezoneOffset()` (UTC - local, in minutes),
    e.g. `-330` for IST (`UTC+05:30`).
    """
    norm = (window or "7d").strip().lower()
    now_utc = datetime.now(timezone.utc)
    offset = timedelta(minutes=-(tz_offset_minutes or 0))
    local_tz = timezone(offset)

    day_counts = {
        "1d": 1,
        "day": 1,
        "today": 1,
        "7d": 7,
        "week": 7,
        "30d": 30,
        "month": 30,
    }
    if norm in day_counts:
        start_dt = now_utc - timedelta(days=day_counts[norm])
        after_epoch = int(start_dt.timestamp())
        return f"after:{after_epoch}", start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), None

    if norm == "custom":
        if not start_date and not end_date:
            raise ValueError("Select at least a start or end date for Custom dates filter.")
        gmail_parts: list[str] = []
        start_iso: str | None = None
        end_iso: str | None = None
        sd: date | None = None
        ed: date | None = None

        if start_date and start_date.strip():
            try:
                sd = date.fromisoformat(start_date.strip())
            except ValueError as exc:
                raise ValueError("Invalid start_date format. Use YYYY-MM-DD.") from exc
            local_start = datetime(sd.year, sd.month, sd.day, 0, 0, 0, tzinfo=local_tz)
            utc_start = local_start.astimezone(timezone.utc)
            gmail_parts.append(f"after:{int(utc_start.timestamp())}")
            start_iso = utc_start.strftime("%Y-%m-%dT%H:%M:%SZ")

        if end_date and end_date.strip():
            try:
                ed = date.fromisoformat(end_date.strip())
            except ValueError as exc:
                raise ValueError("Invalid end_date format. Use YYYY-MM-DD.") from exc
            local_end_next = datetime(
                ed.year, ed.month, ed.day, 0, 0, 0, tzinfo=local_tz
            ) + timedelta(days=1)
            utc_end = local_end_next.astimezone(timezone.utc)
            gmail_parts.append(f"before:{int(utc_end.timestamp())}")
            end_iso = utc_end.strftime("%Y-%m-%dT%H:%M:%SZ")

        if sd and ed and sd > ed:
            raise ValueError("Start date cannot be after end date.")
        return " ".join(gmail_parts), start_iso, end_iso

    return "", None, None


def sync_resumes_from_gmail(
    organization_id: str,
    user_id: str,
    job_id: str,
    limit: int = 25,
    window: str = "7d",
    start_date: str | None = None,
    end_date: str | None = None,
    tz_offset_minutes: int | None = None,
) -> dict[str, Any]:
    """Step 2a: Scan connected Gmail mailbox for PDF/DOCX/scanned resumes within date window."""
    init_db()
    gmail_date_clause, _, _ = _resolve_date_bounds(
        window, start_date, end_date, tz_offset_minutes=tz_offset_minutes
    )
    conn = get_oauth_connection(user_id, "gmail")
    if not conn or not conn.get("access_token"):
        raise PermissionError(
            "Gmail is not connected yet. Connect Gmail under Connected Apps first."
        )
    granted = str(conn.get("scopes") or "")
    if granted and "gmail.readonly" not in granted:
        raise PermissionError(
            "Gmail read permission (gmail.readonly) was not granted. Disconnect Gmail in Connected Apps and reconnect, making sure to check 'View your email messages and settings'."
        )

    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")
        filter_q = (job.email_filter_query or "").strip()

    creds = build_google_credentials(
        user_id=user_id,
        organization_id=organization_id,
        provider="gmail",
        connection=conn,
    )
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    base_q = (
        f"has:attachment ({filter_q})"
        if filter_q
        else 'has:attachment (resume OR cv OR "curriculum vitae" OR application OR "applying for" OR candidate OR profile OR filename:resume OR filename:cv OR ((filename:pdf OR filename:docx) -subject:(invoice OR receipt OR statement OR ticket)))'
    )
    gmail_q = f"{base_q} {gmail_date_clause}".strip()
    try:
        list_res = (
            service.users()
            .messages()
            .list(userId="me", q=gmail_q, maxResults=min(limit, 50))
            .execute()
        )
    except HttpError as exc:
        status_code = getattr(getattr(exc, "resp", None), "status", None)
        err_text = str(exc)
        if "accessNotConfigured" in err_text or "has not been used in project" in err_text:
            raise PermissionError(
                "Gmail API is disabled in your Google Cloud project. Enable Gmail API in Google Cloud Console and retry after ~1 minute."
            ) from exc
        if status_code in {401, 403}:
            raise PermissionError(
                "Gmail permission was denied or expired. Disconnect Gmail in Connected Apps and reconnect, checking 'View your email messages and settings'."
            ) from exc
        raise RuntimeError(f"Gmail API error: {exc}") from exc
    msg_refs = list_res.get("messages") or []

    batch: list[dict[str, Any]] = []
    for ref in msg_refs:
        msg_id = ref.get("id")
        if not msg_id:
            continue
        msg = (
            service.users()
            .messages()
            .get(userId="me", id=msg_id, format="full")
            .execute()
        )
        headers = {
            (h.get("name") or "").lower(): h.get("value") or ""
            for h in ((msg.get("payload") or {}).get("headers") or [])
        }
        attachments: list[dict[str, Any]] = []
        for att_ref in _collect_attachment_parts(msg.get("payload") or {}):
            att_name = att_ref["filename"]
            if Path(att_name).suffix.lower() not in RESUME_EXTENSIONS:
                continue
            try:
                att_res = (
                    service.users()
                    .messages()
                    .attachments()
                    .get(userId="me", messageId=msg_id, id=att_ref["attachment_id"])
                    .execute()
                )
                raw_data = att_res.get("data")
                if raw_data:
                    padded = raw_data + "=" * (-len(raw_data) % 4)
                    attachments.append(
                        {
                            "filename": att_name,
                            "bytes": base64.urlsafe_b64decode(padded.encode("utf-8")),
                        }
                    )
            except Exception:
                continue

        batch.append(
            {
                "id": msg_id,
                "sender": headers.get("from", ""),
                "subject": headers.get("subject", "(No Subject)"),
                "attachments": attachments,
            }
        )

    return _process_email_batch(
        organization_id=organization_id,
        user_id=user_id,
        job_id=job_id,
        source_type="gmail",
        items=batch,
        custom_filter=bool(filter_q),
    )


def sync_resumes_from_outlook(
    organization_id: str,
    user_id: str,
    job_id: str,
    limit: int = 25,
    window: str = "7d",
    start_date: str | None = None,
    end_date: str | None = None,
    tz_offset_minutes: int | None = None,
) -> dict[str, Any]:
    """Step 2b: Scan connected Microsoft Outlook mailbox for PDF/DOCX/scanned resumes."""
    init_db()
    _, start_iso, end_iso = _resolve_date_bounds(
        window, start_date, end_date, tz_offset_minutes=tz_offset_minutes
    )
    conn = get_oauth_connection(user_id, "outlook")
    if not conn or not conn.get("access_token"):
        raise PermissionError(
            "Outlook is not connected yet. Connect Outlook under Connected Apps first."
        )

    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")
        filter_q = job.email_filter_query

    token = get_valid_outlook_token(
        user_id=user_id,
        organization_id=organization_id,
        connection=conn,
    )
    raw = fetch_outlook_messages(
        access_token=token,
        limit=min(limit, 50),
        only_with_attachments=not bool(filter_q),
        search_query=filter_q,
        start_iso=start_iso,
        end_iso=end_iso,
    )
    batch: list[dict[str, Any]] = []
    for msg in raw.get("messages") or []:
        sender_info = ((msg.get("from") or {}).get("emailAddress") or {})
        sender_name = sender_info.get("name") or ""
        sender_addr = sender_info.get("address") or ""
        sender = f"{sender_name} <{sender_addr}>".strip() if sender_name else sender_addr
        batch.append(
            {
                "id": msg.get("id"),
                "sender": sender,
                "subject": msg.get("subject") or "(No Subject)",
                "attachments": msg.get("_attachments") or [],
            }
        )

    return _process_email_batch(
        organization_id=organization_id,
        user_id=user_id,
        job_id=job_id,
        source_type="outlook",
        items=batch,
        custom_filter=bool(filter_q),
    )


def reevaluate_job_candidates(organization_id: str, job_id: str) -> dict[str, Any]:
    """Re-run Step 4 rubric evaluator for all candidates when HR changes skills/weights."""
    init_db()
    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")

        cands = (
            db.query(CandidateProfile)
            .filter(
                CandidateProfile.job_id == job.id,
                CandidateProfile.organization_id == organization_id,
            )
            .all()
        )
        updated_count = 0
        for cand in cands:
            fresh = _evaluate_candidate_row(job, cand)
            existing = (
                db.query(CandidateEvaluation)
                .filter(
                    CandidateEvaluation.job_id == job.id,
                    CandidateEvaluation.candidate_id == cand.id,
                )
                .one_or_none()
            )
            if existing:
                existing.overall_score = fresh.overall_score
                existing.ai_recommendation = fresh.ai_recommendation
                existing.criteria_breakdown = fresh.criteria_breakdown
                existing.matched_required_skills = fresh.matched_required_skills
                existing.missing_required_skills = fresh.missing_required_skills
                existing.matched_optional_skills = fresh.matched_optional_skills
                existing.summary = fresh.summary
                existing.groundedness_passed = fresh.groundedness_passed
                existing.evaluated_at = utc_now()
                existing.updated_at = utc_now()
            else:
                db.add(fresh)
            updated_count += 1
        db.flush()
    return {"status": "ok", "reevaluated": updated_count}


def _get_candidate_bundle(
    db,
    organization_id: str,
    candidate_id: str,
) -> tuple[CandidateProfile, CandidateEvaluation | None, CandidateStage | None]:
    cand = (
        db.query(CandidateProfile)
        .filter(
            CandidateProfile.id == candidate_id,
            CandidateProfile.organization_id == organization_id,
        )
        .one_or_none()
    )
    if not cand:
        raise LookupError("Candidate not found.")
    ev = (
        db.query(CandidateEvaluation)
        .filter(
            CandidateEvaluation.candidate_id == candidate_id,
            CandidateEvaluation.organization_id == organization_id,
        )
        .one_or_none()
    )
    stage = (
        db.query(CandidateStage)
        .filter(
            CandidateStage.candidate_id == candidate_id,
            CandidateStage.job_id == cand.job_id,
            CandidateStage.organization_id == organization_id,
        )
        .one_or_none()
    )
    return cand, ev, stage


def _serialize_candidate_with_activities(
    db,
    cand: CandidateProfile,
    ev: CandidateEvaluation | None,
    stage: CandidateStage | None,
) -> dict[str, Any]:
    acts = (
        db.query(CandidateActivity)
        .filter(
            CandidateActivity.job_id == cand.job_id,
            CandidateActivity.candidate_id == cand.id,
            CandidateActivity.organization_id == cand.organization_id,
        )
        .order_by(CandidateActivity.created_at.desc())
        .all()
    )
    return _serialize_candidate(cand, ev, stage, acts)


def _get_or_create_stage(db, cand: CandidateProfile) -> CandidateStage:
    stage = (
        db.query(CandidateStage)
        .filter(
            CandidateStage.job_id == cand.job_id,
            CandidateStage.candidate_id == cand.id,
            CandidateStage.organization_id == cand.organization_id,
        )
        .one_or_none()
    )
    if stage:
        return stage
    stage = CandidateStage(
        id=f"stage_{secrets.token_hex(8)}",
        organization_id=cand.organization_id,
        job_id=cand.job_id,
        candidate_id=cand.id,
        call_status="not_yet_called",
        interview_status="not_scheduled",
    )
    db.add(stage)
    db.flush()
    return stage


def _parse_iso_datetime(raw: str) -> datetime:
    cleaned = raw.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid datetime format '{raw}'. Expected ISO 8601.") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _build_google_service(
    user_id: str,
    organization_id: str,
    api_name: str,
    api_version: str,
    required_scope_fragment: str,
    permission_label: str,
):
    candidate_providers = (
        ("google_calendar", "gmail") if api_name == "calendar" else ("gmail",)
    )
    selected_provider: str | None = None
    selected_conn: dict[str, Any] | None = None

    for provider in candidate_providers:
        conn = get_oauth_connection(user_id, provider)
        if not conn or not conn.get("access_token"):
            continue
        granted = str(conn.get("scopes") or "")
        if not granted or required_scope_fragment in granted:
            selected_provider = provider
            selected_conn = conn
            break
        if selected_conn is None:
            selected_provider = provider
            selected_conn = conn

    if not selected_conn or not selected_provider:
        target_label = "Google Calendar" if api_name == "calendar" else "Gmail"
        raise PermissionError(
            f"{target_label} is not connected yet. Connect {target_label} under Connected Apps first."
        )

    granted = str(selected_conn.get("scopes") or "")
    if granted and required_scope_fragment not in granted:
        app_label = "Google Calendar" if api_name == "calendar" else "Gmail"
        raise PermissionError(
            f"Missing Google scope ({permission_label}). Connect or reconnect {app_label} in Connected Apps and approve all requested permissions."
        )

    creds = build_google_credentials(
        user_id=user_id,
        organization_id=organization_id,
        provider=selected_provider,
        connection=selected_conn,
    )
    return build(api_name, api_version, credentials=creds, cache_discovery=False), selected_conn.get("account_label")


def submit_hr_decision(
    organization_id: str,
    user_id: str,
    candidate_id: str,
    payload: HRApprovalPayload,
    actor_name: str | None = None,
) -> dict[str, Any]:
    """Step 5: Human HR approval gate (AI cannot set final shortlist/rejection)."""
    init_db()
    with get_db() as db:
        cand, ev, stage = _get_candidate_bundle(db, organization_id, candidate_id)
        if not ev:
            raise LookupError("Evaluation not found for candidate.")

        ev.hr_status = payload.decision
        ev.hr_notes = payload.notes.strip() if payload.notes else None
        ev.reviewed_by = user_id
        ev.reviewed_at = utc_now()
        ev.updated_at = utc_now()
        # Business rule: shortlisting must NEVER auto-mark candidate as Called.
        if not stage:
            stage = _get_or_create_stage(db, cand)
        _log_candidate_activity(
            db=db,
            organization_id=organization_id,
            job_id=cand.job_id,
            candidate_id=cand.id,
            actor_user_id=user_id,
            actor_name=actor_name,
            activity_type="hr_decision",
            summary=f"HR set status to '{payload.decision.replace('_', ' ')}'.",
            metadata={"decision": payload.decision, "notes": ev.hr_notes},
        )
        db.flush()
        return _serialize_candidate_with_activities(db, cand, ev, stage)


def update_candidate_call_status(
    organization_id: str,
    user_id: str,
    candidate_id: str,
    payload: CallUpdatePayload,
    actor_name: str | None = None,
) -> dict[str, Any]:
    """Step 5b: HR manually records candidate calling status, timestamp, caller, and notes."""
    init_db()
    with get_db() as db:
        cand, ev, _ = _get_candidate_bundle(db, organization_id, candidate_id)
        stage = _get_or_create_stage(db, cand)
        stage.call_status = payload.call_status
        if payload.called_at:
            stage.called_at = _parse_iso_datetime(payload.called_at)
        elif payload.call_status != "not_yet_called" and not stage.called_at:
            stage.called_at = utc_now()
        elif payload.call_status == "not_yet_called":
            stage.called_at = None

        stage.call_notes = payload.call_notes.strip() if payload.call_notes else None
        stage.caller_name = (
            payload.caller_name.strip()
            if payload.caller_name and payload.caller_name.strip()
            else (actor_name or user_id)
        )
        stage.caller_user_id = user_id
        stage.updated_at = utc_now()

        # Business rule: maintain separate calling & interview statuses; never auto-schedule.
        _log_candidate_activity(
            db=db,
            organization_id=organization_id,
            job_id=cand.job_id,
            candidate_id=cand.id,
            actor_user_id=user_id,
            actor_name=stage.caller_name,
            activity_type="call_status_updated",
            summary=f"Call status updated to '{payload.call_status.replace('_', ' ')}' by {stage.caller_name}.",
            metadata={
                "call_status": stage.call_status,
                "called_at": stage.called_at.isoformat() if stage.called_at else None,
                "call_notes": stage.call_notes,
            },
        )
        db.flush()
        return _serialize_candidate_with_activities(db, cand, ev, stage)


def check_candidate_availability(
    organization_id: str,
    user_id: str,
    candidate_id: str,
    payload: AvailabilityCheckPayload,
    actor_name: str | None = None,
) -> dict[str, Any]:
    """Check interviewer availability in Google Calendar using Free/Busy API."""
    init_db()
    start_dt = _parse_iso_datetime(payload.start_time)
    end_dt = start_dt + timedelta(minutes=payload.duration_minutes)

    with get_db() as db:
        cand, _, _ = _get_candidate_bundle(db, organization_id, candidate_id)
        job_id = cand.job_id

    cal_service, account_email = _build_google_service(
        user_id=user_id,
        organization_id=organization_id,
        api_name="calendar",
        api_version="v3",
        required_scope_fragment="calendar",
        permission_label="Google Calendar",
    )

    calendars = _clean_skill_list(
        [e for e in payload.interviewer_emails if "@" in e] or ["primary"]
    )
    if account_email and "@" in account_email and account_email not in calendars and "primary" not in calendars:
        calendars.insert(0, account_email)

    try:
        fb_res = (
            cal_service.freebusy()
            .query(
                body={
                    "timeMin": start_dt.isoformat(),
                    "timeMax": end_dt.isoformat(),
                    "items": [{"id": cal_id} for cal_id in calendars],
                }
            )
            .execute()
        )
    except HttpError as exc:
        err_text = str(exc)
        if "accessNotConfigured" in err_text or "has not been used in project" in err_text:
            raise PermissionError(
                "Google Calendar API is disabled in your Google Cloud project. Enable Google Calendar API and retry."
            ) from exc
        if getattr(getattr(exc, "resp", None), "status", None) in {401, 403}:
            raise PermissionError(
                "Google Calendar permission denied. Reconnect Gmail & Calendar in Connected Apps and approve Calendar access."
            ) from exc
        raise RuntimeError(f"Google Calendar error: {exc}") from exc

    busy_slots: list[dict[str, str]] = []
    cal_map = fb_res.get("calendars") or {}
    for cal_id, info in cal_map.items():
        for slot in info.get("busy") or []:
            busy_slots.append(
                {
                    "calendar": cal_id,
                    "start": str(slot.get("start") or ""),
                    "end": str(slot.get("end") or ""),
                }
            )

    available = len(busy_slots) == 0
    with get_db() as db:
        _log_candidate_activity(
            db=db,
            organization_id=organization_id,
            job_id=job_id,
            candidate_id=candidate_id,
            actor_user_id=user_id,
            actor_name=actor_name,
            activity_type="availability_checked",
            summary=(
                f"Checked Calendar availability for {start_dt.isoformat()} ({len(busy_slots)} conflict(s))."
            ),
            metadata={
                "start": start_dt.isoformat(),
                "end": end_dt.isoformat(),
                "calendars": calendars,
                "available": available,
                "busy_slots": busy_slots,
            },
        )

    return {
        "available": available,
        "start_time": start_dt.isoformat(),
        "end_time": end_dt.isoformat(),
        "checked_calendars": calendars,
        "busy_slots": busy_slots,
    }


def schedule_candidate_interview(
    organization_id: str,
    user_id: str,
    candidate_id: str,
    payload: ScheduleInterviewPayload,
    actor_name: str | None = None,
) -> dict[str, Any]:
    """Step 5c: Enforce rules, create Google Calendar + Meet event, and email invite via Gmail."""
    init_db()
    start_dt = _parse_iso_datetime(payload.start_time)
    end_dt = start_dt + timedelta(minutes=payload.duration_minutes)

    with get_db() as db:
        cand, ev, stage = _get_candidate_bundle(db, organization_id, candidate_id)
        if not ev or ev.hr_status != "shortlisted":
            raise ValueError(
                "Only HR-shortlisted candidates can be scheduled for an interview."
            )
        if not stage or stage.call_status == "not_interested":
            raise ValueError(
                "Cannot schedule an interview for a candidate marked Not Interested."
            )
        if stage.call_status != "called":
            raise ValueError(
                "Candidate calling status must be marked 'Called' by HR before scheduling Google Meet."
            )
        job = db.get(RecruitmentJob, cand.job_id)
        if not job:
            raise LookupError("Associated job not found.")

        recipient_email = (payload.candidate_email or cand.email or "").strip()
        if not recipient_email or "@" not in recipient_email:
            raise ValueError(
                "Candidate email is required to send the Google Meet interview invitation."
            )
        job_title = job.title
        cand_name = cand.name
        existing_event_id = stage.calendar_event_id
        was_previously_scheduled = bool(
            stage.calendar_event_id and stage.interview_status != "not_scheduled"
        )

    cal_service, _ = _build_google_service(
        user_id=user_id,
        organization_id=organization_id,
        api_name="calendar",
        api_version="v3",
        required_scope_fragment="calendar.events",
        permission_label="Google Calendar events",
    )
    gmail_service, _ = _build_google_service(
        user_id=user_id,
        organization_id=organization_id,
        api_name="gmail",
        api_version="v1",
        required_scope_fragment="gmail.send",
        permission_label="Gmail Send",
    )

    interviewers = _clean_skill_list(
        [e for e in payload.interviewer_emails if "@" in e]
    )
    attendees = [{"email": recipient_email}] + [{"email": e} for e in interviewers]
    event_body: dict[str, Any] = {
        "summary": f"Interview: {cand_name} — {job_title}",
        "description": (
            f"Candidate interview for {job_title}.\n"
            + (f"Notes: {payload.notes.strip()}\n" if payload.notes else "")
        ),
        "start": {"dateTime": start_dt.isoformat()},
        "end": {"dateTime": end_dt.isoformat()},
        "attendees": attendees,
        "conferenceData": {
            "createRequest": {
                "requestId": f"meet-{secrets.token_hex(8)}",
                "conferenceSolutionKey": {"type": "hangoutsMeet"},
            }
        },
    }

    try:
        if existing_event_id:
            created_event = (
                cal_service.events()
                .patch(
                    calendarId="primary",
                    eventId=existing_event_id,
                    conferenceDataVersion=1,
                    sendUpdates="all",
                    body=event_body,
                )
                .execute()
            )
        else:
            created_event = (
                cal_service.events()
                .insert(
                    calendarId="primary",
                    conferenceDataVersion=1,
                    sendUpdates="all",
                    body=event_body,
                )
                .execute()
            )
    except HttpError as exc:
        err_text = str(exc)
        if "accessNotConfigured" in err_text or "has not been used in project" in err_text:
            raise PermissionError(
                "Google Calendar API is disabled in your Google Cloud project. Enable Google Calendar API and retry."
            ) from exc
        if getattr(getattr(exc, "resp", None), "status", None) in {401, 403}:
            raise PermissionError(
                "Google Calendar permission denied. Reconnect Gmail & Calendar in Connected Apps and allow Calendar event creation."
            ) from exc
        raise RuntimeError(f"Failed to create Google Calendar event: {exc}") from exc

    meet_url = created_event.get("hangoutLink") or ""
    if not meet_url:
        for ep in ((created_event.get("conferenceData") or {}).get("entryPoints") or []):
            if ep.get("entryPointType") == "video" and ep.get("uri"):
                meet_url = ep["uri"]
                break
    event_id = str(created_event.get("id") or "")
    event_html_link = str(created_event.get("htmlLink") or "")

    msg = EmailMessage()
    msg["To"] = recipient_email
    msg["Subject"] = (
        f"Rescheduled Interview: {job_title}"
        if was_previously_scheduled
        else f"Interview Invitation: {job_title}"
    )
    msg.set_content(
        f"Hi {cand_name},\n\n"
        f"You are invited to an interview for the {job_title} role.\n\n"
        f"Date & Time: {start_dt.isoformat()} ({payload.duration_minutes} minutes)\n"
        f"Google Meet Link: {meet_url or 'Attached in calendar invite'}\n"
        + (f"Interviewers: {', '.join(interviewers)}\n" if interviewers else "")
        + (f"\nNotes: {payload.notes.strip()}\n" if payload.notes else "")
        + "\nBest regards,\nHR & Hiring Team"
    )
    raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

    try:
        sent_msg = (
            gmail_service.users()
            .messages()
            .send(userId="me", body={"raw": raw_b64})
            .execute()
        )
    except HttpError as exc:
        if getattr(getattr(exc, "resp", None), "status", None) in {401, 403}:
            raise PermissionError(
                "Gmail Send permission denied. Reconnect Gmail & Calendar in Connected Apps and approve 'Send email on your behalf'."
            ) from exc
        raise RuntimeError(f"Calendar event created, but Gmail send failed: {exc}") from exc

    gmail_msg_id = str(sent_msg.get("id") or "")
    new_status: InterviewStatus = (
        "rescheduled" if was_previously_scheduled else "invitation_sent"
    )

    with get_db() as db:
        cand, ev, _ = _get_candidate_bundle(db, organization_id, candidate_id)
        stage = _get_or_create_stage(db, cand)
        stage.interview_status = new_status
        stage.scheduled_start = start_dt
        stage.scheduled_end = end_dt
        stage.interviewer_emails = interviewers
        stage.meet_url = meet_url
        stage.calendar_event_id = event_id
        stage.calendar_event_url = event_html_link or None
        stage.gmail_message_id = gmail_msg_id
        stage.updated_at = utc_now()

        _log_candidate_activity(
            db=db,
            organization_id=organization_id,
            job_id=cand.job_id,
            candidate_id=cand.id,
            actor_user_id=user_id,
            actor_name=actor_name,
            activity_type="interview_rescheduled" if was_previously_scheduled else "interview_scheduled",
            summary=(
                f"{'Rescheduled' if was_previously_scheduled else 'Scheduled'} Google Meet for {start_dt.isoformat()} and sent Gmail invitation to {recipient_email}."
            ),
            metadata={
                "interview_status": new_status,
                "meet_url": meet_url,
                "calendar_event_id": event_id,
                "calendar_event_url": event_html_link,
                "gmail_message_id": gmail_msg_id,
                "interviewer_emails": interviewers,
            },
        )
        db.flush()
        return _serialize_candidate_with_activities(db, cand, ev, stage)


def update_candidate_interview_status(
    organization_id: str,
    user_id: str,
    candidate_id: str,
    payload: InterviewStatusPayload,
    actor_name: str | None = None,
) -> dict[str, Any]:
    """Update interview progress status separately from calling status and log activity."""
    init_db()
    with get_db() as db:
        cand, ev, _ = _get_candidate_bundle(db, organization_id, candidate_id)
        stage = _get_or_create_stage(db, cand)
        stage.interview_status = payload.interview_status
        stage.updated_at = utc_now()

        _log_candidate_activity(
            db=db,
            organization_id=organization_id,
            job_id=cand.job_id,
            candidate_id=cand.id,
            actor_user_id=user_id,
            actor_name=actor_name,
            activity_type="interview_status_updated",
            summary=f"Interview status updated to '{payload.interview_status.replace('_', ' ')}'.",
            metadata={
                "interview_status": payload.interview_status,
                "notes": payload.notes,
            },
        )
        db.flush()
        return _serialize_candidate_with_activities(db, cand, ev, stage)


GOOGLE_CALENDAR_HOME_URL = "https://calendar.google.com/calendar/u/0/r"


def run_talent_op(operation):
    """Map domain exceptions from Talent operations into HTTP errors consistently."""
    try:
        return operation()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Talent pipeline error: {exc}") from exc


def build_google_calendar_booking_url(
    candidate_name: str,
    job_title: str,
    candidate_email: str | None = None,
    interviewer_emails: list[str] | None = None,
    start_time: str | None = None,
    duration_minutes: int = 45,
    notes: str | None = None,
    meet_url: str | None = None,
) -> str:
    """Build a Google Calendar event creation deep-link pre-filled with candidate interview details."""
    guests = _clean_skill_list(
        ([candidate_email] if candidate_email and "@" in candidate_email else [])
        + [e for e in (interviewer_emails or []) if "@" in e]
    )
    details_parts = [f"Candidate interview for {job_title}."]
    if meet_url:
        details_parts.append(f"Google Meet: {meet_url}")
    if notes and notes.strip():
        details_parts.append(f"Notes: {notes.strip()}")

    params: dict[str, str] = {
        "action": "TEMPLATE",
        "text": f"Interview: {candidate_name} — {job_title}",
        "details": "\n".join(details_parts),
    }
    if guests:
        params["add"] = ",".join(guests)
    if start_time and start_time.strip():
        start_dt = _parse_iso_datetime(start_time).astimezone(timezone.utc)
        end_dt = start_dt + timedelta(minutes=max(15, min(duration_minutes, 180)))
        params["dates"] = f"{start_dt.strftime('%Y%m%dT%H%M%SZ')}/{end_dt.strftime('%Y%m%dT%H%M%SZ')}"

    return f"https://calendar.google.com/calendar/render?{urlencode(params)}"


def list_google_calendar_events(
    user_id: str,
    organization_id: str,
    time_min: str | None = None,
    time_max: str | None = None,
    max_results: int = 15,
) -> dict[str, Any]:
    """Fetch upcoming Google Calendar events so HR can inspect slots before booking."""
    cal_service, account_email = _build_google_service(
        user_id=user_id,
        organization_id=organization_id,
        api_name="calendar",
        api_version="v3",
        required_scope_fragment="calendar",
        permission_label="Google Calendar",
    )
    start_dt = _parse_iso_datetime(time_min) if time_min else utc_now()
    end_dt = (
        _parse_iso_datetime(time_max)
        if time_max
        else start_dt + timedelta(days=7)
    )
    try:
        res = (
            cal_service.events()
            .list(
                calendarId="primary",
                timeMin=start_dt.isoformat(),
                timeMax=end_dt.isoformat(),
                singleEvents=True,
                orderBy="startTime",
                maxResults=max(1, min(max_results, 50)),
            )
            .execute()
        )
    except HttpError as exc:
        err_text = str(exc)
        if "accessNotConfigured" in err_text or "has not been used in project" in err_text:
            raise PermissionError(
                "Google Calendar API is disabled in your Google Cloud project. Enable Google Calendar API and retry."
            ) from exc
        if getattr(getattr(exc, "resp", None), "status", None) in {401, 403}:
            raise PermissionError(
                "Google Calendar permission denied. Connect or reconnect Google Calendar under Apps."
            ) from exc
        raise RuntimeError(f"Google Calendar error: {exc}") from exc

    events: list[dict[str, Any]] = []
    for item in res.get("items") or []:
        start_obj = item.get("start") or {}
        end_obj = item.get("end") or {}
        meet_link = item.get("hangoutLink") or ""
        if not meet_link:
            for ep in ((item.get("conferenceData") or {}).get("entryPoints") or []):
                if ep.get("entryPointType") == "video" and ep.get("uri"):
                    meet_link = ep["uri"]
                    break
        events.append(
            {
                "id": str(item.get("id") or ""),
                "summary": str(item.get("summary") or "(Untitled event)"),
                "status": str(item.get("status") or "confirmed"),
                "start": start_obj.get("dateTime") or start_obj.get("date"),
                "end": end_obj.get("dateTime") or end_obj.get("date"),
                "html_link": item.get("htmlLink") or GOOGLE_CALENDAR_HOME_URL,
                "meet_url": meet_link or None,
                "attendees": [
                    str(a.get("email"))
                    for a in (item.get("attendees") or [])
                    if a.get("email")
                ],
            }
        )

    return {
        "events": events,
        "calendar_home_url": GOOGLE_CALENDAR_HOME_URL,
        "account_email": account_email,
        "time_min": start_dt.isoformat(),
        "time_max": end_dt.isoformat(),
    }


def get_candidate_calendar_booking_info(
    organization_id: str,
    user_id: str,
    candidate_id: str,
    start_time: str | None = None,
    duration_minutes: int = 45,
    interviewer_emails: list[str] | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Return Google Calendar compose link, booked event URL, and eligibility flags."""
    init_db()
    with get_db() as db:
        cand, ev, stage = _get_candidate_bundle(db, organization_id, candidate_id)
        job = db.get(RecruitmentJob, cand.job_id)
        if not job:
            raise LookupError("Associated job not found.")

        effective_start = start_time or (
            stage.scheduled_start.isoformat()
            if stage and stage.scheduled_start
            else None
        )
        effective_interviewers = (
            interviewer_emails
            if interviewer_emails is not None
            else (stage.interviewer_emails if stage else [])
        )
        booking_url = build_google_calendar_booking_url(
            candidate_name=cand.name,
            job_title=job.title,
            candidate_email=cand.email,
            interviewer_emails=effective_interviewers,
            start_time=effective_start,
            duration_minutes=duration_minutes,
            notes=notes,
            meet_url=stage.meet_url if stage else None,
        )
        return {
            "candidate_id": cand.id,
            "job_id": cand.job_id,
            "hr_status": ev.hr_status if ev else "pending_approval",
            "call_status": stage.call_status if stage else "not_yet_called",
            "interview_status": stage.interview_status if stage else "not_scheduled",
            "booking_url": booking_url,
            "calendar_home_url": GOOGLE_CALENDAR_HOME_URL,
            "event_url": stage.calendar_event_url if stage else None,
            "meet_url": stage.meet_url if stage else None,
        }


def delete_candidate(
    organization_id: str,
    user_id: str,
    candidate_id: str,
    permanent: bool = False,
) -> dict[str, Any]:
    """Move a candidate to Deleted tab or permanently erase candidate + RAG records."""
    init_db()
    with get_db() as db:
        cand, ev, stage = _get_candidate_bundle(db, organization_id, candidate_id)

        if permanent or not ev:
            rag_docs = (
                db.query(DocumentRecord)
                .filter(
                    DocumentRecord.organization_id == organization_id,
                    DocumentRecord.source_document_id == f"talent:{cand.job_id}:{cand.id}",
                )
                .all()
            )
            for doc in rag_docs:
                db.delete(doc)
            db.delete(cand)
            db.flush()
            return {"status": "deleted_permanently", "id": candidate_id}

        ev.hr_status = "deleted"
        ev.reviewed_by = user_id
        ev.reviewed_at = utc_now()
        ev.updated_at = utc_now()
        _log_candidate_activity(
            db=db,
            organization_id=organization_id,
            job_id=cand.job_id,
            candidate_id=cand.id,
            actor_user_id=user_id,
            actor_name=user_id,
            activity_type="candidate_deleted",
            summary="Moved candidate to Deleted.",
        )
        db.flush()
        return _serialize_candidate_with_activities(db, cand, ev, stage)


def restore_candidate(
    organization_id: str,
    candidate_id: str,
) -> dict[str, Any]:
    """Restore a soft-deleted candidate back to Pending HR Approval."""
    init_db()
    with get_db() as db:
        cand, ev, stage = _get_candidate_bundle(db, organization_id, candidate_id)
        if not ev:
            raise LookupError("Evaluation not found for candidate.")
        ev.hr_status = "pending_approval"
        ev.updated_at = utc_now()
        _log_candidate_activity(
            db=db,
            organization_id=organization_id,
            job_id=cand.job_id,
            candidate_id=cand.id,
            actor_user_id=None,
            actor_name="HR",
            activity_type="candidate_restored",
            summary="Restored candidate to Pending HR Approval.",
        )
        db.flush()
        return _serialize_candidate_with_activities(db, cand, ev, stage)


def chat_with_candidate_context(
    organization_id: str,
    job_id: str,
    payload: CandidateChatPayload,
) -> dict[str, Any]:
    """Step 6: Grounded AI conversation over candidate profiles, resumes, JD, and rubric scores."""
    init_db()
    with get_db() as db:
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")

        query = db.query(CandidateProfile).filter(
            CandidateProfile.job_id == job.id,
            CandidateProfile.organization_id == organization_id,
        )
        if payload.candidate_ids:
            query = query.filter(CandidateProfile.id.in_(payload.candidate_ids))
        cands = query.all()
        if not cands:
            raise LookupError("No matching candidates found for this conversation.")

        evals = {
            e.candidate_id: e
            for e in db.query(CandidateEvaluation)
            .filter(
                CandidateEvaluation.job_id == job.id,
                CandidateEvaluation.candidate_id.in_([c.id for c in cands]),
            )
            .all()
        }

        context_blocks: list[str] = [
            (
                f"JOB: {job.title}\n"
                f"REQUIRED SKILLS: {', '.join(job.required_skills or [])}\n"
                f"OPTIONAL SKILLS: {', '.join(job.optional_skills or [])}\n"
                f"EXPERIENCE TARGET: {job.experience_range}\n"
                f"EDUCATION TARGET: {job.education_requirement}\n"
                f"DESCRIPTION: {job.description or 'N/A'}"
            )
        ]

        for c in cands[:5]:
            ev = evals.get(c.id)
            eval_text = (
                f"Score: {ev.overall_score}/100 | AI Rec: {ev.ai_recommendation} | HR Status: {ev.hr_status}\n"
                f"Matched Required: {', '.join(ev.matched_required_skills or [])}\n"
                f"Missing Required: {', '.join(ev.missing_required_skills or [])}\n"
                f"Breakdown: {json.dumps(ev.criteria_breakdown or [])}\n"
                f"Summary: {ev.summary}"
                if ev
                else "Not yet evaluated."
            )
            context_blocks.append(
                f"--- CANDIDATE: {c.name} (id={c.id}, email={c.email}, phone={c.phone}) ---\n"
                f"Skills: {', '.join(c.skills or [])}\n"
                f"Experience ({c.experience_years} yrs): {c.experience_summary}\n"
                f"Education: {'; '.join(c.education or [])}\n"
                f"Projects: {'; '.join(c.projects or [])}\n"
                f"Certifications: {'; '.join(c.certifications or [])}\n"
                f"EVALUATION:\n{eval_text}"
            )

        history_text = "\n".join(
            f"{m.get('role', 'user').upper()}: {m.get('content', '')}"
            for m in payload.history[-6:]
            if m.get("content")
        )

        system_prompt = (
            "You are an expert AI Hiring Copilot assisting HR after candidate screening. "
            "Ground every claim strictly in the provided Job Requirements, Rubric Scorecard, and Candidate Resume(s). "
            "Highlight exact strengths, missing skills/gaps, tailored interview questions, and objective comparisons."
        )
        user_prompt = (
            f"CONTEXT:\n{chr(10).join(context_blocks)}\n\n"
            + (f"PREVIOUS CONVERSATION:\n{history_text}\n\n" if history_text else "")
            + f"HR QUESTION:\n{payload.question}"
        )
        answer = _call_ai_text(system_prompt, user_prompt)
        return {
            "answer": answer,
            "candidates_used": [{"id": c.id, "name": c.name} for c in cands[:5]],
        }


def get_talent_assistant_context(
    organization_id: str,
    question: str = "",
    job_ids: list[str] | None = None,
    candidate_ids: list[str] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Return retained Email AI Talent jobs, candidates, scores, and interview status for AI Assistant."""
    init_db()
    q_lower = (question or "").lower()
    target_job_ids = [j for j in (job_ids or []) if j]
    target_cand_ids = [c for c in (candidate_ids or []) if c]

    with get_db() as db:
        job_stmt = db.query(RecruitmentJob).filter(
            RecruitmentJob.organization_id == organization_id
        )
        if target_job_ids:
            job_stmt = job_stmt.filter(RecruitmentJob.id.in_(target_job_ids))
        jobs = job_stmt.order_by(RecruitmentJob.created_at.desc()).all()

        if target_cand_ids:
            explicit_cands = (
                db.query(CandidateProfile)
                .filter(
                    CandidateProfile.organization_id == organization_id,
                    CandidateProfile.id.in_(target_cand_ids),
                )
                .all()
            )
            explicit_job_ids = {c.job_id for c in explicit_cands}
            if explicit_job_ids and not target_job_ids:
                jobs = [j for j in jobs if j.id in explicit_job_ids]

        if not jobs:
            return "", []

        eval_rows = (
            db.query(CandidateEvaluation)
            .filter(
                CandidateEvaluation.organization_id == organization_id,
                CandidateEvaluation.job_id.in_([j.id for j in jobs]),
            )
            .all()
        )
        eval_by_cand = {e.candidate_id: e for e in eval_rows}

        cand_stmt = db.query(CandidateProfile).filter(
            CandidateProfile.organization_id == organization_id,
            CandidateProfile.job_id.in_([j.id for j in jobs]),
        )
        if target_cand_ids:
            cand_stmt = cand_stmt.filter(CandidateProfile.id.in_(target_cand_ids))
        cands = cand_stmt.order_by(CandidateProfile.created_at.desc()).all()

        stage_rows = (
            db.query(CandidateStage)
            .filter(
                CandidateStage.organization_id == organization_id,
                CandidateStage.job_id.in_([j.id for j in jobs]),
            )
            .all()
        )
        stage_by_cand = {s.candidate_id: s for s in stage_rows}

        cands_by_job: dict[str, list[CandidateProfile]] = {}
        for c in cands:
            ev = eval_by_cand.get(c.id)
            if ev and ev.hr_status == "deleted" and c.id not in target_cand_ids:
                continue
            cands_by_job.setdefault(c.job_id, []).append(c)

        # Rank jobs matching query terms first
        jobs_sorted = sorted(
            jobs,
            key=lambda j: (
                1 if j.title.lower() in q_lower else 0,
                1 if j.is_active else 0,
            ),
            reverse=True,
        )[:12]

        blocks: list[str] = []
        citations: list[dict[str, Any]] = []

        for idx, job in enumerate(jobs_sorted, start=1):
            job_cands = cands_by_job.get(job.id, [])
            job_cands.sort(
                key=lambda c: (
                    1 if c.name.lower() in q_lower else 0,
                    eval_by_cand[c.id].overall_score if c.id in eval_by_cand else -1,
                ),
                reverse=True,
            )
            status_counts = {
                "pending_approval": 0,
                "shortlisted": 0,
                "review_required": 0,
                "rejected": 0,
            }
            for c in job_cands:
                st = (
                    eval_by_cand[c.id].hr_status
                    if c.id in eval_by_cand
                    else "pending_approval"
                )
                if st in status_counts:
                    status_counts[st] += 1

            lines = [
                f"[Talent {idx}] JOB: {job.title} (id={job.id}, status={'Active' if job.is_active else 'Archived'})",
                f"Required Skills: {', '.join(job.required_skills or [])} | Optional: {', '.join(job.optional_skills or []) or 'None'}",
                f"Experience Target: {job.experience_range} | Education: {job.education_requirement}",
                (
                    f"Pipeline Counts -> Total: {len(job_cands)}, Shortlisted: {status_counts['shortlisted']}, "
                    f"Review: {status_counts['review_required']}, Rejected: {status_counts['rejected']}, Pending HR: {status_counts['pending_approval']}"
                ),
            ]
            for c in job_cands[:15]:
                ev = eval_by_cand.get(c.id)
                st = stage_by_cand.get(c.id)
                ist = st.interview_status if st else "not_scheduled"
                interview_badge = (
                    "Done"
                    if ist == "completed"
                    else "Scheduled"
                    if ist in {"invitation_sent", "confirmed", "rescheduled"}
                    else "Cancelled"
                    if ist == "cancelled"
                    else "Not Yet"
                )
                call_label = st.call_status if st else "not_yet_called"
                score_str = f"{ev.overall_score}/100 (AI: {ev.ai_recommendation}, HR: {ev.hr_status})" if ev else "Pending eval"
                matched = ", ".join((ev.matched_required_skills or []) if ev else [])
                missing = ", ".join((ev.missing_required_skills or []) if ev else [])
                cand_line = (
                    f"  - Candidate: {c.name} | Email: {c.email or 'N/A'} | Exp: {c.experience_years or 'N/A'} yrs | "
                    f"Score: {score_str} | Call: {call_label} | Interview: {interview_badge}"
                )
                if st and st.scheduled_start:
                    cand_line += f" ({st.scheduled_start.isoformat()})"
                if st and st.meet_url:
                    cand_line += f" [Meet: {st.meet_url}]"
                lines.append(cand_line)
                if c.skills or c.experience_summary:
                    lines.append(
                        f"    Extracted Info -> Skills: {', '.join(c.skills or []) or 'N/A'} | Summary: {c.experience_summary or 'N/A'}"
                    )
                if ev and (matched or missing or ev.summary):
                    lines.append(
                        f"    Eval Evidence -> Matched: {matched or 'None'} | Missing: {missing or 'None'} | {ev.summary}"
                    )

            block_text = "\n".join(lines)
            blocks.append(block_text)
            citations.append(
                {
                    "file_name": f"Email AI Talent · {job.title}",
                    "source_type": "talent",
                    "source_url": f"/jobs/{job.id}",
                    "score": 1.0,
                    "page_label": None,
                    "excerpt": f"{len(job_cands)} active candidate(s) · Shortlisted: {status_counts['shortlisted']} · Pending: {status_counts['pending_approval']}",
                }
            )

        return "\n\n---\n\n".join(blocks), citations


def export_job_candidates_excel(
    organization_id: str,
    job_id: str,
    status_filter: str = "all",
) -> tuple[bytes, str]:
    """Export filtered job candidates, scores, and lifecycle notes as an Excel workbook."""
    from backend.talent_export import (
        build_job_candidates_excel,
        filter_candidates_for_export,
        sanitize_filename_part,
    )

    data = list_candidates_for_job(organization_id, job_id)
    filtered = filter_candidates_for_export(data["candidates"], status_filter)
    xlsx_bytes = build_job_candidates_excel(data["job"], filtered)
    slug = sanitize_filename_part(data["job"].get("title") or job_id, "candidates")
    return xlsx_bytes, f"{slug}_candidates.xlsx"


def export_job_scorecards_pdf(
    organization_id: str,
    job_id: str,
    status_filter: str = "all",
) -> tuple[bytes, str]:
    """Export 1-page structured Candidate Scorecard PDF dossiers for a job."""
    from backend.talent_export import (
        build_candidate_scorecards_pdf,
        filter_candidates_for_export,
        sanitize_filename_part,
    )

    data = list_candidates_for_job(organization_id, job_id)
    filtered = filter_candidates_for_export(data["candidates"], status_filter)
    pdf_bytes = build_candidate_scorecards_pdf(data["job"], filtered)
    slug = sanitize_filename_part(data["job"].get("title") or job_id, "scorecards")
    return pdf_bytes, f"{slug}_scorecards.pdf"


def export_candidate_scorecard_pdf(
    organization_id: str,
    candidate_id: str,
) -> tuple[bytes, str]:
    """Export a single candidate's 1-page structured Candidate Scorecard PDF dossier."""
    from backend.talent_export import (
        build_candidate_scorecards_pdf,
        sanitize_filename_part,
    )

    init_db()
    with get_db() as db:
        cand, ev, stage = _get_candidate_bundle(db, organization_id, candidate_id)
        job = (
            db.query(RecruitmentJob)
            .filter(
                RecruitmentJob.id == cand.job_id,
                RecruitmentJob.organization_id == organization_id,
            )
            .one_or_none()
        )
        if not job:
            raise LookupError("Job not found.")
        job_dict = _serialize_job(job)
        cand_dict = _serialize_candidate(cand, ev, stage, [])

    pdf_bytes = build_candidate_scorecards_pdf(job_dict, [cand_dict])
    slug = sanitize_filename_part(cand_dict.get("name") or candidate_id, "candidate")
    return pdf_bytes, f"{slug}_scorecard.pdf"


def get_talent_dashboard(organization_id: str) -> dict[str, Any]:
    """Return workspace-wide KPIs, per-job funnel summary rows, and cross-job candidate list."""
    init_db()
    with get_db() as db:
        jobs = (
            db.query(RecruitmentJob)
            .filter(RecruitmentJob.organization_id == organization_id)
            .order_by(RecruitmentJob.created_at.desc())
            .all()
        )
        cands = (
            db.query(CandidateProfile)
            .filter(CandidateProfile.organization_id == organization_id)
            .order_by(CandidateProfile.created_at.desc())
            .all()
        )
        evals = (
            db.query(CandidateEvaluation)
            .filter(CandidateEvaluation.organization_id == organization_id)
            .all()
        )
        stages = (
            db.query(CandidateStage)
            .filter(CandidateStage.organization_id == organization_id)
            .all()
        )

        eval_by_cand = {e.candidate_id: e for e in evals}
        stage_by_cand = {s.candidate_id: s for s in stages}
        job_by_id = {j.id: j for j in jobs}

        cands_by_job: dict[str, list[CandidateProfile]] = {}
        for c in cands:
            cands_by_job.setdefault(c.job_id, []).append(c)

        job_rows: list[dict[str, Any]] = []
        total_resumes = 0
        total_shortlisted = 0
        total_pending = 0
        total_rejected = 0
        total_deleted = 0
        total_sched = 0
        total_done = 0

        for j in jobs:
            jcands = cands_by_job.get(j.id, [])
            active_cands = [
                c
                for c in jcands
                if ((eval_by_cand.get(c.id).hr_status if eval_by_cand.get(c.id) else "pending_approval") != "deleted")
            ]
            deleted_count = len(jcands) - len(active_cands)
            shortlisted_c = 0
            pending_c = 0
            rejected_c = 0
            scores: list[int] = []
            sched_c = 0
            done_c = 0

            for c in active_cands:
                ev = eval_by_cand.get(c.id)
                st = stage_by_cand.get(c.id)
                hr_st = ev.hr_status if ev else "pending_approval"
                if ev:
                    scores.append(int(ev.overall_score or 0))
                if hr_st == "shortlisted":
                    shortlisted_c += 1
                elif hr_st == "rejected":
                    rejected_c += 1
                else:
                    pending_c += 1

                ist = (st.interview_status if st else "not_scheduled") or "not_scheduled"
                if ist == "completed":
                    done_c += 1
                elif ist in {"invitation_sent", "confirmed", "rescheduled"}:
                    sched_c += 1

            avg_score = round(sum(scores) / len(scores)) if scores else 0
            total_resumes += len(active_cands)
            total_shortlisted += shortlisted_c
            total_pending += pending_c
            total_rejected += rejected_c
            total_deleted += deleted_count
            total_sched += sched_c
            total_done += done_c

            job_rows.append(
                {
                    "id": j.id,
                    "title": j.title,
                    "experience_range": j.experience_range,
                    "is_active": j.is_active,
                    "linkedin_post_url": j.linkedin_post_url,
                    "linkedin_posted_at": j.linkedin_posted_at.isoformat() if j.linkedin_posted_at else None,
                    "resumes": len(active_cands),
                    "shortlisted": shortlisted_c,
                    "pending": pending_c,
                    "rejected": rejected_c,
                    "avg_score": avg_score,
                    "interviews_scheduled": sched_c,
                    "interviews_done": done_c,
                    "created_at": j.created_at.isoformat() if j.created_at else None,
                }
            )

        serialized_cands: list[dict[str, Any]] = []
        for c in cands:
            ev = eval_by_cand.get(c.id)
            if ev and ev.hr_status == "deleted":
                continue
            st = stage_by_cand.get(c.id)
            item = _serialize_candidate(c, ev, st, [])
            parent_job = job_by_id.get(c.job_id)
            item["job_title"] = parent_job.title if parent_job else c.job_id
            ist = (st.interview_status if st else "not_scheduled") or "not_scheduled"
            item["interview_display"] = (
                "Done"
                if ist == "completed"
                else "Scheduled"
                if ist in {"invitation_sent", "confirmed", "rescheduled"}
                else "Cancelled"
                if ist == "cancelled"
                else "Not Yet"
            )
            serialized_cands.append(item)

        serialized_cands.sort(
            key=lambda item: (item["evaluation"] or {}).get("overall_score", -1),
            reverse=True,
        )

        active_jobs_count = sum(1 for j in jobs if j.is_active)
        linkedin_count = sum(1 for j in jobs if j.linkedin_post_url)

        return {
            "kpis": {
                "total_jobs": len(jobs),
                "active_jobs": active_jobs_count,
                "archived_jobs": len(jobs) - active_jobs_count,
                "linkedin_posted_jobs": linkedin_count,
                "total_resumes": total_resumes,
                "shortlisted": total_shortlisted,
                "pending": total_pending,
                "rejected": total_rejected,
                "deleted": total_deleted,
                "interviews_scheduled": total_sched,
                "interviews_done": total_done,
            },
            "jobs": job_rows,
            "candidates": serialized_cands,
        }


def export_talent_dashboard_excel(
    organization_id: str,
    status_filter: str = "all",
    job_id: str | None = None,
) -> tuple[bytes, str]:
    """Export cross-job Hiring Dashboard Excel workbook."""
    from backend.talent_export import build_talent_dashboard_excel

    dash = get_talent_dashboard(organization_id)
    jobs_rows = dash["jobs"]
    cands = dash["candidates"]
    if job_id:
        jobs_rows = [j for j in jobs_rows if j["id"] == job_id]
        cands = [c for c in cands if c["job_id"] == job_id]

    norm = (status_filter or "all").strip().lower()
    if norm == "scheduled":
        cands = [c for c in cands if c.get("interview_display") == "Scheduled"]
    elif norm == "done":
        cands = [c for c in cands if c.get("interview_display") == "Done"]
    elif norm in {"pending", "pending_approval"}:
        cands = [
            c
            for c in cands
            if ((c.get("evaluation") or {}).get("hr_status") or "pending_approval")
            not in {"shortlisted", "rejected", "deleted"}
        ]
    elif norm != "all":
        cands = [
            c
            for c in cands
            if ((c.get("evaluation") or {}).get("hr_status") or "").lower() == norm
        ]

    xlsx_bytes = build_talent_dashboard_excel(jobs_rows, cands)
    return xlsx_bytes, "hiring_dashboard_summary.xlsx"
