"""Shared router dependencies: database session and role-checked current user."""
from __future__ import annotations

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from config.database import get_session
from schemas.auth_schema import CurrentUser
from services import auth_service
from services.errors import ServiceError


def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_session)) -> CurrentUser:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ServiceError("Authentication required.", 401)
    return auth_service.resolve_current_user(db, authorization.split(" ", 1)[1].strip())


def require_role(*roles: str):
    def _checker(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise ServiceError("You do not have access to this resource.", 403)
        return user
    return _checker


require_super_admin = require_role("SUPER_ADMIN")
require_org_admin = require_role("ORG_ADMIN")
require_any_admin = require_role("SUPER_ADMIN", "ORG_ADMIN")
require_candidate = require_role("CANDIDATE")
