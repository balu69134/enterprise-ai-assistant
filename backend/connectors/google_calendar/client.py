"""Google Calendar v3 API client supporting upcoming & incremental sync."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def fetch_calendar_events(
    creds: Credentials,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Fetch upcoming and recent Google Calendar events with Meet links."""
    service = build("calendar", "v3", credentials=creds, cache_discovery=False)
    params: dict[str, Any] = {
        "calendarId": "primary",
        "maxResults": min(limit, 100),
        "singleEvents": True,
        "orderBy": "startTime",
    }
    if cursor and not cursor.startswith("20"):
        # Optional Google Calendar syncToken support when provided
        params["syncToken"] = cursor
        params.pop("singleEvents", None)
        params.pop("orderBy", None)
    else:
        time_min = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        params["timeMin"] = time_min

    try:
        res = service.events().list(**params).execute()
    except Exception:
        params.pop("syncToken", None)
        params["singleEvents"] = True
        params["orderBy"] = "startTime"
        params["timeMin"] = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        res = service.events().list(**params).execute()

    events = res.get("items") or []
    deleted_ids = [ev["id"] for ev in events if ev.get("status") == "cancelled" and ev.get("id")]
    active_events = [ev for ev in events if ev.get("status") != "cancelled"]

    return {
        "events": active_events[:limit],
        "deleted_ids": deleted_ids,
        "next_cursor": res.get("nextSyncToken") or datetime.now(timezone.utc).isoformat(),
    }
