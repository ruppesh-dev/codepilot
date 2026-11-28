"""SQLAlchemy ORM models (table definitions) for the whole application.

Every tenant-owned table carries `org_id`; db_operations functions always
filter by it for ORG_ADMIN / CANDIDATE callers.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from config.database import Base


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# Role constants ---------------------------------------------------------------
ROLE_SUPER_ADMIN = "SUPER_ADMIN"
ROLE_ORG_ADMIN = "ORG_ADMIN"
ROLE_CANDIDATE = "CANDIDATE"

# Challenge / session constants ------------------------------------------------
OWNER_PLATFORM = "PLATFORM"
OWNER_ORG = "ORG"
CHALLENGE_DRAFT = "DRAFT"
CHALLENGE_PUBLISHED = "PUBLISHED"
TEST_PUBLIC = "PUBLIC"
TEST_HIDDEN = "HIDDEN"
TEST_DEBUG = "DEBUG"
PHASE_BUILD = "BUILD"
PHASE_DEBUG = "DEBUG"
PHASE_SUBMITTED = "SUBMITTED"
SESSION_IN_PROGRESS = "IN_PROGRESS"
SESSION_SUBMITTED = "SUBMITTED"
SESSION_SCORED = "SCORED"
INVITE_INVITED = "INVITED"
INVITE_OPENED = "OPENED"
INVITE_IN_PROGRESS = "IN_PROGRESS"
INVITE_SUBMITTED = "SUBMITTED"
AI_MODE_MANAGED = "MANAGED"
AI_MODE_BYOM = "BYOM"
CODE_SOURCE_STARTER = "STARTER"
CODE_SOURCE_AI = "AI"
CODE_SOURCE_MANUAL = "MANUAL"
CODE_SOURCE_BUG = "BUG_INJECTED"


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")
    ai_mode: Mapped[str] = mapped_column(String(20), default=AI_MODE_MANAGED)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    entitlement: Mapped["OrgEntitlement | None"] = relationship(back_populates="organization", uselist=False)


class OrgEntitlement(Base):
    __tablename__ = "org_entitlements"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), unique=True)
    max_tokens_per_session: Mapped[int] = mapped_column(Integer, default=30000)
    max_duration_min: Mapped[int] = mapped_column(Integer, default=120)
    monthly_token_quota: Mapped[int] = mapped_column(Integer, default=5_000_000)
    max_candidates: Mapped[int] = mapped_column(Integer, default=500)
    allow_org_challenges: Mapped[bool] = mapped_column(Boolean, default=True)
    allowed_languages: Mapped[list] = mapped_column(JSON, default=lambda: ["python", "javascript", "java"])

    organization: Mapped[Organization] = relationship(back_populates="entitlement")


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))
    org_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE | INVITED | SUSPENDED
    # Set when inviting an org admin by email; cleared after they choose a password.
    invite_token: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    invite_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    invite_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AiConnection(Base):
    __tablename__ = "ai_connections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_type: Mapped[str] = mapped_column(String(20), default=OWNER_PLATFORM)
    org_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    provider_type: Mapped[str] = mapped_column(String(40))
    endpoint: Mapped[str] = mapped_column(String(300), default="")
    deployment: Mapped[str] = mapped_column(String(120), default="")
    api_version: Mapped[str] = mapped_column(String(40), default="")
    api_mode: Mapped[str] = mapped_column(String(20), default="responses")
    api_key_enc: Mapped[str] = mapped_column(Text, default="")
    # BYOM: the customer's Azure subscription id (non-secret, for their records).
    subscription_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    price_in_per_1m: Mapped[float] = mapped_column(Float, default=0.0)
    price_out_per_1m: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(20), default="UNTESTED")
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_test_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Challenge(Base):
    __tablename__ = "challenges"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_type: Mapped[str] = mapped_column(String(20), default=OWNER_PLATFORM)
    owner_org_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id"), nullable=True)
    source_challenge_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default=CHALLENGE_DRAFT)
    title: Mapped[str] = mapped_column(String(200))
    statement: Mapped[str] = mapped_column(Text)
    difficulty: Mapped[str] = mapped_column(String(20), default="MEDIUM")
    # python | javascript | java | any  (any → candidate picks in the workspace)
    language: Mapped[str] = mapped_column(String(30), default="python")
    entrypoint: Mapped[str] = mapped_column(String(80))
    starter_code: Mapped[str] = mapped_column(Text, default="")
    reference_solution: Mapped[str] = mapped_column(Text, default="")
    # When language=any: per-lang entrypoint/starter/reference/bug for python|javascript|java.
    # Problem statement + shared test args/expected stay on the challenge / test_cases rows.
    language_variants: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    default_duration_min: Mapped[int] = mapped_column(Integer, default=90)
    default_token_budget: Mapped[int] = mapped_column(Integer, default=20000)
    rubric_weights: Mapped[dict] = mapped_column(JSON, default=dict)
    validation_report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    test_cases: Mapped[list["TestCase"]] = relationship(back_populates="challenge", cascade="all, delete-orphan")
    bug: Mapped["Bug | None"] = relationship(back_populates="challenge", uselist=False, cascade="all, delete-orphan")


class TestCase(Base):
    __tablename__ = "test_cases"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # PUBLIC | HIDDEN | DEBUG
    name: Mapped[str] = mapped_column(String(120))
    args: Mapped[list] = mapped_column(JSON, default=list)
    expected: Mapped[object] = mapped_column(JSON, nullable=True)
    weight: Mapped[int] = mapped_column(Integer, default=1)
    order_index: Mapped[int] = mapped_column(Integer, default=0)

    challenge: Mapped[Challenge] = relationship(back_populates="test_cases")


class Bug(Base):
    __tablename__ = "bugs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id"), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    buggy_code: Mapped[str] = mapped_column(Text)
    hint: Mapped[str] = mapped_column(Text, default="")

    challenge: Mapped[Challenge] = relationship(back_populates="bug")


class ChallengeAssignment(Base):
    __tablename__ = "challenge_assignments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id"), index=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    assigned_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Assessment(Base):
    __tablename__ = "assessments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    # First challenge kept for backward compatibility; full list lives in assessment_challenges.
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id"))
    challenge_version: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(200))
    window_start: Mapped[datetime] = mapped_column(DateTime)
    window_end: Mapped[datetime] = mapped_column(DateTime)
    duration_min: Mapped[int] = mapped_column(Integer)  # sum of per-challenge durations
    token_budget: Mapped[int] = mapped_column(Integer)
    results_visibility: Mapped[str] = mapped_column(String(20), default="SCORE_ONLY")  # NONE | SCORE_ONLY | FULL
    instructions: Mapped[str] = mapped_column(Text, default="")
    require_webcam: Mapped[bool] = mapped_column(Boolean, default=True)
    require_mic: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(20), default="SCHEDULED")
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    challenges: Mapped[list["AssessmentChallenge"]] = relationship(
        back_populates="assessment", order_by="AssessmentChallenge.order_index", cascade="all, delete-orphan",
    )


class AssessmentChallenge(Base):
    """Ordered challenges inside an assessment, each with its own duration."""
    __tablename__ = "assessment_challenges"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id"), index=True)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id"), index=True)
    challenge_version: Mapped[int] = mapped_column(Integer, default=1)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    duration_min: Mapped[int] = mapped_column(Integer, default=90)
    token_budget: Mapped[int | None] = mapped_column(Integer, nullable=True)

    assessment: Mapped[Assessment] = relationship(back_populates="challenges")


class Candidate(Base):
    __tablename__ = "candidates"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    email: Mapped[str] = mapped_column(String(200), index=True)
    name: Mapped[str] = mapped_column(String(120))
    mobile: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CandidateBatch(Base):
    """Named cohort of onboarded candidates (usually from Excel upload)."""
    __tablename__ = "candidate_batches"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    members: Mapped[list["CandidateBatchMember"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan",
    )


class CandidateBatchMember(Base):
    __tablename__ = "candidate_batch_members"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(ForeignKey("candidate_batches.id"), index=True)
    candidate_id: Mapped[str] = mapped_column(ForeignKey("candidates.id"), index=True)

    batch: Mapped[CandidateBatch] = relationship(back_populates="members")


class Invitation(Base):
    __tablename__ = "invitations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id"), index=True)
    candidate_id: Mapped[str] = mapped_column(ForeignKey("candidates.id"))
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # Candidate credential: signs in with (candidate email + access_code). Nullable only for rows created before this column existed.
    access_code: Mapped[str | None] = mapped_column(String(32), unique=True, index=True, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default=INVITE_INVITED)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AssessmentSession(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id"), index=True)
    candidate_id: Mapped[str] = mapped_column(ForeignKey("candidates.id"))
    invitation_id: Mapped[str] = mapped_column(ForeignKey("invitations.id"))
    status: Mapped[str] = mapped_column(String(20), default=SESSION_IN_PROGRESS)
    phase: Mapped[str] = mapped_column(String(20), default=PHASE_BUILD)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    deadline_at: Mapped[datetime] = mapped_column(DateTime)
    bug_injected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    token_budget: Mapped[int] = mapped_column(Integer)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    tokens_saved: Mapped[int] = mapped_column(Integer, default=0)
    current_code: Mapped[str] = mapped_column(Text, default="")
    pre_bug_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Active editor language for this session (set from challenge.language or candidate choice when "any")
    selected_language: Mapped[str] = mapped_column(String(30), default="python")
    # Multi-challenge progress
    current_challenge_index: Mapped[int] = mapped_column(Integer, default=0)
    challenge_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    challenge_progress: Mapped[list] = mapped_column(JSON, default=list)
    # Pre-start proctoring gates
    webcam_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    mic_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    proctor_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ready_to_start: Mapped[bool] = mapped_column(Boolean, default=False)


class Prompt(Base):
    __tablename__ = "prompts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(String(32), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    phase: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    response_text: Mapped[str] = mapped_column(Text, default="")
    extracted_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, default=0)
    naive_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    similarity_to_prev: Mapped[float] = mapped_column(Float, default=0.0)
    hints: Mapped[list] = mapped_column(JSON, default=list)
    quality: Mapped[dict] = mapped_column(JSON, default=dict)
    provider: Mapped[str] = mapped_column(String(20), default="mock")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CodeVersion(Base):
    __tablename__ = "code_versions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(String(32), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(20))
    code: Mapped[str] = mapped_column(Text)
    prompt_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestRun(Base):
    __tablename__ = "test_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(String(32), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    code_version_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    phase: Mapped[str] = mapped_column(String(20))
    scope: Mapped[str] = mapped_column(String(20))  # PUBLIC | PUBLIC_DEBUG | FINAL
    results: Mapped[dict] = mapped_column(JSON, default=dict)
    public_pass: Mapped[int] = mapped_column(Integer, default=0)
    public_total: Mapped[int] = mapped_column(Integer, default=0)
    hidden_pass: Mapped[int] = mapped_column(Integer, default=0)
    hidden_total: Mapped[int] = mapped_column(Integer, default=0)
    debug_pass: Mapped[int] = mapped_column(Integer, default=0)
    debug_total: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IntegrityEvent(Base):
    __tablename__ = "integrity_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(String(32), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(30))
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Score(Base):
    __tablename__ = "scores"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(String(32), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), unique=True)
    prompt_quality: Mapped[float] = mapped_column(Float, default=0)
    prompt_improvement: Mapped[float] = mapped_column(Float, default=0)
    test_cases: Mapped[float] = mapped_column(Float, default=0)
    debug_test_cases: Mapped[float] = mapped_column(Float, default=0)
    total: Mapped[float] = mapped_column(Float, default=0)
    explanation: Mapped[dict] = mapped_column(JSON, default=dict)
    overrides: Mapped[dict] = mapped_column(JSON, default=dict)
    reviewed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    review_decision: Mapped[str | None] = mapped_column(String(20), nullable=True)  # ADVANCE | HOLD | REJECT
    review_notes: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TokenLedger(Base):
    __tablename__ = "token_ledger"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(String(32), index=True)
    session_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    connection_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    mode: Mapped[str] = mapped_column(String(20), default=AI_MODE_MANAGED)
    purpose: Mapped[str] = mapped_column(String(40))  # CANDIDATE_CHAT | JUDGE | SUMMARY | CONNECTION_TEST | VALIDATION
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    actor_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actor_role: Mapped[str] = mapped_column(String(20))
    org_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    target_type: Mapped[str] = mapped_column(String(40), default="")
    target_id: Mapped[str] = mapped_column(String(32), default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SuperAdminChallengeSeed(Base):
    """Raw import of the HuggingFace dataset `newfacade/LeetCodeDataset`,
    used by the Super Admin as a source pool for authoring platform challenges.

    One row per dataset record. Column names and value shapes mirror the
    dataset features exactly: list/struct features (`tags`, `input_output`)
    are stored as JSON, `estimated_date` as a datetime, everything else as
    text/integer. `split` records which dataset split (train | test) the row
    came from.

    Platform-owned reference data: deliberately has no `org_id`, like
    `challenges` with owner_type PLATFORM.
    """

    __tablename__ = "super_admin_challenges_seed"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    split: Mapped[str] = mapped_column(String(10), index=True)

    task_id: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    question_id: Mapped[int] = mapped_column(Integer, index=True)
    difficulty: Mapped[str] = mapped_column(String(20), index=True)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    problem_description: Mapped[str] = mapped_column(Text, default="")
    starter_code: Mapped[str] = mapped_column(Text, default="")
    estimated_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    prompt: Mapped[str] = mapped_column(Text, default="")
    completion: Mapped[str] = mapped_column(Text, default="")
    entry_point: Mapped[str] = mapped_column(String(200), default="")
    test: Mapped[str] = mapped_column(Text, default="")
    input_output: Mapped[list] = mapped_column(JSON, default=list)
    query: Mapped[str] = mapped_column(Text, default="")
    response: Mapped[str] = mapped_column(Text, default="")

    imported_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# Who authored a custom challenge (stored in `created_by`).
CREATED_BY_SUPER_ADMIN = ROLE_SUPER_ADMIN
CREATED_BY_ORG_ADMIN = ROLE_ORG_ADMIN


class CustomCreatedChallenge(Base):
    """Challenges authored in the UI by a Super Admin or an Org Admin.

    Holds everything from the create form's Task and Tests sections and
    nothing else (no reference solution, no bug). The form is deliberately
    free-form so any kind of challenge fits:

    * `entrypoint` is free text: a function (`solve`), a class method
      (`Solution().twoSum`), a class, a command, anything.
    * every test is stored as raw text, `{kind, name, input, output}`, so
      any input/output notation is accepted without conversion.

    `created_by` is SUPER_ADMIN or ORG_ADMIN. `org_id` is set for Org Admin
    authors (tenant scoping) and null for Super Admin authors (platform-wide).
    """

    __tablename__ = "custom_created_challenges"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    created_by: Mapped[str] = mapped_column(String(20), index=True)
    created_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    org_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id"), nullable=True, index=True)

    # Task section
    title: Mapped[str] = mapped_column(String(200))
    entrypoint: Mapped[str] = mapped_column(String(200))
    difficulty: Mapped[str] = mapped_column(String(20), default="MEDIUM")
    language: Mapped[str] = mapped_column(String(30), default="python")
    default_duration_min: Mapped[int] = mapped_column(Integer, default=90)
    default_token_budget: Mapped[int] = mapped_column(Integer, default=20000)
    statement: Mapped[str] = mapped_column(Text, default="")
    starter_code: Mapped[str] = mapped_column(Text, default="")

    # Tests section: [{kind: PUBLIC|HIDDEN, name, input, output}] as raw text
    test_cases: Mapped[list] = mapped_column(JSON, default=list)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
