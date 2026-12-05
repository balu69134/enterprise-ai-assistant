"""Centralized ingestion pipeline supporting local files, DOCX/XLSX/PDF, and connectors."""

from __future__ import annotations

import argparse
import hashlib
import logging
import sys
import threading
from pathlib import Path
from typing import Iterable

from llama_index.core import Settings as LlamaSettings
from llama_index.core.node_parser import SentenceSplitter
from pydantic import BaseModel

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import configure_llama_index, settings
from backend.connectors.base_connector import NormalizedDocument
from backend.database import (
    DocumentChunk,
    DocumentRecord,
    compute_tsvector_expr,
    get_db,
    init_db,
    utc_now,
)
from backend.parsers import SUPPORTED_EXTENSIONS, extract_text_pages_from_bytes

logger = logging.getLogger(__name__)


class IngestionResult(BaseModel):
    """Structured outcome of a document ingestion run."""

    status: str
    documents_loaded: int
    total_chunks_in_store: int
    files: list[str]
    skipped_files: list[str] = []
    message: str


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _document_pk(
    organization_id: str,
    source_platform: str,
    source_document_id: str,
    owner_id: str,
) -> str:
    raw = f"{organization_id}|{source_platform}|{source_document_id}|{owner_id}"
    return f"doc_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:28]}"


def _discover_files(
    source_dir: Path,
    input_files: Iterable[Path] | None = None,
) -> tuple[list[Path], list[str]]:
    candidates = (
        [Path(p) for p in input_files]
        if input_files is not None
        else [p for p in source_dir.rglob("*") if p.is_file()]
    )

    supported: list[Path] = []
    skipped: list[str] = []

    for path in sorted(candidates):
        if path.name.startswith("."):
            continue
        if path.suffix.lower() in SUPPORTED_EXTENSIONS:
            supported.append(path)
        else:
            skipped.append(path.name)

    return supported, skipped


def ingest_normalized_documents(
    organization_id: str,
    source_platform: str,
    owner_id: str,
    documents: list[NormalizedDocument],
    deleted_source_ids: list[str] | None = None,
    replace_all_for_owner_platform: bool = False,
) -> IngestionResult:
    """Deduplicate, chunk, embed, and persist normalized documents into PostgreSQL/pgvector."""
    init_db()
    configure_llama_index()
    splitter = SentenceSplitter(
        chunk_size=settings.CHUNK_SIZE,
        chunk_overlap=settings.CHUNK_OVERLAP,
    )

    with get_db() as db:
        if replace_all_for_owner_platform:
            db.query(DocumentRecord).filter_by(
                organization_id=organization_id,
                source_platform=source_platform,
                owner_id=owner_id,
            ).delete()

        for del_id in deleted_source_ids or []:
            db.query(DocumentRecord).filter_by(
                organization_id=organization_id,
                source_platform=source_platform,
                source_document_id=del_id,
                owner_id=owner_id,
            ).delete()

    to_embed_items: list[tuple[NormalizedDocument, str, str, list[str]]] = []
    skipped_unchanged = 0
    titles: set[str] = set()

    with get_db() as db:
        for doc in documents:
            cleaned = doc.content.strip()
            if not cleaned:
                continue
            doc_pk = _document_pk(
                organization_id=organization_id,
                source_platform=source_platform,
                source_document_id=doc.source_document_id,
                owner_id=owner_id,
            )
            c_hash = _content_hash(cleaned)
            existing = db.get(DocumentRecord, doc_pk)
            if existing and existing.content_hash == c_hash:
                existing.last_synced_at = utc_now()
                skipped_unchanged += 1
                titles.add(doc.document_title)
                continue

            chunks = splitter.split_text(cleaned)
            if chunks:
                to_embed_items.append((doc, doc_pk, c_hash, chunks))
                titles.add(doc.document_title)

    if to_embed_items:
        all_chunk_texts = [
            chunk_text
            for _, _, _, chunks in to_embed_items
            for chunk_text in chunks
        ]
        embeddings = LlamaSettings.embed_model.get_text_embedding_batch(all_chunk_texts)
        emb_cursor = 0

        with get_db() as db:
            now = utc_now()
            for doc, doc_pk, c_hash, chunks in to_embed_items:
                existing = db.get(DocumentRecord, doc_pk)
                if existing:
                    db.query(DocumentChunk).filter_by(document_id=doc_pk).delete()
                    existing.project_id = doc.project_id
                    existing.document_title = doc.document_title
                    existing.document_type = doc.document_type
                    existing.source_url = doc.source_url
                    existing.access_permissions = doc.access_permissions or [f"user:{owner_id}"]
                    existing.content_hash = c_hash
                    existing.updated_at = now
                    existing.last_synced_at = now
                else:
                    db.add(
                        DocumentRecord(
                            id=doc_pk,
                            organization_id=organization_id,
                            source_platform=source_platform,
                            source_document_id=doc.source_document_id,
                            project_id=doc.project_id,
                            owner_id=owner_id,
                            document_title=doc.document_title,
                            document_type=doc.document_type,
                            source_url=doc.source_url,
                            access_permissions=doc.access_permissions or [f"user:{owner_id}"],
                            content_hash=c_hash,
                            created_at=doc.created_at,
                            updated_at=now,
                            last_synced_at=now,
                        )
                    )

                db.flush()

                for idx, chunk_text in enumerate(chunks):
                    vec = embeddings[emb_cursor]
                    emb_cursor += 1
                    chunk_id = f"{doc_pk}_c{idx}"
                    db.add(
                        DocumentChunk(
                            id=chunk_id,
                            document_id=doc_pk,
                            organization_id=organization_id,
                            source_platform=source_platform,
                            project_id=doc.project_id,
                            owner_id=owner_id,
                            document_title=doc.document_title,
                            document_type=doc.document_type,
                            source_url=doc.source_url,
                            access_permissions=doc.access_permissions or [f"user:{owner_id}"],
                            chunk_index=idx,
                            page_label=doc.page_label,
                            content=chunk_text,
                            search_tsv=compute_tsvector_expr(f"{doc.document_title} {chunk_text}"),
                            embedding=vec,
                            metadata_json=doc.metadata_json,
                            created_at=now,
                            updated_at=now,
                        )
                    )

    with get_db() as db:
        total_chunks = db.query(DocumentChunk).filter_by(organization_id=organization_id).count()

    loaded_count = len(documents)
    return IngestionResult(
        status="success" if (loaded_count > 0 or deleted_source_ids) else "skipped",
        documents_loaded=loaded_count,
        total_chunks_in_store=total_chunks,
        files=sorted(titles),
        message=(
            f"Processed {loaded_count} section(s) from {len(titles)} source(s) "
            f"({skipped_unchanged} unchanged). Total chunks in pgvector: {total_chunks}."
        ),
    )


def ingest_documents(
    input_files: Iterable[Path] | None = None,
    reset: bool = False,
    organization_id: str | None = None,
) -> IngestionResult:
    """Ingest supported local files from the organization's documents folder into PostgreSQL + pgvector."""
    settings.ensure_directories()
    init_db()
    org_id = organization_id or settings.DEFAULT_ORG_ID
    docs_dir = settings.org_documents_dir(org_id)

    supported_paths, unsupported_names = _discover_files(
        docs_dir,
        input_files=input_files,
    )

    if not supported_paths:
        with get_db() as db:
            total_chunks = db.query(DocumentChunk).filter_by(organization_id=org_id).count()
        return IngestionResult(
            status="skipped",
            documents_loaded=0,
            total_chunks_in_store=total_chunks,
            files=[],
            skipped_files=unsupported_names,
            message=f"No supported documents found in {docs_dir}.",
        )

    normalized_docs: list[NormalizedDocument] = []
    failed_files: list[str] = []
    active_rel_ids: set[str] = set()

    for path in supported_paths:
        try:
            rel_id = str(path.relative_to(docs_dir))
        except ValueError:
            rel_id = path.name
        active_rel_ids.add(rel_id)

        try:
            raw_bytes = path.read_bytes()
            pages = extract_text_pages_from_bytes(path.name, raw_bytes)
        except Exception as exc:
            logger.warning("Failed to parse %s: %s", path.name, exc)
            failed_files.append(path.name)
            continue

        if not pages:
            continue

        for text_part, page_label in pages:
            src_id = f"{rel_id}#p{page_label}" if page_label else rel_id
            active_rel_ids.add(src_id)
            normalized_docs.append(
                NormalizedDocument(
                    organization_id=org_id,
                    source_platform="local",
                    source_document_id=src_id,
                    owner_id="shared",
                    document_title=path.name,
                    document_type=path.suffix.lower().lstrip(".") or "text",
                    content=text_part,
                    page_label=page_label,
                    access_permissions=["org:all"],
                    source_url=None,
                    metadata_json={"file_name": path.name, "relative_path": rel_id},
                )
            )

    deleted_ids: list[str] = []
    if input_files is None and not reset:
        with get_db() as db:
            existing_local = (
                db.query(DocumentRecord.source_document_id)
                .filter_by(organization_id=org_id, source_platform="local", owner_id="shared")
                .all()
            )
            deleted_ids = [
                row[0] for row in existing_local if row[0] not in active_rel_ids
            ]

    result = ingest_normalized_documents(
        organization_id=org_id,
        source_platform="local",
        owner_id="shared",
        documents=normalized_docs,
        deleted_source_ids=deleted_ids,
        replace_all_for_owner_platform=reset,
    )
    result.skipped_files = unsupported_names + failed_files
    return result


_auto_sync_lock = threading.Lock()
_auto_sync_state_lock = threading.Lock()
_auto_sync_orgs_in_flight: set[str] = set()


def has_pending_local_documents(organization_id: str | None = None) -> bool:
    """Return True when the organization's docs folder has added/removed files vs pgvector index."""
    settings.ensure_directories()
    init_db()
    org_id = organization_id or settings.DEFAULT_ORG_ID
    docs_dir = settings.org_documents_dir(org_id)
    supported_paths, _ = _discover_files(docs_dir)
    disk_titles = {p.name for p in supported_paths}

    with get_db() as db:
        rows = (
            db.query(DocumentRecord.document_title)
            .filter_by(organization_id=org_id, source_platform="local", owner_id="shared")
            .distinct()
            .all()
        )
        indexed_titles = {row[0] for row in rows if row[0]}

    return disk_titles != indexed_titles


def sync_pending_local_documents(
    organization_id: str | None = None,
    blocking: bool = False,
) -> bool:
    """Automatically index any added/removed files in the organization's documents folder."""
    org_id = organization_id or settings.DEFAULT_ORG_ID
    docs_dir = settings.org_documents_dir(org_id)

    def _run() -> None:
        try:
            with _auto_sync_lock:
                if has_pending_local_documents(org_id):
                    logger.info("Auto-syncing pending documents in %s ...", docs_dir)
                    ingest_documents(reset=False, organization_id=org_id)
        except Exception as exc:
            logger.warning("Background document auto-sync skipped: %s", exc)
        finally:
            with _auto_sync_state_lock:
                _auto_sync_orgs_in_flight.discard(org_id)

    try:
        if not has_pending_local_documents(org_id):
            return False
    except Exception:
        return False

    if blocking:
        _run()
        return True

    with _auto_sync_state_lock:
        if org_id in _auto_sync_orgs_in_flight:
            return False
        _auto_sync_orgs_in_flight.add(org_id)
    threading.Thread(target=_run, daemon=True).start()
    return True


def main() -> None:
    """CLI entrypoint for batch local document ingestion into PostgreSQL/pgvector."""
    parser = argparse.ArgumentParser(
        description="Ingest enterprise documents into PostgreSQL + pgvector."
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete and rebuild local documents before ingesting.",
    )
    args = parser.parse_args()
    print(ingest_documents(reset=args.reset).model_dump_json(indent=2))


if __name__ == "__main__":
    main()
