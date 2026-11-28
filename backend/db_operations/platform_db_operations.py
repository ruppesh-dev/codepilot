"""Database access for the platform (Super Admin) feature."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session

from db_operations.models import (
    AiConnection,
    Assessment,
    AssessmentChallenge,
    AssessmentSession,
    AuditLog,
    Bug,
    Candidate,
    CandidateBatch,
    CandidateBatchMember,
    Challenge,
    ChallengeAssignment,
    CodeVersion,
    CustomCreatedChallenge,
    IntegrityEvent,
    Invitation,
    OrgEntitlement,
    Organization,
    Prompt,
    Score,
    TestCase,
    TestRun,
    TokenLedger,
    User,
)


# ---- Organisations -----------------------------------------------------------
def list_organizations(db: Session) -> list[Organization]:
    return list(db.scalars(select(Organization).order_by(Organization.created_at)))


def get_organization(db: Session, org_id: str) -> Organization | None:
    return db.get(Organization, org_id)


def get_organization_by_slug(db: Session, slug: str) -> Organization | None:
    return db.scalar(select(Organization).where(Organization.slug == slug))


def create_organization(db: Session, org: Organization, entitlement: OrgEntitlement) -> Organization:
    db.add(org)
    db.flush()
    entitlement.org_id = org.id
    db.add(entitlement)
    db.commit()
    db.refresh(org)
    return org


def delete_organization_cascade(db: Session, org_id: str) -> None:
    """Permanently remove an organisation and all tenant-scoped data.

    Frees admin emails (users deleted) so they can be invited elsewhere.
    Platform challenges assigned to the org are unassigned, not deleted.
    """
    session_ids = list(
        db.scalars(select(AssessmentSession.id).where(AssessmentSession.org_id == org_id))
    )
    if session_ids:
        for model in (Prompt, CodeVersion, TestRun, IntegrityEvent, Score):
            db.execute(delete(model).where(model.session_id.in_(session_ids)))
        db.execute(delete(AssessmentSession).where(AssessmentSession.org_id == org_id))

    db.execute(delete(TokenLedger).where(TokenLedger.org_id == org_id))
    db.execute(delete(Invitation).where(Invitation.org_id == org_id))

    assessment_ids = list(db.scalars(select(Assessment.id).where(Assessment.org_id == org_id)))
    if assessment_ids:
        db.execute(delete(AssessmentChallenge).where(AssessmentChallenge.assessment_id.in_(assessment_ids)))
        db.execute(delete(Assessment).where(Assessment.org_id == org_id))

    batch_ids = list(db.scalars(select(CandidateBatch.id).where(CandidateBatch.org_id == org_id)))
    if batch_ids:
        db.execute(delete(CandidateBatchMember).where(CandidateBatchMember.batch_id.in_(batch_ids)))
        db.execute(delete(CandidateBatch).where(CandidateBatch.org_id == org_id))

    db.execute(delete(Candidate).where(Candidate.org_id == org_id))
    db.execute(delete(ChallengeAssignment).where(ChallengeAssignment.org_id == org_id))

    org_challenge_ids = list(
        db.scalars(select(Challenge.id).where(Challenge.owner_org_id == org_id))
    )
    if org_challenge_ids:
        db.execute(delete(TestCase).where(TestCase.challenge_id.in_(org_challenge_ids)))
        db.execute(delete(Bug).where(Bug.challenge_id.in_(org_challenge_ids)))
        db.execute(delete(Challenge).where(Challenge.owner_org_id == org_id))

    user_ids = list(db.scalars(select(User.id).where(User.org_id == org_id)))
    if user_ids:
        db.execute(
            delete(CustomCreatedChallenge).where(
                (CustomCreatedChallenge.org_id == org_id)
                | (CustomCreatedChallenge.created_by_user_id.in_(user_ids))
            )
        )
    else:
        db.execute(delete(CustomCreatedChallenge).where(CustomCreatedChallenge.org_id == org_id))

    db.execute(delete(AiConnection).where(AiConnection.org_id == org_id))
    db.execute(delete(OrgEntitlement).where(OrgEntitlement.org_id == org_id))
    db.execute(delete(User).where(User.org_id == org_id))
    db.execute(delete(Organization).where(Organization.id == org_id))
    db.commit()


def save(db: Session, obj) -> None:
    db.add(obj)
    db.commit()
    db.refresh(obj)


def get_entitlement(db: Session, org_id: str) -> OrgEntitlement | None:
    return db.scalar(select(OrgEntitlement).where(OrgEntitlement.org_id == org_id))


def count_admins_by_org(db: Session) -> dict[str, int]:
    rows = db.execute(select(User.org_id, func.count()).where(User.role == "ORG_ADMIN").group_by(User.org_id)).all()
    return {org_id: cnt for org_id, cnt in rows}


def count_assessments_by_org(db: Session) -> dict[str, int]:
    rows = db.execute(select(Assessment.org_id, func.count()).group_by(Assessment.org_id)).all()
    return {org_id: cnt for org_id, cnt in rows}


def count_candidates_by_org(db: Session) -> dict[str, int]:
    rows = db.execute(select(Candidate.org_id, func.count()).group_by(Candidate.org_id)).all()
    return {org_id: cnt for org_id, cnt in rows}


def tokens_by_org_since(db: Session, since: datetime) -> dict[str, dict]:
    rows = db.execute(
        select(TokenLedger.org_id, TokenLedger.mode,
               func.coalesce(func.sum(TokenLedger.input_tokens + TokenLedger.output_tokens), 0),
               func.coalesce(func.sum(TokenLedger.cost_usd), 0.0))
        .where(TokenLedger.created_at >= since)
        .group_by(TokenLedger.org_id, TokenLedger.mode)
    ).all()
    out: dict[str, dict] = {}
    for org_id, mode, tokens, cost in rows:
        entry = out.setdefault(org_id, {"tokens": 0, "cost_usd": 0.0, "managed_tokens": 0, "byom_tokens": 0})
        entry["tokens"] += int(tokens)
        entry["cost_usd"] += float(cost)
        entry["managed_tokens" if mode == "MANAGED" else "byom_tokens"] += int(tokens)
    return out


def assignments_by_org(db: Session) -> dict[str, list[str]]:
    rows = db.execute(select(ChallengeAssignment.org_id, ChallengeAssignment.challenge_id)).all()
    out: dict[str, list[str]] = {}
    for org_id, ch_id in rows:
        out.setdefault(org_id, []).append(ch_id)
    return out


def list_org_admins(db: Session, org_id: str) -> list[User]:
    return list(db.scalars(select(User).where(User.org_id == org_id, User.role == "ORG_ADMIN").order_by(User.created_at)))


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def create_user(db: Session, user: User) -> User:
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


# ---- Challenges --------------------------------------------------------------
def list_platform_challenges(db: Session) -> list[Challenge]:
    return list(db.scalars(select(Challenge).where(Challenge.owner_type == "PLATFORM").order_by(Challenge.created_at)))


def get_challenge(db: Session, challenge_id: str) -> Challenge | None:
    return db.get(Challenge, challenge_id)


def create_challenge(db: Session, challenge: Challenge, tests: list[TestCase], bug: Bug | None) -> Challenge:
    db.add(challenge)
    db.flush()
    for t in tests:
        t.challenge_id = challenge.id
        db.add(t)
    if bug:
        bug.challenge_id = challenge.id
        db.add(bug)
    db.commit()
    db.refresh(challenge)
    return challenge


def replace_tests_and_bug(db: Session, challenge: Challenge, tests: list[TestCase], bug: Bug | None) -> None:
    for old in list(challenge.test_cases):
        db.delete(old)
    if challenge.bug:
        db.delete(challenge.bug)
    db.flush()
    for t in tests:
        t.challenge_id = challenge.id
        db.add(t)
    if bug:
        bug.challenge_id = challenge.id
        db.add(bug)
    db.commit()
    db.refresh(challenge)


def assignments_for_challenge(db: Session, challenge_id: str) -> list[str]:
    return list(db.scalars(select(ChallengeAssignment.org_id).where(ChallengeAssignment.challenge_id == challenge_id)))


def get_assignment(db: Session, challenge_id: str, org_id: str) -> ChallengeAssignment | None:
    return db.scalar(select(ChallengeAssignment).where(ChallengeAssignment.challenge_id == challenge_id, ChallengeAssignment.org_id == org_id))


def add_assignment(db: Session, assignment: ChallengeAssignment) -> None:
    db.add(assignment)
    db.commit()


def remove_assignment(db: Session, assignment: ChallengeAssignment) -> None:
    db.delete(assignment)
    db.commit()


# ---- AI connection & analytics ----------------------------------------------
def get_platform_connection(db: Session) -> AiConnection | None:
    return db.scalar(select(AiConnection).where(AiConnection.owner_type == "PLATFORM"))


def add_ai_connection(db: Session, conn: AiConnection) -> AiConnection:
    db.add(conn)
    db.commit()
    db.refresh(conn)
    return conn


def get_org_connection(db: Session, org_id: str) -> AiConnection | None:
    return db.scalar(
        select(AiConnection).where(AiConnection.owner_type == "ORG", AiConnection.org_id == org_id)
    )


def delete_org_connection(db: Session, org_id: str) -> bool:
    conn = get_org_connection(db, org_id)
    if conn is None:
        return False
    db.delete(conn)
    db.commit()
    return True


def org_connections_map(db: Session) -> dict[str, AiConnection]:
    rows = db.scalars(select(AiConnection).where(AiConnection.owner_type == "ORG"))
    return {c.org_id: c for c in rows if c.org_id}


def add_ledger(db: Session, entry: TokenLedger) -> None:
    db.add(entry)
    db.commit()


def count_active_assessments(db: Session, now: datetime) -> int:
    return db.scalar(select(func.count()).select_from(Assessment).where(Assessment.window_start <= now, Assessment.window_end >= now)) or 0


def count_sessions(db: Session) -> tuple[int, int]:
    total = db.scalar(select(func.count()).select_from(AssessmentSession)) or 0
    live = db.scalar(select(func.count()).select_from(AssessmentSession).where(AssessmentSession.status == "IN_PROGRESS")) or 0
    return total, live


def avg_score_by_org(db: Session) -> dict[str, float]:
    from db_operations.models import Score
    rows = db.execute(select(Score.org_id, func.avg(Score.total)).group_by(Score.org_id)).all()
    return {org_id: round(float(avg), 1) for org_id, avg in rows if avg is not None}


# ---- Managed-AI usage (MANAGED mode only) -----------------------------------
_TOK = TokenLedger.input_tokens + TokenLedger.output_tokens
ADMIN_AI_PURPOSES = ("CHALLENGE_AUTHOR", "CHALLENGE_FIX")
PLATFORM_ORG_ID = "PLATFORM"


def managed_usage_by_org(db: Session, since: datetime, org_ids: list[str]) -> dict[str, dict]:
    if not org_ids:
        return {}
    rows = db.execute(
        select(
            TokenLedger.org_id,
            func.coalesce(func.sum(_TOK), 0),
            func.coalesce(func.sum(TokenLedger.cost_usd), 0.0),
            func.coalesce(func.sum(TokenLedger.cached_tokens), 0),
            func.count(),
            func.coalesce(
                func.sum(case((TokenLedger.purpose.in_(ADMIN_AI_PURPOSES), _TOK), else_=0)),
                0,
            ),
        )
        .where(TokenLedger.mode == "MANAGED", TokenLedger.created_at >= since, TokenLedger.org_id.in_(org_ids))
        .group_by(TokenLedger.org_id)
    ).all()
    out: dict[str, dict] = {}
    for oid, t, c, ca, n, admin_tok in rows:
        tokens = int(t)
        admin_tokens = int(admin_tok)
        out[oid] = {
            "tokens": tokens,
            "cost_usd": float(c),
            "cached": int(ca),
            "requests": int(n),
            "admin_tokens": admin_tokens,
            "candidate_tokens": max(0, tokens - admin_tokens),
        }
    return out


def platform_managed_usage(db: Session, since: datetime) -> dict:
    """Hexaware Super Admin usage of the managed AI (challenge authoring/fix, connection tests)."""
    row = db.execute(
        select(
            func.coalesce(func.sum(_TOK), 0),
            func.coalesce(func.sum(TokenLedger.cost_usd), 0.0),
            func.count(),
        ).where(
            TokenLedger.mode == "MANAGED",
            TokenLedger.created_at >= since,
            TokenLedger.org_id == PLATFORM_ORG_ID,
        )
    ).one()
    purpose_rows = db.execute(
        select(
            TokenLedger.purpose,
            func.coalesce(func.sum(_TOK), 0),
            func.coalesce(func.sum(TokenLedger.cost_usd), 0.0),
            func.count(),
        )
        .where(
            TokenLedger.mode == "MANAGED",
            TokenLedger.created_at >= since,
            TokenLedger.org_id == PLATFORM_ORG_ID,
        )
        .group_by(TokenLedger.purpose)
    ).all()
    return {
        "tokens": int(row[0]),
        "cost_usd": float(row[1]),
        "requests": int(row[2]),
        "by_purpose": [
            {"purpose": p or "OTHER", "tokens": int(t), "cost_usd": float(c), "requests": int(n)}
            for p, t, c, n in purpose_rows
        ],
    }


def managed_candidates_served_by_org(db: Session, since: datetime, org_ids: list[str]) -> dict[str, int]:
    if not org_ids:
        return {}
    rows = db.execute(
        select(TokenLedger.org_id, func.count(func.distinct(AssessmentSession.candidate_id)))
        .join(AssessmentSession, AssessmentSession.id == TokenLedger.session_id)
        .where(TokenLedger.mode == "MANAGED", TokenLedger.created_at >= since, TokenLedger.org_id.in_(org_ids))
        .group_by(TokenLedger.org_id)
    ).all()
    return {oid: int(n) for oid, n in rows}


def managed_usage_by_purpose(db: Session, since: datetime, org_ids: list[str]) -> list[dict]:
    if not org_ids:
        return []
    rows = db.execute(
        select(
            TokenLedger.purpose,
            func.coalesce(func.sum(_TOK), 0),
            func.coalesce(func.sum(TokenLedger.cost_usd), 0.0),
            func.count(),
        )
        .where(TokenLedger.mode == "MANAGED", TokenLedger.created_at >= since, TokenLedger.org_id.in_(org_ids))
        .group_by(TokenLedger.purpose)
    ).all()
    return [{"purpose": p or "OTHER", "tokens": int(t), "cost_usd": float(c), "requests": int(n)} for p, t, c, n in rows]


def managed_usage_by_candidate(db: Session, since: datetime, org_ids: list[str], limit: int = 12) -> list[dict]:
    if not org_ids:
        return []
    rows = db.execute(
        select(
            Organization.name,
            Candidate.name,
            Candidate.email,
            func.coalesce(func.sum(_TOK), 0),
            func.coalesce(func.sum(TokenLedger.cost_usd), 0.0),
            func.count(func.distinct(TokenLedger.session_id)),
            func.count(),
        )
        .join(AssessmentSession, AssessmentSession.id == TokenLedger.session_id)
        .join(Candidate, Candidate.id == AssessmentSession.candidate_id)
        .join(Organization, Organization.id == TokenLedger.org_id)
        .where(TokenLedger.mode == "MANAGED", TokenLedger.created_at >= since, TokenLedger.org_id.in_(org_ids))
        .group_by(AssessmentSession.candidate_id)
        .order_by(func.sum(_TOK).desc())
        .limit(limit)
    ).all()
    return [
        {"org_name": on, "candidate_name": cn, "candidate_email": ce,
         "tokens": int(t), "cost_usd": float(c), "sessions": int(s), "requests": int(n)}
        for on, cn, ce, t, c, s, n in rows
    ]


def managed_usage_daily(db: Session, since: datetime, org_ids: list[str]) -> list[dict]:
    if not org_ids:
        return []
    day = func.strftime("%Y-%m-%d", TokenLedger.created_at)
    rows = db.execute(
        select(day, func.coalesce(func.sum(_TOK), 0), func.coalesce(func.sum(TokenLedger.cost_usd), 0.0))
        .where(TokenLedger.mode == "MANAGED", TokenLedger.created_at >= since, TokenLedger.org_id.in_(org_ids))
        .group_by(day)
        .order_by(day)
    ).all()
    return [{"day": d, "tokens": int(t), "cost_usd": float(c)} for d, t, c in rows]


def managed_tokens_saved(db: Session, since: datetime, org_ids: list[str]) -> int:
    if not org_ids:
        return 0
    val = db.scalar(
        select(func.coalesce(func.sum(AssessmentSession.tokens_saved), 0))
        .where(AssessmentSession.org_id.in_(org_ids), AssessmentSession.started_at >= since)
    )
    return int(val or 0)


def add_audit(db: Session, entry: AuditLog) -> None:
    db.add(entry)
    db.commit()


def list_audit(db: Session, limit: int = 100) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)))
