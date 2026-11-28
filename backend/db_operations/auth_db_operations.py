"""Database access for the auth feature."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from db_operations.models import AssessmentSession, Organization, User


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def get_user_by_id(db: Session, user_id: str) -> User | None:
    return db.get(User, user_id)


def get_user_by_invite_token(db: Session, token: str) -> User | None:
    if not token:
        return None
    return db.scalar(select(User).where(User.invite_token == token))


def get_org_by_id(db: Session, org_id: str) -> Organization | None:
    return db.get(Organization, org_id)


def get_session_by_id(db: Session, session_id: str) -> AssessmentSession | None:
    return db.get(AssessmentSession, session_id)
