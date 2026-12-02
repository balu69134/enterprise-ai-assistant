"""Microsoft Outlook / Graph OAuth token validation and automatic refresh."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import settings
from backend.database import upsert_oauth_connection


def get_valid_outlook_token(
    user_id: str,
    organization_id: str,
    connection: dict[str, Any],
) -> str:
    """Return a valid Microsoft Graph access token, refreshing with `refresh_token` if needed."""
    access_token = connection["access_token"]
    refresh_token = connection.get("refresh_token")
    expires_at = connection.get("expires_at")

    if isinstance(expires_at, str):
        try:
            expires_at = datetime.fromisoformat(expires_at)
        except ValueError:
            expires_at = None

    needs_refresh = bool(
        expires_at
        and expires_at.astimezone(timezone.utc)
        <= datetime.now(timezone.utc) + timedelta(minutes=2)
    )
    if not (needs_refresh and refresh_token):
        return access_token

    tenant = settings.MICROSOFT_TENANT_ID.strip() or "common"
    token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
    resp = httpx.post(
        token_url,
        data={
            "client_id": settings.MICROSOFT_CLIENT_ID,
            "client_secret": settings.MICROSOFT_CLIENT_SECRET,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": "openid email profile offline_access User.Read Mail.Read",
        },
        timeout=20.0,
    )
    resp.raise_for_status()
    data = resp.json()
    new_access = data.get("access_token")
    if not new_access:
        raise RuntimeError(data.get("error_description") or "Failed to refresh Outlook token.")

    expires_in = data.get("expires_in")
    new_expires_at = (
        datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
        if expires_in
        else expires_at
    )
    upsert_oauth_connection(
        user_id=user_id,
        organization_id=organization_id,
        provider="outlook",
        account_label=connection.get("account_label"),
        access_token=new_access,
        refresh_token=data.get("refresh_token") or refresh_token,
        expires_at=new_expires_at,
        scopes=data.get("scope") or connection.get("scopes"),
    )
    return new_access
