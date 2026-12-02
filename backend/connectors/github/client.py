"""GitHub REST API client fetching paginated repositories, READMEs, issues, and PRs."""

from __future__ import annotations

import base64
from typing import Any

import httpx


def fetch_github_repositories(
    headers: dict[str, str],
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Fetch updated repositories, READMEs, and recent issues/PRs."""
    repo_limit = min(limit, 30)
    repos_payload: list[dict[str, Any]] = []
    latest_updated = cursor or ""

    with httpx.Client(timeout=20.0, headers=headers) as client:
        page = 1
        fetched_repos: list[dict[str, Any]] = []
        while len(fetched_repos) < repo_limit:
            per_page = min(30, repo_limit - len(fetched_repos))
            resp = client.get(
                "https://api.github.com/user/repos",
                params={"sort": "updated", "direction": "desc", "per_page": per_page, "page": page},
            )
            resp.raise_for_status()
            batch = resp.json()
            if not batch:
                break
            fetched_repos.extend(batch)
            if len(batch) < per_page:
                break
            page += 1

        for repo in fetched_repos:
            updated_at = repo.get("updated_at") or ""
            if cursor and updated_at and updated_at <= cursor:
                continue
            if updated_at > latest_updated:
                latest_updated = updated_at

            full_name = repo.get("full_name")
            if not full_name:
                continue

            readme_text = ""
            readme_resp = client.get(f"https://api.github.com/repos/{full_name}/readme")
            if readme_resp.is_success:
                encoded = (readme_resp.json().get("content") or "").replace("\n", "")
                if encoded:
                    readme_text = base64.b64decode(encoded).decode("utf-8", errors="replace").strip()

            issues_list: list[dict[str, Any]] = []
            issues_resp = client.get(
                f"https://api.github.com/repos/{full_name}/issues",
                params={"state": "all", "per_page": 15},
            )
            if issues_resp.is_success:
                issues_list = issues_resp.json()

            repos_payload.append(
                {
                    "repo": repo,
                    "readme": readme_text,
                    "issues": issues_list,
                }
            )

    return {
        "repositories": repos_payload,
        "next_cursor": latest_updated or cursor,
    }
