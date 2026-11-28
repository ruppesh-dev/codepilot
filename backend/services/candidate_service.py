"""Candidate feature: invitation → timed session → AI-assisted build → tests →
bug injection → debug → submit → explainable score."""
from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from config.config import settings
from db_operations import candidate_db_operations as db_ops
from db_operations.models import (
    CODE_SOURCE_AI,
    CODE_SOURCE_BUG,
    CODE_SOURCE_MANUAL,
    CODE_SOURCE_STARTER,
    INVITE_IN_PROGRESS,
    INVITE_OPENED,
    INVITE_SUBMITTED,
    PHASE_BUILD,
    PHASE_DEBUG,
    PHASE_SUBMITTED,
    ROLE_CANDIDATE,
    SESSION_IN_PROGRESS,
    SESSION_SCORED,
    AiConnection,
    AssessmentSession,
    CodeVersion,
    IntegrityEvent,
    OrgEntitlement,
    Prompt,
    Score,
    TestRun,
    TokenLedger,
)
from modules import ai_module, application_help_module, auth_module, bug_module, candidate_prompt_module, crypto_module, execution_module, language_module, scoring_module
from schemas.auth_schema import CurrentUser
from schemas.candidate_schema import (
    CandidateLogin,
    ApplicationHelpRequest,
    ApplicationHelpResponse,
    CodeSave,
    CustomRunRequest,
    CustomRunResponse,
    IntegrityEventInput,
    InviteChallengeInfo,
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
    TestResult,
    TokenMeter,
)
from services.errors import ServiceError

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---- Invitation & start ------------------------------------------------------------
def _assessment_challenge_rows(db: Session, a) -> list:
    rows = db_ops.list_assessment_challenges(db, a.id)
    if rows:
        return rows
    # Legacy single-challenge assessments.
    class _Row:
        def __init__(self):
            self.challenge_id = a.challenge_id
            self.challenge_version = a.challenge_version
            self.order_index = 0
            self.duration_min = a.duration_min
    return [_Row()]


def _invite_context(db: Session, token: str):
    inv = db_ops.get_invitation_by_token(db, token)
    if inv is None:
        raise ServiceError("This invitation link is not valid.", 404)
    a = db_ops.get_assessment(db, inv.assessment_id)
    org = db_ops.get_organization(db, inv.org_id)
    cand = db_ops.get_candidate(db, inv.candidate_id)
    rows = _assessment_challenge_rows(db, a)
    ch = db_ops.get_challenge(db, rows[0].challenge_id)
    return inv, a, org, cand, ch


def _org_allowed_languages(org) -> list[str] | None:
    ent = getattr(org, "entitlement", None)
    if ent is None:
        return None
    return list(ent.allowed_languages or ["python"])


def _challenge_catalog(db: Session, a) -> list[InviteChallengeInfo]:
    out = []
    for row in _assessment_challenge_rows(db, a):
        ch = db_ops.get_challenge(db, row.challenge_id)
        if ch is None:
            continue
        out.append(InviteChallengeInfo(
            order_index=row.order_index,
            title=ch.title,
            difficulty=ch.difficulty,
            language=ch.language,
            language_label=language_module.label_for(ch.language),
            duration_min=row.duration_min,
        ))
    return out


def _current_challenge(db: Session, a, index: int):
    rows = _assessment_challenge_rows(db, a)
    idx = max(0, min(index, len(rows) - 1))
    row = rows[idx]
    ch = db_ops.get_challenge(db, row.challenge_id)
    return rows, idx, row, ch


def _starter_for(ch, org) -> tuple[str, str]:
    from modules import language_variants_module
    selected = language_module.resolve_selected_language(ch.language, None, _org_allowed_languages(org))
    variant = language_variants_module.get_variant(ch, selected) if not language_module.language_locked(ch.language) else None
    entry = (variant or {}).get("entrypoint") if variant else ch.entrypoint
    starter = language_module.starter_for_challenge(
        ch.language, selected, entry or ch.entrypoint, ch.starter_code,
        variant_starter=(variant or {}).get("starter_code") if variant else None,
    )
    return selected, starter


def _challenge_view(ch, selected: str, org, *, order_index: int = 0, challenge_count: int = 1, duration_min: int | None = None) -> dict:
    from modules import language_variants_module
    locked = language_module.language_locked(ch.language)
    choices = language_module.candidate_language_choices(ch.language, _org_allowed_languages(org))
    selected = language_module.resolve_selected_language(ch.language, selected, _org_allowed_languages(org))
    entry = language_variants_module.active_entrypoint(ch, selected) if not locked else ch.entrypoint
    return {
        "title": ch.title,
        "statement": ch.statement,
        "language": ch.language,
        "language_label": language_module.label_for(ch.language),
        "selected_language": selected,
        "language_locked": locked,
        "language_choices": [
            {"id": lang, "label": language_module.label_for(lang), "filename": language_module.filename_for(lang)}
            for lang in choices
        ],
        "filename": language_module.filename_for(selected),
        "can_run_tests": language_module.is_executable(selected),
        "entrypoint": entry,
        "difficulty": ch.difficulty,
        "order_index": order_index,
        "challenge_count": challenge_count,
        "duration_min": duration_min,
    }


def invite_info(db: Session, token: str) -> InviteInfo:
    inv, a, org, cand, ch = _invite_context(db, token)
    now = _now()
    session = db_ops.get_session_for_invitation(db, inv.id)
    can_start, reason = True, None
    if org.status != "ACTIVE":
        can_start, reason = False, "This organisation's account is not active."
    elif session is not None and session.status != SESSION_IN_PROGRESS:
        can_start, reason = False, "You have already submitted this assessment."
    elif now < a.window_start:
        can_start, reason = False, f"The assessment opens on {a.window_start.strftime('%d %b %Y %H:%M')} UTC."
    elif now > a.window_end or now > inv.expires_at:
        can_start, reason = False, "The assessment window has closed."
    if inv.status == "INVITED":
        inv.status = INVITE_OPENED
        db_ops.save(db, inv)
    catalog = _challenge_catalog(db, a)
    titles = " + ".join(c.title for c in catalog) if catalog else ch.title
    return InviteInfo(
        org_name=org.name, assessment_name=a.name, challenge_title=titles,
        language=ch.language, language_label=language_module.label_for(ch.language),
        can_choose_language=not language_module.language_locked(ch.language),
        duration_min=a.duration_min, token_budget=a.token_budget,
        window_start=a.window_start, window_end=a.window_end,
        status=inv.status, can_start=can_start, reason=reason, has_session=session is not None,
        instructions=getattr(a, "instructions", "") or "",
        require_webcam=bool(getattr(a, "require_webcam", True)),
        require_mic=bool(getattr(a, "require_mic", True)),
        challenges=catalog,
    )


def login(db: Session, payload: CandidateLogin) -> StartResponse:
    """Candidate sign-in: invitation access code + the candidate's email (+ the emailed link token when present)."""
    inv = db_ops.get_invitation_by_code(db, auth_module.normalize_access_code(payload.access_code))
    cand = db_ops.get_candidate(db, inv.candidate_id) if inv else None
    valid = (
        inv is not None and cand is not None
        and cand.email.lower() == payload.email.strip().lower()
        and (not payload.invite_token or payload.invite_token == inv.token)
    )
    if not valid:
        logger.info("Candidate login failed")
        raise ServiceError("Invalid email or access code.", 401)
    return start_session(db, inv.token)


def start_session(db: Session, token: str) -> StartResponse:
    inv, a, org, cand, ch = _invite_context(db, token)
    info = invite_info(db, token)
    session = db_ops.get_session_for_invitation(db, inv.id)
    if session is None:
        if not info.can_start:
            raise ServiceError(info.reason or "You cannot start this assessment.", 403)
        now = _now()
        budget = min(a.token_budget, settings.platform_policy.max_tokens_per_session)
        rows, idx, row, ch = _current_challenge(db, a, 0)
        selected, starter = _starter_for(ch, org)
        # Timer starts only after proctor checks + Start (mark_ready).
        session = AssessmentSession(
            org_id=inv.org_id, assessment_id=a.id, candidate_id=cand.id, invitation_id=inv.id,
            started_at=now, deadline_at=a.window_end,
            token_budget=budget, current_code=starter, selected_language=selected,
            current_challenge_index=0, challenge_progress=[],
            ready_to_start=False, webcam_ok=False, mic_ok=False,
        )
        db_ops.save(db, session)
        db_ops.save(db, CodeVersion(org_id=inv.org_id, session_id=session.id, seq=1, source=CODE_SOURCE_STARTER, code=starter))
        inv.status = INVITE_IN_PROGRESS
        db_ops.save(db, inv)
        logger.info("Session created %s for candidate %s (awaiting preflight)", session.id, cand.email)
    elif session.status != SESSION_IN_PROGRESS:
        pass  # Allow re-entry to view the result page.
    token_ttl = max(session.deadline_at - _now(), timedelta(minutes=5)) + timedelta(hours=2)
    jwt = auth_module.create_access_token(
        {"sub": cand.id, "role": ROLE_CANDIDATE, "org_id": session.org_id, "session_id": session.id}, token_ttl)
    return StartResponse(access_token=jwt, session_id=session.id)


# ---- Session state --------------------------------------------------------------------
def _load_full(db: Session, actor: CurrentUser):
    s = db_ops.get_session(db, actor.session_id or "")
    if s is None or s.candidate_id != actor.id:
        raise ServiceError("Session not found.", 404)
    a = db_ops.get_assessment(db, s.assessment_id)
    rows, idx, row, ch = _current_challenge(db, a, getattr(s, "current_challenge_index", 0) or 0)
    if ch is None:
        raise ServiceError("Challenge not found for this assessment.", 404)
    org = db_ops.get_organization(db, s.org_id)
    return s, a, ch, org, rows, row, idx


def _load(db: Session, actor: CurrentUser):
    s, a, ch, org, *_rest = _load_full(db, actor)
    return s, a, ch, org


def _tests(ch, kinds: tuple[str, ...]) -> list[dict]:
    return [{"id": t.id, "name": t.name, "kind": t.kind, "args": t.args, "expected": t.expected}
            for t in sorted(ch.test_cases, key=lambda x: x.order_index) if t.kind in kinds]


def _public_view(ch) -> list[dict]:
    return [{"id": t["id"], "name": t["name"], "args": t["args"], "expected": t["expected"]} for t in _tests(ch, ("PUBLIC",))]


def _debug_view(ch) -> list[dict]:
    return [{"id": t["id"], "name": t["name"], "args": t["args"], "expected": t["expected"]} for t in _tests(ch, ("DEBUG",))]


def _month_start() -> datetime:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _managed_org_quota_remaining(db: Session, org) -> int | None:
    """Remaining Hexaware monthly tokens for MANAGED orgs. None = BYOM (not metered here)."""
    if org is None or getattr(org, "ai_mode", None) != "MANAGED":
        return None
    ent = db.scalar(select(OrgEntitlement).where(OrgEntitlement.org_id == org.id))
    quota = int(ent.monthly_token_quota) if ent and ent.monthly_token_quota is not None else 0
    if quota <= 0:
        return 0
    used = int(db_ops.tokens_used_since(db, org.id, _month_start()) or 0)
    return max(0, quota - used)


def _org_llm(db: Session, org):
    """Platform Hexaware model for MANAGED; org BYOM credentials for BYOM."""
    if org is None or getattr(org, "ai_mode", None) != "BYOM":
        return ai_module.get_provider(), None
    conn = db.scalar(
        select(AiConnection).where(AiConnection.owner_type == "ORG", AiConnection.org_id == org.id)
    )
    if conn is None or not conn.api_key_enc:
        raise ServiceError(
            "Your organisation's AI model is not configured. You can still edit code, run tests and submit.",
            503,
        )
    key = crypto_module.decrypt_secret(conn.api_key_enc)
    return ai_module.provider_from_connection(
        endpoint=conn.endpoint, api_key=key, deployment=conn.deployment,
        api_version=conn.api_version or "", api_mode=conn.api_mode or "responses",
    ), conn


def _cost_usd(input_tokens: int, output_tokens: int, conn: AiConnection | None = None) -> float:
    if conn is not None:
        return ai_module.estimate_cost_usd(
            input_tokens, output_tokens,
            price_in_per_1m=conn.price_in_per_1m, price_out_per_1m=conn.price_out_per_1m,
        )
    return ai_module.estimate_cost_usd(input_tokens, output_tokens)


def _ensure_ai_budget(db: Session, s: AssessmentSession, org, estimate: int = 0) -> None:
    """Block AI chat when session or org monthly quota is gone — exam continues without AI."""
    remaining = s.token_budget - s.tokens_used
    if remaining <= 0:
        raise ServiceError("Your AI token budget is exhausted. You can still edit, run tests and submit.", 429)
    if estimate > remaining:
        raise ServiceError(f"This prompt (~{estimate} tokens) exceeds your remaining budget ({remaining}). Shorten it.", 429)
    org_left = _managed_org_quota_remaining(db, org)
    if org_left is not None and org_left <= 0:
        raise ServiceError(
            "Your organisation's Hexaware AI quota is exhausted. You can still edit, run tests and submit.",
            429,
        )
    if org_left is not None and estimate > org_left:
        raise ServiceError(
            f"This prompt (~{estimate} tokens) exceeds your organisation's remaining Hexaware quota ({org_left}).",
            429,
        )


def _meter(db: Session, s: AssessmentSession, prompts: list[Prompt] | None = None, org=None) -> TokenMeter:
    prompts = prompts if prompts is not None else db_ops.list_prompts(db, s.id)
    state = ai_module.budget_state(s.tokens_used, s.token_budget)
    # Org monthly Hexaware quota exhausted → same UX as session budget exhausted (AI off, exam continues).
    org_left = _managed_org_quota_remaining(db, org) if org is not None else None
    if org_left is not None and org_left <= 0:
        state = {**state, "level": "exhausted"}
    cumulative, series = 0, []
    for p in prompts:
        cumulative += p.input_tokens + p.output_tokens
        series.append({
            "seq": p.seq, "tokens": p.input_tokens + p.output_tokens,
            "cumulative": cumulative, "phase": p.phase,
            "characters": len(p.text), "words": len(p.text.split()),
            "input_tokens": p.input_tokens, "output_tokens": p.output_tokens,
        })
    return TokenMeter(**state, saved=s.tokens_saved, cached=sum(p.cached_tokens for p in prompts), series=series)


def _failing_from_run(run: TestRun | None, kinds: tuple[str, ...] = ("PUBLIC", "DEBUG")) -> list[dict]:
    if run is None:
        return []
    return [r for r in run.results.get("results", []) if r.get("kind") in kinds and not r.get("passed")]


def _ensure_active(db: Session, s: AssessmentSession, a, ch, org) -> None:
    if s.status != SESSION_IN_PROGRESS:
        raise ServiceError("This session has been submitted.", 409)
    if not getattr(s, "ready_to_start", True):
        raise ServiceError("Complete the pre-start checks before working on the challenge.", 409)
    if _now() > s.deadline_at:
        logger.info("Deadline passed; auto-submitting session %s", s.id)
        advanced = _finalize(db, s, a, ch, org, s.current_code, auto=True)
        if advanced:
            raise ServiceError("Time is up on this challenge. Moving you to the next one.", 409)
        raise ServiceError("Time is up. Your work was submitted automatically.", 409)


def _shape_run(run: TestRun) -> dict:
    results = run.results.get("results", [])
    return {"id": run.id, "phase": run.phase, "scope": run.scope,
            "public": [r for r in results if r.get("kind") == "PUBLIC"], "debug": [r for r in results if r.get("kind") == "DEBUG"],
            "public_pass": run.public_pass, "public_total": run.public_total, "debug_pass": run.debug_pass, "debug_total": run.debug_total,
            "runtime_error": run.results.get("runtime_error"), "at": run.created_at}


def mark_ready(db: Session, actor: CurrentUser, payload: ProctorReady) -> SessionState:
    """Candidate completed webcam/mic checks and is ready to start the timed challenge."""
    s, a, ch, org, rows, row, idx = _load_full(db, actor)
    if s.status != SESSION_IN_PROGRESS:
        raise ServiceError("This session has been submitted.", 409)
    if getattr(a, "require_webcam", True) and not payload.webcam_ok:
        raise ServiceError("Turn on your webcam before starting.", 422)
    if getattr(a, "require_mic", True) and not payload.mic_ok:
        raise ServiceError("Turn on your microphone before starting.", 422)
    now = _now()
    s.webcam_ok = bool(payload.webcam_ok)
    s.mic_ok = bool(payload.mic_ok)
    s.proctor_checked_at = now
    if not s.ready_to_start:
        s.ready_to_start = True
        s.challenge_started_at = now
        s.deadline_at = min(now + timedelta(minutes=row.duration_min), a.window_end)
        db_ops.save(db, s)
        logger.info("Session %s ready; challenge %s timer started", s.id, idx + 1)
    else:
        db_ops.save(db, s)
    return get_state(db, actor)


def _challenge_prompts(db: Session, s: AssessmentSession) -> list[Prompt]:
    """All prompts of the challenge in progress (an earlier challenge's prompts never leak into the next)."""
    prompts = db_ops.list_prompts(db, s.id)
    if s.challenge_started_at:
        prompts = [p for p in prompts if p.created_at >= s.challenge_started_at]
    return prompts


def _round_prompts(prompts: list[Prompt], s: AssessmentSession) -> list[Prompt]:
    """What the candidate sees as the chat and what the AI remembers. The debug round starts from a clean slate:
    the earlier build conversation is hidden and not sent to the model. Everything stays stored for scoring and review."""
    if s.phase == PHASE_DEBUG and s.bug_injected_at:
        return [p for p in prompts if p.created_at >= s.bug_injected_at]
    return prompts


def get_state(db: Session, actor: CurrentUser) -> SessionState:
    s, a, ch, org, rows, row, idx = _load_full(db, actor)
    advanced = False
    if s.status == SESSION_IN_PROGRESS and s.ready_to_start and _now() > s.deadline_at:
        advanced = bool(_finalize(db, s, a, ch, org, s.current_code, auto=True))
        s, a, ch, org, rows, row, idx = _load_full(db, actor)
    challenge_prompts = _challenge_prompts(db, s)
    prompts = _round_prompts(challenge_prompts, s)  # the debug round starts with an empty chat
    last_run = db_ops.last_test_run(db, s.id)
    chat = []
    for p in prompts:
        chat.append({"role": "user", "seq": p.seq, "text": p.text, "at": p.created_at, "hints": p.hints, "tokens": p.input_tokens})
        chat.append({"role": "assistant", "seq": p.seq, "text": p.response_text, "code": p.extracted_code, "prompt_id": p.id,
                     "tokens_in": p.input_tokens, "tokens_out": p.output_tokens, "cached": p.cached_tokens, "provider": p.provider, "at": p.created_at})
    notice = None
    if s.phase == PHASE_DEBUG and ch.bug:
        failing = [r["name"] for r in _failing_from_run(last_run, ("DEBUG",))]
        notice = bug_module.regression_notice(ch.bug.title, failing)
    selected = language_module.resolve_selected_language(ch.language, s.selected_language, _org_allowed_languages(org))
    if s.selected_language != selected:
        s.selected_language = selected
        db_ops.save(db, s)
    catalog = [
        {"order_index": c.order_index, "title": c.title, "difficulty": c.difficulty, "language": c.language,
         "language_label": c.language_label, "duration_min": c.duration_min,
         "status": "DONE" if c.order_index < idx else ("CURRENT" if c.order_index == idx else "UPCOMING")}
        for c in _challenge_catalog(db, a)
    ]
    for item in catalog:
        for done in (s.challenge_progress or []):
            if done.get("order_index") == item["order_index"]:
                item["status"] = "DONE"
                item["score"] = done.get("total")
    return SessionState(
        session_id=s.id, status=s.status, phase=s.phase, org_name=org.name, assessment_name=a.name,
        challenge=_challenge_view(ch, selected, org, order_index=idx, challenge_count=len(rows), duration_min=row.duration_min),
        public_tests=_public_view(ch), debug_tests=_debug_view(ch) if s.phase != PHASE_BUILD else [], current_code=s.current_code,
        deadline_at=s.deadline_at, remaining_seconds=max(0, int((s.deadline_at - _now()).total_seconds())) if s.ready_to_start else 0,
        meter=_meter(db, s, challenge_prompts, org=org),  # token usage keeps counting across both rounds
        chat=chat, last_run=_shape_run(last_run) if last_run else None, bug_notice=notice,
        hints=prompts[-1].hints if prompts else [],
        ready_to_start=bool(s.ready_to_start), webcam_ok=bool(s.webcam_ok), mic_ok=bool(s.mic_ok),
        debug_available=_debug_available(s, ch, last_run),
        coding_ai_enabled=s.phase != PHASE_DEBUG,
        require_webcam=bool(getattr(a, "require_webcam", True)), require_mic=bool(getattr(a, "require_mic", True)),
        instructions=getattr(a, "instructions", "") or "",
        challenges=catalog, current_challenge_index=idx, challenge_count=len(rows), advanced_to_next=advanced,
        proctor_warnings=db_ops.count_proctor_warnings(db, s.id),
        proctor_max_warnings=PROCTOR_MAX_WARNINGS,
    )


# ---- AI prompt (the gateway) --------------------------------------------------------------
def prompt(db: Session, actor: CurrentUser, payload: PromptRequest) -> PromptResponse:
    s, a, ch, org = _load(db, actor)
    _ensure_active(db, s, a, ch, org)
    if s.phase == PHASE_DEBUG:
        # Enforced here, not just in the UI: the debug round is solved by hand.
        raise ServiceError("The AI coding assistant is switched off during the debug round. Debug the code yourself.", 403)
    if payload.current_code and payload.current_code != s.current_code:
        _save_code_version(db, s, payload.current_code, CODE_SOURCE_MANUAL, None)

    prompts = _round_prompts(_challenge_prompts(db, s), s)  # fresh context for the debug round
    last_run = db_ops.last_test_run(db, s.id)
    failing = _failing_from_run(last_run, ("DEBUG",) if s.phase == PHASE_DEBUG else ("PUBLIC",))
    estimate = ai_module.estimate_tokens(payload.text)
    remaining = s.token_budget - s.tokens_used
    _ensure_ai_budget(db, s, org, estimate=estimate)
    from modules import language_variants_module
    active_lang = language_module.resolve_selected_language(ch.language, s.selected_language, _org_allowed_languages(org))
    active_entry = language_variants_module.active_entrypoint(ch, active_lang)
    llm, byom_conn = _org_llm(db, org)
    unavailable = "Coding AI could not validate this request. No code was generated and nothing was charged. You can still edit, run tests and submit."
    if isinstance(llm, ai_module.MockProvider):
        raise ServiceError(unavailable, 503)
    check_messages = [{"role": "user", "content": json.dumps({
        "assessment": {"language": active_lang, "entrypoint": active_entry, "statement": ch.statement},
        "candidate_request": payload.text,
    })}]
    check_estimate = ai_module.estimate_tokens(candidate_prompt_module.SYSTEM_PROMPT) + ai_module.estimate_tokens(check_messages[0]["content"])
    _ensure_ai_budget(db, s, org, estimate=check_estimate + 128)
    org_left = _managed_org_quota_remaining(db, org)
    available = remaining if org_left is None else min(remaining, org_left)
    checked = ai_module.generate(
        "candidate_prompt_check", candidate_prompt_module.SYSTEM_PROMPT, check_messages,
        min(400, settings.ai.max_output_tokens, available - check_estimate), meta={"json_object": True}, provider=llm,
    )
    if checked.error or checked.provider in {"mock", "mock-fallback"}:
        raise ServiceError(unavailable, 503)
    try:
        check = candidate_prompt_module.PromptCheck.model_validate_json(checked.text)
    except ValidationError as exc:
        logger.warning("Invalid candidate prompt check for session %s (%s)", s.id, type(exc).__name__)
        raise ServiceError(unavailable, 503) from exc
    clarification = check.clarification(payload.text)

    hints, similarity = ai_module.compute_hints(prompt_text=payload.text, statement=ch.statement, current_code=s.current_code,
                                                 previous_prompts=[p.text for p in prompts], failing_tests=failing, estimated_tokens=estimate)
    history = [{"seq": p.seq, "text": p.text, "response_text": p.response_text, "outcome": _outcome_for(p, db_ops.list_test_runs(db, s.id))} for p in prompts]
    all_code_chars = sum(len(v.code) for v in db_ops.list_code_versions(db, s.id))
    ctx = ai_module.build_context(challenge={"language": active_lang, "entrypoint": active_entry, "statement": ch.statement}, phase=s.phase,
                                  prompt_text=payload.text, current_code=s.current_code, history=history, failing_tests=failing,
                                  all_code_versions_chars=all_code_chars)
    max_out = min(settings.ai.max_output_tokens, available - checked.total_tokens - ctx.actual_tokens_est)
    if clarification is None and max_out <= 0:
        clarification = "No code was generated. After checking this prompt, there is not enough AI budget left for code generation. You can still edit, run tests and submit."
    if clarification is not None:
        result = replace(checked, text=clarification)
        code = None
        techniques = ["prompt_validation"]
        naive = result.total_tokens
    else:
        generated = ai_module.generate(
            "coding_assistant", ctx.system, ctx.messages, max_out,
            meta={"language": active_lang}, provider=llm,
        )
        if generated.error or generated.provider in {"mock", "mock-fallback"} or not generated.text.strip():
            raise ServiceError("The AI assistant is temporarily unavailable. No code was generated and nothing was charged.", 503)
        result = replace(
            generated,
            input_tokens=generated.input_tokens + checked.input_tokens,
            output_tokens=generated.output_tokens + checked.output_tokens,
            cached_tokens=generated.cached_tokens + checked.cached_tokens,
            reasoning_tokens=generated.reasoning_tokens + checked.reasoning_tokens,
            latency_ms=generated.latency_ms + checked.latency_ms,
        )
        code = ai_module.extract_code(result.text)
        techniques = ["prompt_validation", *ctx.techniques]
        naive = max(ctx.naive_tokens_est + checked.input_tokens, result.input_tokens) + result.output_tokens
    seq = db_ops.next_prompt_seq(db, s.id)
    quality = scoring_module.assess_prompt(payload.text, ch.entrypoint, bool(failing))
    saved = max(0, naive - (result.input_tokens + result.output_tokens))
    p = Prompt(org_id=s.org_id, session_id=s.id, seq=seq, phase=s.phase, text=payload.text, response_text=result.text, extracted_code=code,
               input_tokens=result.input_tokens, output_tokens=result.output_tokens, cached_tokens=result.cached_tokens,
               reasoning_tokens=result.reasoning_tokens, naive_tokens=naive, latency_ms=result.latency_ms, similarity_to_prev=similarity,
               hints=hints, quality={**quality, "techniques": techniques, "prompt_check": check.model_dump()}, provider=result.provider)
    s.tokens_used += result.input_tokens + result.output_tokens
    s.tokens_saved += saved
    db_ops.add_all(db, [p, s, TokenLedger(org_id=s.org_id, session_id=s.id, mode=org.ai_mode, purpose="CANDIDATE_CHAT",
                                          input_tokens=result.input_tokens, output_tokens=result.output_tokens, cached_tokens=result.cached_tokens,
                                          reasoning_tokens=result.reasoning_tokens,
                                          cost_usd=_cost_usd(result.input_tokens, result.output_tokens, byom_conn))])
    db.refresh(p)
    db.refresh(s)
    meter = _meter(db, s, _challenge_prompts(db, s), org=org)
    warning = None
    if (result.input_tokens + result.output_tokens) > 0.15 * s.token_budget:
        hints = hints + [{"id": "H7", "level": "warn", "message": f"That request used {result.input_tokens + result.output_tokens:,} tokens. Ask for one function at a time."}]
    org_left = _managed_org_quota_remaining(db, org)
    if org_left is not None and org_left <= 0:
        warning = "Organisation Hexaware AI quota is exhausted. AI chat is disabled; you can still edit, run tests and submit."
    elif meter.level == "warning":
        warning = f"{int((1 - meter.ratio) * 100)}% of your token budget left. Be specific."
    elif meter.level == "critical":
        warning = "Less than 10% of your token budget left. Prefer manual edits for small fixes."
    elif meter.level == "exhausted":
        warning = "Token budget exhausted. AI chat is now disabled; you can still edit, run tests and submit."
    logger.info("Prompt %s session=%s in=%s out=%s cached=%s provider=%s", seq, s.id, result.input_tokens, result.output_tokens, result.cached_tokens, result.provider)
    return PromptResponse(prompt_id=p.id, seq=seq, response_text=result.text, code=code,
                          usage={"input_tokens": result.input_tokens, "output_tokens": result.output_tokens, "cached_tokens": result.cached_tokens,
                                 "reasoning_tokens": result.reasoning_tokens, "naive_tokens": naive, "saved_tokens": saved, "latency_ms": result.latency_ms,
                                 "techniques": techniques,
                                 "validation_input_tokens": checked.input_tokens,
                                 "validation_output_tokens": checked.output_tokens},
                          meter=meter, hints=hints, provider=result.provider, warning=warning)


def application_help(db: Session, actor: CurrentUser, payload: ApplicationHelpRequest) -> ApplicationHelpResponse:
    s, a, ch, org = _load(db, actor)
    if s.status != SESSION_IN_PROGRESS:
        raise ServiceError("This assessment session has been submitted.", 409)
    _ensure_active(db, s, a, ch, org)
    # Help chat also spends Hexaware quota for managed orgs.
    org_left = _managed_org_quota_remaining(db, org)
    if org_left is not None and org_left <= 0:
        raise ServiceError(
            "Your organisation's Hexaware AI quota is exhausted. You can still edit, run tests and submit.",
            429,
        )

    if not application_help_module.is_application_question(payload.text):
        return ApplicationHelpResponse(answer=application_help_module.SCOPE_REFUSAL, provider="policy")

    fallback = application_help_module.offline_answer(payload.text)
    llm, byom_conn = _org_llm(db, org)
    result = ai_module.generate(
        "platform_help",
        application_help_module.SYSTEM_PROMPT,
        [{"role": "user", "content": payload.text}],
        max_output_tokens=500,
        meta={"fallback_answer": fallback},
        provider=llm,
    )
    if result.error and not result.text:
        raise ServiceError("The application help chatbot is temporarily unavailable.", 503)

    db_ops.save(db, TokenLedger(
        org_id=s.org_id,
        session_id=s.id,
        mode=org.ai_mode,
        purpose="APPLICATION_HELP",
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cached_tokens=result.cached_tokens,
        reasoning_tokens=result.reasoning_tokens,
        cost_usd=_cost_usd(result.input_tokens, result.output_tokens, byom_conn),
    ))
    return ApplicationHelpResponse(answer=result.text.strip(), provider=result.provider)


def _outcome_for(p: Prompt, runs: list[TestRun]) -> str | None:
    after = [r for r in runs if r.created_at >= p.created_at]
    if not after:
        return None
    r = after[0]
    if r.debug_total:
        return f"public {r.public_pass}/{r.public_total}, debug {r.debug_pass}/{r.debug_total}"
    return f"public {r.public_pass}/{r.public_total}"


# ---- Code & tests ----------------------------------------------------------------------
LARGE_JUMP_CHARS = 400  # a MANUAL edit growing the file by more than this between two saves looks like pasted code


def _flag_large_jump(db: Session, s: AssessmentSession, code: str) -> None:
    """Server-side backstop for the client-side copy/paste block: record (never block) a paste-sized jump in typed code."""
    growth = len(code) - len(s.current_code or "")
    if growth <= LARGE_JUMP_CHARS:
        return
    if any(p.extracted_code == code for p in db_ops.list_prompts(db, s.id)):
        return  # this is AI code applied through the Apply button, which is allowed
    db_ops.add_integrity(db, IntegrityEvent(org_id=s.org_id, session_id=s.id, event_type="LARGE_JUMP", meta={"chars_added": growth}))


def _save_code_version(db: Session, s: AssessmentSession, code: str, source: str, prompt_id: str | None) -> CodeVersion:
    if source == CODE_SOURCE_MANUAL:
        _flag_large_jump(db, s, code)
    v = CodeVersion(org_id=s.org_id, session_id=s.id, seq=db_ops.next_code_seq(db, s.id), source=source, code=code, prompt_id=prompt_id)
    s.current_code = code
    db_ops.add_all(db, [v, s])
    return v


def save_code(db: Session, actor: CurrentUser, payload: CodeSave) -> dict:
    s, a, ch, org = _load(db, actor)
    _ensure_active(db, s, a, ch, org)
    if payload.code == s.current_code:
        return {"saved": True, "changed": False}
    source = CODE_SOURCE_AI if payload.source == "AI" else CODE_SOURCE_MANUAL
    v = _save_code_version(db, s, payload.code, source, payload.prompt_id)
    return {"saved": True, "changed": True, "version": v.seq}


def set_language(db: Session, actor: CurrentUser, payload: LanguageSelect) -> dict:
    """Candidate picks editor language when the challenge allows Any.

    Statement stays the same; starter / entrypoint / bug come from language_variants.
    Shared test args/expected are reused for every language.
    """
    from modules import language_variants_module
    s, a, ch, org = _load(db, actor)
    _ensure_active(db, s, a, ch, org)
    if language_module.language_locked(ch.language):
        raise ServiceError("This challenge locks the programming language.", 400)
    choices = language_module.candidate_language_choices(ch.language, _org_allowed_languages(org))
    lang = language_module.normalize_language(payload.language)
    if lang not in choices:
        raise ServiceError("That language is not available for this assessment.", 400)
    s.selected_language = lang
    new_code = s.current_code
    if payload.reset_starter:
        entry = language_variants_module.active_entrypoint(ch, lang)
        new_code = language_module.starter_for_challenge(
            ch.language, lang, entry, ch.starter_code,
            variant_starter=language_variants_module.active_starter(ch, lang),
        )
        _save_code_version(db, s, new_code, CODE_SOURCE_STARTER, None)
    else:
        db_ops.save(db, s)
    return {
        "selected_language": lang,
        "filename": language_module.filename_for(lang),
        "current_code": new_code,
        "can_run_tests": language_module.is_executable(lang),
        "challenge": _challenge_view(ch, lang, org),
    }


def run_tests(db: Session, actor: CurrentUser, payload: RunRequest) -> RunResponse:
    from modules import language_variants_module
    s, a, ch, org = _load(db, actor)
    _ensure_active(db, s, a, ch, org)
    active_lang = language_module.resolve_selected_language(ch.language, s.selected_language, _org_allowed_languages(org))
    if not language_module.is_executable(active_lang):
        raise ServiceError(
            f"Automated tests are not available for {language_module.label_for(active_lang)} on this server "
            f"(runtime missing). Switch language or submit your solution as written.",
            400,
        )
    if payload.code != s.current_code:
        _save_code_version(db, s, payload.code, CODE_SOURCE_MANUAL, None)
    versions = db_ops.list_code_versions(db, s.id)
    kinds = ("PUBLIC", "DEBUG") if s.phase == PHASE_DEBUG else ("PUBLIC",)
    entry = language_variants_module.active_entrypoint(ch, active_lang)
    summary = execution_module.run_tests(payload.code, entry, _tests(ch, kinds), language=active_lang)
    run = TestRun(org_id=s.org_id, session_id=s.id, code_version_id=versions[-1].id if versions else None, phase=s.phase,
                  scope="PUBLIC_DEBUG" if s.phase == PHASE_DEBUG else "PUBLIC",
                  results={"results": summary.results, "runtime_error": summary.runtime_error, "load_error": summary.load_error}, **summary.counts())
    db_ops.save(db, run)

    # The debug round is NOT started automatically: the candidate is told all public tests pass and chooses when to begin.
    return RunResponse(run_id=run.id, phase=s.phase,
                       public=[TestResult(**r) for r in summary.results if r.get("kind") == "PUBLIC"],
                       debug=[TestResult(**r) for r in summary.results if r.get("kind") == "DEBUG"],
                       public_pass=summary.public_pass, public_total=summary.public_total, debug_pass=summary.debug_pass, debug_total=summary.debug_total,
                       runtime_error=summary.runtime_error, debug_available=_debug_available(s, ch, run))


def run_custom(db: Session, actor: CurrentUser, payload: CustomRunRequest) -> CustomRunResponse:
    from modules import language_variants_module
    s, a, ch, org = _load(db, actor)
    _ensure_active(db, s, a, ch, org)
    active_lang = language_module.resolve_selected_language(ch.language, s.selected_language, _org_allowed_languages(org))
    if not language_module.is_executable(active_lang):
        raise ServiceError(
            f"Custom input execution is not available for {language_module.label_for(active_lang)} on this server.",
            400,
        )
    if payload.code != s.current_code:
        _save_code_version(db, s, payload.code, CODE_SOURCE_MANUAL, None)

    entry = language_variants_module.active_entrypoint(ch, active_lang)
    summary = execution_module.run_tests(payload.code, entry, [
        {"id": "custom", "name": "Custom input", "kind": "CUSTOM", "args": payload.args},
    ], language=active_lang)
    if summary.runtime_error or summary.load_error:
        return CustomRunResponse(error=summary.runtime_error or summary.load_error)
    if not summary.results:
        logger.error("Custom runner returned no result for session %s", s.id)
        raise ServiceError("The custom input runner did not return a result.", 502)
    result = summary.results[0]
    return CustomRunResponse(actual=result["actual"], error=result["error"])


def _debug_available(s: AssessmentSession, ch, last_run: TestRun | None) -> bool:
    """The debug round can start once the latest run of the current challenge passed every public test."""
    return (
        s.phase == PHASE_BUILD and ch.bug is not None and last_run is not None and last_run.scope == "PUBLIC"
        and last_run.public_total > 0 and last_run.public_pass == last_run.public_total
        and (not s.challenge_started_at or last_run.created_at >= s.challenge_started_at)
    )


def start_debug_round(db: Session, actor: CurrentUser) -> RunResponse:
    """Candidate-initiated: inject the challenge's regression into the workspace and run the debug tests."""
    from modules import language_variants_module
    s, a, ch, org = _load(db, actor)
    _ensure_active(db, s, a, ch, org)
    if s.phase != PHASE_BUILD:
        raise ServiceError("The debug round has already started.", 409)
    if ch.bug is None:
        raise ServiceError("This challenge has no debug round.", 400)
    if not _debug_available(s, ch, db_ops.last_test_run(db, s.id)):
        raise ServiceError("Run the tests on your current code and pass every public test first.", 409)
    active_lang = language_module.resolve_selected_language(ch.language, s.selected_language, _org_allowed_languages(org))
    buggy = language_variants_module.active_bug_code(ch, active_lang) or ch.bug.buggy_code
    s.pre_bug_code = s.current_code
    new_code = bug_module.inject_bug(buggy, s.current_code)
    s.phase = PHASE_DEBUG
    s.bug_injected_at = _now()  # the debug timer (part of the Debug score) starts here
    _save_code_version(db, s, new_code, CODE_SOURCE_BUG, None)
    entry = language_variants_module.active_entrypoint(ch, active_lang)
    summary = execution_module.run_tests(new_code, entry, _tests(ch, ("PUBLIC", "DEBUG")), language=active_lang)
    run = TestRun(org_id=s.org_id, session_id=s.id, phase=PHASE_DEBUG, scope="PUBLIC_DEBUG",
                  results={"results": summary.results, "runtime_error": summary.runtime_error}, **summary.counts())
    db_ops.save(db, run)
    failing = [r["name"] for r in summary.results if r.get("kind") == "DEBUG" and not r.get("passed")]
    logger.info("Debug round started by candidate in session %s", s.id)
    return RunResponse(run_id=run.id, phase=s.phase,
                       public=[TestResult(**r) for r in summary.results if r.get("kind") == "PUBLIC"],
                       debug=[TestResult(**r) for r in summary.results if r.get("kind") == "DEBUG"],
                       public_pass=summary.public_pass, public_total=summary.public_total, debug_pass=summary.debug_pass, debug_total=summary.debug_total,
                       runtime_error=summary.runtime_error, bug_injected=True, bug_notice=bug_module.regression_notice(ch.bug.title, failing),
                       new_code=new_code)


# ---- Submit & scoring ---------------------------------------------------------------------
def submit(db: Session, actor: CurrentUser, payload: SubmitRequest) -> SubmitResponse:
    s, a, ch, org = _load(db, actor)
    if s.status != SESSION_IN_PROGRESS:
        return result(db, actor)
    if payload.challenge_index is not None and payload.challenge_index != s.current_challenge_index:
        if payload.challenge_index < s.current_challenge_index:
            logger.info("Ignoring repeated submission for completed challenge %s in session %s", payload.challenge_index, s.id)
            return SubmitResponse(status=SESSION_IN_PROGRESS, visibility=a.results_visibility, result=None)
        raise ServiceError("This challenge is not the current challenge. Refresh your workspace.", 409)
    advanced = _finalize(db, s, a, ch, org, payload.code, auto=_now() >= s.deadline_at)
    if advanced:
        return SubmitResponse(status=SESSION_IN_PROGRESS, visibility=a.results_visibility, result=None)
    return result(db, actor)


def _score_current_challenge(db: Session, s: AssessmentSession, a, ch, org, final_code: str, auto: bool) -> dict:
    from modules import language_variants_module
    if final_code != s.current_code:
        _save_code_version(db, s, final_code, CODE_SOURCE_MANUAL, None)
    active_lang = language_module.resolve_selected_language(ch.language, s.selected_language, _org_allowed_languages(org))
    entry = language_variants_module.active_entrypoint(ch, active_lang)
    summary = execution_module.run_tests(
        final_code, entry, _tests(ch, ("PUBLIC", "HIDDEN", "DEBUG")), language=active_lang,
    )
    final_run = TestRun(org_id=s.org_id, session_id=s.id, phase=PHASE_SUBMITTED, scope="FINAL",
                        results={"results": summary.results, "runtime_error": summary.runtime_error,
                                 "challenge_index": getattr(s, "current_challenge_index", 0)}, **summary.counts())
    db_ops.save(db, final_run)

    since = s.challenge_started_at or s.started_at
    rubric = ch.rubric_weights or settings.platform_policy.default_rubric
    prompts = [p for p in db_ops.list_prompts(db, s.id) if p.created_at >= since]
    runs = [r for r in db_ops.list_test_runs(db, s.id) if r.created_at >= since]
    facts = []
    for p in prompts:
        after = [r for r in runs if r.created_at >= p.created_at and r.scope != "FINAL"]
        rate = (after[0].public_pass / after[0].public_total) if after and after[0].public_total else None
        facts.append(scoring_module.PromptFacts(seq=p.seq, phase=p.phase, text=p.text, tokens=p.input_tokens + p.output_tokens,
                                                hints=[h.get("id") for h in (p.hints or [])], similarity_to_prev=p.similarity_to_prev, pass_rate_after=rate))
    # Prompt quality is AI-only (no heuristic/offline fallback). Tests + debug stay automated.
    judge = _judge(db, s, org, prompts) if prompts else None

    submitted_at = _now()
    fix_seconds = None
    if s.bug_injected_at and summary.all_debug_pass:
        fix_seconds = (submitted_at - s.bug_injected_at).total_seconds()
        debug_runs = [r for r in runs if r.phase == PHASE_DEBUG and r.debug_total and r.debug_pass == r.debug_total]
        if debug_runs:
            fix_seconds = (debug_runs[0].created_at - s.bug_injected_at).total_seconds()
    buggy_for_score = language_variants_module.active_bug_code(ch, active_lang) or (ch.bug.buggy_code if ch.bug else None)
    changed = scoring_module.changed_line_count(buggy_for_score, final_code) if (s.bug_injected_at and buggy_for_score) else None
    parts = {
        "prompt_quality": scoring_module.score_prompt_quality(facts, entry, judge, rubric.get("prompt_quality", 40)),
        "prompt_improvement": scoring_module.score_prompt_improvement(facts, rubric.get("prompt_improvement", 10)),
        "test_cases": scoring_module.score_test_cases(summary.public_pass, summary.public_total, summary.hidden_pass, summary.hidden_total, rubric.get("test_cases", 30)),
        "debug_test_cases": scoring_module.score_debug(summary.debug_pass, summary.debug_total, s.bug_injected_at is not None, fix_seconds,
                                                       db_ops.debug_tokens(db, s.id), changed, rubric.get("debug_test_cases", 20)),
    }
    total = scoring_module.compute_total({k: v for k, v in parts.items() if k != "meta"})
    parts["meta"] = {"auto_submitted": auto, "final_tests": summary.counts(), "tokens_used": s.tokens_used, "token_budget": s.token_budget,
                     "tokens_saved": s.tokens_saved, "prompts": len(prompts), "rubric": rubric, "challenge_id": ch.id, "challenge_title": ch.title}
    return {
        "order_index": getattr(s, "current_challenge_index", 0) or 0,
        "challenge_id": ch.id,
        "title": ch.title,
        "total": total,
        "prompt_quality": parts["prompt_quality"]["score"],
        "prompt_improvement": parts["prompt_improvement"]["score"],
        "test_cases": parts["test_cases"]["score"],
        "debug_test_cases": parts["debug_test_cases"]["score"],
        "explanation": parts,
        "auto": auto,
        "submitted_at": submitted_at.isoformat(),
    }


def _finalize(db: Session, s: AssessmentSession, a, ch, org, final_code: str, auto: bool) -> bool:
    """Score the current challenge. Returns True if advanced to another challenge."""
    if s.status != SESSION_IN_PROGRESS:
        return False
    challenge_score = _score_current_challenge(db, s, a, ch, org, final_code, auto)
    progress = list(s.challenge_progress or [])
    progress.append(challenge_score)
    s.challenge_progress = progress

    rows = _assessment_challenge_rows(db, a)
    next_idx = (getattr(s, "current_challenge_index", 0) or 0) + 1
    if next_idx < len(rows):
        next_row = rows[next_idx]
        next_ch = db_ops.get_challenge(db, next_row.challenge_id)
        selected, starter = _starter_for(next_ch, org)
        now = _now()
        s.current_challenge_index = next_idx
        s.phase = PHASE_BUILD
        s.bug_injected_at = None
        s.pre_bug_code = None
        s.selected_language = selected
        s.current_code = starter
        s.challenge_started_at = now
        s.deadline_at = min(now + timedelta(minutes=next_row.duration_min), a.window_end)
        s.ready_to_start = True
        db_ops.save(db, s)
        db_ops.save(db, CodeVersion(org_id=s.org_id, session_id=s.id, seq=db_ops.next_code_seq(db, s.id), source=CODE_SOURCE_STARTER, code=starter))
        logger.info("Session %s advanced to challenge %s/%s", s.id, next_idx + 1, len(rows))
        return True

    # All challenges done — write aggregate score.
    s.status = SESSION_SCORED
    s.phase = PHASE_SUBMITTED
    s.submitted_at = _now()
    db_ops.save(db, s)
    inv = db_ops.get_invitation(db, s.invitation_id)
    if inv:
        inv.status = INVITE_SUBMITTED
        db_ops.save(db, inv)

    n = max(1, len(progress))
    avg = lambda key: round(sum(p.get(key, 0) for p in progress) / n, 2)
    explanation = {
        "challenges": progress,
        "meta": {"auto_submitted": auto, "challenge_count": n, "tokens_used": s.tokens_used, "token_budget": s.token_budget, "tokens_saved": s.tokens_saved},
    }
    existing = db_ops.get_score(db, s.id) if hasattr(db_ops, "get_score") else None
    # candidate_db_operations may not expose get_score — use Score query via save overwrite
    from sqlalchemy import select
    existing = db.scalar(select(Score).where(Score.session_id == s.id))
    if existing:
        existing.prompt_quality = avg("prompt_quality")
        existing.prompt_improvement = avg("prompt_improvement")
        existing.test_cases = avg("test_cases")
        existing.debug_test_cases = avg("debug_test_cases")
        existing.total = avg("total")
        existing.explanation = explanation
        db_ops.save(db, existing)
        score = existing
    else:
        score = Score(
            org_id=s.org_id, session_id=s.id,
            prompt_quality=avg("prompt_quality"), prompt_improvement=avg("prompt_improvement"),
            test_cases=avg("test_cases"), debug_test_cases=avg("debug_test_cases"),
            total=avg("total"), explanation=explanation,
        )
        db_ops.save(db, score)
    logger.info("Session %s completed all challenges; avg score %.1f (auto=%s)", s.id, score.total, auto)
    return False


def _judge(db: Session, s: AssessmentSession, org, prompts: list[Prompt]) -> dict | None:
    """AI-only prompt-quality judge. Returns None when credit/provider cannot score (no offline substitute)."""
    org_left = _managed_org_quota_remaining(db, org)
    if org_left is not None and org_left <= 0:
        logger.info("Skipping AI judge for session %s — organisation Hexaware quota exhausted", s.id)
        return None
    try:
        llm, byom_conn = _org_llm(db, org)
    except ServiceError:
        logger.info("Skipping AI judge for session %s — BYOM model not configured", s.id)
        return None
    listing = "\n".join(f"[{p.seq}] ({p.phase}) {p.text[:600]}" for p in prompts)
    res = ai_module.generate(
        "prompt_judge", ai_module.PROMPTS["prompt_judge"],
        [{"role": "user", "content": listing}], max_output_tokens=600,
        meta={"seqs": [p.seq for p in prompts]}, provider=llm,
    )
    if res.input_tokens or res.output_tokens:
        db_ops.save(db, TokenLedger(org_id=s.org_id, session_id=s.id, mode=org.ai_mode, purpose="JUDGE", input_tokens=res.input_tokens,
                                    output_tokens=res.output_tokens, cached_tokens=res.cached_tokens, reasoning_tokens=res.reasoning_tokens,
                                    cost_usd=_cost_usd(res.input_tokens, res.output_tokens, byom_conn)))
    if res.error:
        logger.warning("AI judge failed for session %s: %s", s.id, res.error)
        return None
    return ai_module.parse_json_object(res.text)


def result(db: Session, actor: CurrentUser) -> SubmitResponse:
    s, a, ch, org = _load(db, actor)
    if s.status == SESSION_IN_PROGRESS:
        raise ServiceError("The session is still in progress.", 409)
    score = db_ops.get_score(db, s.id)
    vis = a.results_visibility
    if vis == "NONE" or score is None:
        return SubmitResponse(status=s.status, visibility=vis, result=None)
    data = {"total": score.total}
    if vis == "FULL":
        data.update({"prompt_quality": score.prompt_quality, "prompt_improvement": score.prompt_improvement, "test_cases": score.test_cases,
                     "debug_test_cases": score.debug_test_cases, "explanation": score.explanation,
                     "tokens_used": s.tokens_used, "token_budget": s.token_budget, "tokens_saved": s.tokens_saved})
    return SubmitResponse(status=s.status, visibility=vis, result=data)


PROCTOR_WARNING_EVENTS = frozenset({"TAB_BLUR", "WEBCAM_OFF", "MIC_OFF"})
PROCTOR_MAX_WARNINGS = 3
# Same event type within this window is ignored (browser media/effect glitches).
PROCTOR_DEDUP_SECONDS = 15
_PROCTOR_WARNING_TEXT = {
    "TAB_BLUR": "Tab switch detected. Stay on this assessment tab until you finish.",
    "WEBCAM_OFF": "Camera turned off. Keep your camera on until the exam is complete.",
    "MIC_OFF": "Microphone turned off. Keep your microphone on until the exam is complete.",
}


def log_integrity(db: Session, actor: CurrentUser, payload: IntegrityEventInput) -> dict:
    s = db_ops.get_session(db, actor.session_id or "")
    if s is None:
        raise ServiceError("Session not found.", 404)

    count = db_ops.count_proctor_warnings(db, s.id)
    base_resp = {
        "logged": True,
        "ignored": False,
        "proctor_warnings": count,
        "proctor_max_warnings": PROCTOR_MAX_WARNINGS,
        "force_logout": False,
        "warning": None,
    }

    if payload.event_type in PROCTOR_WARNING_EVENTS:
        since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=PROCTOR_DEDUP_SECONDS)
        if db_ops.recent_proctor_event(db, s.id, payload.event_type, since) is not None:
            return {**base_resp, "ignored": True, "logged": False}

    db_ops.add_integrity(db, IntegrityEvent(org_id=s.org_id, session_id=s.id, event_type=payload.event_type, meta=payload.meta))
    if payload.event_type not in PROCTOR_WARNING_EVENTS:
        return {**base_resp, "proctor_warnings": db_ops.count_proctor_warnings(db, s.id)}

    count = db_ops.count_proctor_warnings(db, s.id)
    force = count >= PROCTOR_MAX_WARNINGS
    base = _PROCTOR_WARNING_TEXT.get(payload.event_type, "Proctoring warning.")
    if force:
        warning = f"{base} Warning {count}/{PROCTOR_MAX_WARNINGS}. You have been logged out for too many integrity warnings."
    else:
        warning = f"{base} Warning {count}/{PROCTOR_MAX_WARNINGS}."
    logger.info("Proctor warning %s/%s for session %s (%s)", count, PROCTOR_MAX_WARNINGS, s.id, payload.event_type)
    return {
        "logged": True,
        "ignored": False,
        "proctor_warnings": count,
        "proctor_max_warnings": PROCTOR_MAX_WARNINGS,
        "force_logout": force,
        "warning": warning,
    }
