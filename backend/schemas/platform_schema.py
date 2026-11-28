from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field


# ---- Organisations -----------------------------------------------------------
class EntitlementInput(BaseModel):
    """What the Super Admin may configure for an organisation.

    Max duration, max candidates and private-challenge permission are no longer
    set here; they keep the `OrgEntitlement` model defaults.
    """

    max_tokens_per_session: int = Field(default=30000, gt=0)
    # 0 allowed for BYOM (no Hexaware quota). Managed orgs must use a positive value.
    monthly_token_quota: int = Field(default=5_000_000, ge=0)
    allowed_languages: list[str] = Field(default_factory=lambda: ["python", "javascript", "java"])


class ByomConnectionInput(BaseModel):
    """Azure AI Foundry credentials for a bring-your-own-model organisation.

    The API key is encrypted before it is stored and is never returned.
    """

    endpoint: str = Field(min_length=1, max_length=300)
    deployment: str = Field(min_length=1, max_length=120)
    api_key: str = Field(min_length=1, max_length=400)
    api_version: str = Field(default="", max_length=40)
    api_mode: str = Field(default="responses", pattern="^(responses|chat)$")
    subscription_id: str | None = Field(default=None, max_length=120)
    price_in_per_1m: float = Field(default=0.0, ge=0)
    price_out_per_1m: float = Field(default=0.0, ge=0)


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    ai_mode: str = Field(default="MANAGED", pattern="^(MANAGED|BYOM)$")
    entitlement: EntitlementInput = Field(default_factory=EntitlementInput)
    # Deprecated for Super Admin create: BYOM keys are configured by the org admin, not here.
    byom: ByomConnectionInput | None = None


class OrganizationUpdate(BaseModel):
    status: str | None = Field(default=None, pattern="^(ACTIVE|SUSPENDED)$")
    ai_mode: str | None = Field(default=None, pattern="^(MANAGED|BYOM)$")


class EntitlementResponse(BaseModel):
    max_tokens_per_session: int
    monthly_token_quota: int
    allowed_languages: list[str]
    # Kept for display; no longer configurable by the Super Admin.
    max_duration_min: int
    max_candidates: int
    allow_org_challenges: bool
    effective_max_tokens_per_session: int
    effective_max_duration_min: int


class OrgAiConnectionSummary(BaseModel):
    """Non-secret view of an org's BYOM connection (never includes the key)."""

    provider: str
    endpoint_masked: str
    deployment: str
    api_mode: str
    api_version: str = ""
    subscription_id: str | None = None
    status: str
    configured: bool
    api_key_hint: str = ""


class OrganizationResponse(BaseModel):
    id: str
    name: str
    slug: str
    status: str
    ai_mode: str
    created_at: datetime
    entitlement: EntitlementResponse | None = None
    ai_connection: OrgAiConnectionSummary | None = None
    admin_count: int = 0
    assessment_count: int = 0
    candidate_count: int = 0
    tokens_used_month: int = 0
    assigned_challenge_ids: list[str] = Field(default_factory=list)


class OrgAdminCreate(BaseModel):
    """Invite an organisation admin by name + email (they set their own password)."""

    email: EmailStr
    name: str = Field(min_length=1, max_length=120)


class OrgAdminResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    status: str
    email_sent: bool | None = None
    email_error: str | None = None
    # Present right after invite / re-invite so Super Admin can copy if email is delayed.
    invite_url: str | None = None
    invite_code: str | None = None


# ---- Challenges --------------------------------------------------------------
class TestCaseInput(BaseModel):
    id: str | None = None
    kind: str = Field(pattern="^(PUBLIC|HIDDEN|DEBUG)$")
    name: str = Field(min_length=1, max_length=120)
    args: list[Any] = Field(default_factory=list)
    expected: Any = None
    weight: int = Field(default=1, ge=1)


class BugInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    buggy_code: str = Field(min_length=1)
    hint: str = ""


class ChallengeInput(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    statement: str = Field(min_length=10)
    difficulty: str = Field(default="MEDIUM", pattern="^(EASY|MEDIUM|HARD)$")
    # python | javascript | java | any (any → candidate chooses in the workspace)
    language: str = Field(default="python", pattern="^(python|javascript|java|any)$")
    entrypoint: str = Field(min_length=1, max_length=80)
    starter_code: str = ""
    reference_solution: str = ""
    # When language=any: {python|javascript|java → {entrypoint,starter_code,reference_solution,bug}}.
    # Shared across languages: statement + test args/expected.
    language_variants: dict[str, Any] | None = None
    default_duration_min: int = Field(default=90, gt=0)
    default_token_budget: int = Field(default=20000, gt=0)
    rubric_weights: dict[str, int] | None = None
    test_cases: list[TestCaseInput] = Field(default_factory=list)
    bug: BugInput | None = None


class TestCaseResponse(BaseModel):
    id: str
    kind: str
    name: str
    args: list[Any]
    expected: Any
    weight: int


class BugResponse(BaseModel):
    title: str
    description: str
    buggy_code: str
    hint: str


class ChallengeSummary(BaseModel):
    id: str
    owner_type: str
    owner_org_id: str | None
    source_challenge_id: str | None
    version: int
    status: str
    title: str
    difficulty: str
    language: str
    entrypoint: str
    default_duration_min: int
    default_token_budget: int
    public_tests: int
    hidden_tests: int
    debug_tests: int
    has_bug: bool
    validated: bool
    assigned_org_ids: list[str] = Field(default_factory=list)
    updated_at: datetime


class ChallengeDetail(ChallengeSummary):
    statement: str
    starter_code: str
    reference_solution: str | None
    language_variants: dict[str, Any] | None = None
    rubric_weights: dict[str, int]
    validation_report: dict | None
    test_cases: list[TestCaseResponse]
    bug: BugResponse | None


class AssignRequest(BaseModel):
    org_id: str


class ChallengeAssistRequest(BaseModel):
    brief: str = Field(min_length=10, max_length=4000)
    # Omit → detect from brief / let the model size the problem.
    difficulty: str | None = Field(default=None, pattern="^(EASY|MEDIUM|HARD)$")
    # Omit or null → detect from brief; if brief names no language, defaults to `any`.
    language: str | None = Field(default=None, pattern="^(python|javascript|java|any)$")
    title_hint: str | None = Field(default=None, max_length=200)
    entrypoint_hint: str | None = Field(default=None, max_length=80)


class ChallengeAssistResponse(BaseModel):
    draft: ChallengeInput
    provider: str
    usage: dict[str, Any]
    note: str = "Review the draft, then Validate before publishing."


class ChallengeFixResponse(BaseModel):
    challenge: ChallengeDetail
    fix_summary: str
    provider: str
    usage: dict[str, Any]
    validation_ok: bool
    note: str = "AI applied fixes and re-ran validation. Review before publishing."


class ChallengeFixChatTurn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class ChallengeFixChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[ChallengeFixChatTurn] = Field(default_factory=list)
    # When true (default), apply AI patch if provided and re-validate.
    apply: bool = True


class ChallengeFixChatResponse(BaseModel):
    reply: str
    applied: bool = False
    validation_ok: bool = False
    fix_summary: str = ""
    provider: str = "mock"
    usage: dict[str, Any] = Field(default_factory=dict)
    challenge: ChallengeDetail | None = None
    note: str = ""


# ---- AI & analytics ----------------------------------------------------------
class SandboxStatus(BaseModel):
    mode: str  # docker | process | unavailable
    reason: str
    image: str | None = None
    configured: str
    per_test_timeout_sec: int
    total_timeout_sec: int
    memory_limit_mb: int
    protections: list[str]
    strongest: bool


class AiConnectionResponse(BaseModel):
    provider: str
    configured: bool
    endpoint_masked: str
    deployment: str
    api_mode: str
    status: str
    last_tested_at: datetime | None = None
    last_test_result: dict | None = None


class PlatformAnalytics(BaseModel):
    organizations: int
    active_assessments: int
    sessions_total: int
    sessions_live: int
    tokens_month: int
    cost_month_usd: float
    by_org: list[dict]
    policy: dict


# ---- Managed-AI analytics ----------------------------------------------------
# Only organisations on Hexaware-managed AI are tracked here. BYOM orgs run on
# their own model/key, so Hexaware neither bills nor meters their usage.
class ManagedUsageSummary(BaseModel):
    managed_orgs: int
    byom_orgs: int
    tokens_month: int
    cost_month_usd: float
    candidates_served: int
    avg_tokens_per_candidate: int
    requests: int
    cached_tokens: int
    tokens_saved: int
    quota_total: int
    quota_used_pct: float


class ManagedOrgUsage(BaseModel):
    org_id: str
    name: str
    status: str
    tokens: int
    candidate_tokens: int = 0
    admin_tokens: int = 0
    cost_usd: float
    requests: int
    quota: int
    quota_used_pct: float
    candidates_served: int
    avg_tokens_per_candidate: int
    avg_score: float | None = None


class ManagedPurposeUsage(BaseModel):
    purpose: str
    tokens: int
    cost_usd: float
    requests: int
    share_pct: float


class ManagedCandidateUsage(BaseModel):
    org_name: str
    candidate_label: str  # masked, privacy by design
    tokens: int
    cost_usd: float
    sessions: int
    requests: int
    avg_tokens_per_session: int


class ManagedDailyPoint(BaseModel):
    day: str  # YYYY-MM-DD
    tokens: int
    cost_usd: float


class PlatformHexawareUsage(BaseModel):
    """Super Admin usage of Hexaware AI (challenge create/fix, connection tests)."""
    tokens: int
    cost_usd: float
    requests: int
    by_purpose: list[ManagedPurposeUsage] = Field(default_factory=list)


class ManagedAiAnalytics(BaseModel):
    generated_at: datetime
    window: str
    summary: ManagedUsageSummary
    by_org: list[ManagedOrgUsage]
    by_purpose: list[ManagedPurposeUsage]
    top_candidates: list[ManagedCandidateUsage]
    daily: list[ManagedDailyPoint]
    platform_usage: PlatformHexawareUsage | None = None
