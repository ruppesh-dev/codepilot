"""Auth feature: login for admins and token resolution for every role."""
from __future__ import annotations

import logging
import secrets
from datetime import timedelta

from sqlalchemy.orm import Session

from config.config import settings
from db_operations import auth_db_operations as db_ops
from db_operations import platform_db_operations as platform_db
from db_operations.models import ROLE_CANDIDATE, ROLE_ORG_ADMIN, ROLE_SUPER_ADMIN, User
from modules import auth_module, demo_module, sso_module
from schemas.auth_schema import CurrentUser, DemoAccount, LoginResponse, SsoStatusResponse, UserResponse
from services.errors import ServiceError

logger = logging.getLogger(__name__)


def _login_response(db: Session, user: User) -> LoginResponse:
    org = db_ops.get_org_by_id(db, user.org_id) if user.org_id else None
    token = auth_module.create_access_token(
        {"sub": user.id, "role": user.role, "org_id": user.org_id},
        timedelta(hours=settings.security.admin_token_hours),
    )
    return LoginResponse(
        access_token=token,
        user=UserResponse(
            id=user.id, email=user.email, name=user.name, role=user.role, org_id=user.org_id,
            org_name=org.name if org else None,
        ),
    )


def login(db: Session, email: str, password: str) -> LoginResponse:
    user = db_ops.get_user_by_email(db, email)
    if user is None:
        logger.info("Login failed for %s", email)
        raise ServiceError("Invalid email or password.", 401)
    if user.status == "INVITED":
        raise ServiceError("Check your email for the invite link and code to set your password first.", 403)
    if not auth_module.verify_password(password, user.password_hash):
        logger.info("Login failed for %s", email)
        raise ServiceError("Invalid email or password.", 401)
    if user.status != "ACTIVE":
        raise ServiceError("This account is disabled.", 403)
    if user.role not in (ROLE_SUPER_ADMIN, ROLE_ORG_ADMIN):
        raise ServiceError("Candidates sign in through their invitation link.", 403)
    org = db_ops.get_org_by_id(db, user.org_id) if user.org_id else None
    if org is not None and org.status != "ACTIVE":
        raise ServiceError("Your organisation is suspended. Contact the platform administrator.", 403)

    logger.info("Login ok: %s (%s)", user.email, user.role)
    return _login_response(db, user)


def sso_status() -> SsoStatusResponse:
    enabled = sso_module.sso_configured()
    return SsoStatusResponse(
        enabled=enabled,
        redirect_uri=sso_module.redirect_uri() if enabled else "",
    )


def sso_start_url() -> str:
    if not sso_module.sso_configured():
        raise ServiceError("Microsoft SSO is not enabled.", 503)
    try:
        return sso_module.begin_login()
    except Exception as exc:
        logger.exception("SSO start failed")
        raise ServiceError(str(exc) or "Could not start Microsoft SSO.", 503) from exc


def sso_complete_callback(query_params: dict[str, str]) -> tuple[str, str, dict]:
    """Handle Microsoft redirect. Returns (email, name, claims)."""
    if query_params.get("error"):
        desc = query_params.get("error_description") or query_params.get("error") or "Microsoft login failed."
        raise ServiceError(desc, 400)
    try:
        claims = sso_module.finish_login(query_params)
    except Exception as exc:
        logger.info("SSO callback failed: %s", exc)
        raise ServiceError(str(exc) or "Microsoft login failed.", 401) from exc

    email = sso_module.email_from_claims(claims)
    name = sso_module.display_name_from_claims(claims, email)
    return email, name, claims


def sso_issue_for_super_admin(db: Session, email: str, name: str) -> str:
    """Find or create SUPER_ADMIN and return a one-time frontend exchange code."""
    user = db_ops.get_user_by_email(db, email)
    if user is None:
        if not settings.sso.auto_provision:
            raise ServiceError("No Super Admin account for this Microsoft user. Ask Hexaware to provision you.", 403)
        user = platform_db.create_user(
            db,
            User(
                email=email,
                name=name,
                password_hash=auth_module.hash_password(secrets.token_urlsafe(32)),
                role=ROLE_SUPER_ADMIN,
                org_id=None,
                status="ACTIVE",
            ),
        )
        logger.info("SSO provisioned SUPER_ADMIN %s", email)
    else:
        if user.role != ROLE_SUPER_ADMIN:
            raise ServiceError("Microsoft SSO is only available for Super Admin accounts.", 403)
        if user.status != "ACTIVE":
            raise ServiceError("This account is disabled.", 403)
        if name and user.name != name:
            user.name = name
            db.add(user)
            db.commit()
            db.refresh(user)

    login = _login_response(db, user)
    code = sso_module.store_pending_login(login.model_dump(mode="json"))
    logger.info("SSO login ok: %s (SUPER_ADMIN)", email)
    return code


def sso_exchange_code(code: str) -> LoginResponse:
    try:
        payload = sso_module.consume_pending_login(code)
    except Exception as exc:
        raise ServiceError(str(exc) or "Invalid SSO code.", 401) from exc
    return LoginResponse.model_validate(payload)


def resolve_current_user(db: Session, token: str) -> CurrentUser:
    claims = auth_module.decode_access_token(token)
    if not claims:
        raise ServiceError("Invalid or expired token.", 401)
    role = claims.get("role")
    if role == ROLE_CANDIDATE:
        session = db_ops.get_session_by_id(db, claims.get("session_id", ""))
        if session is None:
            raise ServiceError("Session not found.", 401)
        return CurrentUser(id=claims.get("sub", ""), role=role, org_id=session.org_id, session_id=session.id)
    user = db_ops.get_user_by_id(db, claims.get("sub", ""))
    if user is None or user.status != "ACTIVE":
        raise ServiceError("Account not found or disabled.", 401)
    return CurrentUser(id=user.id, role=user.role, org_id=user.org_id, email=user.email, name=user.name)


def me(db: Session, current: CurrentUser) -> UserResponse:
    user = db_ops.get_user_by_id(db, current.id)
    if user is None:
        raise ServiceError("Account not found.", 404)
    org = db_ops.get_org_by_id(db, user.org_id) if user.org_id else None
    return UserResponse(id=user.id, email=user.email, name=user.name, role=user.role, org_id=user.org_id,
                        org_name=org.name if org else None)


def demo_accounts(db: Session) -> list[DemoAccount]:
    """Deprecated quick-access buttons — login is email/password (plus Super Admin SSO). Always empty."""
    return []
