"""Google Drive file normalization into `NormalizedDocument` records."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import ConnectorSyncBundle, NormalizedDocument
from backend.parsers import extract_text_pages_from_bytes


def parse_drive_payload(
    raw_payload: dict[str, Any],
    organization_id: str,
    user_id: str,
) -> ConnectorSyncBundle:
    """Normalize downloaded/exported Google Drive files into `NormalizedDocument`s."""
    documents: list[NormalizedDocument] = []

    for entry in raw_payload.get("files") or []:
        meta = entry["meta"]
        file_id = meta["id"]
        name = meta.get("name", "Untitled")
        pages = extract_text_pages_from_bytes(entry["effective_name"], entry["bytes"])
        if not pages:
            continue

        full_text = "\n\n".join(text for text, _ in pages).strip()
        if not full_text:
            continue

        documents.append(
            NormalizedDocument(
                organization_id=organization_id,
                source_platform="google_drive",
                source_document_id=file_id,
                owner_id=user_id,
                document_title=f"Drive: {name}",
                document_type="drive_file",
                content=full_text,
                access_permissions=[f"user:{user_id}"],
                source_url=meta.get("webViewLink"),
                metadata_json={"mime_type": meta.get("mimeType"), "file_name": name},
            )
        )

    return ConnectorSyncBundle(
        documents=documents,
        deleted_source_ids=raw_payload.get("deleted_ids") or [],
        next_cursor=raw_payload.get("next_cursor"),
    )
