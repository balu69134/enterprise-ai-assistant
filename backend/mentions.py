"""RBAC-enforced entity mention search and retrieval scope resolution."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import or_

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database import (
    CandidateEvaluation,
    CandidateProfile,
    DocumentRecord,
    RecruitmentJob,
    User,
    get_db,
    init_db,
    list_oauth_connections,
)

MentionType = Literal["document", "platform", "project", "user"]

PLATFORM_LABELS = {
    "local": "Local Documents",
    "talent": "Email AI Talent",
    "gmail": "Gmail",
    "google_calendar": "Google Calendar",
    "outlook": "Outlook",
    "slack": "Slack",
    "github": "GitHub",
    "notion": "Notion",
    "google_drive": "Google Drive",
    "linkedin": "LinkedIn",
}

APP_PLATFORM_ORDER = (
    "gmail",
    "google_calendar",
    "outlook",
    "slack",
    "github",
    "notion",
    "google_drive",
    "linkedin",
)

ROLE_ALLOWED_MENTION_TYPES: dict[str, set[str]] = {
    "admin": {"platform", "document", "project", "user"},
    "member": {"platform", "document", "project", "user"},
    "viewer": {"platform", "document", "project"},
}


class MentionReference(BaseModel):
    """Structured mention token sent from the composer to the AI orchestrator."""

    id: str
    type: MentionType
    label: str
    source_platform: str | None = None


class MentionEntity(BaseModel):
    """Autocomplete entity returned by `/mentions/search`."""

    id: str
    type: MentionType
    label: str
    subtitle: str
    source_platform: str | None = None


def _accessible_doc_predicates(organization_id: str, user_id: str):
    return [
        DocumentRecord.organization_id == organization_id,
        or_(
            DocumentRecord.owner_id == user_id,
            DocumentRecord.access_permissions.contains(["org:all"]),
            DocumentRecord.access_permissions.contains([f"user:{user_id}"]),
        ),
    ]


def search_accessible_mentions(
    user_id: str,
    organization_id: str,
    user_role: str = "member",
    query: str = "",
    limit: int = 12,
) -> list[MentionEntity]:
    """Return authorized mentionable platforms, documents, projects, and org users."""
    init_db()
    q = query.strip().lower()
    allowed_types = ROLE_ALLOWED_MENTION_TYPES.get(user_role, {"platform", "document"})
    results: list[MentionEntity] = []

    with get_db() as db:
        doc_preds = _accessible_doc_predicates(organization_id, user_id)

        # 1. Authorized apps FIRST (connected OAuth apps + indexed app sources), then Local Documents
        if "platform" in allowed_types:
            connected = list_oauth_connections(user_id)
            indexed_platforms = {
                row[0]
                for row in db.query(DocumentRecord.source_platform)
                .filter(*doc_preds)
                .distinct()
                .all()
                if row[0] and row[0] != "local"
            }
            available_apps = set(connected.keys()) | indexed_platforms
            ordered_apps = [p for p in APP_PLATFORM_ORDER if p in available_apps] + [
                p for p in sorted(available_apps) if p not in APP_PLATFORM_ORDER
            ]
            candidate_platforms = [
                *ordered_apps,
                "talent",
                "local",
            ]

            for platform in dict.fromkeys(candidate_platforms):
                label = PLATFORM_LABELS.get(platform, platform.title())
                if q and q not in label.lower() and q not in platform.lower():
                    continue
                if platform == "local":
                    subtitle = "Uploaded files"
                elif platform == "talent":
                    subtitle = "Jobs, candidates, scores & interviews"
                elif platform in connected:
                    subtitle = connected[platform].get("account_label") or "Connected app"
                else:
                    subtitle = "Synced app"
                results.append(
                    MentionEntity(
                        id=f"platform:{platform}",
                        type="platform",
                        label=label,
                        subtitle=subtitle,
                        source_platform=platform,
                    )
                )
                if len(results) >= limit:
                    return results[:limit]

        # 2. Accessible documents (deduplicated by title + platform)
        if "document" in allowed_types:
            stmt = db.query(DocumentRecord).filter(*doc_preds)
            if q:
                stmt = stmt.filter(DocumentRecord.document_title.ilike(f"%{q}%"))
            rows = stmt.order_by(DocumentRecord.updated_at.desc()).limit(40).all()
            seen_titles: set[tuple[str, str]] = set()
            for doc in rows:
                key = (doc.document_title, doc.source_platform)
                if key in seen_titles:
                    continue
                seen_titles.add(key)
                results.append(
                    MentionEntity(
                        id=doc.id,
                        type="document",
                        label=doc.document_title,
                        subtitle=f"{doc.document_type} · {PLATFORM_LABELS.get(doc.source_platform, doc.source_platform)}",
                        source_platform=doc.source_platform,
                    )
                )
                if len(results) >= limit:
                    return results[:limit]

        # 3. Accessible projects & Email AI Talent hiring jobs
        if "project" in allowed_types:
            job_stmt = db.query(RecruitmentJob).filter(
                RecruitmentJob.organization_id == organization_id
            )
            if q:
                job_stmt = job_stmt.filter(RecruitmentJob.title.ilike(f"%{q}%"))
            for job in job_stmt.order_by(RecruitmentJob.created_at.desc()).limit(10).all():
                results.append(
                    MentionEntity(
                        id=f"talent_job:{job.id}",
                        type="project",
                        label=job.title,
                        subtitle=f"Hiring Job · {'Active' if job.is_active else 'Archived'}",
                        source_platform="talent",
                    )
                )
                if len(results) >= limit:
                    return results[:limit]

            proj_stmt = (
                db.query(DocumentRecord.project_id)
                .filter(*doc_preds, DocumentRecord.project_id.is_not(None))
                .distinct()
            )
            for (project_id,) in proj_stmt.all():
                if not project_id:
                    continue
                if q and q not in project_id.lower():
                    continue
                results.append(
                    MentionEntity(
                        id=f"project:{project_id}",
                        type="project",
                        label=project_id,
                        subtitle="Project",
                    )
                )
                if len(results) >= limit:
                    return results[:limit]

        # 4. Organization members & Email AI Talent candidates
        if "user" in allowed_types:
            cand_stmt = db.query(CandidateProfile).filter(
                CandidateProfile.organization_id == organization_id
            )
            if q:
                cand_stmt = cand_stmt.filter(CandidateProfile.name.ilike(f"%{q}%"))
            for cand in cand_stmt.order_by(CandidateProfile.created_at.desc()).limit(10).all():
                ev = (
                    db.query(CandidateEvaluation)
                    .filter(
                        CandidateEvaluation.job_id == cand.job_id,
                        CandidateEvaluation.candidate_id == cand.id,
                    )
                    .one_or_none()
                )
                if ev and ev.hr_status == "deleted":
                    continue
                score_note = f"{ev.overall_score}/100 · {ev.hr_status}" if ev else "Pending eval"
                results.append(
                    MentionEntity(
                        id=f"talent_cand:{cand.id}",
                        type="user",
                        label=cand.name,
                        subtitle=f"Candidate · {score_note}",
                        source_platform="talent",
                    )
                )
                if len(results) >= limit:
                    return results[:limit]

            user_stmt = db.query(User).filter(User.organization_id == organization_id)
            if q:
                user_stmt = user_stmt.filter(
                    or_(User.display_name.ilike(f"%{q}%"), User.email.ilike(f"%{q}%"))
                )
            for member in user_stmt.limit(10).all():
                label = member.display_name or member.email or member.id
                if q and q not in label.lower():
                    continue
                results.append(
                    MentionEntity(
                        id=f"user:{member.id}",
                        type="user",
                        label=label,
                        subtitle=member.role,
                    )
                )

    return results[:limit]


def resolve_mention_scope(
    user_id: str,
    organization_id: str,
    user_role: str,
    mentions: list[MentionReference],
) -> dict:
    """Validate mention permissions via RBAC and return SQL retrieval filters + LLM context."""
    if not mentions:
        return {
            "document_titles": [],
            "platforms": [],
            "projects": [],
            "owners": [],
            "talent_enabled": False,
            "talent_job_ids": [],
            "talent_candidate_ids": [],
            "prompt_hint": "",
        }

    allowed_types = ROLE_ALLOWED_MENTION_TYPES.get(user_role, {"platform", "document"})
    doc_titles: list[str] = []
    platforms: list[str] = []
    projects: list[str] = []
    owners: list[str] = []
    talent_enabled = False
    talent_job_ids: list[str] = []
    talent_candidate_ids: list[str] = []
    hint_parts: list[str] = []

    with get_db() as db:
        doc_preds = _accessible_doc_predicates(organization_id, user_id)

        for m in mentions:
            if m.type not in allowed_types:
                raise PermissionError(
                    f"Role '{user_role}' is not authorized to mention {m.type} entities."
                )

            if m.type == "platform":
                platform = m.id.split("platform:", 1)[-1] if m.id.startswith("platform:") else (m.source_platform or m.id)
                if platform == "talent":
                    talent_enabled = True
                    hint_parts.append(f"@{m.label} [platform:talent]")
                    continue
                if platform != "local":
                    connected = list_oauth_connections(user_id)
                    if platform not in connected:
                        has_indexed_access = (
                            db.query(DocumentRecord.id)
                            .filter(*doc_preds, DocumentRecord.source_platform == platform)
                            .first()
                        )
                        if not has_indexed_access:
                            raise PermissionError(
                                f"Platform '{platform}' is not connected or authorized for this user."
                            )
                platforms.append(platform)
                hint_parts.append(f"@{m.label} [platform:{platform}]")

            elif m.type == "document":
                doc = db.query(DocumentRecord).filter(*doc_preds, DocumentRecord.id == m.id).one_or_none()
                if not doc:
                    raise PermissionError(
                        f"Access denied or document not found for mention '{m.label}'."
                    )
                doc_titles.append(doc.document_title)
                hint_parts.append(f"@{doc.document_title} [document:{doc.id}]")

            elif m.type == "project":
                if m.id.startswith("talent_job:"):
                    jid = m.id.split("talent_job:", 1)[-1]
                    job = (
                        db.query(RecruitmentJob)
                        .filter(
                            RecruitmentJob.id == jid,
                            RecruitmentJob.organization_id == organization_id,
                        )
                        .one_or_none()
                    )
                    if not job:
                        raise PermissionError(
                            f"Access denied or job not found for mention '{m.label}'."
                        )
                    talent_enabled = True
                    talent_job_ids.append(job.id)
                    hint_parts.append(f"@{job.title} [talent_job:{job.id}]")
                    continue

                proj = m.id.split("project:", 1)[-1] if m.id.startswith("project:") else m.label
                exists = (
                    db.query(DocumentRecord.id)
                    .filter(*doc_preds, DocumentRecord.project_id == proj)
                    .first()
                )
                if not exists:
                    raise PermissionError(
                        f"Access denied or no authorized records for project '{proj}'."
                    )
                projects.append(proj)
                hint_parts.append(f"@{proj} [project:{proj}]")

            elif m.type == "user":
                if m.id.startswith("talent_cand:"):
                    cid = m.id.split("talent_cand:", 1)[-1]
                    cand = (
                        db.query(CandidateProfile)
                        .filter(
                            CandidateProfile.id == cid,
                            CandidateProfile.organization_id == organization_id,
                        )
                        .one_or_none()
                    )
                    if not cand:
                        raise PermissionError(
                            f"Candidate not found in organization for mention '{m.label}'."
                        )
                    talent_enabled = True
                    talent_candidate_ids.append(cand.id)
                    hint_parts.append(f"@{cand.name} [talent_cand:{cand.id}]")
                    continue

                target_uid = m.id.split("user:", 1)[-1] if m.id.startswith("user:") else m.id
                target_user = (
                    db.query(User)
                    .filter(User.id == target_uid, User.organization_id == organization_id)
                    .one_or_none()
                )
                if not target_user:
                    raise PermissionError("Cannot mention user outside your organization.")
                owners.append(target_uid)
                hint_parts.append(f"@{m.label} [user:{target_uid}]")

    return {
        "document_titles": list(dict.fromkeys(doc_titles)),
        "platforms": list(dict.fromkeys(platforms)),
        "projects": list(dict.fromkeys(projects)),
        "owners": list(dict.fromkeys(owners)),
        "talent_enabled": talent_enabled,
        "talent_job_ids": list(dict.fromkeys(talent_job_ids)),
        "talent_candidate_ids": list(dict.fromkeys(talent_candidate_ids)),
        "prompt_hint": ", ".join(hint_parts),
    }
