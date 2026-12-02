"""GitHub OAuth header builder."""

from __future__ import annotations


def get_github_headers(connection: dict) -> dict[str, str]:
    """Return Bearer headers for GitHub REST API v3."""
    return {
        "Authorization": f"Bearer {connection['access_token']}",
        "Accept": "application/vnd.github+json",
    }
