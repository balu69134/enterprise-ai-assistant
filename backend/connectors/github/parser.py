"""GitHub repository, README, issue, and PR normalization."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import ConnectorSyncBundle, NormalizedDocument


def parse_github_payload(
    raw_payload: dict[str, Any],
    organization_id: str,
    user_id: str,
) -> ConnectorSyncBundle:
    """Normalize fetched GitHub repositories into `NormalizedDocument`s."""
    documents: list[NormalizedDocument] = []

    for entry in raw_payload.get("repositories") or []:
        repo = entry["repo"]
        full_name = repo["full_name"]
        html_url = repo.get("html_url")
        description = repo.get("description") or "No description"
        language = repo.get("language") or "Unknown"
        is_private = bool(repo.get("private", False))

        issue_lines: list[str] = []
        for item in entry.get("issues") or []:
            kind = "PR" if "pull_request" in item else "Issue"
            body_snippet = (item.get("body") or "").strip().replace("\n", " ")[:200]
            line = f"- [{kind} #{item.get('number')}] ({item.get('state')}) {item.get('title')}"
            if body_snippet:
                line += f" — {body_snippet}"
            issue_lines.append(line)

        sections = [
            f"GitHub Repository: {full_name}",
            f"URL: {html_url}",
            f"Primary Language: {language}",
            f"Description: {description}",
        ]
        if issue_lines:
            sections.append("Recent Issues & Pull Requests:\n" + "\n".join(issue_lines))
        if entry.get("readme"):
            sections.append("README:\n" + entry["readme"][:8000])

        permissions = [f"user:{user_id}"] if is_private else ["org:all", f"user:{user_id}"]
        documents.append(
            NormalizedDocument(
                organization_id=organization_id,
                source_platform="github",
                source_document_id=str(repo.get("id", full_name)),
                project_id=full_name,
                owner_id=user_id,
                document_title=f"GitHub: {full_name}",
                document_type="repository",
                content="\n\n".join(sections),
                access_permissions=permissions,
                source_url=html_url,
                metadata_json={"full_name": full_name, "private": is_private},
            )
        )

    return ConnectorSyncBundle(
        documents=documents,
        next_cursor=raw_payload.get("next_cursor"),
    )
