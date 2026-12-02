"""Slack OAuth token header builder."""

from __future__ import annotations


def get_slack_headers(connection: dict) -> dict[str, str]:
    """Return Bearer authorization headers for Slack Web API."""
    return {"Authorization": f"Bearer {connection['access_token']}"}
