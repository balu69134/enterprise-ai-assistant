"""Google Calendar connector implementation adhering to `BaseConnector`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import BaseConnector, ConnectorSyncBundle
from backend.connectors.gmail.auth import build_google_credentials
from backend.connectors.google_calendar.client import fetch_calendar_events
from backend.connectors.google_calendar.parser import parse_google_calendar_payload


class GoogleCalendarConnector(BaseConnector):
    """Google Calendar OAuth 2.0 connector supporting events, availability, and Meet links."""

    provider = "google_calendar"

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
        return fetch_calendar_events(self._creds, limit=limit, cursor=cursor)

    def normalize_data(self, raw_payload: dict[str, Any]) -> ConnectorSyncBundle:
        return parse_google_calendar_payload(
            raw_payload=raw_payload,
            organization_id=self.organization_id,
            user_id=self.user_id,
        )

    def handle_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        """Trigger incremental Calendar sync on Google Calendar push webhook."""
        return self.sync_updates(limit=25)
