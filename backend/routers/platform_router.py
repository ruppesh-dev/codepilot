"""Super Admin endpoints: /api/platform/*"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from config.database import get_session
from routers.deps import require_super_admin
from schemas.auth_schema import CurrentUser
from schemas.platform_schema import (
    AiConnectionResponse,
    AssignRequest,
    ChallengeAssistRequest,
    ChallengeAssistResponse,
    ChallengeDetail,
    ChallengeFixChatRequest,
    ChallengeFixChatResponse,
    ChallengeFixResponse,
    ChallengeInput,
    ChallengeSummary,
    EntitlementInput,
    ManagedAiAnalytics,
    OrgAdminCreate,
    OrgAdminResponse,
    OrganizationCreate,
    OrganizationResponse,
    OrganizationUpdate,
    PlatformAnalytics,
    SandboxStatus,
)
from services import platform_service

router = APIRouter(prefix="/platform", tags=["platform"], dependencies=[Depends(require_super_admin)])


# ---- Organisations -----------------------------------------------------------
@router.get("/orgs", response_model=list[OrganizationResponse])
def list_orgs(db: Session = Depends(get_session)):
    return platform_service.list_organizations(db)


@router.post("/orgs", response_model=OrganizationResponse, status_code=201)
def create_org(payload: OrganizationCreate, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.create_organization(db, user, payload)


@router.get("/orgs/{org_id}", response_model=OrganizationResponse)
def get_org(org_id: str, db: Session = Depends(get_session)):
    return platform_service.get_organization(db, org_id)


@router.patch("/orgs/{org_id}", response_model=OrganizationResponse)
def update_org(org_id: str, payload: OrganizationUpdate, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.update_organization(db, user, org_id, payload)


@router.delete("/orgs/{org_id}")
def delete_org(org_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    """Permanently delete a suspended organisation (admins, candidates, assessments, etc.)."""
    return platform_service.delete_organization(db, user, org_id)


@router.put("/orgs/{org_id}/entitlements", response_model=OrganizationResponse)
def update_entitlements(org_id: str, payload: EntitlementInput, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.update_entitlement(db, user, org_id, payload)


@router.get("/orgs/{org_id}/admins", response_model=list[OrgAdminResponse])
def list_admins(org_id: str, db: Session = Depends(get_session)):
    return platform_service.list_org_admins(db, org_id)


@router.post("/orgs/{org_id}/admins", response_model=OrgAdminResponse, status_code=201)
def create_admin(org_id: str, payload: OrgAdminCreate, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.create_org_admin(db, user, org_id, payload)


@router.delete("/orgs/{org_id}/admins/{admin_id}")
def cancel_admin_invite(
    org_id: str,
    admin_id: str,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_super_admin),
):
    from services import admin_invite_service
    return admin_invite_service.cancel_pending_org_admin(db, user, org_id, admin_id)


# ---- Challenges --------------------------------------------------------------
@router.get("/challenges", response_model=list[ChallengeSummary])
def list_challenges(db: Session = Depends(get_session)):
    return platform_service.list_challenges(db)


@router.post("/challenges/assist", response_model=ChallengeAssistResponse)
def assist_challenge(payload: ChallengeAssistRequest, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.assist_challenge(db, user, payload)


@router.post("/challenges", response_model=ChallengeDetail, status_code=201)
def create_challenge(payload: ChallengeInput, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.create_challenge(db, user, payload)


@router.get("/challenges/{challenge_id}", response_model=ChallengeDetail)
def get_challenge(challenge_id: str, db: Session = Depends(get_session)):
    return platform_service.get_challenge(db, challenge_id)


@router.put("/challenges/{challenge_id}", response_model=ChallengeDetail)
def update_challenge(challenge_id: str, payload: ChallengeInput, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.update_challenge(db, user, challenge_id, payload)


@router.post("/challenges/{challenge_id}/validate", response_model=ChallengeDetail)
def validate_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.validate_challenge(db, user, challenge_id)


@router.post("/challenges/{challenge_id}/fix", response_model=ChallengeFixResponse)
def fix_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.fix_challenge_with_ai(db, user, challenge_id)


@router.post("/challenges/{challenge_id}/fix-chat", response_model=ChallengeFixChatResponse)
def fix_challenge_chat(
    challenge_id: str,
    payload: ChallengeFixChatRequest,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_super_admin),
):
    return platform_service.fix_challenge_chat(db, user, challenge_id, payload)


@router.post("/challenges/{challenge_id}/publish", response_model=ChallengeDetail)
def publish_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.publish_challenge(db, user, challenge_id)


@router.post("/challenges/{challenge_id}/assign", response_model=ChallengeDetail)
def assign_challenge(challenge_id: str, payload: AssignRequest, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.assign_challenge(db, user, challenge_id, payload.org_id)


@router.post("/challenges/{challenge_id}/unassign", response_model=ChallengeDetail)
def unassign_challenge(challenge_id: str, payload: AssignRequest, db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.unassign_challenge(db, user, challenge_id, payload.org_id)


# ---- AI, analytics, audit ----------------------------------------------------
@router.get("/sandbox", response_model=SandboxStatus)
def sandbox():
    return platform_service.sandbox_status()


@router.get("/ai-connection", response_model=AiConnectionResponse)
def ai_connection(db: Session = Depends(get_session)):
    return platform_service.ai_connection_status(db)


@router.post("/ai-connection/test", response_model=AiConnectionResponse)
def test_ai_connection(db: Session = Depends(get_session), user: CurrentUser = Depends(require_super_admin)):
    return platform_service.test_ai_connection(db, user)


@router.get("/analytics", response_model=PlatformAnalytics)
def analytics(db: Session = Depends(get_session)):
    return platform_service.analytics(db)


@router.get("/analytics/managed", response_model=ManagedAiAnalytics)
def managed_ai_analytics(db: Session = Depends(get_session)):
    return platform_service.managed_ai_analytics(db)


@router.get("/audit")
def audit(limit: int = Query(default=100, le=500), db: Session = Depends(get_session)):
    return platform_service.audit_log(db, limit)
