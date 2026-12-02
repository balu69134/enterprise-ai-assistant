"""Slack Web API client fetching channels, messages, thread replies, and users."""

from __future__ import annotations

from typing import Any

import httpx


def fetch_slack_workspace(
    headers: dict[str, str],
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Fetch accessible Slack channels, recent messages, and thread replies."""
    with httpx.Client(timeout=20.0, headers=headers) as client:
        users_map: dict[str, str] = {}
        users_resp = client.get("https://slack.com/api/users.list", params={"limit": 200})
        if users_resp.is_success and users_resp.json().get("ok"):
            for member in users_resp.json().get("members") or []:
                profile = member.get("profile") or {}
                users_map[member["id"]] = (
                    profile.get("display_name")
                    or profile.get("real_name")
                    or member.get("name")
                    or member["id"]
                )

        team_id = ""
        auth_test = client.post("https://slack.com/api/auth.test")
        if auth_test.is_success and auth_test.json().get("ok"):
            team_id = auth_test.json().get("team_id", "")

        chan_resp = client.get(
            "https://slack.com/api/conversations.list",
            params={
                "types": "public_channel,private_channel",
                "exclude_archived": "true",
                "limit": min(limit, 50),
            },
        )
        chan_resp.raise_for_status()
        chan_data = chan_resp.json()
        if not chan_data.get("ok"):
            raise RuntimeError(f"Slack API error: {chan_data.get('error', 'unknown')}")

        channels_payload: list[dict[str, Any]] = []
        per_channel_limit = max(15, min(limit, 50))
        latest_ts = cursor or ""

        for channel in chan_data.get("channels") or []:
            channel_id = channel["id"]
            params: dict[str, Any] = {"channel": channel_id, "limit": per_channel_limit}
            if cursor:
                params["oldest"] = cursor

            hist_resp = client.get("https://slack.com/api/conversations.history", params=params)
            if not hist_resp.is_success or not hist_resp.json().get("ok"):
                continue

            messages = hist_resp.json().get("messages") or []
            for msg in messages:
                ts = msg.get("ts", "")
                if ts and ts > latest_ts:
                    latest_ts = ts
                if msg.get("reply_count", 0) > 0 and msg.get("thread_ts"):
                    rep_resp = client.get(
                        "https://slack.com/api/conversations.replies",
                        params={"channel": channel_id, "ts": msg["thread_ts"], "limit": 20},
                    )
                    if rep_resp.is_success and rep_resp.json().get("ok"):
                        msg["_replies"] = (rep_resp.json().get("messages") or [])[1:]

            if messages:
                channels_payload.append(
                    {
                        "id": channel_id,
                        "name": channel.get("name", channel_id),
                        "is_private": bool(channel.get("is_private", False)),
                        "messages": messages,
                    }
                )

    return {
        "team_id": team_id,
        "users_map": users_map,
        "channels": channels_payload,
        "next_cursor": latest_ts or cursor,
    }
