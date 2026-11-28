"""Invite organisation admins by email; they set their own password before first login."""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from config.config import settings
from db_operations import auth_db_operations as auth_db
from db_operations import platform_db_operations as platform_db
from db_operations.models import ROLE_ORG_ADMIN, AuditLog, User
from modules import auth_module, mail_module
from schemas.auth_schema import AdminInviteInfo, AdminSetupRequest, CurrentUser, LoginResponse, UserResponse
from schemas.platform_schema import OrgAdminResponse
from services.errors import ServiceError

logger = logging.getLogger(__name__)

SETUP_PATH = "/org-setup?token="
INVITE_DAYS = 7


def _audit(db: Session, actor: CurrentUser, action: str, entity_type: str, entity_id: str, details: dict, org_id: str | None = None) -> None:
    platform_db.add_audit(
        db,
        AuditLog(
            actor_id=actor.id,
            actor_role=actor.role,
            org_id=org_id,
            action=action,
            target_type=entity_type,
            target_id=entity_id,
            meta=details,
        ),
    )


def _invite_url(token: str) -> str:
    base = (settings.mail.public_base_url or "").rstrip("/")
    return f"{base}{SETUP_PATH}{token}"


def invite_org_admin(db: Session, actor: CurrentUser, org_id: str, name: str, email: str) -> OrgAdminResponse:
    org = platform_db.get_organization(db, org_id)
    if org is None:
        raise ServiceError("Organisation not found.", 404)
    email_l = email.strip().lower()
    existing = platform_db.get_user_by_email(db, email_l)
    if existing is not None:
        if existing.org_id == org_id and existing.role == ROLE_ORG_ADMIN and existing.status == "INVITED":
            user = existing
        elif existing.org_id == org_id and existing.role == ROLE_ORG_ADMIN and existing.status == "ACTIVE":
            raise ServiceError(
                "This person is already an active admin for this organisation. They can sign in at Organisation login.",
                409,
            )
        else:
            raise ServiceError(
                "That email is already registered (another organisation or role). Use a different email.",
                409,
            )
    else:
        # Unusable placeholder hash until they complete setup.
        user = User(
            email=email_l,
            name=name.strip(),
            password_hash=auth_module.hash_password(secrets.token_urlsafe(32)),
            role=ROLE_ORG_ADMIN,
            org_id=org_id,
            status="INVITED",
        )
        db.add(user)
        db.flush()

    token = secrets.token_urlsafe(24)
    code = auth_module.generate_access_code()
    user.invite_token = token
    user.invite_code = code
    user.invite_expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=INVITE_DAYS)
    user.name = name.strip() or user.name
    user.status = "INVITED"
    _save_user(db, user)

    email_sent, email_error = _send_invite_email(org.name, user)
    _audit(db, actor, "ORG_ADMIN_INVITED", "user", user.id, {"email": user.email, "email_sent": email_sent}, org_id)
    return OrgAdminResponse(
        id=user.id, email=user.email, name=user.name, role=user.role, status=user.status,
        email_sent=email_sent, email_error=email_error,
        invite_url=_invite_url(token),
        invite_code=code,
    )


def _save_user(db: Session, user: User) -> None:
    db.add(user)
    db.commit()
    db.refresh(user)


def _send_invite_email(org_name: str, user: User) -> tuple[bool | None, str | None]:
    if not settings.mail.enabled:
        return None, None
    url = _invite_url(user.invite_token or "")
    text, html = mail_module.admin_invite_email_bodies(
        org_name=org_name, admin_name=user.name, setup_url=url, invite_code=user.invite_code or "",
    )
    result = mail_module.send_email(
        to=user.email,
        subject=f"You're invited to administer {org_name} on {settings.mail.from_name or 'CodePilot'}",
        text_body=text,
        html_body=html,
    )
    if result.get("ok"):
        return True, None
    return False, result.get("error") or "Email failed"


def invite_info(db: Session, token: str) -> AdminInviteInfo:
    token = (token or "").strip()
    user = auth_db.get_user_by_invite_token(db, token)
    if user is None:
        # Common case: Super Admin clicked Invite twice → older email link is dead.
        raise ServiceError(
            "This admin invite link is not valid or was replaced by a newer invite. "
            "Ask Super Admin to invite again and use the latest email (or the link they copy from the console).",
            404,
        )
    if user.role != ROLE_ORG_ADMIN:
        raise ServiceError("This admin invite link is not valid.", 404)
    if user.status == "ACTIVE":
        raise ServiceError("This invite was already used. Sign in at Organisation login with your password.", 409)
    if user.status != "INVITED":
        raise ServiceError("This admin invite link is not valid.", 404)
    if user.invite_expires_at and user.invite_expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        raise ServiceError("This invite has expired. Ask Super Admin to send a new one.", 410)
    org = auth_db.get_org_by_id(db, user.org_id) if user.org_id else None
    return AdminInviteInfo(
        org_name=org.name if org else "Organisation",
        admin_name=user.name,
        email=user.email,
        expires_at=user.invite_expires_at.isoformat() if user.invite_expires_at else None,
    )


def complete_setup(db: Session, payload: AdminSetupRequest) -> LoginResponse:
    user = auth_db.get_user_by_invite_token(db, payload.token.strip())
    if user is None or user.status != "INVITED" or user.role != ROLE_ORG_ADMIN:
        raise ServiceError("This admin invite link is not valid.", 404)
    if user.invite_expires_at and user.invite_expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        raise ServiceError("This invite has expired. Ask an admin to send a new one.", 410)
    expected = auth_module.normalize_access_code(user.invite_code or "")
    if auth_module.normalize_access_code(payload.code) != expected:
        raise ServiceError("Invalid invite code.", 422)
    user.password_hash = auth_module.hash_password(payload.password)
    user.status = "ACTIVE"
    user.invite_token = None
    user.invite_code = None
    user.invite_expires_at = None
    _save_user(db, user)
    org = auth_db.get_org_by_id(db, user.org_id) if user.org_id else None
    if org is not None and org.status != "ACTIVE":
        raise ServiceError("Your organisation is suspended. Contact the platform administrator.", 403)
    token = auth_module.create_access_token(
        {"sub": user.id, "role": user.role, "org_id": user.org_id},
        timedelta(hours=settings.security.admin_token_hours),
    )
    logger.info("Org admin setup complete: %s", user.email)
    return LoginResponse(
        access_token=token,
        user=UserResponse(
            id=user.id, email=user.email, name=user.name, role=user.role,
            org_id=user.org_id, org_name=org.name if org else None,
        ),
    )


def list_org_admins_for_org(db: Session, org_id: str) -> list[OrgAdminResponse]:
    return [
        OrgAdminResponse(id=u.id, email=u.email, name=u.name, role=u.role, status=u.status)
        for u in platform_db.list_org_admins(db, org_id)
    ]


def cancel_pending_org_admin(db: Session, actor: CurrentUser, org_id: str, user_id: str) -> dict:
    """Remove a pending (INVITED) org admin invite. Active admins cannot be cancelled this way."""
    org = platform_db.get_organization(db, org_id)
    if org is None:
        raise ServiceError("Organisation not found.", 404)
    user = db.get(User, user_id)
    if user is None or user.org_id != org_id or user.role != ROLE_ORG_ADMIN:
        raise ServiceError("Admin invite not found.", 404)
    if user.status != "INVITED":
        raise ServiceError(
            "Only pending invites can be cancelled. Active admins keep their access.",
            409,
        )
    email, name = user.email, user.name
    db.delete(user)
    db.commit()
    _audit(db, actor, "ORG_ADMIN_INVITE_CANCELLED", "user", user_id, {"email": email, "name": name}, org_id)
    logger.info("Cancelled pending org admin invite %s (%s) for org %s", email, user_id, org_id)
    return {"ok": True, "id": user_id, "email": email, "name": name}
