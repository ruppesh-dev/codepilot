from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from config.database import get_session
from modules import sso_module
from routers.deps import current_user
from schemas.auth_schema import (
    AdminInviteInfo,
    AdminSetupRequest,
    CurrentUser,
    DemoAccount,
    LoginRequest,
    LoginResponse,
    SsoStatusResponse,
    SsoTokenRequest,
    UserResponse,
)
from services import admin_invite_service, auth_service
from services.errors import ServiceError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_session)) -> LoginResponse:
    return auth_service.login(db, payload.email, payload.password)


@router.get("/me", response_model=UserResponse)
def me(user: CurrentUser = Depends(current_user), db: Session = Depends(get_session)) -> UserResponse:
    return auth_service.me(db, user)


@router.get("/demo-accounts", response_model=list[DemoAccount])
def demo_accounts(db: Session = Depends(get_session)) -> list[DemoAccount]:
    return auth_service.demo_accounts(db)


@router.get("/admin-invite/{token}", response_model=AdminInviteInfo)
def admin_invite_info(token: str, db: Session = Depends(get_session)) -> AdminInviteInfo:
    return admin_invite_service.invite_info(db, token)


@router.post("/admin-setup", response_model=LoginResponse)
def admin_setup(payload: AdminSetupRequest, db: Session = Depends(get_session)) -> LoginResponse:
    return admin_invite_service.complete_setup(db, payload)


# ---- Super Admin Microsoft SSO -------------------------------------------------

@router.get("/sso/status", response_model=SsoStatusResponse)
def sso_status() -> SsoStatusResponse:
    return auth_service.sso_status()


@router.get("/sso")
def sso_start():
    """Redirect the browser to Microsoft Entra ID."""
    url = auth_service.sso_start_url()
    return RedirectResponse(url, status_code=302)


@router.get("/sso/callback")
def sso_callback(request: Request, db: Session = Depends(get_session)):
    """Microsoft redirects here. Exchange code, then send the user to the SPA."""
    params = {k: v for k, v in request.query_params.multi_items()}
    try:
        email, name, _claims = auth_service.sso_complete_callback(params)
        code = auth_service.sso_issue_for_super_admin(db, email, name)
        return RedirectResponse(sso_module.success_redirect_url(code), status_code=302)
    except ServiceError as exc:
        return RedirectResponse(sso_module.failure_redirect_url(exc.message), status_code=302)
    except Exception as exc:
        return RedirectResponse(sso_module.failure_redirect_url(str(exc) or "SSO failed."), status_code=302)


@router.post("/token", response_model=LoginResponse)
def sso_token(payload: SsoTokenRequest) -> LoginResponse:
    """Frontend exchanges the one-time SSO code for the application JWT."""
    return auth_service.sso_exchange_code(payload.code)
