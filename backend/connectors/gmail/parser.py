"""Gmail message and attachment normalization into `NormalizedDocument` records."""

from __future__ import annotations

import base64
import re
import sys
from html import unescape
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import ConnectorSyncBundle, NormalizedDocument
from backend.parsers import extract_text_pages_from_bytes


def _decode_base64_urlsafe(raw: str) -> str:
    padded = raw + "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8", errors="replace")


def _strip_html(html_text: str) -> str:
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_text, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return re.sub(r"\s+", " ", unescape(cleaned)).strip()


def _extract_body(payload: dict[str, Any]) -> str:
    mime_type = payload.get("mimeType", "")
    body_data = (payload.get("body") or {}).get("data")

    if mime_type == "text/plain" and body_data:
        return _decode_base64_urlsafe(body_data).strip()

    for part in payload.get("parts") or []:
        if part.get("mimeType") == "text/plain":
            part_data = (part.get("body") or {}).get("data")
            if part_data:
                return _decode_base64_urlsafe(part_data).strip()
        nested = _extract_body(part)
        if nested:
            return nested

    if mime_type == "text/html" and body_data:
        return _strip_html(_decode_base64_urlsafe(body_data))

    return ""


def parse_gmail_payload(
    raw_payload: dict[str, Any],
    organization_id: str,
    user_id: str,
) -> ConnectorSyncBundle:
    """Convert fetched Gmail messages and attachments into `NormalizedDocument`s."""
    documents: list[NormalizedDocument] = []
    for msg in raw_payload.get("messages") or []:
        msg_id = msg["id"]
        thread_id = msg.get("threadId", msg_id)
        headers = {
            h["name"].lower(): h["value"]
            for h in (msg.get("payload") or {}).get("headers") or []
        }
        subject = headers.get("subject", "(No Subject)")
        sender = headers.get("from", "Unknown Sender")
        date = headers.get("date", "")
        body = _extract_body(msg.get("payload") or {}) or msg.get("snippet", "")

        att_sections: list[str] = []
        for att in msg.get("_attachments") or []:
            pages = extract_text_pages_from_bytes(att["filename"], att["bytes"])
            if pages:
                att_text = "\n".join(text for text, _ in pages)
                att_sections.append(f"Attachment ({att['filename']}):\n{att_text}")

        parts = [
            f"Subject: {subject}",
            f"From: {sender}",
            f"Date: {date}",
        ]
        if body.strip():
            parts.append(body.strip())
        if att_sections:
            parts.extend(att_sections)

        full_text = "\n\n".join(parts).strip()
        if not full_text:
            continue

        documents.append(
            NormalizedDocument(
                organization_id=organization_id,
                source_platform="gmail",
                source_document_id=msg_id,
                owner_id=user_id,
                document_title=f"Gmail: {subject[:120]}",
                document_type="email",
                content=full_text,
                access_permissions=[f"user:{user_id}"],
                source_url=f"https://mail.google.com/mail/u/0/#inbox/{thread_id}",
                metadata_json={"thread_id": thread_id, "from": sender, "date": date},
            )
        )

    return ConnectorSyncBundle(
        documents=documents,
        deleted_source_ids=raw_payload.get("deleted_ids") or [],
        next_cursor=raw_payload.get("next_cursor"),
    )
