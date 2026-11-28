"""Candidate endpoints: /api/assess/*"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from config.database import get_session
from routers.deps import require_candidate
from schemas.auth_schema import CurrentUser
from schemas.candidate_schema import (
    CandidateLogin,
    ApplicationHelpRequest,
    ApplicationHelpResponse,
    CodeSave,
    CustomRunRequest,
    CustomRunResponse,
    IntegrityEventInput,
    IntegrityLogResponse,
    InviteInfo,
    LanguageSelect,
    ProctorReady,
    PromptRequest,
    PromptResponse,
    RunRequest,
    RunResponse,
    SessionState,
    StartResponse,
    SubmitRequest,
    SubmitResponse,
)
from services import candidate_service

router = APIRouter(prefix="/assess", tags=["candidate"])


@router.get("/invite/{token}", response_model=InviteInfo)
def invite_info(token: str, db: Session = Depends(get_session)):
    return candidate_service.invite_info(db, token)


@router.post("/login", response_model=StartResponse)
def login(payload: CandidateLogin, db: Session = Depends(get_session)):
    return candidate_service.login(db, payload)


@router.get("/session", response_model=SessionState)
def session_state(db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.get_state(db, user)


@router.post("/ready", response_model=SessionState)
def mark_ready(payload: ProctorReady, db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.mark_ready(db, user, payload)


@router.post("/prompt", response_model=PromptResponse)
def prompt(payload: PromptRequest, db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.prompt(db, user, payload)


@router.post("/help-chat", response_model=ApplicationHelpResponse)
def application_help(payload: ApplicationHelpRequest, db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.application_help(db, user, payload)


@router.post("/code")
def save_code(payload: CodeSave, db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.save_code(db, user, payload)


@router.post("/language")
def set_language(payload: LanguageSelect, db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.set_language(db, user, payload)


@router.post("/run", response_model=RunResponse)
def run_tests(payload: RunRequest, db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.run_tests(db, user, payload)


@router.post("/debug-round", response_model=RunResponse)
def start_debug_round(db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.start_debug_round(db, user)


@router.post("/run-custom", response_model=CustomRunResponse)
def run_custom(payload: CustomRunRequest, db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.run_custom(db, user, payload)


@router.post("/submit", response_model=SubmitResponse)
def submit(payload: SubmitRequest, db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.submit(db, user, payload)


@router.get("/result", response_model=SubmitResponse)
def result(db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.result(db, user)


@router.post("/integrity", response_model=IntegrityLogResponse)
def integrity(payload: IntegrityEventInput, db: Session = Depends(get_session), user: CurrentUser = Depends(require_candidate)):
    return candidate_service.log_integrity(db, user, payload)
