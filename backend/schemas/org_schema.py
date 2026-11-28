from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field

# Shared challenge authoring contracts (same shape as platform).
from schemas.platform_schema import BugInput, BugResponse, ChallengeInput, TestCaseInput, TestCaseResponse

__all__ = [
    "BugInput",
    "BugResponse",
    "ChallengeInput",
    "TestCaseInput",
    "TestCaseResponse",
    "OrgChallengeItem",
    "OrgChallengeDetail",
    "ChallengeAssistRequest",
    "ChallengeAssistResponse",
    "ChallengeFixResponse",
    "ChallengeFixChatRequest",
    "ChallengeFixChatTurn",
    "ChallengeFixChatResponse",
    "AssessmentChallengeInput",
    "AssessmentChallengeResponse",
    "AssessmentCreate",
    "AssessmentUpdate",
    "AssessmentResponse",
    "InviteCandidateInput",
    "InvitationsCreate",
    "InvitationResponse",
    "CandidateBatchCreate",
    "CandidateBatchMemberResponse",
    "CandidateBatchResponse",
    "LimitsResponse",
    "ResultRow",
    "ScoreOverride",
    "SessionReplay",
    "OrgAnalytics",
]


class OrgChallengeItem(BaseModel):
    id: str
    title: str
    owner_type: str
    source_challenge_id: str | None
    version: int
    status: str
    difficulty: str
    language: str
    entrypoint: str = ""
    default_duration_min: int
    default_token_budget: int
    public_tests: int
    hidden_tests: int
    debug_tests: int
    has_bug: bool = False
    validated: bool = False
    editable: bool


class OrgChallengeDetail(OrgChallengeItem):
    statement: str
    starter_code: str
    reference_solution: str | None = None
    language_variants: dict[str, Any] | None = None
    rubric_weights: dict[str, int] = Field(default_factory=dict)
    validation_report: dict | None = None
    test_cases: list[TestCaseResponse] = Field(default_factory=list)
    bug: BugResponse | None = None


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
    challenge: OrgChallengeDetail
    fix_summary: str
    provider: str
    usage: dict[str, Any]
    validation_ok: bool
    note: str = "AI applied fixes and re-ran validation. Review before publishing."


# Re-export chat contracts from platform (same shape; challenge detail type differs in response).
from schemas.platform_schema import ChallengeFixChatRequest, ChallengeFixChatTurn  # noqa: E402


class ChallengeFixChatResponse(BaseModel):
    reply: str
    applied: bool = False
    validation_ok: bool = False
    fix_summary: str = ""
    provider: str = "mock"
    usage: dict[str, Any] = Field(default_factory=dict)
    challenge: OrgChallengeDetail | None = None
    note: str = ""


class AssessmentChallengeInput(BaseModel):
    challenge_id: str
    duration_min: int | None = Field(default=None, gt=0)


class AssessmentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    window_start: datetime
    window_end: datetime
    token_budget: int = Field(gt=0)
    results_visibility: str = Field(default="SCORE_ONLY", pattern="^(NONE|SCORE_ONLY|FULL)$")
    instructions: str = Field(default="", max_length=8000)
    require_webcam: bool = True
    require_mic: bool = True
    # Preferred: one or more challenges (order = sequence for the candidate).
    challenges: list[AssessmentChallengeInput] = Field(default_factory=list)
    # Legacy single-challenge fields (still accepted).
    challenge_id: str | None = None
    duration_min: int | None = Field(default=None, gt=0)


class AssessmentUpdate(AssessmentCreate):
    """Same fields as create — full replace of schedule settings and challenge list."""


class AssessmentChallengeResponse(BaseModel):
    challenge_id: str
    challenge_title: str
    challenge_version: int
    order_index: int
    duration_min: int
    difficulty: str = "MEDIUM"
    language: str = "python"


class AssessmentResponse(BaseModel):
    id: str
    name: str
    challenge_id: str
    challenge_title: str
    challenge_version: int
    challenges: list[AssessmentChallengeResponse] = Field(default_factory=list)
    window_start: datetime
    window_end: datetime
    duration_min: int
    token_budget: int
    results_visibility: str
    instructions: str = ""
    require_webcam: bool = True
    require_mic: bool = True
    status: str
    invited: int = 0
    in_progress: int = 0
    submitted: int = 0
    created_at: datetime


class InviteCandidateInput(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    mobile: str | None = Field(default=None, max_length=40)


class InvitationsCreate(BaseModel):
    candidates: list[InviteCandidateInput] = Field(default_factory=list)
    batch_id: str | None = None
    send_email: bool = True


class InvitationResponse(BaseModel):
    id: str
    candidate_name: str
    candidate_email: str
    candidate_mobile: str | None = None
    token: str
    access_code: str | None = None
    link_path: str
    invite_url: str = ""  # absolute URL from PUBLIC_BASE_URL (reachable by candidates)
    status: str
    expires_at: datetime
    session_id: str | None = None
    score_total: float | None = None
    email_sent: bool | None = None
    email_error: str | None = None


class CandidateBatchMemberResponse(BaseModel):
    candidate_id: str
    name: str
    email: str
    mobile: str | None = None


class CandidateBatchResponse(BaseModel):
    id: str
    name: str
    member_count: int
    created_at: datetime
    members: list[CandidateBatchMemberResponse] = Field(default_factory=list)


class CandidateBatchCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    candidates: list[InviteCandidateInput] = Field(default_factory=list)


class LimitsResponse(BaseModel):
    max_tokens_per_session: int
    max_duration_min: int
    max_candidates: int
    monthly_token_quota: int
    tokens_used_month: int
    ai_mode: str
    allow_org_challenges: bool = True
    byom_configured: bool = False


class OrgAiConnectionResponse(BaseModel):
    """Org-admin view of BYOM connection. Endpoint is returned for editing; API key never is."""

    ai_mode: str
    configured: bool
    provider: str = ""
    endpoint: str = ""
    endpoint_masked: str = ""
    deployment: str = ""
    api_mode: str = ""
    api_version: str = ""
    subscription_id: str | None = None
    status: str = "UNCONFIGURED"
    api_key_hint: str = ""
    price_in_per_1m: float = 0.0
    price_out_per_1m: float = 0.0
    last_tested_at: datetime | None = None
    last_test_result: dict | None = None
    max_tokens_per_session: int = 30000


class OrgByomConnectionInput(BaseModel):
    endpoint: str = Field(min_length=1, max_length=300)
    deployment: str = Field(min_length=1, max_length=120)
    # Empty allowed on update to keep the existing encrypted key.
    api_key: str = Field(default="", max_length=400)
    api_version: str = Field(default="", max_length=40)
    api_mode: str = Field(default="responses", pattern="^(responses|chat)$")
    subscription_id: str | None = Field(default=None, max_length=120)
    price_in_per_1m: float = Field(default=0.0, ge=0)
    price_out_per_1m: float = Field(default=0.0, ge=0)


class OrgCandidateLimitUpdate(BaseModel):
    """BYOM orgs may set a default max token budget per candidate session (not a Hexaware quota)."""

    max_tokens_per_session: int = Field(gt=0, le=500_000)


class ResultRow(BaseModel):
    session_id: str
    candidate_name: str
    candidate_email: str
    status: str
    phase: str
    total: float | None
    prompt_quality: float | None
    prompt_improvement: float | None
    test_cases: float | None
    debug_test_cases: float | None
    tokens_used: int
    token_budget: int
    tokens_saved: int
    prompts: int
    integrity_flags: int
    started_at: datetime
    submitted_at: datetime | None
    reviewed_by: str | None = None
    review_decision: str | None = None


class ScoreOverride(BaseModel):
    component: str = Field(pattern="^(prompt_quality|prompt_improvement|test_cases|debug_test_cases)$")
    new_score: float = Field(ge=0)
    comment: str = Field(min_length=3)


class ReviewDecision(BaseModel):
    decision: str = Field(pattern="^(ADVANCE|HOLD|REJECT)$")
    notes: str = Field(default="", max_length=4000)


class SessionReplay(BaseModel):
    session: dict[str, Any]
    candidate: dict[str, Any]
    challenge: dict[str, Any]
    score: dict[str, Any] | None
    timeline: list[dict[str, Any]]
    token_series: list[dict[str, Any]]
    integrity: list[dict[str, Any]]


class OrgAnalytics(BaseModel):
    assessments: int
    candidates_invited: int
    sessions_submitted: int
    avg_score: float | None
    tokens_month: int
    monthly_token_quota: int
    tokens_saved_total: int
    efficiency: list[dict]
    ai_mode: str = "MANAGED"
    quota_used_pct: float = 0.0
    candidate_tokens: int = 0
    admin_tokens: int = 0
    cost_month_usd: float = 0.0
    by_purpose: list[dict] = Field(default_factory=list)
    by_candidate: list[dict] = Field(default_factory=list)
    admin_by_purpose: list[dict] = Field(default_factory=list)
