"""Session management and OAuth 2.0 (with PKCE) for Gmail, Slack, GitHub, Notion, Drive."""

from __future__ import annotations

import base64
import hashlib
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Cookie, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import settings
from backend.database import (
    authenticate_user_by_password,
    check_infrastructure_health,
    claim_workspace_credentials,
    consume_oauth_state,
    create_isolated_workspace_user,
    create_oauth_state,
    create_session,
    create_user,
    delete_oauth_connection,
    delete_session,
    get_user_by_session,
    list_oauth_connections,
    update_user_profile,
    upsert_oauth_connection,
)

SESSION_COOKIE_NAME = "ea_session"
SUPPORTED_PROVIDERS = (
    "gmail",
    "google_calendar",
    "outlook",
    "slack",
    "github",
    "notion",
    "google_drive",
    "linkedin",
)

_MS_TENANT = settings.MICROSOFT_TENANT_ID.strip() or "common"

OAUTH_SPECS = {
    "gmail": {
        "label": "Gmail",
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "scopes": (
            "openid email profile "
            "https://www.googleapis.com/auth/gmail.readonly "
            "https://www.googleapis.com/auth/gmail.send"
        ),
        "pkce": True,
    },
    "google_calendar": {
        "label": "Google Calendar",
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "scopes": (
            "openid email profile "
            "https://www.googleapis.com/auth/calendar.events "
            "https://www.googleapis.com/auth/calendar.readonly"
        ),
        "pkce": True,
    },
    "outlook": {
        "label": "Outlook",
        "auth_url": f"https://login.microsoftonline.com/{_MS_TENANT}/oauth2/v2.0/authorize",
        "token_url": f"https://login.microsoftonline.com/{_MS_TENANT}/oauth2/v2.0/token",
        "scopes": "openid email profile offline_access User.Read Mail.Read",
        "pkce": True,
    },
    "google_drive": {
        "label": "Google Drive",
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "scopes": "openid email profile https://www.googleapis.com/auth/drive.readonly",
        "pkce": True,
    },
    "slack": {
        "label": "Slack",
        "auth_url": "https://slack.com/oauth/v2/authorize",
        "token_url": "https://slack.com/api/oauth.v2.access",
        "scopes": "channels:read,channels:history,groups:read,groups:history,users:read",
        "pkce": False,
    },
    "github": {
        "label": "GitHub",
        "auth_url": "https://github.com/login/oauth/authorize",
        "token_url": "https://github.com/login/oauth/access_token",
        "scopes": "repo read:user user:email",
        "pkce": True,
    },
    "notion": {
        "label": "Notion",
        "auth_url": "https://api.notion.com/v1/oauth/authorize",
        "token_url": "https://api.notion.com/v1/oauth/token",
        "scopes": "",
        "pkce": False,
    },
    "linkedin": {
        "label": "LinkedIn",
        "auth_url": "https://www.linkedin.com/oauth/v2/authorization",
        "token_url": "https://www.linkedin.com/oauth/v2/accessToken",
        "scopes": "openid profile email w_member_social",
        "pkce": False,
    },
}

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _client_credentials(provider: str) -> tuple[str, str]:
    return settings.oauth_credentials(provider)


def _callback_url(provider: str) -> str:
    return f"{settings.BACKEND_URL.rstrip('/')}/auth/oauth/{provider}/callback"


def _generate_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.BACKEND_URL.lower().startswith("https://"),
        max_age=30 * 24 * 3600,
        path="/",
    )


def _extract_session_token(request: Request, query_token: str | None = None) -> str | None:
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    if query_token:
        return query_token.strip() or None
    return None


def get_optional_current_user(request: Request, query_token: str | None = None) -> dict | None:
    """Resolve authenticated user from session cookie or Bearer header without auto-provisioning."""
    return get_user_by_session(_extract_session_token(request, query_token=query_token))


def require_current_user(request: Request, query_token: str | None = None) -> dict:
    """Require an authenticated user session for protected endpoints."""
    user = get_optional_current_user(request, query_token=query_token)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Please sign in to your workspace.",
        )
    return user


def get_or_create_current_user(
    request: Request,
    response: Response | None = None,
) -> tuple[dict, str | None]:
    """Resolve current user from session cookie or provision an org-scoped user."""
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    user = get_user_by_session(cookie_token)
    if user:
        return user, None

    user = create_user(organization_id=settings.DEFAULT_ORG_ID, role="admin")
    new_token = create_session(user["id"], user["organization_id"])
    if response is not None:
        _set_session_cookie(response, new_token)
    return user, new_token


def build_auth_payload(user: dict | None, session_token: str | None = None) -> dict:
    """Build sanitized user + provider connection status payload."""
    saved = list_oauth_connections(user["id"]) if user else {}
    providers: dict[str, dict] = {}
    for provider in SUPPORTED_PROVIDERS:
        info = saved.get(provider, {})
        providers[provider] = {
            "label": OAUTH_SPECS[provider]["label"],
            "configured": settings.provider_configured(provider),
            "connected": bool(info.get("connected", False)),
            "account_label": info.get("account_label"),
            "last_synced_at": info.get("last_synced_at"),
            "synced_items_count": info.get("synced_items_count", 0),
            "last_error": info.get("last_error"),
        }

    payload: dict = {"authenticated": bool(user), "user": user, "providers": providers}
    if session_token:
        payload["session_token"] = session_token
    return payload


class RegisterWorkspacePayload(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=255)
    workspace_name: str | None = Field(default=None, max_length=255)


class LoginWorkspacePayload(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


@router.get("/me")
def auth_me(request: Request) -> dict:
    """Return current user session and connected OAuth providers."""
    if not check_infrastructure_health()["postgres"]:
        return build_auth_payload(None)
    user = get_optional_current_user(request)
    return build_auth_payload(user)


@router.post("/register")
def auth_register(payload: RegisterWorkspacePayload, response: Response) -> dict:
    """Create a new user with an isolated Organization workspace and start session."""
    try:
        user = create_isolated_workspace_user(
            email=payload.email,
            password=payload.password,
            display_name=payload.display_name,
            workspace_name=payload.workspace_name,
        )
    except ValueError as exc:
        status = 409 if "already exists" in str(exc).lower() else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc

    token = create_session(user["id"], user["organization_id"])
    _set_session_cookie(response, token)
    return build_auth_payload(user, session_token=token)


@router.post("/login")
def auth_login(payload: LoginWorkspacePayload, response: Response) -> dict:
    """Sign in with email & password and bind session cookie to user's workspace."""
    user = authenticate_user_by_password(payload.email, payload.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = create_session(user["id"], user["organization_id"])
    _set_session_cookie(response, token)
    return build_auth_payload(user, session_token=token)


@router.post("/claim")
def auth_claim_workspace(
    payload: RegisterWorkspacePayload,
    request: Request,
) -> dict:
    """Attach email & password to an active passwordless legacy session workspace."""
    user = require_current_user(request)
    try:
        updated = claim_workspace_credentials(
            user_id=user["id"],
            email=payload.email,
            password=payload.password,
            display_name=payload.display_name,
            workspace_name=payload.workspace_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return build_auth_payload(updated)


@router.post("/logout")
def auth_logout(request: Request, response: Response) -> dict:
    """Revoke current session cookie/token and sign out."""
    delete_session(_extract_session_token(request))
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "signed_out"}


@router.get("/oauth/{provider}/start")
def oauth_start(
    provider: str,
    request: Request,
    session_token: str | None = Query(default=None),
) -> RedirectResponse:
    """Redirect to provider's OAuth 2.0 consent screen with state + PKCE."""
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=404, detail=f"Unsupported provider: {provider}")

    client_id, client_secret = _client_credentials(provider)
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=400,
            detail=f"{OAUTH_SPECS[provider]['label']} OAuth credentials are not configured in .env.",
        )

    user = require_current_user(request, query_token=session_token)
    new_token = None
    spec = OAUTH_SPECS[provider]
    verifier: str | None = None
    challenge: str | None = None
    if spec["pkce"]:
        verifier, challenge = _generate_pkce_pair()

    state = create_oauth_state(
        provider=provider,
        user_id=user["id"],
        organization_id=user["organization_id"],
        code_verifier=verifier,
    )
    redirect_uri = _callback_url(provider)

    if provider in {"gmail", "google_drive", "google_calendar"}:
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": spec["scopes"],
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    elif provider == "outlook":
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "response_mode": "query",
            "scope": spec["scopes"],
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    elif provider == "slack":
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "user_scope": spec["scopes"],
            "state": state,
        }
    elif provider == "notion":
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "owner": "user",
            "state": state,
        }
    elif provider == "linkedin":
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": spec["scopes"],
            "state": state,
        }
    else:  # github
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": spec["scopes"],
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }

    resp = RedirectResponse(url=f"{spec['auth_url']}?{urlencode(params)}", status_code=302)
    if new_token:
        _set_session_cookie(resp, new_token)
    return resp


async def _exchange_code(
    provider: str,
    code: str,
    code_verifier: str | None,
) -> dict:
    """Exchange OAuth authorization code for tokens and account profile."""
    client_id, client_secret = _client_credentials(provider)
    redirect_uri = _callback_url(provider)
    token_url = OAUTH_SPECS[provider]["token_url"]

    async with httpx.AsyncClient(timeout=20.0) as client:
        if provider == "notion":
            basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
            token_resp = await client.post(
                token_url,
                headers={
                    "Authorization": f"Basic {basic}",
                    "Content-Type": "application/json",
                },
                json={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
            token_resp.raise_for_status()
            data = token_resp.json()
            access_token = data.get("access_token")
            if not access_token:
                raise RuntimeError(data.get("error") or "Notion OAuth failed.")
            owner_user = (data.get("owner") or {}).get("user") or {}
            person = owner_user.get("person") or {}
            return {
                "access_token": access_token,
                "refresh_token": None,
                "expires_at": None,
                "scopes": None,
                "account_label": data.get("workspace_name") or owner_user.get("name") or "Notion Workspace",
                "email": person.get("email"),
                "display_name": owner_user.get("name"),
            }

        form_data = {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
        }
        if provider in {"gmail", "google_drive", "google_calendar", "outlook", "linkedin"}:
            form_data["grant_type"] = "authorization_code"
        if provider == "outlook":
            form_data["scope"] = OAUTH_SPECS["outlook"]["scopes"]
        if code_verifier:
            form_data["code_verifier"] = code_verifier

        headers = {"Accept": "application/json"} if provider == "github" else {}
        token_resp = await client.post(token_url, data=form_data, headers=headers)
        token_resp.raise_for_status()
        data = token_resp.json()

        if provider == "outlook":
            access_token = data.get("access_token")
            if not access_token:
                raise RuntimeError(
                    data.get("error_description") or data.get("error") or "Missing Microsoft access token."
                )
            expires_in = data.get("expires_in")
            expires_at = (
                datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
                if expires_in
                else None
            )
            profile_resp = await client.get(
                "https://graph.microsoft.com/v1.0/me",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            profile = profile_resp.json() if profile_resp.is_success else {}
            email_addr = profile.get("mail") or profile.get("userPrincipalName")
            display_name = profile.get("displayName")
            return {
                "access_token": access_token,
                "refresh_token": data.get("refresh_token"),
                "expires_at": expires_at,
                "scopes": data.get("scope"),
                "account_label": email_addr or display_name or "Outlook Account",
                "email": email_addr,
                "display_name": display_name,
            }

        if provider in {"gmail", "google_drive", "google_calendar"}:
            access_token = data.get("access_token")
            if not access_token:
                raise RuntimeError(data.get("error_description") or "Missing Google access token.")
            granted_scopes = set(str(data.get("scope") or "").split())
            if provider == "gmail":
                required_scope = "https://www.googleapis.com/auth/gmail.readonly"
                perm_label = "View your email messages and settings"
            elif provider == "google_calendar":
                required_scope = "https://www.googleapis.com/auth/calendar.events"
                perm_label = "See, edit, share, and permanently delete all the calendars you can access"
            else:
                required_scope = "https://www.googleapis.com/auth/drive.readonly"
                perm_label = "See and download all your Google Drive files"
            if granted_scopes and required_scope not in granted_scopes:
                raise RuntimeError(
                    f"Required Google permission was not checked. Reconnect and select '{perm_label}'."
                )
            expires_in = data.get("expires_in")
            expires_at = (
                datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
                if expires_in
                else None
            )
            profile_resp = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            profile = profile_resp.json() if profile_resp.is_success else {}
            return {
                "access_token": access_token,
                "refresh_token": data.get("refresh_token"),
                "expires_at": expires_at,
                "scopes": data.get("scope"),
                "account_label": profile.get("email") or profile.get("name") or "Google Account",
                "email": profile.get("email"),
                "display_name": profile.get("name"),
            }

        if provider == "slack":
            if not data.get("ok"):
                raise RuntimeError(data.get("error") or "Slack OAuth failed.")
            authed_user = data.get("authed_user") or {}
            access_token = authed_user.get("access_token") or data.get("access_token")
            if not access_token:
                raise RuntimeError("Missing Slack access token.")
            team_name = (data.get("team") or {}).get("name") or "Slack Workspace"
            return {
                "access_token": access_token,
                "refresh_token": authed_user.get("refresh_token") or data.get("refresh_token"),
                "expires_at": None,
                "scopes": authed_user.get("scope") or data.get("scope"),
                "account_label": team_name,
                "email": None,
                "display_name": None,
            }

        if provider == "linkedin":
            access_token = data.get("access_token")
            if not access_token:
                raise RuntimeError(
                    data.get("error_description") or data.get("error") or "Missing LinkedIn access token."
                )
            expires_in = data.get("expires_in")
            expires_at = (
                datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
                if expires_in
                else None
            )
            profile_resp = await client.get(
                "https://api.linkedin.com/v2/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            profile = profile_resp.json() if profile_resp.is_success else {}
            return {
                "access_token": access_token,
                "refresh_token": data.get("refresh_token"),
                "expires_at": expires_at,
                "scopes": data.get("scope"),
                "account_label": profile.get("name") or profile.get("email") or "LinkedIn Account",
                "email": profile.get("email"),
                "display_name": profile.get("name"),
            }

        access_token = data.get("access_token")
        if not access_token:
            raise RuntimeError(data.get("error_description") or data.get("error") or "GitHub OAuth failed.")
        user_resp = await client.get(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github+json",
            },
        )
        profile = user_resp.json() if user_resp.is_success else {}
        login = profile.get("login")
        return {
            "access_token": access_token,
            "refresh_token": data.get("refresh_token"),
            "expires_at": None,
            "scopes": data.get("scope"),
            "account_label": f"@{login}" if login else "GitHub Account",
            "email": profile.get("email"),
            "display_name": profile.get("name") or login,
        }


@router.get("/oauth/{provider}/callback")
async def oauth_callback(
    provider: str,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    ea_session: str | None = Cookie(default=None),
) -> RedirectResponse:
    """Validate OAuth callback, store encrypted tokens, and redirect to UI."""
    frontend_base = settings.FRONTEND_URL.rstrip("/")
    if provider not in SUPPORTED_PROVIDERS:
        return RedirectResponse(f"{frontend_base}/?auth_error=unsupported_provider")

    if error or not code or not state:
        err_msg = error or "missing_oauth_code"
        return RedirectResponse(
            f"{frontend_base}/?{urlencode({'auth_error': err_msg, 'provider': provider})}"
        )

    state_data = consume_oauth_state(state, provider)
    if not state_data:
        return RedirectResponse(
            f"{frontend_base}/?{urlencode({'auth_error': 'invalid_or_expired_state', 'provider': provider})}"
        )

    try:
        token_data = await _exchange_code(
            provider=provider,
            code=code,
            code_verifier=state_data.get("code_verifier"),
        )
    except Exception as exc:
        return RedirectResponse(
            f"{frontend_base}/?{urlencode({'auth_error': str(exc), 'provider': provider})}"
        )

    user_id = state_data["user_id"]
    org_id = state_data["organization_id"]
    upsert_oauth_connection(
        user_id=user_id,
        organization_id=org_id,
        provider=provider,
        account_label=token_data["account_label"],
        access_token=token_data["access_token"],
        refresh_token=token_data.get("refresh_token"),
        expires_at=token_data.get("expires_at"),
        scopes=token_data.get("scopes"),
    )
    update_user_profile(
        user_id=user_id,
        email=token_data.get("email"),
        display_name=token_data.get("display_name"),
    )

    resp = RedirectResponse(
        url=f"{frontend_base}/?{urlencode({'connected': provider})}",
        status_code=302,
    )
    if not get_user_by_session(ea_session):
        _set_session_cookie(resp, create_session(user_id, org_id))
    return resp


@router.delete("/oauth/{provider}")
def disconnect_provider(provider: str, request: Request) -> dict:
    """Disconnect an OAuth provider and purge its indexed data for this user."""
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=404, detail=f"Unsupported provider: {provider}")

    user = require_current_user(request)
    delete_oauth_connection(user["id"], provider)
    return build_auth_payload(user)
