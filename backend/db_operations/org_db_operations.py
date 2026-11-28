"""Database access for the organisation-admin feature. Every query is scoped by org_id."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, func, select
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
    IntegrityEvent,
    Invitation,
    OrgEntitlement,
    Organization,
    Prompt,
    Score,
    TestCase,
    TestRun,
    TokenLedger,
)


def get_organization(db: Session, org_id: str) -> Organization | None:
    return db.get(Organization, org_id)


def get_entitlement(db: Session, org_id: str) -> OrgEntitlement | None:
    return db.scalar(select(OrgEntitlement).where(OrgEntitlement.org_id == org_id))


def get_org_ai_connection(db: Session, org_id: str) -> AiConnection | None:
    return db.scalar(
        select(AiConnection).where(AiConnection.owner_type == "ORG", AiConnection.org_id == org_id)
    )


def save_org_ai_connection(db: Session, conn: AiConnection) -> AiConnection:
    db.add(conn)
    db.commit()
    db.refresh(conn)
    return conn


def delete_org_ai_connection(db: Session, org_id: str) -> bool:
    conn = get_org_ai_connection(db, org_id)
    if conn is None:
        return False
    db.delete(conn)
    db.commit()
    return True


def tokens_used_since(db: Session, org_id: str, since: datetime) -> int:
    return int(db.scalar(
        select(func.coalesce(func.sum(TokenLedger.input_tokens + TokenLedger.output_tokens), 0))
        .where(TokenLedger.org_id == org_id, TokenLedger.created_at >= since)
    ) or 0)


# ---- Challenges visible to the org --------------------------------------------
def list_assigned_challenges(db: Session, org_id: str) -> list[Challenge]:
    """Generally available: published platform challenges explicitly assigned to this org."""
    stmt = (
        select(Challenge)
        .join(ChallengeAssignment, ChallengeAssignment.challenge_id == Challenge.id)
        .where(
            ChallengeAssignment.org_id == org_id,
            Challenge.owner_type == "PLATFORM",
            Challenge.status == "PUBLISHED",
        )
        .order_by(Challenge.title)
    )
    return list(db.scalars(stmt))


def list_org_challenges(db: Session, org_id: str) -> list[Challenge]:
    return list(db.scalars(select(Challenge).where(Challenge.owner_type == "ORG", Challenge.owner_org_id == org_id).order_by(Challenge.created_at)))


def get_visible_challenge(db: Session, org_id: str, challenge_id: str) -> Challenge | None:
    """Org-owned challenge, or a published platform challenge assigned to this org."""
    ch = db.get(Challenge, challenge_id)
    if ch is None:
        return None
    if ch.owner_type == "ORG" and ch.owner_org_id == org_id:
        return ch
    if ch.owner_type == "PLATFORM" and ch.status == "PUBLISHED":
        assigned = db.scalar(
            select(ChallengeAssignment.id).where(
                ChallengeAssignment.challenge_id == challenge_id,
                ChallengeAssignment.org_id == org_id,
            )
        )
        if assigned:
            return ch
    return None


def get_org_owned_challenge(db: Session, org_id: str, challenge_id: str) -> Challenge | None:
    ch = db.get(Challenge, challenge_id)
    if ch is None or ch.owner_type != "ORG" or ch.owner_org_id != org_id:
        return None
    return ch


def create_org_challenge(db: Session, challenge: Challenge, tests: list[TestCase], bug: Bug | None) -> Challenge:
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


def create_challenge_clone(db: Session, challenge: Challenge, tests: list[TestCase], bug: Bug | None) -> Challenge:
    return create_org_challenge(db, challenge, tests, bug)


def count_assessments_for_challenge(db: Session, org_id: str, challenge_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(Assessment)
            .where(Assessment.org_id == org_id, Assessment.challenge_id == challenge_id)
        )
        or 0
    )


def delete_org_challenge(db: Session, challenge: Challenge) -> None:
    """Delete an org-owned challenge. Tests/bug cascade via ORM relationships."""
    db.delete(challenge)
    db.commit()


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


# ---- Assessments & invitations ------------------------------------------------
def list_assessments(db: Session, org_id: str) -> list[Assessment]:
    return list(db.scalars(select(Assessment).where(Assessment.org_id == org_id).order_by(Assessment.created_at.desc())))


def get_assessment(db: Session, org_id: str, assessment_id: str) -> Assessment | None:
    return db.scalar(select(Assessment).where(Assessment.id == assessment_id, Assessment.org_id == org_id))


def create(db: Session, obj) -> None:
    db.add(obj)
    db.commit()
    db.refresh(obj)


def assessment_activity(db: Session, org_id: str, assessment_id: str) -> dict[str, int]:
    """Counts used for delete confirmation (invites + live/submitted sessions)."""
    invited = db.scalar(
        select(func.count()).select_from(Invitation).where(
            Invitation.org_id == org_id, Invitation.assessment_id == assessment_id,
        )
    ) or 0
    in_progress = db.scalar(
        select(func.count()).select_from(AssessmentSession).where(
            AssessmentSession.org_id == org_id,
            AssessmentSession.assessment_id == assessment_id,
            AssessmentSession.status == "IN_PROGRESS",
        )
    ) or 0
    submitted = db.scalar(
        select(func.count()).select_from(AssessmentSession).where(
            AssessmentSession.org_id == org_id,
            AssessmentSession.assessment_id == assessment_id,
            AssessmentSession.status != "IN_PROGRESS",
        )
    ) or 0
    return {"invited": int(invited), "in_progress": int(in_progress), "submitted": int(submitted)}


def delete_assessment_cascade(db: Session, org_id: str, assessment: Assessment) -> None:
    """Delete an assessment and all session-scoped data. Candidates are kept."""
    session_ids = list(db.scalars(
        select(AssessmentSession.id).where(
            AssessmentSession.org_id == org_id, AssessmentSession.assessment_id == assessment.id,
        )
    ))
    if session_ids:
        # Child rows first (no ORM cascades configured on these tables).
        for model in (Prompt, CodeVersion, TestRun, IntegrityEvent, Score):
            db.execute(delete(model).where(model.session_id.in_(session_ids)))
        db.execute(delete(TokenLedger).where(TokenLedger.session_id.in_(session_ids)))
        db.execute(
            delete(AssessmentSession).where(
                AssessmentSession.org_id == org_id, AssessmentSession.assessment_id == assessment.id,
            )
        )
    db.execute(
        delete(Invitation).where(Invitation.org_id == org_id, Invitation.assessment_id == assessment.id)
    )
    db.execute(delete(AssessmentChallenge).where(AssessmentChallenge.assessment_id == assessment.id))
    db.execute(delete(Assessment).where(Assessment.id == assessment.id, Assessment.org_id == org_id))
    db.commit()


def invitation_counts(db: Session, org_id: str) -> dict[str, dict[str, int]]:
    rows = db.execute(
        select(Invitation.assessment_id, Invitation.status, func.count())
        .where(Invitation.org_id == org_id)
        .group_by(Invitation.assessment_id, Invitation.status)
    ).all()
    out: dict[str, dict[str, int]] = {}
    for a_id, status, cnt in rows:
        out.setdefault(a_id, {})[status] = cnt
    return out


def count_candidates(db: Session, org_id: str) -> int:
    return db.scalar(select(func.count()).select_from(Candidate).where(Candidate.org_id == org_id)) or 0


def get_candidate_by_email(db: Session, org_id: str, email: str) -> Candidate | None:
    return db.scalar(select(Candidate).where(Candidate.org_id == org_id, Candidate.email == email.lower()))


def invitation_code_exists(db: Session, access_code: str) -> bool:
    return db.scalar(select(Invitation.id).where(Invitation.access_code == access_code)) is not None


def get_invitation_for_candidate(db: Session, assessment_id: str, candidate_id: str) -> Invitation | None:
    """Most recent invitation for this candidate on the assessment (if any)."""
    return db.scalar(
        select(Invitation)
        .where(Invitation.assessment_id == assessment_id, Invitation.candidate_id == candidate_id)
        .order_by(Invitation.created_at.desc())
    )


def list_invitations_for_candidate(db: Session, assessment_id: str, candidate_id: str) -> list[Invitation]:
    return list(db.scalars(
        select(Invitation)
        .where(Invitation.assessment_id == assessment_id, Invitation.candidate_id == candidate_id)
        .order_by(Invitation.created_at.desc())
    ))


def get_invitation(db: Session, org_id: str, assessment_id: str, invitation_id: str) -> Invitation | None:
    return db.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.org_id == org_id,
            Invitation.assessment_id == assessment_id,
        )
    )


def get_session_for_invitation(db: Session, invitation_id: str) -> AssessmentSession | None:
    return db.scalar(select(AssessmentSession).where(AssessmentSession.invitation_id == invitation_id))


def delete_invitation(db: Session, invitation: Invitation) -> None:
    db.execute(delete(Invitation).where(Invitation.id == invitation.id))
    db.commit()


def list_invitations(db: Session, org_id: str, assessment_id: str) -> list[tuple[Invitation, Candidate]]:
    stmt = (
        select(Invitation, Candidate)
        .join(Candidate, Candidate.id == Invitation.candidate_id)
        .where(Invitation.org_id == org_id, Invitation.assessment_id == assessment_id)
        .order_by(Invitation.created_at)
    )
    return [(inv, cand) for inv, cand in db.execute(stmt).all()]


def sessions_by_invitation(db: Session, org_id: str, assessment_id: str) -> dict[str, AssessmentSession]:
    rows = db.scalars(select(AssessmentSession).where(AssessmentSession.org_id == org_id, AssessmentSession.assessment_id == assessment_id))
    return {s.invitation_id: s for s in rows}


# ---- Results -------------------------------------------------------------------
def list_results(db: Session, org_id: str, assessment_id: str) -> list[tuple[AssessmentSession, Candidate, Score | None]]:
    stmt = (
        select(AssessmentSession, Candidate, Score)
        .join(Candidate, Candidate.id == AssessmentSession.candidate_id)
        .outerjoin(Score, Score.session_id == AssessmentSession.id)
        .where(AssessmentSession.org_id == org_id, AssessmentSession.assessment_id == assessment_id)
        .order_by(AssessmentSession.started_at)
    )
    return [(s, c, sc) for s, c, sc in db.execute(stmt).all()]


def prompt_counts(db: Session, org_id: str) -> dict[str, int]:
    rows = db.execute(select(Prompt.session_id, func.count()).where(Prompt.org_id == org_id).group_by(Prompt.session_id)).all()
    return {sid: cnt for sid, cnt in rows}


def integrity_counts(db: Session, org_id: str) -> dict[str, int]:
    rows = db.execute(select(IntegrityEvent.session_id, func.count()).where(IntegrityEvent.org_id == org_id).group_by(IntegrityEvent.session_id)).all()
    return {sid: cnt for sid, cnt in rows}


def get_session(db: Session, org_id: str, session_id: str) -> AssessmentSession | None:
    return db.scalar(select(AssessmentSession).where(AssessmentSession.id == session_id, AssessmentSession.org_id == org_id))


def get_candidate(db: Session, candidate_id: str) -> Candidate | None:
    return db.get(Candidate, candidate_id)


def get_challenge(db: Session, challenge_id: str) -> Challenge | None:
    return db.get(Challenge, challenge_id)


def get_score(db: Session, session_id: str) -> Score | None:
    return db.scalar(select(Score).where(Score.session_id == session_id))


def list_prompts(db: Session, session_id: str) -> list[Prompt]:
    return list(db.scalars(select(Prompt).where(Prompt.session_id == session_id).order_by(Prompt.seq)))


def list_code_versions(db: Session, session_id: str) -> list[CodeVersion]:
    return list(db.scalars(select(CodeVersion).where(CodeVersion.session_id == session_id).order_by(CodeVersion.seq)))


def list_test_runs(db: Session, session_id: str) -> list[TestRun]:
    return list(db.scalars(select(TestRun).where(TestRun.session_id == session_id).order_by(TestRun.created_at)))


def list_integrity(db: Session, session_id: str) -> list[IntegrityEvent]:
    return list(db.scalars(select(IntegrityEvent).where(IntegrityEvent.session_id == session_id).order_by(IntegrityEvent.created_at)))


def ledger_cost(db: Session, session_id: str) -> float:
    return float(db.scalar(select(func.coalesce(func.sum(TokenLedger.cost_usd), 0.0)).where(TokenLedger.session_id == session_id)) or 0.0)


def save(db: Session, obj) -> None:
    db.add(obj)
    db.commit()
    db.refresh(obj)


def add_audit(db: Session, entry: AuditLog) -> None:
    db.add(entry)
    db.commit()


def add_ledger(db: Session, entry: TokenLedger) -> None:
    db.add(entry)
    db.commit()


def org_summary(db: Session, org_id: str) -> dict:
    assessments = db.scalar(select(func.count()).select_from(Assessment).where(Assessment.org_id == org_id)) or 0
    invited = db.scalar(select(func.count()).select_from(Invitation).where(Invitation.org_id == org_id)) or 0
    submitted = db.scalar(select(func.count()).select_from(AssessmentSession).where(AssessmentSession.org_id == org_id, AssessmentSession.status != "IN_PROGRESS")) or 0
    avg = db.scalar(select(func.avg(Score.total)).where(Score.org_id == org_id))
    saved = db.scalar(select(func.coalesce(func.sum(AssessmentSession.tokens_saved), 0)).where(AssessmentSession.org_id == org_id)) or 0
    return {"assessments": assessments, "candidates_invited": invited, "sessions_submitted": submitted,
            "avg_score": round(float(avg), 1) if avg is not None else None, "tokens_saved_total": int(saved)}


def efficiency_points(db: Session, org_id: str) -> list[dict]:
    stmt = (
        select(Candidate.name, Score.total, AssessmentSession.tokens_used)
        .join(AssessmentSession, AssessmentSession.id == Score.session_id)
        .join(Candidate, Candidate.id == AssessmentSession.candidate_id)
        .where(Score.org_id == org_id)
    )
    return [{"candidate": n, "score": float(t), "tokens": int(u)} for n, t, u in db.execute(stmt).all()]


_TOK = TokenLedger.input_tokens + TokenLedger.output_tokens
# Admin-side usage (not candidate exam chat). CONNECTION_TEST is the AI settings “Test connection”.
_ADMIN_AI_PURPOSES = ("CHALLENGE_AUTHOR", "CHALLENGE_FIX", "CONNECTION_TEST")


def org_usage_by_purpose(db: Session, org_id: str, since: datetime) -> list[dict]:
    """All AI usage for this org (managed or BYOM) broken down by purpose."""
    rows = db.execute(
        select(
            TokenLedger.purpose,
            func.coalesce(func.sum(_TOK), 0),
            func.coalesce(func.sum(TokenLedger.cost_usd), 0.0),
            func.count(),
        )
        .where(TokenLedger.org_id == org_id, TokenLedger.created_at >= since)
        .group_by(TokenLedger.purpose)
    ).all()
    return [{"purpose": p or "OTHER", "tokens": int(t), "cost_usd": float(c), "requests": int(n)} for p, t, c, n in rows]


def org_usage_by_candidate(db: Session, org_id: str, since: datetime, limit: int = 25) -> list[dict]:
    rows = db.execute(
        select(
            Candidate.name,
            Candidate.email,
            func.coalesce(func.sum(_TOK), 0),
            func.coalesce(func.sum(TokenLedger.cost_usd), 0.0),
            func.count(func.distinct(TokenLedger.session_id)),
            func.count(),
        )
        .join(AssessmentSession, AssessmentSession.id == TokenLedger.session_id)
        .join(Candidate, Candidate.id == AssessmentSession.candidate_id)
        .where(TokenLedger.org_id == org_id, TokenLedger.created_at >= since)
        .group_by(AssessmentSession.candidate_id)
        .order_by(func.sum(_TOK).desc())
        .limit(limit)
    ).all()
    return [
        {
            "candidate": cn or ce or "Candidate",
            "email": ce,
            "tokens": int(t),
            "cost_usd": float(c),
            "sessions": int(s),
            "requests": int(n),
        }
        for cn, ce, t, c, s, n in rows
    ]


def org_admin_ai_usage(db: Session, org_id: str, since: datetime) -> dict:
    """Org-admin challenge authoring / fix usage (no candidate session)."""
    row = db.execute(
        select(
            func.coalesce(func.sum(_TOK), 0),
            func.coalesce(func.sum(TokenLedger.cost_usd), 0.0),
            func.count(),
        ).where(
            TokenLedger.org_id == org_id,
            TokenLedger.created_at >= since,
            TokenLedger.purpose.in_(_ADMIN_AI_PURPOSES),
        )
    ).one()
    purpose_rows = db.execute(
        select(
            TokenLedger.purpose,
            func.coalesce(func.sum(_TOK), 0),
            func.count(),
        )
        .where(
            TokenLedger.org_id == org_id,
            TokenLedger.created_at >= since,
            TokenLedger.purpose.in_(_ADMIN_AI_PURPOSES),
        )
        .group_by(TokenLedger.purpose)
    ).all()
    return {
        "tokens": int(row[0]),
        "cost_usd": float(row[1]),
        "requests": int(row[2]),
        "by_purpose": [{"purpose": p, "tokens": int(t), "requests": int(n)} for p, t, n in purpose_rows],
    }


def list_assessment_challenges(db: Session, assessment_id: str) -> list[AssessmentChallenge]:
    return list(db.scalars(
        select(AssessmentChallenge).where(AssessmentChallenge.assessment_id == assessment_id).order_by(AssessmentChallenge.order_index)
    ))


def replace_assessment_challenges(db: Session, assessment_id: str, rows: list[AssessmentChallenge]) -> None:
    db.execute(delete(AssessmentChallenge).where(AssessmentChallenge.assessment_id == assessment_id))
    for row in rows:
        row.assessment_id = assessment_id
        db.add(row)
    db.commit()


def list_batches(db: Session, org_id: str) -> list[CandidateBatch]:
    return list(db.scalars(select(CandidateBatch).where(CandidateBatch.org_id == org_id).order_by(CandidateBatch.created_at.desc())))


def get_batch(db: Session, org_id: str, batch_id: str) -> CandidateBatch | None:
    return db.scalar(select(CandidateBatch).where(CandidateBatch.id == batch_id, CandidateBatch.org_id == org_id))


def list_batch_members(db: Session, batch_id: str) -> list[tuple[CandidateBatchMember, Candidate]]:
    stmt = (
        select(CandidateBatchMember, Candidate)
        .join(Candidate, Candidate.id == CandidateBatchMember.candidate_id)
        .where(CandidateBatchMember.batch_id == batch_id)
        .order_by(Candidate.name)
    )
    return list(db.execute(stmt).all())


def count_batch_members(db: Session, batch_id: str) -> int:
    return int(db.scalar(select(func.count()).select_from(CandidateBatchMember).where(CandidateBatchMember.batch_id == batch_id)) or 0)


def delete_batch(db: Session, org_id: str, batch: CandidateBatch) -> None:
    db.execute(delete(CandidateBatchMember).where(CandidateBatchMember.batch_id == batch.id))
    db.execute(delete(CandidateBatch).where(CandidateBatch.id == batch.id, CandidateBatch.org_id == org_id))
    db.commit()
