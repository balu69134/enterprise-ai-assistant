"""Google Drive connector implementing `BaseConnector`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import BaseConnector, ConnectorSyncBundle
from backend.connectors.google_drive.auth import build_drive_credentials
from backend.connectors.google_drive.client import fetch_drive_files
from backend.connectors.google_drive.parser import parse_drive_payload


class GoogleDriveConnector(BaseConnector):
    """Google Drive OAuth 2.0 connector supporting Docs, Sheets, Slides, PDFs, and changes."""

    provider = "google_drive"

    def authenticate(self) -> dict[str, Any]:
        conn = super().authenticate()
        self._creds = build_drive_credentials(
            user_id=self.user_id,
            organization_id=self.organization_id,
            connection=conn,
        )
        return conn

    def fetch_data(self, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        return fetch_drive_files(self._creds, limit=limit, cursor=cursor)

    def normalize_data(self, raw_payload: dict[str, Any]) -> ConnectorSyncBundle:
        return parse_drive_payload(
            raw_payload=raw_payload,
            organization_id=self.organization_id,
            user_id=self.user_id,
        )

    def handle_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        if headers.get("x-goog-resource-state") in {"change", "update", "trash"} or payload:
            return self.sync_updates(limit=25)
        return {"status": "ignored", "provider": self.provider}
