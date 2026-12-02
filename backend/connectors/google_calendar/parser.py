"""Normalize Google Calendar events into `NormalizedDocument` records."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import ConnectorSyncBundle, NormalizedDocument


def parse_google_calendar_payload(
    raw_payload: dict[str, Any],
    organization_id: str,
    user_id: str,
) -> ConnectorSyncBundle:
    """Convert Google Calendar events into searchable `NormalizedDocument` entries."""
    documents: list[NormalizedDocument] = []
    for ev in raw_payload.get("events") or []:
        ev_id = ev.get("id")
        if not ev_id:
            continue
        summary = ev.get("summary") or "(Untitled Event)"
        start = (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date") or ""
        end = (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date") or ""
        attendees = [a.get("email") for a in (ev.get("attendees") or []) if a.get("email")]
        meet_link = ev.get("hangoutLink") or ""
        desc = (ev.get("description") or "").strip()

        lines = [
            f"Event: {summary}",
            f"Start: {start}",
            f"End: {end}",
        ]
        if attendees:
            lines.append(f"Attendees: {', '.join(attendees)}")
        if meet_link:
            lines.append(f"Google Meet: {meet_link}")
        if desc:
            lines.append(f"Details: {desc}")

        documents.append(
            NormalizedDocument(
                organization_id=organization_id,
                source_platform="google_calendar",
                source_document_id=ev_id,
                owner_id=user_id,
                document_title=f"Calendar: {summary[:110]}",
                document_type="calendar_event",
                content="\n".join(lines),
                access_permissions=[f"user:{user_id}"],
                source_url=ev.get("htmlLink") or meet_link or None,
                metadata_json={"start": start, "end": end, "meet_link": meet_link},
            )
        )

    return ConnectorSyncBundle(
        documents=documents,
        deleted_source_ids=raw_payload.get("deleted_ids") or [],
        next_cursor=raw_payload.get("next_cursor"),
    )
