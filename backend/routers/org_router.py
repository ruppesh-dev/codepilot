"""Organisation Admin endpoints: /api/org/* (org_id always comes from the JWT)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from config.database import get_session
from routers.deps import require_org_admin
from schemas.auth_schema import CurrentUser
from schemas.org_schema import (
    AssessmentCreate,
    AssessmentUpdate,
    AssessmentResponse,
    CandidateBatchCreate,
    CandidateBatchResponse,
    ChallengeAssistRequest,
    ChallengeAssistResponse,
    ChallengeFixChatRequest,
    ChallengeFixChatResponse,
    ChallengeFixResponse,
    ChallengeInput,
    InvitationResponse,
    InvitationsCreate,
    LimitsResponse,
    OrgAiConnectionResponse,
    OrgAnalytics,
    OrgByomConnectionInput,
    OrgCandidateLimitUpdate,
    OrgChallengeDetail,
    OrgChallengeItem,
    ResultRow,
    ReviewDecision,
    ScoreOverride,
    SessionReplay,
)
from schemas.platform_schema import OrgAdminCreate, OrgAdminResponse
from services import admin_invite_service, org_service

router = APIRouter(prefix="/org", tags=["org"])


@router.get("/admins", response_model=list[OrgAdminResponse])
def list_admins(db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return admin_invite_service.list_org_admins_for_org(db, user.org_id)


@router.post("/admins", response_model=OrgAdminResponse, status_code=201)
def invite_admin(payload: OrgAdminCreate, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return admin_invite_service.invite_org_admin(db, user, user.org_id, payload.name, str(payload.email))


@router.delete("/admins/{admin_id}")
def cancel_admin_invite(admin_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return admin_invite_service.cancel_pending_org_admin(db, user, user.org_id, admin_id)


@router.get("/limits", response_model=LimitsResponse)
def limits(db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.limits(db, user)


@router.get("/ai-connection", response_model=OrgAiConnectionResponse)
def get_ai_connection(db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.get_ai_connection(db, user)


@router.put("/ai-connection", response_model=OrgAiConnectionResponse)
def upsert_ai_connection(
    payload: OrgByomConnectionInput,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_org_admin),
):
    return org_service.upsert_ai_connection(db, user, payload)


@router.post("/ai-connection/test", response_model=OrgAiConnectionResponse)
def test_ai_connection(db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.test_ai_connection(db, user)


@router.delete("/ai-connection", response_model=OrgAiConnectionResponse)
def disconnect_ai_connection(db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.disconnect_ai_connection(db, user)


@router.put("/candidate-token-limit", response_model=LimitsResponse)
def update_candidate_token_limit(
    payload: OrgCandidateLimitUpdate,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_org_admin),
):
    return org_service.update_candidate_token_limit(db, user, payload)


@router.get("/challenges", response_model=dict[str, list[OrgChallengeItem]])
def list_challenges(db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.list_challenges(db, user)


@router.post("/challenges/assist", response_model=ChallengeAssistResponse)
def assist_challenge(payload: ChallengeAssistRequest, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.assist_challenge(db, user, payload)


@router.post("/challenges", response_model=OrgChallengeDetail, status_code=201)
def create_challenge(payload: ChallengeInput, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.create_challenge(db, user, payload)


@router.get("/challenges/{challenge_id}", response_model=OrgChallengeDetail)
def challenge_preview(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.challenge_preview(db, user, challenge_id)


@router.put("/challenges/{challenge_id}", response_model=OrgChallengeDetail)
def update_challenge(challenge_id: str, payload: ChallengeInput, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.update_challenge(db, user, challenge_id, payload)


@router.post("/challenges/{challenge_id}/clone", response_model=OrgChallengeDetail, status_code=201)
def clone_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.clone_challenge(db, user, challenge_id)


@router.post("/challenges/{challenge_id}/validate", response_model=OrgChallengeDetail)
def validate_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.validate_challenge(db, user, challenge_id)


@router.post("/challenges/{challenge_id}/fix", response_model=ChallengeFixResponse)
def fix_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.fix_challenge_with_ai(db, user, challenge_id)


@router.post("/challenges/{challenge_id}/fix-chat", response_model=ChallengeFixChatResponse)
def fix_challenge_chat(
    challenge_id: str,
    payload: ChallengeFixChatRequest,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_org_admin),
):
    return org_service.fix_challenge_chat(db, user, challenge_id, payload)


@router.post("/challenges/{challenge_id}/publish", response_model=OrgChallengeDetail)
def publish_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.publish_challenge(db, user, challenge_id)


@router.delete("/challenges/{challenge_id}")
def delete_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.delete_challenge(db, user, challenge_id)


@router.get("/assessments", response_model=list[AssessmentResponse])
def list_assessments(db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.list_assessments(db, user)


@router.post("/assessments", response_model=AssessmentResponse, status_code=201)
def create_assessment(payload: AssessmentCreate, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.create_assessment(db, user, payload)


@router.get("/assessments/{assessment_id}", response_model=AssessmentResponse)
def get_assessment(assessment_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.get_assessment(db, user, assessment_id)


@router.put("/assessments/{assessment_id}", response_model=AssessmentResponse)
def update_assessment(
    assessment_id: str,
    payload: AssessmentUpdate,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_org_admin),
):
    return org_service.update_assessment(db, user, assessment_id, payload)


@router.delete("/assessments/{assessment_id}")
def delete_assessment(
    assessment_id: str,
    confirm_in_progress: bool = False,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_org_admin),
):
    return org_service.delete_assessment(db, user, assessment_id, confirm_in_progress=confirm_in_progress)


@router.get("/batches", response_model=list[CandidateBatchResponse])
def list_batches(db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.list_batches(db, user)


@router.get("/batches/sample.xlsx")
def batch_sample_excel(user: CurrentUser = Depends(require_org_admin)):
    data, filename = org_service.candidate_sample_excel()
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/batches/{batch_id}", response_model=CandidateBatchResponse)
def get_batch(batch_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.get_batch(db, user, batch_id)


@router.post("/batches", response_model=CandidateBatchResponse, status_code=201)
def create_batch(payload: CandidateBatchCreate, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.create_batch(db, user, payload)


@router.post("/batches/upload", response_model=CandidateBatchResponse, status_code=201)
async def upload_batch(
    name: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_org_admin),
):
    filename = (file.filename or "").strip()
    content = await file.read()
    return org_service.create_batch_from_excel(db, user, name=name, content=content, filename=filename)


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.delete_batch(db, user, batch_id)


@router.get("/assessments/{assessment_id}/invitations", response_model=list[InvitationResponse])
def list_invitations(assessment_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.list_invitations(db, user, assessment_id)


@router.post("/assessments/{assessment_id}/invitations", response_model=list[InvitationResponse], status_code=201)
def create_invitations(assessment_id: str, payload: InvitationsCreate, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.create_invitations(db, user, assessment_id, payload)


@router.delete("/assessments/{assessment_id}/invitations/{invitation_id}")
def cancel_invitation(
    assessment_id: str,
    invitation_id: str,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_org_admin),
):
    return org_service.cancel_invitation(db, user, assessment_id, invitation_id)


@router.post("/assessments/{assessment_id}/invitations/{invitation_id}/resend", response_model=InvitationResponse)
def resend_invitation(
    assessment_id: str,
    invitation_id: str,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_org_admin),
):
    return org_service.resend_invitation_email(db, user, assessment_id, invitation_id)


@router.get("/assessments/{assessment_id}/results", response_model=list[ResultRow])
def list_results(assessment_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.list_results(db, user, assessment_id)


@router.get("/assessments/{assessment_id}/export.xlsx")
def export_results(assessment_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    data, filename = org_service.export_assessment_xlsx(db, user, assessment_id)
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/sessions/{session_id}/replay", response_model=SessionReplay)
def session_replay(session_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.session_replay(db, user, session_id)


@router.patch("/sessions/{session_id}/score")
def override_score(session_id: str, payload: ScoreOverride, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.override_score(db, user, session_id, payload)


@router.put("/sessions/{session_id}/review")
def review_session(session_id: str, payload: ReviewDecision, db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.review_session(db, user, session_id, payload)


@router.get("/analytics", response_model=OrgAnalytics)
def analytics(db: Session = Depends(get_session), user: CurrentUser = Depends(require_org_admin)):
    return org_service.analytics(db, user)
