"""Microsoft Entra ID (Azure AD) SSO helpers for Super Admin login.

Simple auth-code flow via MSAL. No RS256 app keys, no multi-session policy —
exchanges the Microsoft code, then the auth service issues the normal app JWT.
"""
from __future__ import annotations

import logging
import secrets
import threading
import time
from typing import Any
from urllib.parse import urlencode

import msal

from config.config import settings

logger = logging.getLogger(__name__)

# In-memory stores (single-process). Fine for simple SSO; restart clears pending logins.
_flows_lock = threading.Lock()
_auth_flows: dict[str, dict[str, Any]] = {}  # state -> MSAL auth code flow
_pending_tokens: dict[str, dict[str, Any]] = {}  # one-time code -> {payload, exp}
_FLOW_TTL_SEC = 600
_TOKEN_TTL_SEC = 120

# MSAL reserves openid/profile/offline_access and injects them itself.
# Empty scopes = ID-token login only (enough for Super Admin SSO).
SCOPES: list[str] = []


def sso_configured() -> bool:
    s = settings.sso
    return bool(s.enabled and s.tenant_id and s.client_id and s.client_secret)


def redirect_uri() -> str:
    base = (settings.mail.public_base_url or "http://localhost:8000").rstrip("/")
    return f"{base}/api/auth/sso/callback"


def frontend_base() -> str:
    return (settings.mail.public_base_url or "http://localhost:8000").rstrip("/")


def _client() -> msal.ConfidentialClientApplication:
    s = settings.sso
    return msal.ConfidentialClientApplication(
        s.client_id,
        authority=f"https://login.microsoftonline.com/{s.tenant_id}",
        client_credential=s.client_secret,
    )


def _purge_expired() -> None:
    now = time.time()
    with _flows_lock:
        for store, key_exp in ((_auth_flows, "created_at"), (_pending_tokens, "exp")):
            dead = [k for k, v in store.items() if float(v.get(key_exp, 0)) < now]
            for k in dead:
                store.pop(k, None)


def begin_login() -> str:
    """Start MSAL auth-code flow; return the Microsoft authorization URL."""
    if not sso_configured():
        raise RuntimeError("SSO is not configured.")
    _purge_expired()
    app = _client()
    flow = app.initiate_auth_code_flow(scopes=SCOPES, redirect_uri=redirect_uri())
    if "auth_uri" not in flow:
        raise RuntimeError(flow.get("error_description") or "Could not start Microsoft login.")
    state = flow.get("state") or secrets.token_urlsafe(16)
    flow["created_at"] = time.time() + _FLOW_TTL_SEC
    with _flows_lock:
        _auth_flows[state] = flow
    logger.info("SSO login started (state=%s…)", state[:8])
    return flow["auth_uri"]


def finish_login(query_params: dict[str, str]) -> dict[str, Any]:
    """Complete the MSAL flow from the callback query string. Returns ID token claims."""
    if not sso_configured():
        raise RuntimeError("SSO is not configured.")
    _purge_expired()
    state = query_params.get("state") or ""
    with _flows_lock:
        flow = _auth_flows.pop(state, None)
    if flow is None:
        raise RuntimeError("SSO login expired or state mismatch. Try again.")

    app = _client()
    result = app.acquire_token_by_auth_code_flow(flow, query_params)
    if "error" in result:
        raise RuntimeError(result.get("error_description") or result.get("error") or "Microsoft login failed.")

    claims = result.get("id_token_claims") or {}
    if not claims:
        raise RuntimeError("Microsoft did not return an ID token.")

    tid = str(claims.get("tid") or "")
    if settings.sso.tenant_id and tid and tid.lower() != settings.sso.tenant_id.lower():
        raise RuntimeError("Unexpected Microsoft tenant.")

    required = (settings.sso.required_role or "").strip()
    if required:
        roles = claims.get("roles") or []
        if isinstance(roles, str):
            roles = [roles]
        if required not in roles:
            raise RuntimeError(f"Missing required application role: {required}")

    return claims


def email_from_claims(claims: dict[str, Any]) -> str:
    for key in ("preferred_username", "email", "upn"):
        raw = (claims.get(key) or "").strip()
        if raw and "@" in raw:
            return raw.lower()
    raise RuntimeError("Microsoft account has no email claim.")


def display_name_from_claims(claims: dict[str, Any], email: str) -> str:
    name = (claims.get("name") or "").strip()
    return name or email.split("@")[0]


def store_pending_login(payload: dict[str, Any]) -> str:
    """Store LoginResponse-shaped payload under a one-time code for the frontend."""
    _purge_expired()
    code = secrets.token_urlsafe(24)
    with _flows_lock:
        _pending_tokens[code] = {"payload": payload, "exp": time.time() + _TOKEN_TTL_SEC}
    return code


def consume_pending_login(code: str) -> dict[str, Any]:
    _purge_expired()
    with _flows_lock:
        entry = _pending_tokens.pop((code or "").strip(), None)
    if entry is None:
        raise RuntimeError("Login code expired or already used. Sign in again.")
    return entry["payload"]


def success_redirect_url(one_time_code: str) -> str:
    return f"{frontend_base()}/auth/success?{urlencode({'code': one_time_code})}"


def failure_redirect_url(message: str) -> str:
    return f"{frontend_base()}/auth/failure?{urlencode({'error': message[:300]})}"
