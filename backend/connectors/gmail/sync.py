"""Gmail connector implementation adhering to `BaseConnector`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import BaseConnector, ConnectorSyncBundle
from backend.connectors.gmail.auth import build_google_credentials
from backend.connectors.gmail.client import fetch_gmail_messages
from backend.connectors.gmail.parser import parse_gmail_payload


class GmailConnector(BaseConnector):
    """Gmail OAuth 2.0 connector supporting emails, threads, and attachments."""

    provider = "gmail"

    def authenticate(self) -> dict[str, Any]:
        conn = super().authenticate()
        self._creds = build_google_credentials(
            user_id=self.user_id,
            organization_id=self.organization_id,
            provider=self.provider,
            connection=conn,
        )
        return conn

    def fetch_data(self, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        return fetch_gmail_messages(self._creds, limit=limit, cursor=cursor)

    def normalize_data(self, raw_payload: dict[str, Any]) -> ConnectorSyncBundle:
        return parse_gmail_payload(
            raw_payload=raw_payload,
            organization_id=self.organization_id,
            user_id=self.user_id,
        )

    def handle_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        """Accept Google Pub/Sub Gmail push notification and trigger incremental sync."""
        if payload.get("message"):
            return self.sync_updates(limit=25)
        return {"status": "ignored", "provider": self.provider}
