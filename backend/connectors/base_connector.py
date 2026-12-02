"""Universal connector base interface and normalized document schema."""

from __future__ import annotations

import sys
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database import (
    delete_oauth_connection,
    get_oauth_connection,
    record_sync_job,
    update_sync_metadata,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class NormalizedDocument(BaseModel):
    """Canonical cross-platform document schema stored in PostgreSQL + pgvector."""

    organization_id: str
    source_platform: str
    source_document_id: str
    project_id: str | None = None
    owner_id: str
    document_title: str
    document_type: str
    content: str
    page_label: str | None = None
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)
    last_synced_at: datetime = Field(default_factory=_utc_now)
    access_permissions: list[str] = Field(default_factory=list)
    source_url: str | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class ConnectorSyncBundle(BaseModel):
    """Normalized records, deletions, and incremental cursor from a connector sync."""

    documents: list[NormalizedDocument] = Field(default_factory=list)
    deleted_source_ids: list[str] = Field(default_factory=list)
    next_cursor: str | None = None


class BaseConnector(ABC):
    """Abstract interface implemented by every enterprise platform connector."""

    provider: str = ""

    def __init__(self, user_id: str, organization_id: str) -> None:
        self.user_id = user_id
        self.organization_id = organization_id
        self.connection: dict[str, Any] | None = None

    def connect(self) -> dict[str, Any]:
        """Load and validate an existing OAuth connection for the user."""
        return self.authenticate()

    def authenticate(self) -> dict[str, Any]:
        """Retrieve decrypted OAuth credentials, refreshing if required."""
        conn = get_oauth_connection(self.user_id, self.provider)
        if not conn or not conn.get("access_token"):
            raise PermissionError(
                f"{self.provider.replace('_', ' ').title()} is not connected for this user."
            )
        self.connection = conn
        return conn

    @abstractmethod
    def fetch_data(self, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        """Fetch raw items, changes, and deletions from the external platform API."""

    @abstractmethod
    def normalize_data(self, raw_payload: dict[str, Any]) -> ConnectorSyncBundle:
        """Transform raw provider responses into `NormalizedDocument` records."""

    def sync_updates(self, limit: int = 50) -> dict[str, Any]:
        """Execute incremental/full sync, index into pgvector, and record sync job."""
        from backend.ingestion import ingest_normalized_documents

        try:
            conn = self.authenticate()
            raw_payload = self.fetch_data(
                limit=limit,
                cursor=conn.get("sync_cursor"),
            )
            bundle = self.normalize_data(raw_payload)
            result = ingest_normalized_documents(
                organization_id=self.organization_id,
                source_platform=self.provider,
                owner_id=self.user_id,
                documents=bundle.documents,
                deleted_source_ids=bundle.deleted_source_ids,
            )
            update_sync_metadata(
                user_id=self.user_id,
                provider=self.provider,
                synced_items_count=len(bundle.documents),
                sync_cursor=bundle.next_cursor,
            )
            record_sync_job(
                organization_id=self.organization_id,
                user_id=self.user_id,
                provider=self.provider,
                status="success",
                items_synced=len(bundle.documents),
            )
            return result.model_dump()
        except Exception as exc:
            update_sync_metadata(
                user_id=self.user_id,
                provider=self.provider,
                synced_items_count=0,
                last_error=str(exc),
            )
            record_sync_job(
                organization_id=self.organization_id,
                user_id=self.user_id,
                provider=self.provider,
                status="failed",
                items_synced=0,
                error_message=str(exc),
            )
            raise

    @abstractmethod
    def handle_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        """Process incoming provider webhook or Events API notifications."""

    def disconnect(self) -> None:
        """Revoke/delete stored tokens and indexed documents for this user."""
        delete_oauth_connection(self.user_id, self.provider)
