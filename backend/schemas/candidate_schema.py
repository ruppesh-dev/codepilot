from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class InviteChallengeInfo(BaseModel):
    order_index: int
    title: str
    difficulty: str
    language: str
    language_label: str
    duration_min: int


class InviteInfo(BaseModel):
    org_name: str
    assessment_name: str
    challenge_title: str
    language: str
    language_label: str = "Python"
    can_choose_language: bool = False
    duration_min: int
    token_budget: int
    window_start: datetime
    window_end: datetime
    status: str
    can_start: bool
    reason: str | None = None
    has_session: bool = False
    instructions: str = ""
    require_webcam: bool = True
    require_mic: bool = True
    challenges: list[InviteChallengeInfo] = Field(default_factory=list)


class CandidateLogin(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    access_code: str = Field(min_length=3, max_length=32)
    invite_token: str | None = None  # present when the candidate arrived through the emailed link


class StartResponse(BaseModel):
    access_token: str
    session_id: str


class TestResult(BaseModel):
    id: str | None = None
    name: str
    kind: str
    passed: bool
    expected: Any = None
    actual: Any = None
    error: str | None = None


class TokenMeter(BaseModel):
    used: int
    budget: int
    remaining: int
    ratio: float
    level: str
    saved: int
    cached: int
    series: list[dict[str, Any]]


class SessionState(BaseModel):
    session_id: str
    status: str
    phase: str
    org_name: str
    assessment_name: str
    challenge: dict[str, Any]
    public_tests: list[dict[str, Any]]
    debug_tests: list[dict[str, Any]]
    current_code: str
    deadline_at: datetime
    remaining_seconds: int
    meter: TokenMeter
    chat: list[dict[str, Any]]
    last_run: dict[str, Any] | None
    bug_notice: str | None
    hints: list[dict[str, Any]]
    ready_to_start: bool = True
    debug_available: bool = False
    coding_ai_enabled: bool = True
    webcam_ok: bool = False
    mic_ok: bool = False
    require_webcam: bool = True
    require_mic: bool = True
    instructions: str = ""
    challenges: list[dict[str, Any]] = Field(default_factory=list)
    current_challenge_index: int = 0
    challenge_count: int = 1
    advanced_to_next: bool = False
    proctor_warnings: int = 0
    proctor_max_warnings: int = 3


class PromptRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    current_code: str = ""


class PromptResponse(BaseModel):
    prompt_id: str
    seq: int
    response_text: str
    code: str | None
    usage: dict[str, Any]
    meter: TokenMeter
    hints: list[dict[str, Any]]
    provider: str
    warning: str | None = None


class ApplicationHelpRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ApplicationHelpResponse(BaseModel):
    answer: str
    provider: str


class CodeSave(BaseModel):
    code: str
    source: str = Field(default="MANUAL", pattern="^(MANUAL|AI)$")
    prompt_id: str | None = None


class LanguageSelect(BaseModel):
    language: str = Field(pattern="^(python|javascript|java)$")
    reset_starter: bool = True


class ProctorReady(BaseModel):
    webcam_ok: bool = False
    mic_ok: bool = False


class RunRequest(BaseModel):
    code: str


class CustomRunRequest(BaseModel):
    code: str
    args: list[Any] = Field(max_length=64)


class CustomRunResponse(BaseModel):
    actual: Any = None
    error: str | None = None


class RunResponse(BaseModel):
    run_id: str
    phase: str
    public: list[TestResult]
    debug: list[TestResult]
    public_pass: int
    public_total: int
    debug_pass: int
    debug_total: int
    runtime_error: str | None
    bug_injected: bool = False
    bug_notice: str | None = None
    new_code: str | None = None
    debug_available: bool = False  # all public tests pass: the candidate may now start the debug round


class SubmitRequest(BaseModel):
    code: str
    challenge_index: int | None = Field(default=None, ge=0)


class SubmitResponse(BaseModel):
    status: str
    visibility: str
    result: dict[str, Any] | None


class IntegrityEventInput(BaseModel):
    event_type: str = Field(
        pattern="^(PASTE|CUT|COPY|CONTEXT_MENU|DRAG|PRINT|SHORTCUT|TAB_BLUR|TAB_FOCUS|IDLE|DEVTOOLS|WEBCAM_OFF|MIC_OFF)$"
    )
    meta: dict[str, Any] = Field(default_factory=dict)


class IntegrityLogResponse(BaseModel):
    logged: bool = True
    ignored: bool = False
    proctor_warnings: int = 0
    proctor_max_warnings: int = 3
    force_logout: bool = False
    warning: str | None = None
