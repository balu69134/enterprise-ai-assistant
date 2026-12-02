"""Notion API client fetching pages, subpages, block text, and databases."""

from __future__ import annotations

from typing import Any

import httpx


def _fetch_block_children(
    client: httpx.Client,
    block_id: str,
    depth: int = 0,
) -> list[dict[str, Any]]:
    if depth > 2:
        return []
    blocks: list[dict[str, Any]] = []
    next_cursor: str | None = None
    while True:
        params: dict[str, Any] = {"page_size": 50}
        if next_cursor:
            params["start_cursor"] = next_cursor
        resp = client.get(f"https://api.notion.com/v1/blocks/{block_id}/children", params=params)
        if not resp.is_success:
            break
        data = resp.json()
        for blk in data.get("results") or []:
            blocks.append(blk)
            if blk.get("has_children") and blk.get("type") not in {"child_page", "child_database"}:
                blocks.extend(_fetch_block_children(client, blk["id"], depth=depth + 1))
        if not data.get("has_more"):
            break
        next_cursor = data.get("next_cursor")
    return blocks


def fetch_notion_workspace(
    headers: dict[str, str],
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Search Notion pages and databases modified after `cursor`."""
    items: list[dict[str, Any]] = []
    latest_edited = cursor or ""

    with httpx.Client(timeout=25.0, headers=headers) as client:
        next_cursor: str | None = None
        results: list[dict[str, Any]] = []
        while len(results) < limit:
            body: dict[str, Any] = {
                "page_size": min(50, limit - len(results)),
                "sort": {"direction": "descending", "timestamp": "last_edited_time"},
            }
            if next_cursor:
                body["start_cursor"] = next_cursor
            resp = client.post("https://api.notion.com/v1/search", json=body)
            resp.raise_for_status()
            data = resp.json()
            batch = data.get("results") or []
            if not batch:
                break
            results.extend(batch)
            if not data.get("has_more"):
                break
            next_cursor = data.get("next_cursor")

        for obj in results:
            edited = obj.get("last_edited_time") or ""
            if cursor and edited and edited <= cursor:
                continue
            if edited > latest_edited:
                latest_edited = edited

            obj_type = obj.get("object")
            if obj_type == "page":
                obj["_blocks"] = _fetch_block_children(client, obj["id"])
            elif obj_type == "database":
                q_resp = client.post(
                    f"https://api.notion.com/v1/databases/{obj['id']}/query",
                    json={"page_size": 25},
                )
                obj["_rows"] = q_resp.json().get("results") or [] if q_resp.is_success else []
            items.append(obj)

    return {
        "items": items,
        "next_cursor": latest_edited or cursor,
    }
