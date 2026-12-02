"""Permission-aware PostgreSQL (pgvector + tsvector) hybrid retrieval and Gemini SSE streaming."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Iterator

from llama_index.core import PromptTemplate
from llama_index.core import Settings as LlamaSettings
from pydantic import BaseModel
from sqlalchemy import func, or_, select

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import configure_llama_index, settings
from backend.database import DocumentChunk, get_db, init_db
from backend.mentions import MentionReference, resolve_mention_scope

ENTERPRISE_QA_PROMPT = PromptTemplate(
    "You are an Enterprise AI Assistant. Answer the user's question using ONLY "
    "the provided context excerpts below.\n"
    "If the context does not contain enough information to answer reliably, "
    "state that clearly and do not fabricate details.\n\n"
    "Context:\n"
    "---------------------\n"
    "{context_str}\n"
    "---------------------\n"
    "Question: {query_str}\n"
    "Answer: "
)


class EmptyKnowledgeBaseError(RuntimeError):
    """Raised when querying before any accessible documents have been indexed."""


class SourceCitation(BaseModel):
    """Permission-aware source citation attached to RAG answers."""

    file_name: str
    source_type: str = "local"
    source_url: str | None = None
    score: float | None = None
    page_label: str | None = None
    excerpt: str


class QueryResult(BaseModel):
    """Structured RAG response containing the answer and supporting citations."""

    question: str
    answer: str
    retrieval_mode: str = "hybrid"
    sources: list[SourceCitation]


class IndexStats(BaseModel):
    """Summary of accessible documents and chunks in PostgreSQL/pgvector."""

    collection_name: str
    total_chunks: int
    indexed_files: list[str]
    source_counts: dict[str, int] = {}


def _permission_predicates(
    organization_id: str,
    user_id: str | None,
    source_type: str | None = None,
    file_name: str | None = None,
    project_id: str | None = None,
    mention_scope: dict | None = None,
):
    """Build strict SQLAlchemy predicates for multi-tenant RBAC/ACL enforcement."""
    preds = [DocumentChunk.organization_id == organization_id]

    if user_id:
        preds.append(
            or_(
                DocumentChunk.owner_id == user_id,
                DocumentChunk.access_permissions.contains(["org:all"]),
                DocumentChunk.access_permissions.contains([f"user:{user_id}"]),
            )
        )
    else:
        preds.append(DocumentChunk.access_permissions.contains(["org:all"]))

    if source_type:
        preds.append(DocumentChunk.source_platform == source_type)
    if file_name:
        preds.append(DocumentChunk.document_title == file_name)
    if project_id:
        preds.append(DocumentChunk.project_id == project_id)

    if mention_scope:
        scope_clauses = []
        if mention_scope.get("document_titles"):
            scope_clauses.append(
                DocumentChunk.document_title.in_(mention_scope["document_titles"])
            )
        if mention_scope.get("platforms"):
            scope_clauses.append(
                DocumentChunk.source_platform.in_(mention_scope["platforms"])
            )
        if mention_scope.get("projects"):
            scope_clauses.append(
                DocumentChunk.project_id.in_(mention_scope["projects"])
            )
        if mention_scope.get("owners"):
            scope_clauses.append(
                DocumentChunk.owner_id.in_(mention_scope["owners"])
            )
        if scope_clauses:
            preds.append(or_(*scope_clauses))

    return preds


def get_index_stats(
    user_id: str | None = None,
    organization_id: str | None = None,
) -> IndexStats:
    """Inspect accessible chunks and files in PostgreSQL without calling the LLM."""
    org_id = organization_id or settings.DEFAULT_ORG_ID
    try:
        init_db()
        with get_db() as db:
            preds = _permission_predicates(org_id, user_id)
            total_chunks = (
                db.query(func.count(DocumentChunk.id)).filter(*preds).scalar() or 0
            )
            title_rows = (
                db.query(DocumentChunk.document_title)
                .filter(*preds)
                .distinct()
                .all()
            )
            platform_rows = (
                db.query(DocumentChunk.source_platform, func.count(DocumentChunk.id))
                .filter(*preds)
                .group_by(DocumentChunk.source_platform)
                .all()
            )
    except Exception:
        return IndexStats(
            collection_name="pgvector",
            total_chunks=0,
            indexed_files=[],
            source_counts={},
        )

    return IndexStats(
        collection_name="pgvector",
        total_chunks=int(total_chunks),
        indexed_files=sorted(row[0] for row in title_rows if row[0]),
        source_counts={row[0]: int(row[1]) for row in platform_rows},
    )


def _search_chunks(
    question: str,
    top_k: int,
    user_id: str | None,
    organization_id: str,
    user_role: str = "member",
    source_type: str | None = None,
    file_name: str | None = None,
    project_id: str | None = None,
    mentions: list[MentionReference] | None = None,
    hybrid: bool = True,
) -> tuple[list[tuple[DocumentChunk, float]], str, str]:
    """Run RBAC-enforced pgvector semantic search + PostgreSQL tsvector keyword search with RRF."""
    configure_llama_index()
    mention_scope = resolve_mention_scope(
        user_id=user_id or "",
        organization_id=organization_id,
        user_role=user_role,
        mentions=mentions or [],
    )
    stats = get_index_stats(user_id=user_id, organization_id=organization_id)
    has_non_talent_scope = bool(
        file_name
        or (source_type and source_type != "talent")
        or mention_scope.get("document_titles")
        or mention_scope.get("platforms")
        or mention_scope.get("projects")
        or mention_scope.get("owners")
    )
    explicit_talent_only = bool(
        (source_type == "talent" or mention_scope.get("talent_enabled"))
        and not has_non_talent_scope
    )
    if explicit_talent_only:
        return [], "talent", mention_scope

    if stats.total_chunks == 0:
        if has_non_talent_scope:
            raise EmptyKnowledgeBaseError(
                "Knowledge base is empty. Ingest documents or sync a connector before querying."
            )
        return [], "direct", mention_scope

    query_embedding = LlamaSettings.embed_model.get_query_embedding(question)
    preds = _permission_predicates(
        organization_id=organization_id,
        user_id=user_id,
        source_type=source_type,
        file_name=file_name,
        project_id=project_id,
        mention_scope=mention_scope,
    )
    candidate_limit = max(top_k * 2, 12)

    with get_db() as db:
        distance_expr = DocumentChunk.embedding.cosine_distance(query_embedding)
        vec_stmt = (
            select(DocumentChunk, (1.0 - distance_expr).label("score"))
            .where(*preds)
            .order_by(distance_expr.asc())
            .limit(candidate_limit)
        )
        vec_rows = db.execute(vec_stmt).all()

        use_hybrid = hybrid and settings.HYBRID_SEARCH_ENABLED
        kw_rows = []
        if use_hybrid:
            ts_query = func.plainto_tsquery("english", question)
            kw_score_expr = func.ts_rank_cd(DocumentChunk.search_tsv, ts_query)
            kw_stmt = (
                select(DocumentChunk, kw_score_expr.label("score"))
                .where(*preds, DocumentChunk.search_tsv.op("@@")(ts_query))
                .order_by(kw_score_expr.desc())
                .limit(candidate_limit)
            )
            kw_rows = db.execute(kw_stmt).all()

        if not use_hybrid:
            ranked = [(row[0], float(row[1] or 0.0)) for row in vec_rows[:top_k]]
            return ranked, "vector", mention_scope

        # Reciprocal Rank Fusion combining semantic pgvector and PostgreSQL full-text ranks.
        rrf_scores: dict[str, float] = {}
        chunk_map: dict[str, DocumentChunk] = {}
        raw_sim: dict[str, float] = {}
        k_const = 60.0

        for rank, (chunk, sim_score) in enumerate(vec_rows, start=1):
            chunk_map[chunk.id] = chunk
            raw_sim[chunk.id] = float(sim_score or 0.0)
            rrf_scores[chunk.id] = rrf_scores.get(chunk.id, 0.0) + (
                settings.VECTOR_WEIGHT / (k_const + rank)
            )

        for rank, (chunk, _) in enumerate(kw_rows, start=1):
            chunk_map[chunk.id] = chunk
            rrf_scores[chunk.id] = rrf_scores.get(chunk.id, 0.0) + (
                settings.effective_keyword_weight / (k_const + rank)
            )

        ordered_ids = sorted(
            rrf_scores.keys(),
            key=lambda cid: rrf_scores[cid],
            reverse=True,
        )[:top_k]

        results = [
            (chunk_map[cid], raw_sim.get(cid, rrf_scores[cid]))
            for cid in ordered_ids
        ]
        return results, "hybrid", mention_scope


def _to_citations(chunks: list[tuple[DocumentChunk, float]]) -> list[SourceCitation]:
    citations: list[SourceCitation] = []
    seen_sources: set[tuple[str, str | None]] = set()
    for chunk, score in chunks:
        key = (chunk.document_title, chunk.source_url)
        if key in seen_sources:
            continue
        seen_sources.add(key)
        text = chunk.content.strip()
        citations.append(
            SourceCitation(
                file_name=chunk.document_title,
                source_type=chunk.source_platform,
                source_url=chunk.source_url,
                score=round(float(score), 4),
                page_label=chunk.page_label,
                excerpt=text[:360] + ("..." if len(text) > 360 else ""),
            )
        )
    return citations


def _build_prompt(
    question: str,
    chunks: list[tuple[DocumentChunk, float]],
    mention_hint: str = "",
    talent_context: str = "",
) -> str:
    context_blocks = []
    for idx, (chunk, _) in enumerate(chunks, start=1):
        header = f"[{idx}] {chunk.document_title} ({chunk.source_platform})"
        if chunk.page_label:
            header += f" p.{chunk.page_label}"
        context_blocks.append(f"{header}\n{chunk.content}")
    if talent_context:
        context_blocks.append(talent_context)

    if not context_blocks:
        return (
            "You are a helpful Enterprise AI Assistant. No enterprise documents, Email AI Talent records, "
            "or connector sources are currently indexed in the knowledge base.\n"
            "Answer greetings or general questions concisely and clearly. If the user asks about private "
            "company documents, jobs, candidates, emails, GitHub, Slack, Calendar, or Notion data, let them know "
            "they can upload documents, add hiring jobs/candidates in Email AI Talent, or sync apps in the sidebar.\n\n"
            f"Question: {question}\n"
            "Answer:"
        )

    context_str = "\n\n---\n\n".join(context_blocks)
    effective_question = (
        f"{question}\n(Referenced entities: {mention_hint})"
        if mention_hint
        else question
    )
    return ENTERPRISE_QA_PROMPT.format(context_str=context_str, query_str=effective_question)


def _gather_talent_for_scope(
    organization_id: str,
    question: str,
    mention_scope: dict,
    file_name: str | None,
    source_type: str | None,
) -> tuple[str, list[SourceCitation]]:
    has_non_talent_scope = bool(
        file_name
        or (source_type and source_type != "talent")
        or mention_scope.get("document_titles")
        or mention_scope.get("platforms")
        or mention_scope.get("projects")
        or mention_scope.get("owners")
    )
    should_include = bool(
        source_type == "talent"
        or mention_scope.get("talent_enabled")
        or not has_non_talent_scope
    )
    if not should_include:
        return "", []

    from backend.talent import get_talent_assistant_context

    raw_ctx, raw_cits = get_talent_assistant_context(
        organization_id=organization_id,
        question=question,
        job_ids=mention_scope.get("talent_job_ids") or None,
        candidate_ids=mention_scope.get("talent_candidate_ids") or None,
    )
    return raw_ctx, [SourceCitation(**c) for c in raw_cits]


def retrieve_context(
    question: str,
    top_k: int | None = None,
    file_name: str | None = None,
    source_type: str | None = None,
    user_id: str | None = None,
    organization_id: str | None = None,
    user_role: str = "member",
    mentions: list[MentionReference] | None = None,
    hybrid: bool = True,
) -> list[SourceCitation]:
    """Retrieve permission-filtered document chunks and Email AI Talent citations."""
    org_id = organization_id or settings.DEFAULT_ORG_ID
    chunks, _, mention_scope = _search_chunks(
        question=question,
        top_k=top_k or settings.TOP_K,
        user_id=user_id,
        organization_id=org_id,
        user_role=user_role,
        source_type=source_type,
        file_name=file_name,
        mentions=mentions,
        hybrid=hybrid,
    )
    _, talent_cits = _gather_talent_for_scope(
        org_id, question, mention_scope, file_name, source_type
    )
    return _to_citations(chunks) + talent_cits


def query_knowledge_base(
    question: str,
    top_k: int | None = None,
    file_name: str | None = None,
    source_type: str | None = None,
    user_id: str | None = None,
    organization_id: str | None = None,
    user_role: str = "member",
    mentions: list[MentionReference] | None = None,
    hybrid: bool = True,
) -> QueryResult:
    """Retrieve permission-filtered chunks + Email AI Talent context and generate an answer."""
    org_id = organization_id or settings.DEFAULT_ORG_ID
    chunks, mode, mention_scope = _search_chunks(
        question=question,
        top_k=top_k or settings.TOP_K,
        user_id=user_id,
        organization_id=org_id,
        user_role=user_role,
        source_type=source_type,
        file_name=file_name,
        mentions=mentions,
        hybrid=hybrid,
    )
    talent_ctx, talent_cits = _gather_talent_for_scope(
        org_id, question, mention_scope, file_name, source_type
    )
    if mode == "direct" and talent_ctx:
        mode = "talent"
    citations = _to_citations(chunks) + talent_cits
    prompt = _build_prompt(
        question,
        chunks,
        mention_hint=mention_scope.get("prompt_hint", ""),
        talent_context=talent_ctx,
    )
    completion = LlamaSettings.llm.complete(prompt)
    return QueryResult(
        question=question,
        answer=str(completion.text).strip(),
        retrieval_mode=mode,
        sources=citations,
    )


def _format_sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


def stream_knowledge_base(
    question: str,
    top_k: int | None = None,
    file_name: str | None = None,
    source_type: str | None = None,
    user_id: str | None = None,
    organization_id: str | None = None,
    user_role: str = "member",
    mentions: list[MentionReference] | None = None,
    hybrid: bool = True,
) -> Iterator[str]:
    """Stream AI synthesis tokens and permission-aware citations (Docs + Email AI Talent) over SSE."""
    org_id = organization_id or settings.DEFAULT_ORG_ID
    chunks, mode, mention_scope = _search_chunks(
        question=question,
        top_k=top_k or settings.TOP_K,
        user_id=user_id,
        organization_id=org_id,
        user_role=user_role,
        source_type=source_type,
        file_name=file_name,
        mentions=mentions,
        hybrid=hybrid,
    )
    talent_ctx, talent_cits = _gather_talent_for_scope(
        org_id, question, mention_scope, file_name, source_type
    )
    if mode == "direct" and talent_ctx:
        mode = "talent"
    citations = _to_citations(chunks) + talent_cits
    prompt = _build_prompt(
        question,
        chunks,
        mention_hint=mention_scope.get("prompt_hint", ""),
        talent_context=talent_ctx,
    )

    try:
        full_chunks: list[str] = []
        for resp_chunk in LlamaSettings.llm.stream_complete(prompt):
            delta = getattr(resp_chunk, "delta", "") or ""
            if not delta:
                continue
            full_chunks.append(delta)
            yield _format_sse("token", {"delta": delta})

        yield _format_sse(
            "done",
            {
                "question": question,
                "answer": "".join(full_chunks).strip(),
                "retrieval_mode": mode,
                "sources": [c.model_dump() for c in citations],
            },
        )
    except Exception as exc:
        yield _format_sse("error", {"detail": str(exc)})
