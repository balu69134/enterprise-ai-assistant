"""Universal connector registry and dispatch helpers."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import settings
from backend.connectors.base_connector import BaseConnector
from backend.connectors.github import GitHubConnector
from backend.connectors.gmail import GmailConnector
from backend.connectors.google_calendar import GoogleCalendarConnector
from backend.connectors.google_drive import GoogleDriveConnector
from backend.connectors.linkedin import LinkedInConnector
from backend.connectors.notion import NotionConnector
from backend.connectors.outlook import OutlookConnector
from backend.connectors.slack import SlackConnector

CONNECTOR_REGISTRY: dict[str, type[BaseConnector]] = {
    "gmail": GmailConnector,
    "google_calendar": GoogleCalendarConnector,
    "outlook": OutlookConnector,
    "slack": SlackConnector,
    "github": GitHubConnector,
    "notion": NotionConnector,
    "google_drive": GoogleDriveConnector,
    "linkedin": LinkedInConnector,
}


def get_connector(
    provider: str,
    user_id: str,
    organization_id: str,
) -> BaseConnector:
    """Instantiate the registered `BaseConnector` implementation for a provider."""
    cls = CONNECTOR_REGISTRY.get(provider)
    if not cls:
        raise ValueError(f"Unsupported connector provider: {provider}")
    return cls(user_id=user_id, organization_id=organization_id)


def sync_provider_for_user(
    user_id: str,
    organization_id: str,
    provider: str,
    limit: int | None = None,
) -> dict:
    """Run connector `sync_updates()` for the given user and organization."""
    connector = get_connector(provider=provider, user_id=user_id, organization_id=organization_id)
    return connector.sync_updates(limit=limit or settings.CONNECTOR_SYNC_LIMIT)
