"""LinkedIn REST API client for OIDC member profile lookup and Posts publishing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import httpx


def fetch_linkedin_userinfo(access_token: str) -> dict[str, Any]:
    """Fetch authenticated LinkedIn member OIDC profile (`sub`, `name`, `email`)."""
    resp = httpx.get(
        "https://api.linkedin.com/v2/userinfo",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20.0,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"LinkedIn userinfo error ({resp.status_code}): {resp.text[:300]}")
    return resp.json()


def _candidate_linkedin_versions() -> list[str]:
    """Return recent LinkedIn YYYYMM API version headers (avoid hardcoded expiry)."""
    now = datetime.now(timezone.utc)
    versions: list[str] = []
    for days_back in (35, 65, 95):
        v = (now - timedelta(days=days_back)).strftime("%Y%m")
        if v not in versions:
            versions.append(v)
    return versions


def publish_linkedin_member_post(access_token: str, commentary: str) -> dict[str, str]:
    """Publish a public post on the authenticated member's LinkedIn feed (`w_member_social`)."""
    text = (commentary or "").strip()
    if not text:
        raise ValueError("LinkedIn post content cannot be empty.")

    profile = fetch_linkedin_userinfo(access_token)
    member_sub = str(profile.get("sub") or "").strip()
    if not member_sub:
        raise RuntimeError("LinkedIn userinfo did not return member 'sub' ID.")
    author_urn = f"urn:li:person:{member_sub}"

    rest_payload = {
        "author": author_urn,
        "commentary": text[:3000],
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }

    last_err = ""
    for version in _candidate_linkedin_versions():
        resp = httpx.post(
            "https://api.linkedin.com/rest/posts",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
                "X-Restli-Protocol-Version": "2.0.0",
                "Linkedin-Version": version,
            },
            json=rest_payload,
            timeout=25.0,
        )
        if resp.status_code in (200, 201):
            post_urn = (
                resp.headers.get("x-restli-id")
                or resp.headers.get("X-RestLi-Id")
                or ""
            ).strip()
            post_url = (
                f"https://www.linkedin.com/feed/update/{quote(post_urn, safe=':')}/"
                if post_urn
                else "https://www.linkedin.com/feed/"
            )
            return {
                "post_urn": post_urn or f"urn:li:memberPost:{member_sub}",
                "post_url": post_url,
                "author_urn": author_urn,
                "author_name": str(profile.get("name") or profile.get("email") or "LinkedIn"),
            }
        last_err = f"LinkedIn REST /posts ({resp.status_code}): {resp.text[:300]}"
        if resp.status_code not in (400, 426) or "version" not in resp.text.lower():
            break

    # Compatibility fallback to legacy v2/ugcPosts when REST monthly version header is rejected.
    ugc_payload = {
        "author": author_urn,
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": text[:3000]},
                "shareMediaCategory": "NONE",
            }
        },
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
    }
    ugc_resp = httpx.post(
        "https://api.linkedin.com/v2/ugcPosts",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "X-Restli-Protocol-Version": "2.0.0",
        },
        json=ugc_payload,
        timeout=25.0,
    )
    if ugc_resp.status_code in (200, 201):
        data = ugc_resp.json() if ugc_resp.text.strip() else {}
        post_urn = str(
            data.get("id")
            or ugc_resp.headers.get("x-restli-id")
            or ugc_resp.headers.get("X-RestLi-Id")
            or ""
        ).strip()
        post_url = (
            f"https://www.linkedin.com/feed/update/{quote(post_urn, safe=':')}/"
            if post_urn
            else "https://www.linkedin.com/feed/"
        )
        return {
            "post_urn": post_urn or f"urn:li:ugcPost:{member_sub}",
            "post_url": post_url,
            "author_urn": author_urn,
            "author_name": str(profile.get("name") or profile.get("email") or "LinkedIn"),
        }

    raise RuntimeError(last_err or f"LinkedIn publish failed ({ugc_resp.status_code}): {ugc_resp.text[:300]}")
