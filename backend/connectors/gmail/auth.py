"""Google OAuth credential construction and automatic refresh for Gmail & Drive."""

from __future__ import annotations

import sys
from pathlib import Path

from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import settings
from backend.database import upsert_oauth_connection


def build_google_credentials(
    user_id: str,
    organization_id: str,
    provider: str,
    connection: dict,
) -> Credentials:
    """Build Google OAuth `Credentials` and persist refreshed tokens if expired."""
    client_id, client_secret = settings.oauth_credentials(provider)
    creds = Credentials(
        token=connection["access_token"],
        refresh_token=connection.get("refresh_token"),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )

    if creds.expired and creds.refresh_token:
        creds.refresh(GoogleAuthRequest())
        upsert_oauth_connection(
            user_id=user_id,
            organization_id=organization_id,
            provider=provider,
            account_label=connection.get("account_label"),
            access_token=creds.token,
            refresh_token=creds.refresh_token,
            expires_at=creds.expiry,
            scopes=connection.get("scopes"),
        )
    return creds
