"""Slack conversation and thread normalization into `NormalizedDocument`s."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.connectors.base_connector import ConnectorSyncBundle, NormalizedDocument


def _format_ts(ts: str) -> str:
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return ts


def parse_slack_payload(
    raw_payload: dict[str, Any],
    organization_id: str,
    user_id: str,
    workspace_name: str,
) -> ConnectorSyncBundle:
    """Normalize Slack channels, messages, and thread replies."""
    users_map: dict[str, str] = raw_payload.get("users_map") or {}
    team_id = raw_payload.get("team_id") or ""
    documents: list[NormalizedDocument] = []

    for channel in raw_payload.get("channels") or []:
        channel_id = channel["id"]
        channel_name = channel["name"]
        lines: list[str] = []

        for msg in reversed(channel.get("messages") or []):
            text = (msg.get("text") or "").strip()
            if not text:
                continue
            author = users_map.get(msg.get("user", ""), msg.get("username") or "user")
            lines.append(f"[{_format_ts(msg.get('ts', ''))}] {author}: {text}")

            for reply in msg.get("_replies") or []:
                r_text = (reply.get("text") or "").strip()
                if not r_text:
                    continue
                r_author = users_map.get(reply.get("user", ""), "user")
                lines.append(f"  ↳ [{_format_ts(reply.get('ts', ''))}] {r_author}: {r_text}")

        if not lines:
            continue

        permissions = (
            [f"user:{user_id}"]
            if channel.get("is_private")
            else ["org:all", f"user:{user_id}"]
        )
        source_url = (
            f"https://app.slack.com/client/{team_id}/{channel_id}"
            if team_id
            else None
        )
        content = (
            f"Slack Workspace: {workspace_name}\n"
            f"Channel: #{channel_name}\n\n" + "\n".join(lines)
        )
        documents.append(
            NormalizedDocument(
                organization_id=organization_id,
                source_platform="slack",
                source_document_id=channel_id,
                owner_id=user_id,
                document_title=f"Slack: #{channel_name}",
                document_type="slack_channel",
                content=content,
                access_permissions=permissions,
                source_url=source_url,
                metadata_json={"channel_name": channel_name, "is_private": channel.get("is_private", False)},
            )
        )

    return ConnectorSyncBundle(
        documents=documents,
        next_cursor=raw_payload.get("next_cursor"),
    )
