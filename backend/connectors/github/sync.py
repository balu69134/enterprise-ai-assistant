"""GitHub connector implementing `BaseConnector` and webhook handling."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import BaseConnector, ConnectorSyncBundle
from backend.connectors.github.auth import get_github_headers
from backend.connectors.github.client import fetch_github_repositories
from backend.connectors.github.parser import parse_github_payload


class GitHubConnector(BaseConnector):
    """GitHub OAuth 2.0 connector supporting repos, READMEs, issues, PRs, and webhooks."""

    provider = "github"

    def authenticate(self) -> dict[str, Any]:
        conn = super().authenticate()
        self._headers = get_github_headers(conn)
        return conn

    def fetch_data(self, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        return fetch_github_repositories(self._headers, limit=limit, cursor=cursor)

    def normalize_data(self, raw_payload: dict[str, Any]) -> ConnectorSyncBundle:
        return parse_github_payload(
            raw_payload=raw_payload,
            organization_id=self.organization_id,
            user_id=self.user_id,
        )

    def handle_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        event = headers.get("x-github-event", "")
        if event in {"push", "issues", "pull_request", "repository"} or payload.get("repository"):
            return self.sync_updates(limit=15)
        return {"status": "ignored", "provider": self.provider}
