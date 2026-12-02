"""Google Drive OAuth credential wrapper reusing shared Google refresh logic."""

from __future__ import annotations

import sys
from pathlib import Path

from google.oauth2.credentials import Credentials

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.gmail.auth import build_google_credentials


def build_drive_credentials(
    user_id: str,
    organization_id: str,
    connection: dict,
) -> Credentials:
    """Build and refresh Google Drive OAuth credentials."""
    return build_google_credentials(
        user_id=user_id,
        organization_id=organization_id,
        provider="google_drive",
        connection=connection,
    )
