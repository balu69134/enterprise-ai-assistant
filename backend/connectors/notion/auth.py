"""Notion OAuth header builder."""

from __future__ import annotations


def get_notion_headers(connection: dict) -> dict[str, str]:
    """Return Notion API v1 Bearer and version headers."""
    return {
        "Authorization": f"Bearer {connection['access_token']}",
        "Notion-Version": "2022-06-28",
        "Content-Type": "application/json",
    }
