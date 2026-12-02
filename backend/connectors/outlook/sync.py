"""Microsoft Outlook connector implementation adhering to `BaseConnector`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import BaseConnector, ConnectorSyncBundle
from backend.connectors.outlook.auth import get_valid_outlook_token
from backend.connectors.outlook.client import fetch_outlook_messages
from backend.connectors.outlook.parser import parse_outlook_payload


class OutlookConnector(BaseConnector):
    """Microsoft Outlook (Graph API) OAuth 2.0 connector supporting emails & attachments."""

    provider = "outlook"

    def authenticate(self) -> dict[str, Any]:
        conn = super().authenticate()
        self._access_token = get_valid_outlook_token(
            user_id=self.user_id,
            organization_id=self.organization_id,
            connection=conn,
        )
        return conn

    def fetch_data(self, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        return fetch_outlook_messages(
            access_token=self._access_token,
            limit=limit,
            cursor=cursor,
        )

    def normalize_data(self, raw_payload: dict[str, Any]) -> ConnectorSyncBundle:
        return parse_outlook_payload(
            raw_payload=raw_payload,
            organization_id=self.organization_id,
            user_id=self.user_id,
        )

    def handle_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        """Accept Microsoft Graph change notifications and trigger incremental sync."""
        if payload.get("value"):
            return self.sync_updates(limit=25)
        return {"status": "ignored", "provider": self.provider}
