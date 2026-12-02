"""Notion connector implementing `BaseConnector`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import BaseConnector, ConnectorSyncBundle
from backend.connectors.notion.auth import get_notion_headers
from backend.connectors.notion.client import fetch_notion_workspace
from backend.connectors.notion.parser import parse_notion_payload


class NotionConnector(BaseConnector):
    """Notion OAuth 2.0 connector supporting pages, subpages, and databases."""

    provider = "notion"

    def authenticate(self) -> dict[str, Any]:
        conn = super().authenticate()
        self._headers = get_notion_headers(conn)
        return conn

    def fetch_data(self, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        return fetch_notion_workspace(self._headers, limit=limit, cursor=cursor)

    def normalize_data(self, raw_payload: dict[str, Any]) -> ConnectorSyncBundle:
        return parse_notion_payload(
            raw_payload=raw_payload,
            organization_id=self.organization_id,
            user_id=self.user_id,
        )

    def handle_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        if payload.get("entity") or payload.get("type"):
            return self.sync_updates(limit=25)
        return {"status": "ignored", "provider": self.provider}
