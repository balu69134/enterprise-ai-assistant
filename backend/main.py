"""FastAPI server for Enterprise AI Platform (PostgreSQL/pgvector, Redis, OAuth, SSE)."""

from __future__ import annotations

import logging
import shutil
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.ai_provider import check_ollama_status, is_ai_configured, warmup_ollama_model
from backend.auth import (
    SUPPORTED_PROVIDERS,
    get_optional_current_user,
    require_current_user,
    router as auth_router,
)
from backend.config import set_runtime_ai_provider, settings
from backend.connectors import get_connector, sync_provider_for_user
from backend.database import check_infrastructure_health, init_db
from backend.ingestion import IngestionResult, ingest_documents, sync_pending_local_documents
from backend.mentions import (
    MentionEntity,
    MentionReference,
    resolve_mention_scope,
    search_accessible_mentions,
)
from backend.retrieval import (
    EmptyKnowledgeBaseError,
    IndexStats,
    QueryResult,
    SourceCitation,
    get_index_stats,
    query_knowledge_base,
    retrieve_context,
    stream_knowledge_base,
)
from backend.talent import (
    AvailabilityCheckPayload,
    CallUpdatePayload,
    CandidateChatPayload,
    HRApprovalPayload,
    InterviewStatusPayload,
    LinkedInPostPayload,
    RecruitmentJobPayload,
    ScheduleInterviewPayload,
    chat_with_candidate_context,
    check_candidate_availability,
    create_job,
    delete_candidate,
    delete_job,
    draft_linkedin_job_post,
    export_candidate_scorecard_pdf,
    export_job_candidates_excel,
    export_job_scorecards_pdf,
    export_talent_dashboard_excel,
    get_talent_dashboard,
    ingest_resume_upload_for_job,
    list_candidates_for_job,
    list_jobs,
    publish_job_to_linkedin,
    reevaluate_job_candidates,
    restore_candidate,
    run_talent_op,
    schedule_candidate_interview,
    set_job_archive_state,
    submit_hr_decision,
    sync_resumes_from_gmail,
    sync_resumes_from_outlook,
    update_candidate_call_status,
    update_candidate_interview_status,
    update_job,
)
from backend.talent_calendar import router as talent_calendar_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize directories and PostgreSQL/pgvector schema on startup."""
    settings.ensure_directories()
    try:
        init_db()
    except Exception as exc:
        logger.warning("PostgreSQL initialization deferred (check Docker Compose): %s", exc)
    def _startup_background() -> None:
        warmup_ollama_model(settings)
        sync_pending_local_documents(blocking=True)

    threading.Thread(
        target=_startup_background,
        daemon=True,
    ).start()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Enterprise AI Integration & Knowledge Intelligence Platform.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_cors_origins,
    allow_origin_regex=r"https?://(127\.0\.0\.1|localhost)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.include_router(auth_router)
app.include_router(talent_calendar_router)


class QueryRequest(BaseModel):
    """Request payload for querying the enterprise knowledge base."""

    question: str = Field(..., min_length=1, description="User question to answer.")
    top_k: int | None = Field(default=None, ge=1, le=20)
    file_name: str | None = Field(default=None)
    source_type: str | None = Field(default=None)
    mentions: list[MentionReference] = Field(default_factory=list)
    hybrid: bool = Field(default=True)


class IngestRequest(BaseModel):
    """Request payload for triggering local document ingestion."""

    reset: bool = Field(default=False)


class SyncRequest(BaseModel):
    """Optional limit override for syncing an OAuth connector."""

    limit: int | None = Field(default=None, ge=1, le=100)


class DocumentsResponse(BaseModel):
    """Inventory of local files on disk and chunks indexed in pgvector."""

    documents_dir: str
    files_on_disk: list[str]
    index_stats: IndexStats


@app.get("/")
def root_info() -> dict:
    """Return basic API metadata and links."""
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "health": "/health",
        "docs": "/docs",
    }


@app.get("/health")
def health_check(request: Request, response: Response) -> dict:
    """Return service status, PostgreSQL/Redis readiness, Ollama status, and index stats."""
    infra = check_infrastructure_health()
    ai_provider = settings.active_ai_provider
    ai_ready = is_ai_configured(settings)
    ollama_info = check_ollama_status(settings) if ai_provider == "ollama" else None
    if ollama_info is not None and not ollama_info.get("reachable"):
        ai_ready = False

    user = get_optional_current_user(request) if infra["postgres"] else None
    if infra["postgres"] and user:
        sync_pending_local_documents(organization_id=user["organization_id"], blocking=False)
        stats = get_index_stats(
            user_id=user["id"],
            organization_id=user["organization_id"],
        )
    else:
        stats = IndexStats(
            collection_name="pgvector",
            total_chunks=0,
            indexed_files=[],
            source_counts={},
        )

    gemini_key = settings.GOOGLE_API_KEY.strip()
    gemini_ready = bool(gemini_key and gemini_key != "your_google_api_key_here")

    return {
        "status": "ok" if infra["postgres"] else "degraded",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "ai_provider": ai_provider,
        "chat_model": settings.active_chat_model,
        "gemini_model": settings.active_chat_model,
        "embedding_model": settings.active_embed_model,
        "embedding_dim": settings.EMBEDDING_DIM,
        "hybrid_search_enabled": settings.HYBRID_SEARCH_ENABLED,
        "api_key_configured": ai_ready,
        "gemini_configured": gemini_ready,
        "ollama": ollama_info,
        "infrastructure": infra,
        "indexed_chunks": stats.total_chunks,
        "indexed_files": stats.indexed_files,
        "source_counts": stats.source_counts,
    }


class AIProviderRequest(BaseModel):
    """Switch active AI chat/reasoning provider between Ollama and Gemini."""

    provider: str = Field(..., pattern="^(ollama|gemini)$")


@app.get("/ai/provider")
def get_ai_provider_status() -> dict:
    """Return active AI provider, Ollama status, and Gemini key readiness."""
    gemini_key = settings.GOOGLE_API_KEY.strip()
    return {
        "ai_provider": settings.active_ai_provider,
        "chat_model": settings.active_chat_model,
        "embedding_model": settings.OLLAMA_EMBED_MODEL.strip()
        if int(settings.EMBEDDING_DIM) == 1024
        else settings.active_embed_model,
        "gemini_configured": bool(gemini_key and gemini_key != "your_google_api_key_here"),
        "ollama": check_ollama_status(settings),
    }


@app.post("/ai/provider")
def switch_ai_provider(body: AIProviderRequest, request: Request) -> dict:
    """Switch active AI chat/evaluation provider (`ollama` or `gemini`) live."""
    require_current_user(request)
    try:
        active = set_runtime_ai_provider(body.provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    gemini_key = settings.GOOGLE_API_KEY.strip()
    return {
        "ai_provider": active,
        "chat_model": settings.active_chat_model,
        "embedding_model": settings.OLLAMA_EMBED_MODEL.strip()
        if int(settings.EMBEDDING_DIM) == 1024
        else settings.active_embed_model,
        "gemini_configured": bool(gemini_key and gemini_key != "your_google_api_key_here"),
        "ollama": check_ollama_status(settings),
    }


@app.get("/documents", response_model=DocumentsResponse)
def list_documents(request: Request) -> DocumentsResponse:
    """List raw documents in the user's organization folder and accessible chunks in pgvector."""
    user = require_current_user(request)
    org_id = user["organization_id"]
    org_docs_dir = settings.org_documents_dir(org_id)
    files_on_disk = sorted(
        str(p.relative_to(org_docs_dir))
        for p in org_docs_dir.rglob("*")
        if p.is_file() and not p.name.startswith(".")
    )

    infra = check_infrastructure_health()
    if infra["postgres"]:
        sync_pending_local_documents(organization_id=org_id, blocking=False)
        stats = get_index_stats(
            user_id=user["id"],
            organization_id=org_id,
        )
    else:
        stats = IndexStats(
            collection_name="pgvector",
            total_chunks=0,
            indexed_files=[],
            source_counts={},
        )

    return DocumentsResponse(
        documents_dir=str(org_docs_dir),
        files_on_disk=files_on_disk,
        index_stats=stats,
    )


@app.post("/documents/upload")
async def upload_documents(
    request: Request,
    files: list[UploadFile] = File(...),
    auto_ingest: bool = Query(default=True),
) -> dict:
    """Upload one or more documents to the user's isolated folder and optionally index them."""
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required.")

    user = require_current_user(request)
    org_id = user["organization_id"]
    org_docs_dir = settings.org_documents_dir(org_id)
    saved_paths: list[Path] = []

    for upload in files:
        safe_name = Path(upload.filename or "").name
        if not safe_name or safe_name in {".", ".."}:
            raise HTTPException(status_code=400, detail="Uploaded file is missing a filename.")

        destination = org_docs_dir / safe_name
        with destination.open("wb") as buffer:
            shutil.copyfileobj(upload.file, buffer)
        saved_paths.append(destination)

    if not auto_ingest:
        return {"status": "uploaded", "saved_files": [p.name for p in saved_paths]}

    try:
        result = ingest_documents(
            input_files=saved_paths,
            reset=False,
            organization_id=org_id,
        )
        return {
            "status": "uploaded_and_ingested",
            "saved_files": [p.name for p in saved_paths],
            "ingestion": result.model_dump(),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Ingestion failed: {exc}") from exc


@app.post("/ingest", response_model=IngestionResult)
def trigger_ingestion(
    request: Request,
    payload: IngestRequest | None = None,
) -> IngestionResult:
    """Ingest all supported documents from the user's organization folder into pgvector."""
    user = require_current_user(request)
    reset = payload.reset if payload else False
    try:
        return ingest_documents(reset=reset, organization_id=user["organization_id"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Ingestion failed: {exc}") from exc


@app.post("/connectors/{provider}/sync")
def sync_connector(
    provider: str,
    request: Request,
    response: Response,
    payload: SyncRequest | None = None,
) -> dict:
    """Sync items from a connected OAuth provider (Gmail, Slack, GitHub, Notion, Drive)."""
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=404, detail=f"Unsupported provider: {provider}")

    user = require_current_user(request)
    try:
        return sync_provider_for_user(
            user_id=user["id"],
            organization_id=user["organization_id"],
            provider=provider,
            limit=payload.limit if payload else None,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"{provider} sync failed: {exc}") from exc


@app.post("/webhooks/{provider}")
async def handle_provider_webhook(provider: str, request: Request) -> dict:
    """Receive webhook / Events API notifications from connected platforms."""
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=404, detail=f"Unsupported provider: {provider}")

    payload = await request.json()
    headers = {k.lower(): v for k, v in request.headers.items()}
    user = require_current_user(request)
    connector = get_connector(
        provider=provider,
        user_id=user["id"],
        organization_id=user["organization_id"],
    )
    if provider == "slack" and payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}
    try:
        return connector.handle_webhook(payload=payload, headers=headers)
    except PermissionError:
        return {"status": "accepted_no_active_connection", "provider": provider}


@app.get("/mentions/search", response_model=list[MentionEntity])
def search_mentions(
    request: Request,
    response: Response,
    q: str = Query(default="", description="Search query for @ mentions."),
    limit: int = Query(default=12, ge=1, le=25),
) -> list[MentionEntity]:
    """Search authorized platforms, documents, projects, and org users for @ mentions."""
    if not check_infrastructure_health()["postgres"]:
        return []
    user = require_current_user(request)
    return search_accessible_mentions(
        user_id=user["id"],
        organization_id=user["organization_id"],
        user_role=user.get("role", "member"),
        query=q,
        limit=limit,
    )


@app.post("/query", response_model=QueryResult)
def query_assistant(
    payload: QueryRequest,
    request: Request,
    response: Response,
) -> QueryResult:
    """Query accessible pgvector knowledge and synthesize a grounded Gemini answer."""
    user = require_current_user(request)
    try:
        return query_knowledge_base(
            question=payload.question,
            top_k=payload.top_k,
            file_name=payload.file_name,
            source_type=payload.source_type,
            user_id=user["id"],
            organization_id=user["organization_id"],
            user_role=user.get("role", "member"),
            mentions=payload.mentions,
            hybrid=payload.hybrid,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except EmptyKnowledgeBaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Query failed: {exc}") from exc


@app.post("/query/stream")
def stream_assistant(
    payload: QueryRequest,
    request: Request,
    response: Response,
):
    """Stream grounded Gemini RAG tokens and permission-aware citations over SSE."""
    user = require_current_user(request)
    try:
        settings.validate_api_key()
        stats = get_index_stats(
            user_id=user["id"],
            organization_id=user["organization_id"],
        )
        scope = resolve_mention_scope(
            user_id=user["id"],
            organization_id=user["organization_id"],
            user_role=user.get("role", "member"),
            mentions=payload.mentions,
        )
        has_non_talent_scope = bool(
            payload.file_name
            or (payload.source_type and payload.source_type != "talent")
            or scope.get("document_titles")
            or scope.get("platforms")
            or scope.get("projects")
            or scope.get("owners")
        )
        if stats.total_chunks == 0 and has_non_talent_scope:
            raise EmptyKnowledgeBaseError(
                "Knowledge base is empty. Ingest documents or sync a connector before querying."
            )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except EmptyKnowledgeBaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    generator = stream_knowledge_base(
        question=payload.question,
        top_k=payload.top_k,
        file_name=payload.file_name,
        source_type=payload.source_type,
        user_id=user["id"],
        organization_id=user["organization_id"],
        user_role=user.get("role", "member"),
        mentions=payload.mentions,
        hybrid=payload.hybrid,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/retrieve", response_model=list[SourceCitation])
def retrieve_chunks(
    payload: QueryRequest,
    request: Request,
    response: Response,
) -> list[SourceCitation]:
    """Retrieve permission-filtered chunks from pgvector without LLM synthesis."""
    user = require_current_user(request)
    try:
        return retrieve_context(
            question=payload.question,
            top_k=payload.top_k,
            file_name=payload.file_name,
            source_type=payload.source_type,
            user_id=user["id"],
            organization_id=user["organization_id"],
            user_role=user.get("role", "member"),
            mentions=payload.mentions,
            hybrid=payload.hybrid,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except EmptyKnowledgeBaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Retrieval failed: {exc}") from exc


_run_talent_op = run_talent_op


@app.get("/talent/dashboard")
def talent_dashboard_summary(request: Request) -> dict:
    """Return workspace-wide Hiring Dashboard KPIs, every-job counts, and candidate list."""
    user = require_current_user(request)
    return _run_talent_op(lambda: get_talent_dashboard(user["organization_id"]))


@app.get("/talent/dashboard/export/excel")
def talent_dashboard_export_excel(
    request: Request,
    status_filter: str = Query(default="all"),
    job_id: str | None = Query(default=None),
) -> Response:
    """Download cross-job Hiring Dashboard workbook (.xlsx)."""
    user = require_current_user(request)
    xlsx_bytes, filename = _run_talent_op(
        lambda: export_talent_dashboard_excel(
            organization_id=user["organization_id"],
            status_filter=status_filter,
            job_id=job_id,
        )
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/talent/jobs")
def talent_list_jobs(request: Request, response: Response) -> list[dict]:
    """List HR jobs configured in Email AI Talent."""
    user = require_current_user(request)
    return _run_talent_op(lambda: list_jobs(user["organization_id"]))


@app.post("/talent/jobs")
def talent_create_job(
    payload: RecruitmentJobPayload,
    request: Request,
    response: Response,
) -> dict:
    """Step 1: Create an HR job with required skills, optional skills, and rubric weights."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: create_job(user["organization_id"], user["id"], payload)
    )


@app.post("/talent/jobs/linkedin-draft")
def talent_linkedin_draft(
    payload: RecruitmentJobPayload,
    request: Request,
    response: Response,
) -> dict:
    """Draft a formatted LinkedIn hiring announcement for a job description."""
    require_current_user(request)
    return _run_talent_op(lambda: draft_linkedin_job_post(payload, use_ai=True))


@app.post("/talent/jobs/{job_id}/publish-linkedin")
def talent_publish_job_linkedin(
    job_id: str,
    payload: LinkedInPostPayload,
    request: Request,
    response: Response,
) -> dict:
    """Publish (or re-publish) an Email AI Talent job opening to connected LinkedIn."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: publish_job_to_linkedin(
            organization_id=user["organization_id"],
            user_id=user["id"],
            job_id=job_id,
            custom_text=payload.text,
        )
    )


@app.put("/talent/jobs/{job_id}")
def talent_update_job(
    job_id: str,
    payload: RecruitmentJobPayload,
    request: Request,
    response: Response,
) -> dict:
    """Update an HR job opening and its rubric weights."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: update_job(user["organization_id"], job_id, payload)
    )


@app.post("/talent/jobs/{job_id}/archive")
def talent_archive_job(
    job_id: str,
    request: Request,
    response: Response,
    archived: bool = Query(default=True),
) -> dict:
    """Archive or unarchive a job without deleting any candidate or evaluation records."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: set_job_archive_state(user["organization_id"], job_id, archived)
    )


@app.delete("/talent/jobs/{job_id}")
def talent_delete_job(
    job_id: str,
    request: Request,
    response: Response,
) -> dict:
    """Permanently delete a job opening and its job-scoped candidates."""
    user = require_current_user(request)
    return _run_talent_op(lambda: delete_job(user["organization_id"], job_id))


@app.get("/talent/jobs/{job_id}/candidates")
def talent_job_candidates(
    job_id: str,
    request: Request,
    response: Response,
) -> dict:
    """List extracted & evaluated candidates for an HR job."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: list_candidates_for_job(user["organization_id"], job_id)
    )


@app.post("/talent/jobs/{job_id}/sync-gmail")
def talent_sync_gmail(
    job_id: str,
    request: Request,
    response: Response,
    limit: int = Query(default=25, ge=1, le=50),
    window: str = Query(default="7d"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    tz_offset_minutes: int | None = Query(default=None),
) -> dict:
    """Step 2-4: Scan Gmail recruitment attachments within date window, OCR/extract, and evaluate."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: sync_resumes_from_gmail(
            organization_id=user["organization_id"],
            user_id=user["id"],
            job_id=job_id,
            limit=limit,
            window=window,
            start_date=start_date,
            end_date=end_date,
            tz_offset_minutes=tz_offset_minutes,
        )
    )


@app.post("/talent/jobs/{job_id}/sync-outlook")
def talent_sync_outlook(
    job_id: str,
    request: Request,
    response: Response,
    limit: int = Query(default=25, ge=1, le=50),
    window: str = Query(default="7d"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    tz_offset_minutes: int | None = Query(default=None),
) -> dict:
    """Step 2b-4: Scan Outlook recruitment attachments within date window, OCR/extract, and evaluate."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: sync_resumes_from_outlook(
            organization_id=user["organization_id"],
            user_id=user["id"],
            job_id=job_id,
            limit=limit,
            window=window,
            start_date=start_date,
            end_date=end_date,
            tz_offset_minutes=tz_offset_minutes,
        )
    )


@app.post("/talent/jobs/{job_id}/upload")
async def talent_upload_resumes(
    job_id: str,
    request: Request,
    response: Response,
    files: list[UploadFile] = File(...),
) -> dict:
    """Step 2b-4: Upload PDF/DOCX/scanned resume files directly and auto-evaluate."""
    user = require_current_user(request)
    imported: list[dict] = []
    skipped = 0
    errors: list[str] = []
    for file in files:
        filename = Path(file.filename or "resume.pdf").name
        raw_bytes = b""
        try:
            raw_bytes = await file.read()
            res = ingest_resume_upload_for_job(
                organization_id=user["organization_id"],
                user_id=user["id"],
                job_id=job_id,
                filename=filename,
                raw_bytes=raw_bytes,
            )
            if res["created"]:
                imported.append(res["candidate"])
            else:
                skipped += 1
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            errors.append(f"{filename}: {exc}")
        finally:
            raw_bytes = b""
            await file.close()
    return {
        "status": "ok",
        "imported": len(imported),
        "duplicates_skipped": skipped,
        "errors": errors,
        "candidates": imported,
    }


@app.post("/talent/jobs/{job_id}/reevaluate")
def talent_reevaluate(
    job_id: str,
    request: Request,
    response: Response,
) -> dict:
    """Re-run Step 4 rubric evaluation after HR updates required skills or weights."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: reevaluate_job_candidates(user["organization_id"], job_id)
    )


@app.post("/talent/candidates/{candidate_id}/decision")
def talent_hr_decision(
    candidate_id: str,
    payload: HRApprovalPayload,
    request: Request,
    response: Response,
) -> dict:
    """Step 5: Record mandatory human HR approval decision."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: submit_hr_decision(
            organization_id=user["organization_id"],
            user_id=user["id"],
            candidate_id=candidate_id,
            payload=payload,
            actor_name=user.get("display_name") or user.get("email") or user["id"],
        )
    )


@app.post("/talent/candidates/{candidate_id}/call")
def talent_update_call(
    candidate_id: str,
    payload: CallUpdatePayload,
    request: Request,
    response: Response,
) -> dict:
    """Step 5b: HR manually updates candidate calling status, timestamp, and call notes."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: update_candidate_call_status(
            organization_id=user["organization_id"],
            user_id=user["id"],
            candidate_id=candidate_id,
            payload=payload,
            actor_name=user.get("display_name") or user.get("email") or user["id"],
        )
    )


@app.post("/talent/candidates/{candidate_id}/check-availability")
def talent_check_availability(
    candidate_id: str,
    payload: AvailabilityCheckPayload,
    request: Request,
    response: Response,
) -> dict:
    """Check interviewer free/busy availability via Google Calendar API."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: check_candidate_availability(
            organization_id=user["organization_id"],
            user_id=user["id"],
            candidate_id=candidate_id,
            payload=payload,
            actor_name=user.get("display_name") or user.get("email") or user["id"],
        )
    )


@app.post("/talent/candidates/{candidate_id}/schedule-interview")
def talent_schedule_interview(
    candidate_id: str,
    payload: ScheduleInterviewPayload,
    request: Request,
    response: Response,
) -> dict:
    """Step 5c: Schedule Google Meet via Calendar API and send Gmail invite."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: schedule_candidate_interview(
            organization_id=user["organization_id"],
            user_id=user["id"],
            candidate_id=candidate_id,
            payload=payload,
            actor_name=user.get("display_name") or user.get("email") or user["id"],
        )
    )


@app.post("/talent/candidates/{candidate_id}/interview-status")
def talent_update_interview_status(
    candidate_id: str,
    payload: InterviewStatusPayload,
    request: Request,
    response: Response,
) -> dict:
    """Update interview progress status separately from calling status."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: update_candidate_interview_status(
            organization_id=user["organization_id"],
            user_id=user["id"],
            candidate_id=candidate_id,
            payload=payload,
            actor_name=user.get("display_name") or user.get("email") or user["id"],
        )
    )


@app.delete("/talent/candidates/{candidate_id}")
def talent_delete_candidate(
    candidate_id: str,
    request: Request,
    response: Response,
    permanent: bool = Query(default=False),
) -> dict:
    """Soft-delete candidate to Deleted tab or permanently delete when permanent=true."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: delete_candidate(
            organization_id=user["organization_id"],
            user_id=user["id"],
            candidate_id=candidate_id,
            permanent=permanent,
        )
    )


@app.post("/talent/candidates/{candidate_id}/restore")
def talent_restore_candidate(
    candidate_id: str,
    request: Request,
    response: Response,
) -> dict:
    """Restore a soft-deleted candidate back to Pending HR Approval."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: restore_candidate(
            organization_id=user["organization_id"],
            candidate_id=candidate_id,
        )
    )


@app.post("/talent/jobs/{job_id}/chat")
def talent_candidate_chat(
    job_id: str,
    payload: CandidateChatPayload,
    request: Request,
    response: Response,
) -> dict:
    """Step 6: Grounded AI conversation over candidate resume(s), JD, and scorecard."""
    user = require_current_user(request)
    return _run_talent_op(
        lambda: chat_with_candidate_context(
            organization_id=user["organization_id"],
            job_id=job_id,
            payload=payload,
        )
    )


@app.get("/talent/jobs/{job_id}/export/excel")
def talent_export_job_excel(
    job_id: str,
    request: Request,
    response: Response,
    status_filter: str = Query(default="all"),
) -> Response:
    """Download job candidate profiles, rubric scores, and interview statuses as Excel (.xlsx)."""
    user = require_current_user(request)
    xlsx_bytes, filename = _run_talent_op(
        lambda: export_job_candidates_excel(
            organization_id=user["organization_id"],
            job_id=job_id,
            status_filter=status_filter,
        )
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/talent/jobs/{job_id}/export/pdf")
def talent_export_job_pdf(
    job_id: str,
    request: Request,
    response: Response,
    status_filter: str = Query(default="all"),
) -> Response:
    """Download 1-page Candidate Scorecard PDF dossiers for candidates in a job."""
    user = require_current_user(request)
    pdf_bytes, filename = _run_talent_op(
        lambda: export_job_scorecards_pdf(
            organization_id=user["organization_id"],
            job_id=job_id,
            status_filter=status_filter,
        )
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/talent/candidates/{candidate_id}/export/pdf")
def talent_export_candidate_pdf(
    candidate_id: str,
    request: Request,
    response: Response,
) -> Response:
    """Download a single candidate's 1-page structured Candidate Scorecard PDF dossier."""
    user = require_current_user(request)
    pdf_bytes, filename = _run_talent_op(
        lambda: export_candidate_scorecard_pdf(
            organization_id=user["organization_id"],
            candidate_id=candidate_id,
        )
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if __name__ == "__main__":
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
