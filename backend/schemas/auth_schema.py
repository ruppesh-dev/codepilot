from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    org_id: str | None = None
    org_name: str | None = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class DemoAccount(BaseModel):
    """One-touch sign-in entry; only ever returned when APP_ENV=development."""
    label: str
    subtitle: str
    email: str
    password: str
    role: str


class CurrentUser(BaseModel):
    """Resolved identity attached to each authenticated request."""
    id: str
    role: str
    org_id: str | None = None
    session_id: str | None = None
    email: str | None = None
    name: str | None = None


class AdminInviteInfo(BaseModel):
    org_name: str
    admin_name: str
    email: str
    expires_at: str | None = None


class AdminSetupRequest(BaseModel):
    token: str = Field(min_length=8)
    code: str = Field(min_length=4)
    password: str = Field(min_length=6, max_length=128)


class SsoStatusResponse(BaseModel):
    enabled: bool
    redirect_uri: str = ""


class SsoTokenRequest(BaseModel):
    code: str = Field(min_length=8, max_length=200)
