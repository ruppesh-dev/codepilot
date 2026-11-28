"""Custom-created challenges: /api/library/custom/*

Open to both admin roles. Who may see or change a row is decided in the
service from the caller's JWT (role and org_id), never from the request.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from config.database import get_session
from routers.deps import require_any_admin
from schemas.auth_schema import CurrentUser
from schemas.custom_challenge_schema import (
    CustomChallengeDetail,
    CustomChallengeInput,
    CustomChallengeSummary,
)
from services import custom_challenge_service

router = APIRouter(prefix="/library/custom", tags=["library"])


@router.get("", response_model=list[CustomChallengeSummary])
def list_custom_challenges(db: Session = Depends(get_session), user: CurrentUser = Depends(require_any_admin)):
    return custom_challenge_service.list_challenges(db, user)


@router.post("", response_model=CustomChallengeDetail, status_code=201)
def create_custom_challenge(
    payload: CustomChallengeInput, db: Session = Depends(get_session), user: CurrentUser = Depends(require_any_admin)
):
    return custom_challenge_service.create_challenge(db, user, payload)


@router.get("/{challenge_id}", response_model=CustomChallengeDetail)
def get_custom_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_any_admin)):
    return custom_challenge_service.get_challenge(db, user, challenge_id)


@router.put("/{challenge_id}", response_model=CustomChallengeDetail)
def update_custom_challenge(
    challenge_id: str,
    payload: CustomChallengeInput,
    db: Session = Depends(get_session),
    user: CurrentUser = Depends(require_any_admin),
):
    return custom_challenge_service.update_challenge(db, user, challenge_id, payload)


@router.delete("/{challenge_id}")
def delete_custom_challenge(challenge_id: str, db: Session = Depends(get_session), user: CurrentUser = Depends(require_any_admin)):
    return custom_challenge_service.delete_challenge(db, user, challenge_id)
