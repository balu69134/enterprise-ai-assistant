"""LinkedIn connector indexing published job posts from Enterprise AI Talent."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from backend.connectors.base_connector import BaseConnector, NormalizedDocument
from backend.database import RecruitmentJob, get_db


class LinkedInConnector(BaseConnector):
    """Connector syncing job posts published to LinkedIn by the organization into the RAG store."""

    provider_name = "linkedin"

    def fetch_updates(
        self,
        cursor: str | None = None,
        limit: int = 50,
    ) -> tuple[list[dict[str, Any]], str | None]:
        del cursor
        with get_db() as db:
            jobs = (
                db.query(RecruitmentJob)
                .filter(
                    RecruitmentJob.organization_id == self.organization_id,
                    RecruitmentJob.linkedin_post_urn.isnot(None),
                )
                .order_by(RecruitmentJob.linkedin_posted_at.desc())
                .limit(limit)
                .all()
            )
            items = [
                {
                    "id": j.id,
                    "title": j.title,
                    "description": j.description,
                    "required_skills": j.required_skills or [],
                    "experience_range": j.experience_range,
                    "linkedin_post_urn": j.linkedin_post_urn,
                    "linkedin_post_url": j.linkedin_post_url,
                    "linkedin_post_text": j.linkedin_post_text or "",
                    "linkedin_posted_at": (
                        j.linkedin_posted_at.isoformat() if j.linkedin_posted_at else None
                    ),
                }
                for j in jobs
            ]
        return items, datetime.now(timezone.utc).isoformat()

    def parse_documents(self, raw_items: list[dict[str, Any]]) -> list[NormalizedDocument]:
        docs: list[NormalizedDocument] = []
        for item in raw_items:
            content = (
                f"LinkedIn Hiring Post for {item['title']}\n"
                f"Post URL: {item.get('linkedin_post_url') or ''}\n"
                f"Post URN: {item.get('linkedin_post_urn') or ''}\n"
                f"Experience: {item.get('experience_range') or ''}\n"
                f"Required Skills: {', '.join(item.get('required_skills') or [])}\n\n"
                f"{item.get('linkedin_post_text') or item.get('description') or ''}"
            ).strip()
            docs.append(
                NormalizedDocument(
                    source_platform="linkedin",
                    source_document_id=f"linkedin_job_{item['id']}",
                    title=f"LinkedIn Post · {item['title']}",
                    document_type="linkedin_post",
                    content=content,
                    owner_id=self.user_id,
                    organization_id=self.organization_id,
                    source_url=item.get("linkedin_post_url"),
                    access_permissions=["org:all"],
                    metadata={
                        "job_id": item["id"],
                        "linkedin_post_urn": item.get("linkedin_post_urn"),
                        "linkedin_posted_at": item.get("linkedin_posted_at"),
                    },
                )
            )
        return docs
