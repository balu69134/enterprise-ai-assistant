"""PostgreSQL + pgvector + Redis persistence, multi-tenant models, and encrypted OAuth tokens."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import ssl
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterator
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import redis
from cryptography.fernet import Fernet
from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import settings


def utc_now() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """SQLAlchemy declarative base for all enterprise platform tables."""


class Organization(Base):
    """Tenant organization boundary."""

    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class User(Base):
    """Authenticated user belonging to an organization with an RBAC role."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(String(32), default="admin", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SessionRecord(Base):
    """Persistent HTTP session token bound to a user and organization."""

    __tablename__ = "sessions"

    token: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class OAuthState(Base):
    """Short-lived CSRF state and PKCE verifier for OAuth 2.0 callbacks."""

    __tablename__ = "oauth_states"

    state: Mapped[str] = mapped_column(String(128), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    code_verifier: Mapped[str | None] = mapped_column(String(256), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class OAuthConnection(Base):
    """Encrypted OAuth tokens and incremental sync state per user and provider."""

    __tablename__ = "oauth_connections"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", name="uq_user_provider"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    account_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    encrypted_access_token: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scopes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sync_cursor: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    synced_items_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DocumentRecord(Base):
    """Normalized enterprise document metadata across local uploads and OAuth platforms."""

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "source_platform",
            "source_document_id",
            "owner_id",
            name="uq_org_platform_doc_owner",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_platform: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_document_id: Mapped[str] = mapped_column(String(512), nullable=False)
    project_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    document_title: Mapped[str] = mapped_column(String(512), nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_permissions: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DocumentChunk(Base):
    """Searchable chunk storing text, full-text tsvector, and pgvector embedding."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        Index("idx_chunks_org_platform", "organization_id", "source_platform"),
        Index("idx_chunks_permissions", "access_permissions", postgresql_using="gin"),
    )

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_platform: Mapped[str] = mapped_column(String(32), nullable=False)
    project_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    document_title: Mapped[str] = mapped_column(String(512), nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_permissions: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_label: Mapped[str | None] = mapped_column(String(32), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    search_tsv: Mapped[str | None] = mapped_column(TSVECTOR, nullable=True)
    embedding: Mapped[list[float]] = mapped_column(
        Vector(settings.EMBEDDING_DIM), nullable=False
    )
    metadata_json: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SyncJob(Base):
    """Synchronization execution history and error tracking."""

    __tablename__ = "sync_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    items_synced: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RecruitmentJob(Base):
    """HR job opening with required skills, thresholds, and evaluation rubric weights."""

    __tablename__ = "recruitment_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    required_skills: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    optional_skills: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    experience_range: Mapped[str] = mapped_column(String(64), default="1-3 years", nullable=False)
    min_experience_years: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    education_requirement: Mapped[str] = mapped_column(
        String(255), default="B.Tech or equivalent", nullable=False
    )
    email_filter_query: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    weights_json: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    shortlist_threshold: Mapped[int] = mapped_column(Integer, default=75, nullable=False)
    review_threshold: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    linkedin_post_urn: Mapped[str | None] = mapped_column(String(255), nullable=True)
    linkedin_post_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    linkedin_post_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    linkedin_posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class CandidateProfile(Base):
    """Extracted applicant profile and resume text ingested from Gmail or upload."""

    __tablename__ = "candidates"
    __table_args__ = (
        UniqueConstraint("job_id", "content_hash", name="uq_job_candidate_hash"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("recruitment_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(32), default="gmail", nullable=False)
    source_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_subject: Mapped[str | None] = mapped_column(String(512), nullable=True)
    resume_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ocr_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pipeline_stage: Mapped[str] = mapped_column(String(32), default="received", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="Unknown Candidate", nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    skills: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    experience_years: Mapped[float | None] = mapped_column(Float, nullable=True)
    experience_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    education: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    projects: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    certifications: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    resume_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class CandidateEvaluation(Base):
    """Weighted AI rubric evaluation paired with mandatory human HR approval state."""

    __tablename__ = "candidate_evaluations"
    __table_args__ = (
        UniqueConstraint("job_id", "candidate_id", name="uq_job_candidate_eval"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("recruitment_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    overall_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ai_recommendation: Mapped[str] = mapped_column(String(32), default="review_required", nullable=False)
    criteria_breakdown: Mapped[list[dict]] = mapped_column(JSONB, default=list, nullable=False)
    matched_required_skills: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    missing_required_skills: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    matched_optional_skills: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    groundedness_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    hr_status: Mapped[str] = mapped_column(String(32), default="pending_approval", nullable=False)
    hr_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class CandidateStage(Base):
    """Separate HR calling status and Google Meet interview scheduling state per candidate."""

    __tablename__ = "candidate_stages"
    __table_args__ = (
        UniqueConstraint("job_id", "candidate_id", name="uq_job_candidate_stage"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("recruitment_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    call_status: Mapped[str] = mapped_column(
        String(32), default="not_yet_called", nullable=False
    )
    called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    call_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    caller_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    caller_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    interview_status: Mapped[str] = mapped_column(
        String(32), default="not_scheduled", nullable=False
    )
    scheduled_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    interviewer_emails: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    meet_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    calendar_event_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    calendar_event_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    gmail_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class CandidateActivity(Base):
    """Append-only candidate audit trail tied to job_id and candidate_id."""

    __tablename__ = "candidate_activities"
    __table_args__ = (
        Index("idx_cand_activities_job_cand", "job_id", "candidate_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("recruitment_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    activity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


def _prepare_engine_args(raw_url: str) -> tuple[str, dict]:
    """Normalize PostgreSQL URLs (including Supabase) for pg8000 + SSL."""
    normalized = raw_url.strip()
    if "[YOUR-DATABASE-PASSWORD]" in normalized or "[YOUR-PASSWORD]" in normalized:
        raise ValueError(
            "DATABASE_URL still contains a password placeholder. Set your real password in .env."
        )
    if normalized.startswith("postgres://"):
        normalized = "postgresql+pg8000://" + normalized[len("postgres://") :]
    elif normalized.startswith("postgresql://"):
        normalized = "postgresql+pg8000://" + normalized[len("postgresql://") :]
    elif normalized.startswith("postgresql+psycopg://"):
        normalized = "postgresql+pg8000://" + normalized[len("postgresql+psycopg://") :]

    parsed = urlparse(normalized)
    query = parse_qs(parsed.query)
    sslmode = (query.pop("sslmode", [""])[0] or "").lower()
    use_ssl = sslmode in {"require", "verify-ca", "verify-full"} or "supabase" in (
        parsed.hostname or ""
    ).lower()

    clean_query = urlencode({k: v[0] for k, v in query.items() if v})
    clean_url = urlunparse(parsed._replace(query=clean_query))
    connect_args: dict = {}
    if use_ssl:
        if sslmode in {"verify-ca", "verify-full"}:
            ctx = ssl.create_default_context()
        else:
            # Supabase Supavisor pooler uses Supabase's self-signed root CA (sslmode=require).
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        connect_args = {"ssl_context": ctx}
    return clean_url, connect_args


@lru_cache(maxsize=1)
def get_engine():
    """Create and cache the SQLAlchemy PostgreSQL engine."""
    db_url, connect_args = _prepare_engine_args(settings.DATABASE_URL)
    return create_engine(
        db_url,
        connect_args=connect_args,
        pool_pre_ping=True,
        future=True,
    )


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Return cached SQLAlchemy session factory."""
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


@contextmanager
def get_db() -> Iterator[Session]:
    """Yield a transactional SQLAlchemy session."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@lru_cache(maxsize=1)
def get_redis_client() -> redis.Redis:
    """Return a Redis client configured from `REDIS_URL`."""
    return redis.Redis.from_url(
        settings.REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )


@lru_cache(maxsize=1)
def _get_fernet() -> Fernet:
    """Return a Fernet cipher using `.env` key or a persisted local key file."""
    settings.ensure_directories()
    configured = settings.TOKEN_ENCRYPTION_KEY.strip()
    if configured:
        return Fernet(configured.encode("utf-8"))

    key_file = settings.TOKEN_KEY_PATH
    if key_file.exists():
        key_bytes = key_file.read_bytes().strip()
    else:
        key_bytes = Fernet.generate_key()
        key_file.write_bytes(key_bytes)
    return Fernet(key_bytes)


def encrypt_secret(value: str | None) -> str | None:
    """Encrypt an OAuth token for at-rest storage."""
    if not value:
        return None
    return _get_fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_secret(value: str | None) -> str | None:
    """Decrypt a stored OAuth token."""
    if not value:
        return None
    return _get_fernet().decrypt(value.encode("utf-8")).decode("utf-8")


_db_initialized = False


def init_db() -> None:
    """Initialize pgvector extension, PostgreSQL tables, GIN full-text index, and default org."""
    global _db_initialized
    if _db_initialized:
        return
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE candidate_stages "
                "ADD COLUMN IF NOT EXISTS calendar_event_url TEXT;"
            )
        )
        for stmt in (
            "ALTER TABLE recruitment_jobs ADD COLUMN IF NOT EXISTS linkedin_post_urn VARCHAR(255);",
            "ALTER TABLE recruitment_jobs ADD COLUMN IF NOT EXISTS linkedin_post_url TEXT;",
            "ALTER TABLE recruitment_jobs ADD COLUMN IF NOT EXISTS linkedin_post_text TEXT;",
            "ALTER TABLE recruitment_jobs ADD COLUMN IF NOT EXISTS linkedin_posted_at TIMESTAMPTZ;",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash TEXT;",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email_lower ON users (LOWER(email)) WHERE email IS NOT NULL;",
        ):
            conn.execute(text(stmt))
        conn.execute(
            text("DELETE FROM documents WHERE source_document_id LIKE 'talent:%';")
        )
        conn.execute(
            text(
                "UPDATE candidates "
                "SET resume_text = '', resume_filename = '', source_subject = NULL "
                "WHERE resume_text != '' OR resume_filename != '' OR source_subject IS NOT NULL;"
            )
        )
        target_dim = int(settings.EMBEDDING_DIM)
        col_type = conn.execute(
            text(
                "SELECT format_type(a.atttypid, a.atttypmod) "
                "FROM pg_attribute a "
                "JOIN pg_class c ON a.attrelid = c.oid "
                "WHERE c.relname = 'document_chunks' AND a.attname = 'embedding' AND NOT a.attisdropped;"
            )
        ).scalar_one_or_none()
        if col_type and col_type != f"vector({target_dim})":
            # Different embedding models produce incompatible vector dimensions/spaces;
            # clear old vector chunks/docs safely while preserving jobs, candidates & OAuth.
            conn.execute(text("TRUNCATE TABLE document_chunks;"))
            conn.execute(text("DELETE FROM documents;"))
            conn.execute(
                text(
                    f"ALTER TABLE document_chunks ALTER COLUMN embedding TYPE vector({target_dim});"
                )
            )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS idx_document_chunks_tsv "
                "ON document_chunks USING GIN (search_tsv);"
            )
        )

    with get_db() as db:
        org = db.get(Organization, settings.DEFAULT_ORG_ID)
        if not org:
            db.add(
                Organization(
                    id=settings.DEFAULT_ORG_ID,
                    name=settings.DEFAULT_ORG_NAME,
                )
            )
    _db_initialized = True


def check_infrastructure_health() -> dict:
    """Check connectivity to PostgreSQL/pgvector and Redis without raising."""
    postgres_ok = False
    postgres_error: str | None = None
    redis_ok = False
    db_target = "supabase" if "supabase" in settings.DATABASE_URL.lower() else "local"

    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
            postgres_ok = True
    except Exception as exc:
        postgres_ok = False
        postgres_error = str(exc)

    try:
        redis_ok = bool(get_redis_client().ping())
    except Exception:
        redis_ok = False

    return {
        "postgres": postgres_ok,
        "redis": redis_ok,
        "database_target": db_target,
        "postgres_error": postgres_error,
    }


def hash_password(password: str) -> str:
    """Hash a password with per-user random salt using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 210_000)
    return f"pbkdf2_sha256${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Verify a plaintext password against a stored PBKDF2 hash in constant time."""
    if not stored_hash or not stored_hash.startswith("pbkdf2_sha256$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 210_000)
    return hmac.compare_digest(actual, expected)


def _serialize_user_record(user: User, org_name: str | None = None) -> dict:
    return {
        "id": user.id,
        "organization_id": user.organization_id,
        "workspace_name": org_name or user.organization_id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "has_password": bool(user.password_hash),
    }


def create_user(
    organization_id: str | None = None,
    email: str | None = None,
    display_name: str | None = None,
    role: str = "admin",
    password_hash: str | None = None,
    workspace_name: str | None = None,
) -> dict:
    """Create a user in an organization and return user dict."""
    org_id = organization_id or settings.DEFAULT_ORG_ID
    user_id = f"usr_{secrets.token_hex(12)}"
    norm_email = email.strip().lower() if email and email.strip() else None
    resolved_ws_name = (workspace_name or "").strip() or settings.DEFAULT_ORG_NAME
    with get_db() as db:
        org = db.get(Organization, org_id)
        if not org:
            org = Organization(id=org_id, name=resolved_ws_name)
            db.add(org)
        user = User(
            id=user_id,
            organization_id=org_id,
            email=norm_email,
            display_name=(display_name or "").strip() or None,
            password_hash=password_hash,
            role=role,
        )
        db.add(user)
        db.flush()
        return _serialize_user_record(user, org.name)


def create_isolated_workspace_user(
    email: str,
    password: str,
    display_name: str | None = None,
    workspace_name: str | None = None,
) -> dict:
    """Create a new user with their own dedicated Organization workspace."""
    norm_email = email.strip().lower()
    if not norm_email or "@" not in norm_email:
        raise ValueError("Enter a valid email address.")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters long.")
    clean_name = (display_name or "").strip() or norm_email.split("@", 1)[0]
    ws_name = (workspace_name or "").strip() or f"{clean_name}'s Workspace"
    org_id = f"org_{secrets.token_hex(8)}"

    with get_db() as db:
        existing = (
            db.query(User)
            .filter(func.lower(User.email) == norm_email)
            .one_or_none()
        )
        if existing:
            raise ValueError("An account with this email already exists.")

    return create_user(
        organization_id=org_id,
        email=norm_email,
        display_name=clean_name,
        role="admin",
        password_hash=hash_password(password),
        workspace_name=ws_name,
    )


def authenticate_user_by_password(email: str, password: str) -> dict | None:
    """Authenticate an email + password account and return serialized user dict."""
    norm_email = (email or "").strip().lower()
    if not norm_email or not password:
        return None
    with get_db() as db:
        user = (
            db.query(User)
            .filter(func.lower(User.email) == norm_email)
            .one_or_none()
        )
        if not user or not verify_password(password, user.password_hash):
            return None
        org = db.get(Organization, user.organization_id)
        return _serialize_user_record(user, org.name if org else None)


def claim_workspace_credentials(
    user_id: str,
    email: str,
    password: str,
    display_name: str | None = None,
    workspace_name: str | None = None,
) -> dict:
    """Attach email/password login credentials to an existing anonymous workspace user."""
    norm_email = (email or "").strip().lower()
    if not norm_email or "@" not in norm_email:
        raise ValueError("Enter a valid email address.")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters long.")
    with get_db() as db:
        conflict = (
            db.query(User)
            .filter(func.lower(User.email) == norm_email, User.id != user_id)
            .one_or_none()
        )
        if conflict:
            raise ValueError("That email is already registered to another workspace.")
        user = db.get(User, user_id)
        if not user:
            raise LookupError("Workspace user not found.")
        user.email = norm_email
        user.password_hash = hash_password(password)
        if display_name and display_name.strip():
            user.display_name = display_name.strip()
        org = db.get(Organization, user.organization_id)
        if org and workspace_name and workspace_name.strip():
            org.name = workspace_name.strip()
        db.flush()
        return _serialize_user_record(user, org.name if org else None)


def delete_session(session_token: str | None) -> None:
    """Delete an active browser session token on sign-out."""
    if not session_token:
        return
    with get_db() as db:
        sess = db.get(SessionRecord, session_token)
        if sess:
            db.delete(sess)


def create_session(user_id: str, organization_id: str, ttl_days: int = 30) -> str:
    """Create a persistent browser session token."""
    token = secrets.token_urlsafe(32)
    expires_at = utc_now() + timedelta(days=ttl_days)
    with get_db() as db:
        db.add(
            SessionRecord(
                token=token,
                user_id=user_id,
                organization_id=organization_id,
                expires_at=expires_at,
            )
        )
    return token


def get_user_by_session(session_token: str | None) -> dict | None:
    """Resolve an active session token into user and organization details."""
    if not session_token:
        return None
    with get_db() as db:
        sess = db.get(SessionRecord, session_token)
        if not sess:
            return None
        if sess.expires_at <= utc_now():
            db.delete(sess)
            return None
        user = db.get(User, sess.user_id)
        if not user:
            return None
        org = db.get(Organization, user.organization_id)
        return _serialize_user_record(user, org.name if org else None)


def update_user_profile(
    user_id: str,
    email: str | None = None,
    display_name: str | None = None,
) -> None:
    """Populate user email or display name from OAuth profile if not already set."""
    with get_db() as db:
        user = db.get(User, user_id)
        if not user:
            return
        if email and not user.email:
            norm_email = email.strip().lower()
            taken = (
                db.query(User)
                .filter(func.lower(User.email) == norm_email, User.id != user_id)
                .one_or_none()
            )
            if not taken:
                user.email = norm_email
        if display_name and not user.display_name:
            user.display_name = display_name


def create_oauth_state(
    provider: str,
    user_id: str,
    organization_id: str,
    code_verifier: str | None = None,
    ttl_minutes: int = 15,
) -> str:
    """Persist a short-lived CSRF state and optional PKCE verifier."""
    state = secrets.token_urlsafe(24)
    with get_db() as db:
        db.add(
            OAuthState(
                state=state,
                provider=provider,
                user_id=user_id,
                organization_id=organization_id,
                code_verifier=code_verifier,
                expires_at=utc_now() + timedelta(minutes=ttl_minutes),
            )
        )
    return state


def consume_oauth_state(state: str, provider: str) -> dict | None:
    """Validate and consume a one-time OAuth state token."""
    with get_db() as db:
        record = db.get(OAuthState, state)
        if not record:
            return None
        data = {
            "user_id": record.user_id,
            "organization_id": record.organization_id,
            "provider": record.provider,
            "code_verifier": record.code_verifier,
            "expires_at": record.expires_at,
        }
        db.delete(record)
        if data["provider"] != provider or data["expires_at"] <= utc_now():
            return None
        return data


def upsert_oauth_connection(
    user_id: str,
    organization_id: str,
    provider: str,
    account_label: str | None,
    access_token: str,
    refresh_token: str | None = None,
    expires_at: datetime | None = None,
    scopes: str | None = None,
) -> None:
    """Create or update encrypted OAuth credentials for a user and provider."""
    enc_access = encrypt_secret(access_token) or ""
    enc_refresh = encrypt_secret(refresh_token)
    with get_db() as db:
        existing = (
            db.query(OAuthConnection)
            .filter_by(user_id=user_id, provider=provider)
            .one_or_none()
        )
        if existing:
            existing.account_label = account_label
            existing.encrypted_access_token = enc_access
            if enc_refresh:
                existing.encrypted_refresh_token = enc_refresh
            existing.expires_at = expires_at
            existing.scopes = scopes
            existing.last_error = None
            existing.updated_at = utc_now()
        else:
            db.add(
                OAuthConnection(
                    organization_id=organization_id,
                    user_id=user_id,
                    provider=provider,
                    account_label=account_label,
                    encrypted_access_token=enc_access,
                    encrypted_refresh_token=enc_refresh,
                    expires_at=expires_at,
                    scopes=scopes,
                )
            )


def get_oauth_connection(user_id: str, provider: str) -> dict | None:
    """Return decrypted OAuth connection details for a user and provider."""
    with get_db() as db:
        row = (
            db.query(OAuthConnection)
            .filter_by(user_id=user_id, provider=provider)
            .one_or_none()
        )
        if not row:
            return None
        return {
            "organization_id": row.organization_id,
            "user_id": row.user_id,
            "provider": row.provider,
            "account_label": row.account_label,
            "access_token": decrypt_secret(row.encrypted_access_token),
            "refresh_token": decrypt_secret(row.encrypted_refresh_token),
            "expires_at": row.expires_at,
            "scopes": row.scopes,
            "sync_cursor": row.sync_cursor,
            "last_synced_at": row.last_synced_at.isoformat() if row.last_synced_at else None,
            "synced_items_count": row.synced_items_count,
            "last_error": row.last_error,
        }


def find_oauth_connection_for_org(organization_id: str, provider: str) -> dict | None:
    """Return the most recently updated OAuth connection for an org + provider."""
    with get_db() as db:
        row = (
            db.query(OAuthConnection)
            .filter_by(organization_id=organization_id, provider=provider)
            .order_by(OAuthConnection.updated_at.desc())
            .first()
        )
        if not row:
            return None
        return {
            "organization_id": row.organization_id,
            "user_id": row.user_id,
            "provider": row.provider,
            "account_label": row.account_label,
            "access_token": decrypt_secret(row.encrypted_access_token),
            "refresh_token": decrypt_secret(row.encrypted_refresh_token),
            "expires_at": row.expires_at,
            "scopes": row.scopes,
            "sync_cursor": row.sync_cursor,
        }


def list_oauth_connections(user_id: str) -> dict[str, dict]:
    """Return sanitized OAuth connection summaries keyed by provider."""
    with get_db() as db:
        rows = db.query(OAuthConnection).filter_by(user_id=user_id).all()
        return {
            row.provider: {
                "connected": True,
                "account_label": row.account_label,
                "last_synced_at": row.last_synced_at.isoformat() if row.last_synced_at else None,
                "synced_items_count": row.synced_items_count,
                "last_error": row.last_error,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
            for row in rows
        }


def update_sync_metadata(
    user_id: str,
    provider: str,
    synced_items_count: int,
    sync_cursor: str | None = None,
    last_error: str | None = None,
) -> None:
    """Update connector sync timestamp, item count, cursor, and optional error."""
    with get_db() as db:
        row = (
            db.query(OAuthConnection)
            .filter_by(user_id=user_id, provider=provider)
            .one_or_none()
        )
        if not row:
            return
        if last_error is None:
            row.last_synced_at = utc_now()
            row.synced_items_count = synced_items_count
            if sync_cursor is not None:
                row.sync_cursor = sync_cursor
            row.last_error = None
        else:
            row.last_error = last_error
        row.updated_at = utc_now()


def record_sync_job(
    organization_id: str,
    user_id: str,
    provider: str,
    status: str,
    items_synced: int = 0,
    error_message: str | None = None,
) -> str:
    """Persist an entry in `sync_jobs` and cache latest status in Redis when available."""
    job_id = f"job_{secrets.token_hex(8)}"
    now = utc_now()
    with get_db() as db:
        db.add(
            SyncJob(
                id=job_id,
                organization_id=organization_id,
                user_id=user_id,
                provider=provider,
                status=status,
                items_synced=items_synced,
                error_message=error_message,
                started_at=now,
                finished_at=now,
            )
        )
    try:
        get_redis_client().setex(
            f"sync:latest:{user_id}:{provider}",
            3600,
            f"{status}:{items_synced}",
        )
    except Exception:
        pass
    return job_id


def delete_oauth_connection(user_id: str, provider: str) -> None:
    """Remove OAuth credentials and any indexed documents for that user and provider."""
    with get_db() as db:
        db.query(OAuthConnection).filter_by(user_id=user_id, provider=provider).delete()
        db.query(DocumentRecord).filter_by(owner_id=user_id, source_platform=provider).delete()


def compute_tsvector_expr(text_expr):
    """Build a PostgreSQL `to_tsvector` expression for keyword search."""
    return func.to_tsvector("english", text_expr)
