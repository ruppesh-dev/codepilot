"""Database access for custom-created challenges (`custom_created_challenges`).

Visibility rules live in the query conditions so every caller gets them for
free:
* SUPER_ADMIN sees the challenges Super Admins created (platform-wide).
* ORG_ADMIN sees the Super Admin ones plus their own organisation's
  (`org_id` always comes from the caller's JWT, never from a request).
"""
from __future__ import annotations

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from db_operations.models import (
    CREATED_BY_ORG_ADMIN,
    CREATED_BY_SUPER_ADMIN,
    AuditLog,
    CustomCreatedChallenge as Custom,
    OrgEntitlement,
    User,
)


def _visible_to(role: str, org_id: str | None) -> ColumnElement[bool]:
    if role == CREATED_BY_ORG_ADMIN:
        return or_(Custom.created_by == CREATED_BY_SUPER_ADMIN, Custom.org_id == org_id)
    return Custom.created_by == CREATED_BY_SUPER_ADMIN


def org_allows_custom_challenges(db: Session, org_id: str) -> bool:
    """Plan check: may this organisation author its own challenges?"""
    ent = db.scalar(select(OrgEntitlement).where(OrgEntitlement.org_id == org_id))
    return bool(ent and ent.allow_org_challenges)


def list_visible(db: Session, role: str, org_id: str | None) -> list[tuple[Custom, str | None]]:
    """(challenge, creator name) pairs, newest first."""
    stmt = (
        select(Custom, User.name)
        .outerjoin(User, User.id == Custom.created_by_user_id)
        .where(_visible_to(role, org_id))
        .order_by(Custom.updated_at.desc(), Custom.id)
    )
    return [(challenge, name) for challenge, name in db.execute(stmt)]


def get_visible(db: Session, challenge_id: str, role: str, org_id: str | None) -> tuple[Custom, str | None] | None:
    stmt = (
        select(Custom, User.name)
        .outerjoin(User, User.id == Custom.created_by_user_id)
        .where(Custom.id == challenge_id, _visible_to(role, org_id))
    )
    row = db.execute(stmt).first()
    return (row[0], row[1]) if row else None


def save(db: Session, challenge: Custom) -> Custom:
    db.add(challenge)
    db.commit()
    db.refresh(challenge)
    return challenge


def delete(db: Session, challenge: Custom) -> None:
    db.delete(challenge)
    db.commit()


def add_audit(db: Session, entry: AuditLog) -> None:
    db.add(entry)
    db.commit()
