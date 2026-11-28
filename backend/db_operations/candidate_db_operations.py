"""Database access for the candidate feature (invite → session → prompts → runs → score)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db_operations.models import (
    Assessment,
    AssessmentChallenge,
    AssessmentSession,
    Candidate,
    Challenge,
    CodeVersion,
    IntegrityEvent,
    Invitation,
    Organization,
    Prompt,
    Score,
    TestRun,
    TokenLedger,
)


def get_invitation_by_token(db: Session, token: str) -> Invitation | None:
    return db.scalar(select(Invitation).where(Invitation.token == token))


def get_invitation_by_code(db: Session, access_code: str) -> Invitation | None:
    return db.scalar(select(Invitation).where(Invitation.access_code == access_code))


def get_invitation(db: Session, invitation_id: str) -> Invitation | None:
    return db.get(Invitation, invitation_id)


def get_assessment(db: Session, assessment_id: str) -> Assessment | None:
    return db.get(Assessment, assessment_id)


def get_organization(db: Session, org_id: str) -> Organization | None:
    return db.get(Organization, org_id)


def get_candidate(db: Session, candidate_id: str) -> Candidate | None:
    return db.get(Candidate, candidate_id)


def get_challenge(db: Session, challenge_id: str) -> Challenge | None:
    return db.get(Challenge, challenge_id)


def list_assessment_challenges(db: Session, assessment_id: str) -> list[AssessmentChallenge]:
    return list(db.scalars(
        select(AssessmentChallenge).where(AssessmentChallenge.assessment_id == assessment_id).order_by(AssessmentChallenge.order_index)
    ))


def get_session_for_invitation(db: Session, invitation_id: str) -> AssessmentSession | None:
    return db.scalar(select(AssessmentSession).where(AssessmentSession.invitation_id == invitation_id))


def get_session(db: Session, session_id: str) -> AssessmentSession | None:
    return db.get(AssessmentSession, session_id)


def save(db: Session, obj) -> None:
    db.add(obj)
    db.commit()
    db.refresh(obj)


def add_all(db: Session, objs: list) -> None:
    db.add_all(objs)
    db.commit()


def list_prompts(db: Session, session_id: str) -> list[Prompt]:
    return list(db.scalars(select(Prompt).where(Prompt.session_id == session_id).order_by(Prompt.seq)))


def list_code_versions(db: Session, session_id: str) -> list[CodeVersion]:
    return list(db.scalars(select(CodeVersion).where(CodeVersion.session_id == session_id).order_by(CodeVersion.seq)))


def next_code_seq(db: Session, session_id: str) -> int:
    return int(db.scalar(select(func.coalesce(func.max(CodeVersion.seq), 0)).where(CodeVersion.session_id == session_id)) or 0) + 1


def next_prompt_seq(db: Session, session_id: str) -> int:
    return int(db.scalar(select(func.coalesce(func.max(Prompt.seq), 0)).where(Prompt.session_id == session_id)) or 0) + 1


def list_test_runs(db: Session, session_id: str) -> list[TestRun]:
    return list(db.scalars(select(TestRun).where(TestRun.session_id == session_id).order_by(TestRun.created_at)))


def last_test_run(db: Session, session_id: str) -> TestRun | None:
    return db.scalar(select(TestRun).where(TestRun.session_id == session_id).order_by(TestRun.created_at.desc()).limit(1))


def get_score(db: Session, session_id: str) -> Score | None:
    return db.scalar(select(Score).where(Score.session_id == session_id))


def tokens_used_since(db: Session, org_id: str, since: datetime) -> int:
    return int(db.scalar(
        select(func.coalesce(func.sum(TokenLedger.input_tokens + TokenLedger.output_tokens), 0))
        .where(TokenLedger.org_id == org_id, TokenLedger.created_at >= since)
    ) or 0)


def debug_tokens(db: Session, session_id: str) -> int:
    return int(db.scalar(
        select(func.coalesce(func.sum(Prompt.input_tokens + Prompt.output_tokens), 0))
        .where(Prompt.session_id == session_id, Prompt.phase == "DEBUG")
    ) or 0)


def add_integrity(db: Session, event: IntegrityEvent) -> None:
    db.add(event)
    db.commit()


_PROCTOR_WARNING_TYPES = ("TAB_BLUR", "WEBCAM_OFF", "MIC_OFF")


def count_proctor_warnings(db: Session, session_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(IntegrityEvent)
            .where(
                IntegrityEvent.session_id == session_id,
                IntegrityEvent.event_type.in_(_PROCTOR_WARNING_TYPES),
            )
        )
        or 0
    )


def recent_proctor_event(
    db: Session, session_id: str, event_type: str, since: datetime,
) -> IntegrityEvent | None:
    """Most recent matching proctor event for this session since `since`, if any."""
    return db.scalar(
        select(IntegrityEvent)
        .where(
            IntegrityEvent.session_id == session_id,
            IntegrityEvent.event_type == event_type,
            IntegrityEvent.created_at >= since,
        )
        .order_by(IntegrityEvent.created_at.desc())
        .limit(1)
    )
