"""Notion pages, blocks, and database normalization."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import ConnectorSyncBundle, NormalizedDocument


def _rich_text_to_str(rich_list: list[dict[str, Any]] | None) -> str:
    return "".join(item.get("plain_text", "") for item in (rich_list or [])).strip()


def _extract_title(obj: dict[str, Any]) -> str:
    if obj.get("object") == "database":
        return _rich_text_to_str(obj.get("title")) or "Untitled Database"

    props = obj.get("properties") or {}
    for prop in props.values():
        if prop.get("type") == "title":
            title = _rich_text_to_str(prop.get("title"))
            if title:
                return title
    return "Untitled Page"


def _extract_property_value(prop: dict[str, Any]) -> str:
    ptype = prop.get("type", "")
    val = prop.get(ptype)
    if val is None:
        return ""
    if ptype in {"title", "rich_text"}:
        return _rich_text_to_str(val)
    if ptype == "select":
        return val.get("name", "")
    if ptype == "multi_select":
        return ", ".join(item.get("name", "") for item in val)
    if ptype == "status":
        return val.get("name", "")
    if ptype == "date":
        return val.get("start", "")
    if ptype == "checkbox":
        return "Yes" if val else "No"
    if ptype in {"number", "url", "email", "phone_number"}:
        return str(val)
    return ""


def _blocks_to_text(blocks: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for blk in blocks:
        btype = blk.get("type", "")
        payload = blk.get(btype) or {}
        text = _rich_text_to_str(payload.get("rich_text"))
        if text:
            if btype.startswith("heading_"):
                lines.append(f"## {text}")
            elif btype in {"bulleted_list_item", "numbered_list_item"}:
                lines.append(f"- {text}")
            elif btype == "to_do":
                checked = "x" if payload.get("checked") else " "
                lines.append(f"- [{checked}] {text}")
            else:
                lines.append(text)
    return "\n".join(lines).strip()


def parse_notion_payload(
    raw_payload: dict[str, Any],
    organization_id: str,
    user_id: str,
) -> ConnectorSyncBundle:
    """Normalize Notion pages and database rows into `NormalizedDocument`s."""
    documents: list[NormalizedDocument] = []

    for obj in raw_payload.get("items") or []:
        title = _extract_title(obj)
        obj_type = obj.get("object", "page")
        source_url = obj.get("url")

        if obj_type == "page":
            props_lines = []
            for key, prop in (obj.get("properties") or {}).items():
                if prop.get("type") == "title":
                    continue
                pval = _extract_property_value(prop)
                if pval:
                    props_lines.append(f"{key}: {pval}")
            body = _blocks_to_text(obj.get("_blocks") or [])
            sections = [f"Notion Page: {title}"]
            if props_lines:
                sections.append("Properties:\n" + "\n".join(props_lines))
            if body:
                sections.append(body)
            content = "\n\n".join(sections).strip()
        else:
            row_lines: list[str] = []
            for row in obj.get("_rows") or []:
                row_title = _extract_title(row)
                fields = [
                    f"{k}={_extract_property_value(v)}"
                    for k, v in (row.get("properties") or {}).items()
                    if v.get("type") != "title" and _extract_property_value(v)
                ]
                row_lines.append(f"- {row_title}" + (f" ({'; '.join(fields)})" if fields else ""))
            content = f"Notion Database: {title}\n\n" + (
                "\n".join(row_lines) if row_lines else "Empty database."
            )

        if not content:
            continue

        documents.append(
            NormalizedDocument(
                organization_id=organization_id,
                source_platform="notion",
                source_document_id=obj["id"],
                owner_id=user_id,
                document_title=f"Notion: {title[:120]}",
                document_type=f"notion_{obj_type}",
                content=content,
                access_permissions=["org:all", f"user:{user_id}"],
                source_url=source_url,
                metadata_json={"notion_type": obj_type},
            )
        )

    return ConnectorSyncBundle(
        documents=documents,
        next_cursor=raw_payload.get("next_cursor"),
    )
