"""Microsoft Graph Mail API client supporting messages and file attachments."""

from __future__ import annotations

import base64
from typing import Any

import httpx

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


def fetch_outlook_messages(
    access_token: str,
    limit: int = 50,
    cursor: str | None = None,
    only_with_attachments: bool = False,
    search_query: str = "",
    start_iso: str | None = None,
    end_iso: str | None = None,
) -> dict[str, Any]:
    """Fetch Outlook emails via Microsoft Graph `/me/messages` along with file attachments."""
    headers = {"Authorization": f"Bearer {access_token}"}
    params: dict[str, Any] = {
        "$top": min(limit * 2, 50) if (only_with_attachments and (start_iso or end_iso)) else min(limit, 50),
        "$select": "id,subject,from,receivedDateTime,bodyPreview,body,hasAttachments,webLink",
        "$orderby": "receivedDateTime DESC",
    }
    filters: list[str] = []
    if start_iso:
        filters.append(f"receivedDateTime ge {start_iso}")
    if end_iso:
        filters.append(f"receivedDateTime lt {end_iso}")
    # Only mix hasAttachments into $filter when no receivedDateTime range is set;
    # combining non-indexed hasAttachments with receivedDateTime + $orderby triggers
    # Graph API 400 InefficientFilter.
    if only_with_attachments and not filters:
        filters.append("hasAttachments eq true")
    if filters:
        params["$filter"] = " and ".join(filters)
    elif cursor and cursor.startswith("http"):
        # Optional nextLink/deltaLink support when stored
        pass

    if search_query.strip():
        params["$search"] = f'"{search_query.strip()}"'
        params.pop("$orderby", None)
        params.pop("$filter", None)
        headers["ConsistencyLevel"] = "eventual"

    resp = httpx.get(
        f"{GRAPH_BASE}/me/messages",
        headers=headers,
        params=params,
        timeout=30.0,
    )
    resp.raise_for_status()
    payload = resp.json()
    raw_messages = payload.get("value") or []
    if only_with_attachments and (start_iso or end_iso or search_query.strip()):
        raw_messages = [m for m in raw_messages if m.get("hasAttachments")]
    if search_query.strip() and (start_iso or end_iso):
        raw_messages = [
            m
            for m in raw_messages
            if (not start_iso or (m.get("receivedDateTime") or "") >= start_iso)
            and (not end_iso or (m.get("receivedDateTime") or "") < end_iso)
        ]

    enriched: list[dict[str, Any]] = []
    for msg in raw_messages[:limit]:
        attachments: list[dict[str, Any]] = []
        if msg.get("hasAttachments"):
            try:
                att_resp = httpx.get(
                    f"{GRAPH_BASE}/me/messages/{msg['id']}/attachments",
                    headers={"Authorization": f"Bearer {access_token}"},
                    timeout=30.0,
                )
                if att_resp.is_success:
                    for att in (att_resp.json().get("value") or []):
                        content_b64 = att.get("contentBytes")
                        name = att.get("name") or ""
                        if content_b64 and name:
                            attachments.append(
                                {
                                    "filename": name,
                                    "bytes": base64.b64decode(content_b64),
                                }
                            )
            except Exception:
                pass
        msg["_attachments"] = attachments
        enriched.append(msg)

    latest_ts = enriched[0].get("receivedDateTime") if enriched else cursor
    return {
        "messages": enriched,
        "deleted_ids": [],
        "next_cursor": latest_ts,
    }
