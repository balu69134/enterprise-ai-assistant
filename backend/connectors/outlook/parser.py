"""Microsoft Outlook email and attachment normalization into `NormalizedDocument` records."""

from __future__ import annotations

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


def _strip_html(html_text: str) -> str:
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_text, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return re.sub(r"\s+", " ", unescape(cleaned)).strip()


def parse_outlook_payload(
    raw_payload: dict[str, Any],
    organization_id: str,
    user_id: str,
) -> ConnectorSyncBundle:
    """Convert Microsoft Graph Outlook messages and attachments into `NormalizedDocument`s."""
    documents: list[NormalizedDocument] = []
    for msg in raw_payload.get("messages") or []:
        msg_id = msg["id"]
        subject = msg.get("subject") or "(No Subject)"
        sender_info = ((msg.get("from") or {}).get("emailAddress") or {})
        sender_name = sender_info.get("name") or ""
        sender_addr = sender_info.get("address") or "Unknown Sender"
        sender = f"{sender_name} <{sender_addr}>".strip() if sender_name else sender_addr
        received_at = msg.get("receivedDateTime") or ""

        body_obj = msg.get("body") or {}
        raw_body = body_obj.get("content") or ""
        if (body_obj.get("contentType") or "").lower() == "html":
            body_text = _strip_html(raw_body)
        else:
            body_text = raw_body.strip()
        if not body_text:
            body_text = msg.get("bodyPreview") or ""

        att_sections: list[str] = []
        for att in msg.get("_attachments") or []:
            try:
                pages = extract_text_pages_from_bytes(att["filename"], att["bytes"])
                if pages:
                    att_text = "\n".join(text for text, _ in pages)
                    att_sections.append(f"Attachment ({att['filename']}):\n{att_text}")
            except Exception:
                continue

        parts = [
            f"Subject: {subject}",
            f"From: {sender}",
            f"Date: {received_at}",
        ]
        if body_text.strip():
            parts.append(body_text.strip())
        if att_sections:
            parts.extend(att_sections)

        full_text = "\n\n".join(parts).strip()
        if not full_text:
            continue

        documents.append(
            NormalizedDocument(
                organization_id=organization_id,
                source_platform="outlook",
                source_document_id=msg_id,
                owner_id=user_id,
                document_title=f"Outlook: {subject[:120]}",
                document_type="email",
                content=full_text,
                access_permissions=[f"user:{user_id}"],
                source_url=msg.get("webLink"),
                metadata_json={"from": sender, "received_at": received_at},
            )
        )

    return ConnectorSyncBundle(
        documents=documents,
        deleted_source_ids=raw_payload.get("deleted_ids") or [],
        next_cursor=raw_payload.get("next_cursor"),
    )
