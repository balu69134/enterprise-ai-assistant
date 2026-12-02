"""Gmail API client supporting initial, incremental history, and attachment fetches."""

from __future__ import annotations

import base64
from typing import Any

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def _collect_attachment_parts(payload: dict[str, Any]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    filename = payload.get("filename") or ""
    att_id = (payload.get("body") or {}).get("attachmentId")
    if filename and att_id:
        found.append({"filename": filename, "attachment_id": att_id})
    for part in payload.get("parts") or []:
        found.extend(_collect_attachment_parts(part))
    return found


def fetch_gmail_messages(
    creds: Credentials,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Fetch Gmail messages (incremental via historyId when cursor exists) + attachments."""
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    profile = service.users().getProfile(userId="me").execute()
    latest_history_id = str(profile.get("historyId", "")) or cursor

    message_ids: list[str] = []
    deleted_ids: list[str] = []

    if cursor:
        try:
            hist_res = (
                service.users()
                .history()
                .list(
                    userId="me",
                    startHistoryId=cursor,
                    historyTypes=["messageAdded", "messageDeleted"],
                )
                .execute()
            )
            for item in hist_res.get("history") or []:
                for added in item.get("messagesAdded") or []:
                    msg_id = (added.get("message") or {}).get("id")
                    if msg_id:
                        message_ids.append(msg_id)
                for removed in item.get("messagesDeleted") or []:
                    msg_id = (removed.get("message") or {}).get("id")
                    if msg_id:
                        deleted_ids.append(msg_id)
        except Exception:
            # History ID expired; fall back to recent list.
            cursor = None

    if not cursor:
        list_res = (
            service.users()
            .messages()
            .list(userId="me", maxResults=min(limit, 100))
            .execute()
        )
        message_ids = [m["id"] for m in (list_res.get("messages") or [])]

    unique_ids = list(dict.fromkeys(message_ids))[:limit]
    messages: list[dict[str, Any]] = []

    for msg_id in unique_ids:
        msg = (
            service.users()
            .messages()
            .get(userId="me", id=msg_id, format="full")
            .execute()
        )
        attachments: list[dict[str, Any]] = []
        for att_ref in _collect_attachment_parts(msg.get("payload") or {}):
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
                            "filename": att_ref["filename"],
                            "bytes": base64.urlsafe_b64decode(padded.encode("utf-8")),
                        }
                    )
            except Exception:
                continue

        msg["_attachments"] = attachments
        messages.append(msg)

    return {
        "messages": messages,
        "deleted_ids": list(dict.fromkeys(deleted_ids)),
        "next_cursor": latest_history_id,
    }
