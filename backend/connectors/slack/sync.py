"""Slack connector implementing `BaseConnector` and Events API webhooks."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import BaseConnector, ConnectorSyncBundle
from backend.connectors.slack.auth import get_slack_headers
from backend.connectors.slack.client import fetch_slack_workspace
from backend.connectors.slack.parser import parse_slack_payload


class SlackConnector(BaseConnector):
    """Slack OAuth 2.0 connector supporting channels, threads, and Events API."""

    provider = "slack"

    def authenticate(self) -> dict[str, Any]:
        conn = super().authenticate()
        self._headers = get_slack_headers(conn)
        return conn

    def fetch_data(self, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        return fetch_slack_workspace(self._headers, limit=limit, cursor=cursor)

    def normalize_data(self, raw_payload: dict[str, Any]) -> ConnectorSyncBundle:
        workspace = (self.connection or {}).get("account_label") or "Slack"
        return parse_slack_payload(
            raw_payload=raw_payload,
            organization_id=self.organization_id,
            user_id=self.user_id,
            workspace_name=workspace,
        )

    def handle_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        if payload.get("type") == "url_verification":
            return {"challenge": payload.get("challenge")}
        if payload.get("event"):
            return self.sync_updates(limit=25)
        return {"status": "ignored", "provider": self.provider}
