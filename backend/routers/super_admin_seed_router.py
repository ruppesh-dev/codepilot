"""Generally available challenges: /api/library/available/*

Read-only view of the `super_admin_challenges_seed` table for both admin
roles (Super Admin and Org Admin).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from config.database import get_session
from routers.deps import require_any_admin
from schemas.super_admin_seed_schema import (
    AvailableChallengeDetail,
    AvailableChallengeFilters,
    AvailableChallengePage,
)
from services import super_admin_seed_service

router = APIRouter(prefix="/library/available", tags=["library"], dependencies=[Depends(require_any_admin)])


@router.get("", response_model=AvailableChallengePage)
def list_available_challenges(
    search: str | None = Query(default=None, max_length=100, description="Name fragment or LeetCode number"),
    difficulty: str | None = Query(default=None, max_length=10),
    tag: str | None = Query(default=None, max_length=60),
    split: str | None = Query(default=None, max_length=10),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_session),
):
    return super_admin_seed_service.list_available_challenges(
        db, search=search, difficulty=difficulty, tag=tag, split=split, limit=limit, offset=offset
    )


# Declared before `/{seed_id}` so "filters" is not read as an id.
@router.get("/filters", response_model=AvailableChallengeFilters)
def available_filters(db: Session = Depends(get_session)):
    return super_admin_seed_service.get_available_filters(db)


@router.get("/{seed_id}", response_model=AvailableChallengeDetail)
def get_available_challenge(seed_id: str, db: Session = Depends(get_session)):
    return super_admin_seed_service.get_available_challenge(db, seed_id)
