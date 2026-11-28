"""Organisation-admin feature: challenge library, assessments, invitations,
results, review and export. All data is scoped to the caller's org_id."""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from config.config import settings
from db_operations import org_db_operations as db_ops
from db_operations.models import (
    Assessment,
    AssessmentChallenge,
    AiConnection,
    AuditLog,
    Bug,
    Candidate,
    CandidateBatch,
    CandidateBatchMember,
    Challenge,
    Invitation,
    TestCase,
    TokenLedger,
)
from modules import ai_module, auth_module, candidate_excel_module, crypto_module, execution_module, mail_module, policy_module, report_module
from schemas.auth_schema import CurrentUser
from schemas.org_schema import (
    AssessmentChallengeResponse,
    AssessmentCreate,
    AssessmentUpdate,
    AssessmentResponse,
    BugResponse,
    CandidateBatchCreate,
    CandidateBatchMemberResponse,
    CandidateBatchResponse,
    ChallengeAssistRequest,
    ChallengeAssistResponse,
    ChallengeFixChatRequest,
    ChallengeFixChatResponse,
    ChallengeFixResponse,
    ChallengeInput,
    InvitationResponse,
    InvitationsCreate,
    LimitsResponse,
    OrgAiConnectionResponse,
    OrgAnalytics,
    OrgByomConnectionInput,
    OrgCandidateLimitUpdate,
    OrgChallengeDetail,
    OrgChallengeItem,
    ResultRow,
    ReviewDecision,
    ScoreOverride,
    SessionReplay,
    TestCaseResponse,
)
from services.errors import ServiceError

logger = logging.getLogger(__name__)

INVITE_LINK_PREFIX = "/?invite="  # candidate landing page reads the token from the query string
MIN_ORG_TOKENS_TO_INVITE = 500  # MANAGED orgs need this much Hexaware credit left before inviting


def _new_access_code(db: Session) -> str:
    for _ in range(10):
        code = auth_module.generate_access_code()
        if not db_ops.invitation_code_exists(db, code):
            return code
    raise ServiceError("Could not generate an access code. Please try again.", 500)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _to_naive_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _month_start() -> datetime:
    return _now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _org_id(actor: CurrentUser) -> str:
    if not actor.org_id:
        raise ServiceError("No organisation is linked to this account.", 403)
    return actor.org_id


def _audit(db: Session, actor: CurrentUser, action: str, target_type: str, target_id: str, meta: dict | None = None) -> None:
    db_ops.add_audit(db, AuditLog(actor_id=actor.id, actor_role=actor.role, org_id=actor.org_id, action=action,
                                  target_type=target_type, target_id=target_id, meta=meta or {}))


def _limits(db: Session, org_id: str) -> policy_module.Limits:
    ent = db_ops.get_entitlement(db, org_id)
    if ent is None:
        raise ServiceError("Organisation entitlement missing.", 500)
    return policy_module.effective_org_limits(ent.max_tokens_per_session, ent.max_duration_min, ent.max_candidates, ent.monthly_token_quota)


def _byom_configured(db: Session, org_id: str) -> bool:
    conn = db_ops.get_org_ai_connection(db, org_id)
    return bool(conn and conn.api_key_enc)


def _mask_endpoint(value: str) -> str:
    if not value:
        return ""
    import re
    return re.sub(r"https?://([^./]{3})[^./]*", r"https://\1****", value)


def _org_ai_provider(db: Session, org) -> tuple[object, AiConnection | None]:
    """Resolve LLM provider for this org. BYOM requires an org-configured connection."""
    if org is None or getattr(org, "ai_mode", None) != "BYOM":
        return ai_module.get_provider(), None
    conn = db_ops.get_org_ai_connection(db, org.id)
    if conn is None or not conn.api_key_enc:
        raise ServiceError(
            "Your organisation has not configured its AI model yet. "
            "Open AI settings, enter your Azure endpoint, deployment and API key, then try again.",
            503,
        )
    key = crypto_module.decrypt_secret(conn.api_key_enc)
    provider = ai_module.provider_from_connection(
        endpoint=conn.endpoint,
        api_key=key,
        deployment=conn.deployment,
        api_version=conn.api_version or "",
        api_mode=conn.api_mode or "responses",
    )
    return provider, conn


def _cost_usd(input_tokens: int, output_tokens: int, conn: AiConnection | None = None) -> float:
    if conn is not None:
        return ai_module.estimate_cost_usd(
            input_tokens, output_tokens,
            price_in_per_1m=conn.price_in_per_1m, price_out_per_1m=conn.price_out_per_1m,
        )
    return ai_module.estimate_cost_usd(input_tokens, output_tokens)


def limits(db: Session, actor: CurrentUser) -> LimitsResponse:
    org_id = _org_id(actor)
    lim = _limits(db, org_id)
    org = db_ops.get_organization(db, org_id)
    ent = db_ops.get_entitlement(db, org_id)
    return LimitsResponse(
        max_tokens_per_session=lim.max_tokens_per_session, max_duration_min=lim.max_duration_min,
        max_candidates=lim.max_candidates, monthly_token_quota=lim.monthly_token_quota,
        tokens_used_month=db_ops.tokens_used_since(db, org_id, _month_start()),
        ai_mode=org.ai_mode if org else "MANAGED",
        allow_org_challenges=bool(ent.allow_org_challenges) if ent else False,
        byom_configured=_byom_configured(db, org_id) if org and org.ai_mode == "BYOM" else True,
    )


def get_ai_connection(db: Session, actor: CurrentUser) -> OrgAiConnectionResponse:
    org_id = _org_id(actor)
    org = db_ops.get_organization(db, org_id)
    if org is None:
        raise ServiceError("Organisation not found.", 404)
    lim = _limits(db, org_id)
    if org.ai_mode != "BYOM":
        return OrgAiConnectionResponse(
            ai_mode=org.ai_mode,
            configured=True,
            provider="hexaware",
            status="MANAGED",
            max_tokens_per_session=lim.max_tokens_per_session,
        )
    conn = db_ops.get_org_ai_connection(db, org_id)
    if conn is None:
        return OrgAiConnectionResponse(
            ai_mode="BYOM",
            configured=False,
            status="UNCONFIGURED",
            max_tokens_per_session=lim.max_tokens_per_session,
        )
    return OrgAiConnectionResponse(
        ai_mode="BYOM",
        configured=bool(conn.api_key_enc),
        provider=conn.provider_type,
        endpoint=conn.endpoint or "",
        endpoint_masked=_mask_endpoint(conn.endpoint),
        deployment=conn.deployment,
        api_mode=conn.api_mode,
        api_version=conn.api_version or "",
        subscription_id=conn.subscription_id,
        status=conn.status,
        api_key_hint=crypto_module.last4(crypto_module.decrypt_secret(conn.api_key_enc)),
        price_in_per_1m=conn.price_in_per_1m,
        price_out_per_1m=conn.price_out_per_1m,
        last_tested_at=conn.last_tested_at,
        last_test_result=conn.last_test_result,
        max_tokens_per_session=lim.max_tokens_per_session,
    )


def upsert_ai_connection(db: Session, actor: CurrentUser, payload: OrgByomConnectionInput) -> OrgAiConnectionResponse:
    org_id = _org_id(actor)
    org = db_ops.get_organization(db, org_id)
    if org is None:
        raise ServiceError("Organisation not found.", 404)
    if org.ai_mode != "BYOM":
        raise ServiceError("Only bring-your-own-model organisations configure their own AI connection.", 422)
    conn = db_ops.get_org_ai_connection(db, org_id)
    if conn is None:
        conn = AiConnection(owner_type="ORG", org_id=org_id, provider_type="azure_openai")
    # Allow keeping the existing key when updating other fields (empty api_key on update).
    if not payload.api_key.strip():
        if not conn.api_key_enc:
            raise ServiceError("API key is required to configure your AI model.", 422)
    else:
        conn.api_key_enc = crypto_module.encrypt_secret(payload.api_key)
        conn.status = "UNTESTED"
        conn.last_tested_at = None
        conn.last_test_result = None
    conn.name = f"{org.name} BYOM - {payload.deployment.strip()}"
    conn.endpoint = payload.endpoint.strip()
    conn.deployment = payload.deployment.strip()
    conn.api_version = (payload.api_version or "").strip()
    conn.api_mode = payload.api_mode
    conn.subscription_id = (payload.subscription_id or None)
    conn.price_in_per_1m = payload.price_in_per_1m
    conn.price_out_per_1m = payload.price_out_per_1m
    db_ops.save_org_ai_connection(db, conn)
    _audit(db, actor, "ORG_BYOM_CONFIGURED", "ai_connection", conn.id, {
        "deployment": conn.deployment, "endpoint": _mask_endpoint(conn.endpoint),
    })
    return get_ai_connection(db, actor)


def disconnect_ai_connection(db: Session, actor: CurrentUser) -> OrgAiConnectionResponse:
    org_id = _org_id(actor)
    org = db_ops.get_organization(db, org_id)
    if org is None:
        raise ServiceError("Organisation not found.", 404)
    if org.ai_mode != "BYOM":
        raise ServiceError("Only bring-your-own-model organisations can disconnect their AI connection.", 422)
    db_ops.delete_org_ai_connection(db, org_id)
    _audit(db, actor, "ORG_BYOM_DISCONNECTED", "ai_connection", "", {})
    return get_ai_connection(db, actor)


def test_ai_connection(db: Session, actor: CurrentUser) -> OrgAiConnectionResponse:
    org_id = _org_id(actor)
    org = db_ops.get_organization(db, org_id)
    if org is None:
        raise ServiceError("Organisation not found.", 404)
    if org.ai_mode != "BYOM":
        raise ServiceError("Connection test for Hexaware-managed AI is done by Super Admin.", 422)
    provider, conn = _org_ai_provider(db, org)
    result = ai_module.generate(
        "connection_test", ai_module.PROMPTS["connection_test"],
        [{"role": "user", "content": "ping"}], max_output_tokens=64, provider=provider,
    )
    ok = result.error is None and "pong" in (result.text or "").lower()
    payload = {
        "ok": ok, "provider": result.provider, "model": result.model, "latency_ms": result.latency_ms,
        "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
        "reply": (result.text or "")[:80], "error": result.error,
    }
    if conn:
        conn.status = "OK" if ok else "FAILED"
        conn.last_tested_at = _now()
        conn.last_test_result = payload
        db_ops.save(db, conn)
        db_ops.add_ledger(db, TokenLedger(
            org_id=org_id, mode="BYOM", purpose="CONNECTION_TEST",
            input_tokens=result.input_tokens, output_tokens=result.output_tokens,
            cached_tokens=result.cached_tokens, reasoning_tokens=result.reasoning_tokens,
            cost_usd=_cost_usd(result.input_tokens, result.output_tokens, conn),
        ))
    _audit(db, actor, "ORG_BYOM_TESTED", "ai_connection", conn.id if conn else "", payload)
    return get_ai_connection(db, actor)


def update_candidate_token_limit(db: Session, actor: CurrentUser, payload: OrgCandidateLimitUpdate) -> LimitsResponse:
    """BYOM org admins set the default max tokens per candidate session (not a Hexaware quota)."""
    org_id = _org_id(actor)
    org = db_ops.get_organization(db, org_id)
    ent = db_ops.get_entitlement(db, org_id)
    if org is None or ent is None:
        raise ServiceError("Organisation not found.", 404)
    if org.ai_mode != "BYOM":
        raise ServiceError("Candidate session limits for Hexaware-managed orgs are set by Super Admin.", 422)
    ent.max_tokens_per_session = payload.max_tokens_per_session
    db_ops.save(db, ent)
    _audit(db, actor, "ORG_CANDIDATE_LIMIT_UPDATED", "organization", org_id, payload.model_dump())
    return limits(db, actor)


# ---- Challenge library -----------------------------------------------------------
def _require_org_challenges(db: Session, org_id: str) -> None:
    ent = db_ops.get_entitlement(db, org_id)
    if ent is None or not ent.allow_org_challenges:
        raise ServiceError("Your plan does not include creating or editing private challenges.", 403)


def _item(ch: Challenge, editable: bool) -> OrgChallengeItem:
    return OrgChallengeItem(
        id=ch.id, title=ch.title, owner_type=ch.owner_type, source_challenge_id=ch.source_challenge_id, version=ch.version,
        status=ch.status, difficulty=ch.difficulty, language=ch.language, entrypoint=ch.entrypoint,
        default_duration_min=ch.default_duration_min, default_token_budget=ch.default_token_budget,
        public_tests=sum(1 for t in ch.test_cases if t.kind == "PUBLIC"),
        hidden_tests=sum(1 for t in ch.test_cases if t.kind == "HIDDEN"),
        debug_tests=sum(1 for t in ch.test_cases if t.kind == "DEBUG"),
        has_bug=ch.bug is not None,
        validated=bool(ch.validation_report and ch.validation_report.get("ok")),
        editable=editable,
    )


def _detail(ch: Challenge, editable: bool) -> OrgChallengeDetail:
    base = _item(ch, editable).model_dump()
    return OrgChallengeDetail(
        **base,
        statement=ch.statement,
        starter_code=ch.starter_code,
        reference_solution=ch.reference_solution if editable else None,
        language_variants=getattr(ch, "language_variants", None) if editable else None,
        rubric_weights=ch.rubric_weights or settings.platform_policy.default_rubric,
        validation_report=ch.validation_report if editable else None,
        test_cases=[
            TestCaseResponse(
                id=t.id, kind=t.kind, name=t.name,
                args=t.args if (editable or t.kind != "HIDDEN") else [],
                expected=t.expected if (editable or t.kind != "HIDDEN") else None,
                weight=t.weight,
            )
            for t in sorted(ch.test_cases, key=lambda x: x.order_index)
        ],
        bug=(
            BugResponse(title=ch.bug.title, description=ch.bug.description,
                        buggy_code=ch.bug.buggy_code if editable else "", hint=ch.bug.hint if editable else "")
            if ch.bug else None
        ),
    )


def _tests_from_input(payload: ChallengeInput) -> list[TestCase]:
    return [
        TestCase(kind=t.kind, name=t.name, args=t.args, expected=t.expected, weight=t.weight, order_index=i)
        for i, t in enumerate(payload.test_cases)
    ]


def _bug_from_input(payload: ChallengeInput) -> Bug | None:
    if payload.bug is None:
        return None
    return Bug(title=payload.bug.title, description=payload.bug.description,
               buggy_code=payload.bug.buggy_code, hint=payload.bug.hint)


def _rubric_or_default(weights: dict[str, int] | None) -> dict[str, int]:
    rubric = weights or settings.platform_policy.default_rubric
    if sum(rubric.values()) != 100:
        raise ServiceError("Rubric weights must add up to 100.", 422)
    return rubric


def list_challenges(db: Session, actor: CurrentUser) -> dict[str, list[OrgChallengeItem]]:
    org_id = _org_id(actor)
    return {
        "assigned": [_item(c, False) for c in db_ops.list_assigned_challenges(db, org_id)],
        "own": [_item(c, True) for c in db_ops.list_org_challenges(db, org_id)],
    }


def challenge_preview(db: Session, actor: CurrentUser, challenge_id: str) -> OrgChallengeDetail:
    """Full detail for org-owned challenges; assigned platform challenges keep hidden tests masked."""
    org_id = _org_id(actor)
    ch = db_ops.get_visible_challenge(db, org_id, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    own = ch.owner_type == "ORG" and ch.owner_org_id == org_id
    return _detail(ch, own)


def create_challenge(db: Session, actor: CurrentUser, payload: ChallengeInput) -> OrgChallengeDetail:
    from modules import language_variants_module
    org_id = _org_id(actor)
    _require_org_challenges(db, org_id)
    ch = Challenge(
        owner_type="ORG", owner_org_id=org_id, version=1, status="DRAFT",
        title=payload.title, statement=payload.statement, difficulty=payload.difficulty,
        language=payload.language, entrypoint=payload.entrypoint, starter_code=payload.starter_code,
        reference_solution=payload.reference_solution, default_duration_min=payload.default_duration_min,
        default_token_budget=payload.default_token_budget, rubric_weights=_rubric_or_default(payload.rubric_weights),
    )
    language_variants_module.apply_variants_to_challenge(ch, language_variants_module.variants_from_payload(payload))
    db_ops.create_org_challenge(db, ch, _tests_from_input(payload), _bug_from_input(payload))
    _audit(db, actor, "ORG_CHALLENGE_CREATED", "challenge", ch.id, {"title": ch.title})
    logger.info("Org %s created challenge %s", org_id, ch.id)
    return _detail(ch, True)


def update_challenge(db: Session, actor: CurrentUser, challenge_id: str, payload: ChallengeInput) -> OrgChallengeDetail:
    from modules import language_variants_module
    org_id = _org_id(actor)
    _require_org_challenges(db, org_id)
    ch = db_ops.get_org_owned_challenge(db, org_id, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    was_published = ch.status == "PUBLISHED"
    ch.title, ch.statement, ch.difficulty, ch.language = payload.title, payload.statement, payload.difficulty, payload.language
    ch.entrypoint, ch.starter_code, ch.reference_solution = payload.entrypoint, payload.starter_code, payload.reference_solution
    language_variants_module.apply_variants_to_challenge(ch, language_variants_module.variants_from_payload(payload))
    ch.default_duration_min, ch.default_token_budget = payload.default_duration_min, payload.default_token_budget
    ch.rubric_weights = _rubric_or_default(payload.rubric_weights)
    ch.validation_report = None
    if was_published:
        ch.version += 1
        ch.status = "DRAFT"
    db_ops.replace_tests_and_bug(db, ch, _tests_from_input(payload), _bug_from_input(payload))
    _audit(db, actor, "ORG_CHALLENGE_UPDATED", "challenge", ch.id, {"version": ch.version})
    return _detail(ch, True)


def _run_validation(db: Session, ch: Challenge) -> dict:
    if not (ch.reference_solution or "").strip():
        raise ServiceError("Add a reference solution before validating.", 422)
    from modules import language_module, language_variants_module
    lang = language_module.normalize_language(ch.language)
    tests = [{"id": t.id, "name": t.name, "kind": t.kind, "args": t.args, "expected": t.expected} for t in ch.test_cases]

    if lang == language_module.ANY_LANGUAGE:
        variants = language_variants_module.ensure_variants_for_challenge(ch)
        needs_fill = any(
            not str((variants.get(L) or {}).get("reference_solution") or "").strip()
            for L in ("javascript", "java")
        )
        if needs_fill:
            draft = _challenge_payload_for_ai(ch)
            draft["language_variants"] = variants
            filled, _ = ai_module.ensure_language_variants_on_draft(draft)
            variants = filled.get("language_variants") or variants
            language_variants_module.apply_variants_to_challenge(ch, variants)
            db_ops.save(db, ch)
        report = execution_module.validate_language_variants(tests=tests, variants=variants)
        py = report.get("variants", {}).get("python") or {}
        report = {
            **report,
            "reference": py.get("reference"),
            "bug": py.get("bug"),
            "ok": report.get("ok", False),
            "reasons": report.get("reasons") or [],
        }
        report["validated_at"] = datetime.now(timezone.utc).isoformat()
        ch.validation_report = report
        db_ops.save(db, ch)
        return report

    if not language_module.runtime_available(lang):
        report = {
            "ok": True,
            "skipped_execution": True,
            "note": (
                f"Automated test execution skipped for {language_module.label_for(lang)} "
                f"(runtime not installed on this server)."
            ),
            "reasons": [],
            "validated_at": datetime.now(timezone.utc).isoformat(),
        }
        ch.validation_report = report
        db_ops.save(db, ch)
        return report
    report = execution_module.validate_challenge(
        ch.reference_solution, ch.bug.buggy_code if ch.bug else None, ch.entrypoint, tests, language=lang,
    )
    report["validated_at"] = datetime.now(timezone.utc).isoformat()
    ch.validation_report = report
    db_ops.save(db, ch)
    return report


def _challenge_payload_for_ai(ch: Challenge) -> dict:
    return {
        "title": ch.title,
        "statement": ch.statement,
        "difficulty": ch.difficulty,
        "language": ch.language,
        "entrypoint": ch.entrypoint,
        "starter_code": ch.starter_code,
        "reference_solution": ch.reference_solution,
        "default_duration_min": ch.default_duration_min,
        "default_token_budget": ch.default_token_budget,
        "language_variants": getattr(ch, "language_variants", None),
        "test_cases": [
            {"kind": t.kind, "name": t.name, "args": t.args, "expected": t.expected, "weight": t.weight}
            for t in sorted(ch.test_cases, key=lambda x: x.order_index)
        ],
        "bug": (
            {"title": ch.bug.title, "description": ch.bug.description, "buggy_code": ch.bug.buggy_code, "hint": ch.bug.hint}
            if ch.bug else None
        ),
    }


def validate_challenge(db: Session, actor: CurrentUser, challenge_id: str) -> OrgChallengeDetail:
    org_id = _org_id(actor)
    _require_org_challenges(db, org_id)
    ch = db_ops.get_org_owned_challenge(db, org_id, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    report = _run_validation(db, ch)
    _audit(db, actor, "ORG_CHALLENGE_VALIDATED", "challenge", ch.id, {"ok": report["ok"]})
    return _detail(ch, True)


def fix_challenge_with_ai(db: Session, actor: CurrentUser, challenge_id: str) -> ChallengeFixResponse:
    """Use AI to repair a challenge that failed validation, then re-validate."""
    org_id = _org_id(actor)
    _require_org_challenges(db, org_id)
    ch = db_ops.get_org_owned_challenge(db, org_id, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    org = db_ops.get_organization(db, org_id)
    lim = _limits(db, org_id)
    used = db_ops.tokens_used_since(db, org_id, _month_start())
    if org and org.ai_mode == "MANAGED" and lim.monthly_token_quota and used >= lim.monthly_token_quota:
        raise ServiceError("Your organisation's monthly AI token quota is exhausted.", 429)
    llm, byom_conn = _org_ai_provider(db, org)

    report = ch.validation_report
    if not report:
        report = _run_validation(db, ch)
    if report.get("ok"):
        raise ServiceError("Validation already passed — nothing to fix.", 422)
    if "reasons" not in report:
        report = {**report, "reasons": execution_module.explain_validation_failures(report)}

    summaries: list[str] = []
    total_in = total_out = total_cached = total_reason = total_lat = 0
    provider = "mock"
    active_report = report
    new_report = report
    last_error: str | None = None
    try:
        for attempt in range(3):
            try:
                draft, fix_summary, result = ai_module.repair_challenge(
                    current=_challenge_payload_for_ai(ch),
                    validation_report=active_report,
                    provider=llm,
                )
            except ValueError as exc:
                last_error = str(exc)
                logger.warning("AI repair attempt %s failed for org challenge %s: %s", attempt + 1, challenge_id, exc)
                continue
            if result.error and not result.text and result.provider != "mock":
                last_error = result.error or "empty AI response"
                continue
            summaries.append(fix_summary)
            provider = result.provider
            total_in += result.input_tokens
            total_out += result.output_tokens
            total_cached += result.cached_tokens
            total_reason += result.reasoning_tokens
            total_lat += result.latency_ms

            draft, _ = ai_module.ensure_language_variants_on_draft(draft, provider=llm)
            payload = ChallengeInput(**draft)
            was_published = ch.status == "PUBLISHED"
            from modules import language_variants_module
            # Keep identity fields; apply code/tests/bug fixes from the AI draft.
            ch.difficulty = payload.difficulty or ch.difficulty
            ch.starter_code = payload.starter_code
            ch.reference_solution = payload.reference_solution
            language_variants_module.apply_variants_to_challenge(
                ch, language_variants_module.variants_from_payload(payload),
            )
            ch.default_duration_min = payload.default_duration_min or ch.default_duration_min
            ch.default_token_budget = payload.default_token_budget or ch.default_token_budget
            ch.rubric_weights = _rubric_or_default(payload.rubric_weights)
            if was_published and attempt == 0:
                ch.version += 1
                ch.status = "DRAFT"
            bug_model = _bug_from_input(payload)
            if bug_model is None and ch.bug is not None:
                # Never delete an existing bug during Fix with AI — that falsely "passes" validation.
                bug_model = Bug(
                    title=ch.bug.title,
                    description=ch.bug.description,
                    buggy_code=ch.bug.buggy_code,
                    hint=ch.bug.hint,
                )
            db_ops.replace_tests_and_bug(db, ch, _tests_from_input(payload), bug_model)
            new_report = _run_validation(db, ch)
            if new_report.get("ok"):
                break
            active_report = new_report
    except Exception as exc:
        logger.exception("Unexpected challenge fix failure for org %s challenge %s", org_id, challenge_id)
        raise ServiceError("Could not AI-fix this challenge right now. Edit manually or try again.", 503) from exc

    if not summaries and last_error:
        raise ServiceError(last_error, 422)

    db_ops.add_ledger(
        db,
        TokenLedger(
            org_id=org_id,
            mode=org.ai_mode if org else "MANAGED",
            purpose="CHALLENGE_FIX",
            input_tokens=total_in,
            output_tokens=total_out,
            cached_tokens=total_cached,
            reasoning_tokens=total_reason,
            cost_usd=_cost_usd(total_in, total_out, byom_conn),
        ),
    )
    fix_summary = " ".join(summaries) if summaries else (last_error or "No changes applied.")
    _audit(db, actor, "ORG_CHALLENGE_AI_FIXED", "challenge", ch.id, {
        "ok": new_report.get("ok"), "fix_summary": fix_summary, "provider": provider, "attempts": len(summaries),
    })
    note = (
        "AI applied fixes and validation now passes. You can Publish."
        if new_report.get("ok")
        else (
            "AI could not fully repair this challenge. Review the validation reasons, "
            "edit reference/tests/bug manually if needed, then Validate or try Fix with AI again."
        )
    )
    return ChallengeFixResponse(
        challenge=_detail(ch, True),
        fix_summary=fix_summary,
        provider=provider,
        usage={
            "input_tokens": total_in,
            "output_tokens": total_out,
            "cached_tokens": total_cached,
            "reasoning_tokens": total_reason,
            "latency_ms": total_lat,
            "cost_usd": _cost_usd(total_in, total_out, byom_conn),
        },
        validation_ok=bool(new_report.get("ok")),
        note=note,
    )


def _apply_ai_patch_to_challenge(db: Session, ch: Challenge, patch: dict) -> None:
    """Merge a conversational AI patch onto an org-owned challenge and persist tests/bug."""
    from modules import language_variants_module

    if patch.get("starter_code") is not None:
        ch.starter_code = str(patch.get("starter_code") or "")
    if patch.get("reference_solution") is not None:
        ch.reference_solution = str(patch.get("reference_solution") or "")
    bug_patch = patch.get("bug") if isinstance(patch.get("bug"), dict) else None
    tests_patch = patch.get("test_cases") if isinstance(patch.get("test_cases"), list) else None
    variants_patch = patch.get("language_variants") if isinstance(patch.get("language_variants"), dict) else None

    if variants_patch is not None or ch.language == "any":
        payload_like = ChallengeInput(
            title=ch.title,
            statement=ch.statement,
            difficulty=ch.difficulty,
            language=ch.language,
            entrypoint=ch.entrypoint,
            starter_code=ch.starter_code,
            reference_solution=ch.reference_solution,
            language_variants=variants_patch if variants_patch is not None else getattr(ch, "language_variants", None),
            default_duration_min=ch.default_duration_min,
            default_token_budget=ch.default_token_budget,
            rubric_weights=ch.rubric_weights,
            test_cases=[],
            bug=None,
        )
        language_variants_module.apply_variants_to_challenge(
            ch, language_variants_module.variants_from_payload(payload_like),
        )

    bug_model = None
    if bug_patch and str(bug_patch.get("buggy_code") or "").strip():
        bug_model = Bug(
            title=str(bug_patch.get("title") or "Injected regression"),
            description=str(bug_patch.get("description") or ""),
            buggy_code=str(bug_patch.get("buggy_code")),
            hint=str(bug_patch.get("hint") or ""),
        )
    elif ch.bug is not None:
        bug_model = Bug(
            title=ch.bug.title, description=ch.bug.description,
            buggy_code=ch.bug.buggy_code, hint=ch.bug.hint,
        )

    if tests_patch is not None:
        tests = [
            TestCase(
                kind=str(t.get("kind") or "PUBLIC").upper(),
                name=str(t.get("name") or f"test_{i}"),
                args=t.get("args") if isinstance(t.get("args"), list) else [],
                expected=t.get("expected"),
                weight=int(t.get("weight") or 1),
                order_index=i,
            )
            for i, t in enumerate(tests_patch) if isinstance(t, dict)
        ]
    else:
        tests = [
            TestCase(
                kind=t.kind, name=t.name, args=t.args, expected=t.expected,
                weight=t.weight, order_index=t.order_index,
            )
            for t in sorted(ch.test_cases, key=lambda x: x.order_index)
        ]
    db_ops.replace_tests_and_bug(db, ch, tests, bug_model)

    if ch.status == "PUBLISHED":
        ch.version += 1
        ch.status = "DRAFT"
    db_ops.save(db, ch)


def fix_challenge_chat(
    db: Session, actor: CurrentUser, challenge_id: str, payload: ChallengeFixChatRequest,
) -> ChallengeFixChatResponse:
    """Conversational AI repair for a failing org challenge."""
    org_id = _org_id(actor)
    _require_org_challenges(db, org_id)
    ch = db_ops.get_org_owned_challenge(db, org_id, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    org = db_ops.get_organization(db, org_id)
    lim = _limits(db, org_id)
    used = db_ops.tokens_used_since(db, org_id, _month_start())
    if org and org.ai_mode == "MANAGED" and lim.monthly_token_quota and used >= lim.monthly_token_quota:
        raise ServiceError("Your organisation's monthly AI token quota is exhausted.", 429)
    llm, byom_conn = _org_ai_provider(db, org)

    report = ch.validation_report or _run_validation(db, ch)
    if "reasons" not in report:
        report = {**report, "reasons": execution_module.explain_validation_failures(report)}

    history = [{"role": t.role, "content": t.content} for t in (payload.history or [])]
    try:
        chat, result = ai_module.fix_challenge_chat(
            current=_challenge_payload_for_ai(ch),
            validation_report=report,
            message=payload.message,
            history=history,
            provider=llm,
        )
    except Exception as exc:
        logger.exception("Challenge fix chat failed for org %s challenge %s", org_id, challenge_id)
        raise ServiceError("Could not chat-fix this challenge right now. Try again.", 503) from exc

    db_ops.add_ledger(
        db,
        TokenLedger(
            org_id=org_id,
            mode=org.ai_mode if org else "MANAGED",
            purpose="CHALLENGE_FIX",
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cached_tokens=result.cached_tokens,
            reasoning_tokens=result.reasoning_tokens,
            cost_usd=_cost_usd(result.input_tokens, result.output_tokens, byom_conn),
        ),
    )

    applied = False
    if payload.apply and chat.get("apply_changes") and isinstance(chat.get("patch"), dict):
        _apply_ai_patch_to_challenge(db, ch, chat["patch"])
        report = _run_validation(db, ch)
        applied = True
        _audit(db, actor, "ORG_CHALLENGE_AI_CHAT_FIXED", "challenge", ch.id, {
            "ok": report.get("ok"), "fix_summary": chat.get("fix_summary"),
        })

    note = ""
    if applied:
        note = (
            "Patch applied — validation now passes. You can Publish."
            if report.get("ok")
            else "Patch applied but validation still fails. Continue the chat or edit manually."
        )
    return ChallengeFixChatResponse(
        reply=str(chat.get("reply") or ""),
        applied=applied,
        validation_ok=bool(report.get("ok")),
        fix_summary=str(chat.get("fix_summary") or ""),
        provider=result.provider,
        usage={
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "cached_tokens": result.cached_tokens,
            "reasoning_tokens": result.reasoning_tokens,
            "latency_ms": result.latency_ms,
            "cost_usd": _cost_usd(result.input_tokens, result.output_tokens, byom_conn),
        },
        challenge=_detail(ch, True),
        note=note,
    )


def delete_challenge(db: Session, actor: CurrentUser, challenge_id: str) -> dict:
    """Delete an org-owned challenge. Blocked if any assessment still references it."""
    org_id = _org_id(actor)
    _require_org_challenges(db, org_id)
    ch = db_ops.get_org_owned_challenge(db, org_id, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    in_use = db_ops.count_assessments_for_challenge(db, org_id, challenge_id)
    if in_use:
        raise ServiceError(
            f"Cannot delete this challenge — it is used by {in_use} assessment(s). "
            "Remove or finish those assessments first.",
            422,
        )
    title = ch.title
    db_ops.delete_org_challenge(db, ch)
    _audit(db, actor, "ORG_CHALLENGE_DELETED", "challenge", challenge_id, {"title": title})
    logger.info("Org %s deleted challenge %s (%s)", org_id, challenge_id, title)
    return {"ok": True, "id": challenge_id, "title": title}


def publish_challenge(db: Session, actor: CurrentUser, challenge_id: str) -> OrgChallengeDetail:
    org_id = _org_id(actor)
    _require_org_challenges(db, org_id)
    ch = db_ops.get_org_owned_challenge(db, org_id, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    if not (ch.validation_report and ch.validation_report.get("ok")):
        raise ServiceError("Validate the challenge successfully before publishing.", 422)
    pub = sum(1 for t in ch.test_cases if t.kind == "PUBLIC")
    dbg = sum(1 for t in ch.test_cases if t.kind == "DEBUG")
    if pub == 0 or dbg == 0 or ch.bug is None:
        raise ServiceError("A publishable challenge needs public tests, debug tests and a bug definition.", 422)
    ch.status = "PUBLISHED"
    db_ops.save(db, ch)
    _audit(db, actor, "ORG_CHALLENGE_PUBLISHED", "challenge", ch.id, {"version": ch.version})
    return _detail(ch, True)


def assist_challenge(db: Session, actor: CurrentUser, payload: ChallengeAssistRequest) -> ChallengeAssistResponse:
    """AI helper that drafts a full org challenge from an admin brief. Does not save — admin reviews first."""
    org_id = _org_id(actor)
    _require_org_challenges(db, org_id)
    org = db_ops.get_organization(db, org_id)
    lim = _limits(db, org_id)
    used = db_ops.tokens_used_since(db, org_id, _month_start())
    if org and org.ai_mode == "MANAGED" and lim.monthly_token_quota and used >= lim.monthly_token_quota:
        raise ServiceError("Your organisation's monthly AI token quota is exhausted.", 429)
    llm, byom_conn = _org_ai_provider(db, org)
    try:
        draft, result = ai_module.draft_challenge(
            brief=payload.brief,
            difficulty=payload.difficulty,
            language=payload.language,
            title_hint=payload.title_hint,
            entrypoint_hint=payload.entrypoint_hint,
            provider=llm,
        )
    except ServiceError:
        raise
    except Exception as exc:
        logger.exception("Unexpected challenge assist failure for org %s", org_id)
        raise ServiceError("Could not generate a challenge draft right now. Please try again.", 503) from exc
    db_ops.add_ledger(
        db,
        TokenLedger(
            org_id=org_id,
            mode=org.ai_mode if org else "MANAGED",
            purpose="CHALLENGE_AUTHOR",
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cached_tokens=result.cached_tokens,
            reasoning_tokens=result.reasoning_tokens,
            cost_usd=_cost_usd(result.input_tokens, result.output_tokens, byom_conn),
        ),
    )
    _audit(db, actor, "ORG_CHALLENGE_AI_ASSIST", "challenge", "", {"title": draft.get("title"), "provider": result.provider})
    logger.info("Org %s AI challenge assist provider=%s in=%s out=%s", org_id, result.provider, result.input_tokens, result.output_tokens)
    note = "Review the draft, then Validate before publishing."
    if result.error and "template" in (result.error or "").lower():
        note = result.error + " Then Validate before publishing."
    return ChallengeAssistResponse(
        draft=ChallengeInput(**draft),
        provider=result.provider,
        usage={
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "cached_tokens": result.cached_tokens,
            "reasoning_tokens": result.reasoning_tokens,
            "latency_ms": result.latency_ms,
            "cost_usd": _cost_usd(result.input_tokens, result.output_tokens, byom_conn),
        },
        note=note,
    )


def clone_challenge(db: Session, actor: CurrentUser, challenge_id: str) -> OrgChallengeDetail:
    org_id = _org_id(actor)
    _require_org_challenges(db, org_id)
    src = db_ops.get_visible_challenge(db, org_id, challenge_id)
    if src is None:
        raise ServiceError("Challenge not found.", 404)
    # Clones start as DRAFT so org admins validate + publish in the same flow as new challenges.
    # Keep the source validation_report when present so Publish can unlock after a quick re-validate.
    clone = Challenge(
        owner_type="ORG", owner_org_id=org_id, source_challenge_id=src.id, version=1, status="DRAFT",
        title=f"{src.title} ({actor.name.split()[0] if actor.name else 'Org'} copy)", statement=src.statement, difficulty=src.difficulty,
        language=src.language, entrypoint=src.entrypoint, starter_code=src.starter_code, reference_solution=src.reference_solution,
        language_variants=getattr(src, "language_variants", None),
        default_duration_min=src.default_duration_min, default_token_budget=src.default_token_budget,
        rubric_weights=src.rubric_weights, validation_report=src.validation_report,
    )
    tests = [TestCase(kind=t.kind, name=t.name, args=t.args, expected=t.expected, weight=t.weight, order_index=t.order_index) for t in src.test_cases]
    bug = Bug(title=src.bug.title, description=src.bug.description, buggy_code=src.bug.buggy_code, hint=src.bug.hint) if src.bug else None
    db_ops.create_challenge_clone(db, clone, tests, bug)
    _audit(db, actor, "CHALLENGE_CLONED", "challenge", clone.id, {"source": src.id})
    return _detail(clone, True)


# ---- Assessments -------------------------------------------------------------------
def _challenge_rows_for_assessment(db: Session, a: Assessment) -> list[AssessmentChallengeResponse]:
    rows = db_ops.list_assessment_challenges(db, a.id)
    if not rows:
        ch = db_ops.get_challenge(db, a.challenge_id)
        return [AssessmentChallengeResponse(
            challenge_id=a.challenge_id,
            challenge_title=ch.title if ch else "?",
            challenge_version=a.challenge_version,
            order_index=0,
            duration_min=a.duration_min,
            difficulty=ch.difficulty if ch else "MEDIUM",
            language=ch.language if ch else "python",
        )]
    out = []
    for row in rows:
        ch = db_ops.get_challenge(db, row.challenge_id)
        out.append(AssessmentChallengeResponse(
            challenge_id=row.challenge_id,
            challenge_title=ch.title if ch else "?",
            challenge_version=row.challenge_version,
            order_index=row.order_index,
            duration_min=row.duration_min,
            difficulty=ch.difficulty if ch else "MEDIUM",
            language=ch.language if ch else "python",
        ))
    return out


def _assessment_response(db: Session, a: Assessment, counts: dict[str, int]) -> AssessmentResponse:
    challenges = _challenge_rows_for_assessment(db, a)
    first = challenges[0] if challenges else None
    titles = " + ".join(c.challenge_title for c in challenges) if challenges else "?"
    return AssessmentResponse(
        id=a.id, name=a.name,
        challenge_id=first.challenge_id if first else a.challenge_id,
        challenge_title=titles,
        challenge_version=first.challenge_version if first else a.challenge_version,
        challenges=challenges,
        window_start=a.window_start, window_end=a.window_end, duration_min=a.duration_min, token_budget=a.token_budget,
        results_visibility=a.results_visibility,
        instructions=a.instructions or "",
        require_webcam=bool(a.require_webcam),
        require_mic=bool(a.require_mic),
        status=a.status,
        invited=sum(counts.values()), in_progress=counts.get("IN_PROGRESS", 0), submitted=counts.get("SUBMITTED", 0), created_at=a.created_at,
    )


def _ensure_assessment_challenges_backfill(db: Session, a: Assessment) -> None:
    """Older assessments have no junction rows — create one from challenge_id."""
    if db_ops.list_assessment_challenges(db, a.id):
        return
    db_ops.create(db, AssessmentChallenge(
        assessment_id=a.id, challenge_id=a.challenge_id, challenge_version=a.challenge_version,
        order_index=0, duration_min=a.duration_min,
    ))


def list_assessments(db: Session, actor: CurrentUser) -> list[AssessmentResponse]:
    org_id = _org_id(actor)
    counts = db_ops.invitation_counts(db, org_id)
    out = []
    for a in db_ops.list_assessments(db, org_id):
        _ensure_assessment_challenges_backfill(db, a)
        out.append(_assessment_response(db, a, counts.get(a.id, {})))
    return out


def get_assessment(db: Session, actor: CurrentUser, assessment_id: str) -> AssessmentResponse:
    org_id = _org_id(actor)
    a = db_ops.get_assessment(db, org_id, assessment_id)
    if a is None:
        raise ServiceError("Assessment not found.", 404)
    _ensure_assessment_challenges_backfill(db, a)
    return _assessment_response(db, a, db_ops.invitation_counts(db, org_id).get(a.id, {}))


def _resolve_assessment_challenge_items(
    db: Session, org_id: str, payload: AssessmentCreate | AssessmentUpdate,
) -> list[tuple[Challenge, int]]:
    from schemas.org_schema import AssessmentChallengeInput
    items = list(payload.challenges or [])
    if not items and payload.challenge_id:
        items = [AssessmentChallengeInput(challenge_id=payload.challenge_id, duration_min=payload.duration_min)]
    if not items:
        raise ServiceError("Select at least one challenge.", 422)

    resolved: list[tuple[Challenge, int]] = []
    seen: set[str] = set()
    for raw in items:
        cid = raw.challenge_id
        dur = raw.duration_min
        if cid in seen:
            raise ServiceError("Each challenge can only appear once in an assessment.", 422)
        seen.add(cid)
        ch = db_ops.get_visible_challenge(db, org_id, cid)
        if ch is None:
            raise ServiceError("Challenge not available to your organisation.", 404)
        if ch.status != "PUBLISHED":
            raise ServiceError(f"Only published challenges can be scheduled ({ch.title}).", 422)
        duration = int(dur or ch.default_duration_min or 90)
        resolved.append((ch, duration))
    return resolved


def create_assessment(db: Session, actor: CurrentUser, payload: AssessmentCreate) -> AssessmentResponse:
    org_id = _org_id(actor)
    resolved = _resolve_assessment_challenge_items(db, org_id, payload)

    total_duration = sum(d for _, d in resolved)
    lim = _limits(db, org_id)
    problems = policy_module.validate_assessment_settings(lim, payload.token_budget, total_duration)
    start, end = _to_naive_utc(payload.window_start), _to_naive_utc(payload.window_end)
    if end <= start:
        problems.append("The window end must be after the window start.")
    if problems:
        raise ServiceError(problems[0], 422, {"violations": problems})

    first_ch, _first_dur = resolved[0]
    a = Assessment(
        org_id=org_id, challenge_id=first_ch.id, challenge_version=first_ch.version, name=payload.name.strip(),
        window_start=start, window_end=end, duration_min=total_duration, token_budget=payload.token_budget,
        results_visibility=payload.results_visibility, instructions=(payload.instructions or "").strip(),
        require_webcam=payload.require_webcam, require_mic=payload.require_mic, created_by=actor.id,
    )
    db_ops.create(db, a)
    for idx, (ch, duration) in enumerate(resolved):
        db_ops.create(db, AssessmentChallenge(
            assessment_id=a.id, challenge_id=ch.id, challenge_version=ch.version,
            order_index=idx, duration_min=duration,
        ))
    _audit(db, actor, "ASSESSMENT_CREATED", "assessment", a.id, {
        "challenge_ids": [c.id for c, _ in resolved], "duration_min": total_duration, "token_budget": a.token_budget,
    })
    logger.info("Assessment created %s for org %s (%s challenges)", a.name, org_id, len(resolved))
    return _assessment_response(db, a, {})


def update_assessment(
    db: Session, actor: CurrentUser, assessment_id: str, payload: AssessmentUpdate,
) -> AssessmentResponse:
    org_id = _org_id(actor)
    a = db_ops.get_assessment(db, org_id, assessment_id)
    if a is None:
        raise ServiceError("Assessment not found.", 404)

    resolved = _resolve_assessment_challenge_items(db, org_id, payload)
    activity = db_ops.assessment_activity(db, org_id, assessment_id)
    existing_ids = [row.challenge_id for row in db_ops.list_assessment_challenges(db, a.id)]
    if not existing_ids and a.challenge_id:
        existing_ids = [a.challenge_id]
    new_ids = [ch.id for ch, _ in resolved]
    if activity["in_progress"] > 0 and new_ids != existing_ids:
        raise ServiceError(
            f"{activity['in_progress']} candidate(s) are still in progress. "
            "You can change name, window, instructions, durations and budgets, "
            "but not add/remove/reorder challenges until those sessions finish.",
            409,
            {"requires_wait": True, **activity},
        )

    total_duration = sum(d for _, d in resolved)
    lim = _limits(db, org_id)
    problems = policy_module.validate_assessment_settings(lim, payload.token_budget, total_duration)
    start, end = _to_naive_utc(payload.window_start), _to_naive_utc(payload.window_end)
    if end <= start:
        problems.append("The window end must be after the window start.")
    if problems:
        raise ServiceError(problems[0], 422, {"violations": problems})

    first_ch, _ = resolved[0]
    a.name = payload.name.strip()
    a.challenge_id = first_ch.id
    a.challenge_version = first_ch.version
    a.window_start = start
    a.window_end = end
    a.duration_min = total_duration
    a.token_budget = payload.token_budget
    a.results_visibility = payload.results_visibility
    a.instructions = (payload.instructions or "").strip()
    a.require_webcam = payload.require_webcam
    a.require_mic = payload.require_mic

    rows = [
        AssessmentChallenge(
            challenge_id=ch.id, challenge_version=ch.version,
            order_index=idx, duration_min=duration,
        )
        for idx, (ch, duration) in enumerate(resolved)
    ]
    db_ops.replace_assessment_challenges(db, a.id, rows)
    db.add(a)
    db.commit()
    db.refresh(a)

    _audit(db, actor, "ASSESSMENT_UPDATED", "assessment", a.id, {
        "challenge_ids": new_ids, "duration_min": total_duration, "token_budget": a.token_budget,
    })
    logger.info("Assessment updated %s for org %s (%s challenges)", a.name, org_id, len(resolved))
    return _assessment_response(db, a, db_ops.invitation_counts(db, org_id).get(a.id, {}))


def delete_assessment(db: Session, actor: CurrentUser, assessment_id: str, *, confirm_in_progress: bool = False) -> dict:
    """Delete an assessment and related invites/sessions. Requires confirm_in_progress when live sessions exist."""
    org_id = _org_id(actor)
    a = db_ops.get_assessment(db, org_id, assessment_id)
    if a is None:
        raise ServiceError("Assessment not found.", 404)
    activity = db_ops.assessment_activity(db, org_id, assessment_id)
    if activity["in_progress"] > 0 and not confirm_in_progress:
        raise ServiceError(
            f"{activity['in_progress']} candidate(s) are still in progress. "
            "Confirm deletion to remove their live sessions and all assessment data.",
            409,
            {"requires_confirmation": True, **activity},
        )
    name = a.name
    db_ops.delete_assessment_cascade(db, org_id, a)
    _audit(db, actor, "ASSESSMENT_DELETED", "assessment", assessment_id, {"name": name, **activity})
    logger.info("Org %s deleted assessment %s (%s)", org_id, assessment_id, name)
    return {"ok": True, "id": assessment_id, "name": name, **activity}


# ---- Invitations -------------------------------------------------------------------
def _invitation_response(
    inv: Invitation,
    cand: Candidate,
    session,
    score_total: float | None,
    *,
    email_sent: bool | None = None,
    email_error: str | None = None,
) -> InvitationResponse:
    path = f"{INVITE_LINK_PREFIX}{inv.token}"
    base = (settings.mail.public_base_url or "").rstrip("/")
    return InvitationResponse(
        id=inv.id, candidate_name=cand.name, candidate_email=cand.email, candidate_mobile=cand.mobile,
        token=inv.token, access_code=inv.access_code, link_path=path,
        invite_url=f"{base}{path}" if base else path,
        status=inv.status, expires_at=inv.expires_at,
        session_id=session.id if session else None, score_total=score_total,
        email_sent=email_sent, email_error=email_error,
    )


def _send_invite_email(db: Session, a: Assessment, org_name: str, cand: Candidate, inv: Invitation) -> tuple[bool | None, str | None]:
    if not settings.mail.enabled:
        return None, None
    base = (settings.mail.public_base_url or "").rstrip("/")
    url = f"{base}{INVITE_LINK_PREFIX}{inv.token}"
    challenges = db_ops.list_assessment_challenges(db, a.id)
    text, html = mail_module.invite_email_bodies(
        org_name=org_name, assessment_name=a.name, candidate_name=cand.name,
        invite_url=url, access_code=inv.access_code or "",
        duration_min=a.duration_min, challenge_count=max(1, len(challenges)),
    )
    result = mail_module.send_email(
        to=cand.email, subject=f"Your invitation from {org_name}: {a.name}", text_body=text, html_body=html,
    )
    if result.get("ok"):
        return True, None
    return False, result.get("error") or "Email failed"


def list_invitations(db: Session, actor: CurrentUser, assessment_id: str) -> list[InvitationResponse]:
    org_id = _org_id(actor)
    if db_ops.get_assessment(db, org_id, assessment_id) is None:
        raise ServiceError("Assessment not found.", 404)
    sessions = db_ops.sessions_by_invitation(db, org_id, assessment_id)
    out = []
    for inv, cand in db_ops.list_invitations(db, org_id, assessment_id):
        s = sessions.get(inv.id)
        score = db_ops.get_score(db, s.id) if s else None
        out.append(_invitation_response(inv, cand, s, score.total if score else None))
    return out


def create_invitations(db: Session, actor: CurrentUser, assessment_id: str, payload: InvitationsCreate) -> list[InvitationResponse]:
    org_id = _org_id(actor)
    a = db_ops.get_assessment(db, org_id, assessment_id)
    if a is None:
        raise ServiceError("Assessment not found.", 404)
    org = db_ops.get_organization(db, org_id)
    if org and org.ai_mode == "MANAGED":
        lim = _limits(db, org_id)
        quota = int(lim.monthly_token_quota or 0)
        used = int(db_ops.tokens_used_since(db, org_id, _month_start()) or 0)
        remaining = max(0, quota - used) if quota > 0 else 0
        if remaining < MIN_ORG_TOKENS_TO_INVITE:
            raise ServiceError(
                f"Not enough AI credit to invite candidates "
                f"({remaining:,} tokens left; need at least {MIN_ORG_TOKENS_TO_INVITE:,}). "
                "Kindly contact the CodePilot admin to increase your organisation's credit.",
                403,
            )
    elif org and org.ai_mode == "BYOM" and not _byom_configured(db, org_id):
        raise ServiceError(
            "Configure your organisation's AI model under AI settings before inviting candidates.",
            403,
        )

    people: list[tuple[str, str, str | None]] = []
    if payload.batch_id:
        batch = db_ops.get_batch(db, org_id, payload.batch_id)
        if batch is None:
            raise ServiceError("Candidate batch not found.", 404)
        for _, cand in db_ops.list_batch_members(db, batch.id):
            people.append((cand.name, cand.email, cand.mobile))
    for c in payload.candidates or []:
        people.append((c.name.strip(), str(c.email).lower(), c.mobile or None))
    if not people:
        raise ServiceError("Select a candidate batch and/or add at least one candidate.", 422)

    by_email: dict[str, tuple[str, str, str | None]] = {}
    for name, email, mobile in people:
        by_email[email.lower()] = (name, email.lower(), mobile)

    created = []
    skipped_pending: list[str] = []
    skipped_live: list[str] = []
    for email, (name, _, mobile) in by_email.items():
        cand = db_ops.get_candidate_by_email(db, org_id, email)
        if cand is None:
            cand = Candidate(org_id=org_id, email=email, name=name, mobile=mobile)
            db_ops.create(db, cand)
        else:
            changed = False
            if name and cand.name != name:
                cand.name = name
                changed = True
            if mobile and cand.mobile != mobile:
                cand.mobile = mobile
                changed = True
            if changed:
                db_ops.create(db, cand)

        # Allow another attempt after SUBMITTED. Block while still pending or in progress.
        existing = db_ops.list_invitations_for_candidate(db, a.id, cand.id)
        if any(i.status == "IN_PROGRESS" for i in existing):
            skipped_live.append(email)
            continue
        if any(i.status in _PENDING_INVITE_STATUSES for i in existing):
            skipped_pending.append(email)
            continue

        inv = Invitation(
            org_id=org_id, assessment_id=a.id, candidate_id=cand.id, token=secrets.token_urlsafe(24),
            access_code=_new_access_code(db), expires_at=a.window_end + timedelta(hours=1),
        )
        db_ops.create(db, inv)
        email_sent, email_error = (None, None)
        if payload.send_email:
            email_sent, email_error = _send_invite_email(db, a, org.name if org else "Your organization", cand, inv)
        created.append(_invitation_response(inv, cand, None, None, email_sent=email_sent, email_error=email_error))

    if not created and (skipped_live or skipped_pending):
        bits = []
        if skipped_live:
            bits.append(f"already in progress: {', '.join(skipped_live)}")
        if skipped_pending:
            bits.append(f"still pending (cancel first): {', '.join(skipped_pending)}")
        raise ServiceError(
            "No new invitations created. " + "; ".join(bits) + ". "
            "Candidates who already submitted can be invited again for another attempt.",
            409,
        )

    _audit(db, actor, "CANDIDATES_INVITED", "assessment", a.id, {
        "count": len(created), "batch_id": payload.batch_id,
        "skipped_live": skipped_live, "skipped_pending": skipped_pending,
    })
    return created


_PENDING_INVITE_STATUSES = frozenset({"INVITED", "OPENED"})


def cancel_invitation(db: Session, actor: CurrentUser, assessment_id: str, invitation_id: str) -> dict:
    """Cancel a pending invite (not started). In-progress / submitted invites are left alone."""
    org_id = _org_id(actor)
    a = db_ops.get_assessment(db, org_id, assessment_id)
    if a is None:
        raise ServiceError("Assessment not found.", 404)
    inv = db_ops.get_invitation(db, org_id, assessment_id, invitation_id)
    if inv is None:
        raise ServiceError("Invitation not found.", 404)
    session = db_ops.get_session_for_invitation(db, inv.id)
    if session is not None or inv.status not in _PENDING_INVITE_STATUSES:
        raise ServiceError(
            "This candidate has already started (or finished). You can only cancel invites that are still pending.",
            409,
        )
    cand = db_ops.get_candidate(db, inv.candidate_id)
    email = cand.email if cand else invitation_id
    name = cand.name if cand else email
    db_ops.delete_invitation(db, inv)
    _audit(db, actor, "CANDIDATE_INVITE_CANCELLED", "invitation", invitation_id, {
        "assessment_id": assessment_id, "email": email, "name": name,
    })
    logger.info("Org %s cancelled invite %s for %s on assessment %s", org_id, invitation_id, email, assessment_id)
    return {"ok": True, "id": invitation_id, "email": email, "name": name}


def resend_invitation_email(db: Session, actor: CurrentUser, assessment_id: str, invitation_id: str) -> InvitationResponse:
    """Resend the invite email for a pending invitation. Blocked once the exam is in progress."""
    org_id = _org_id(actor)
    a = db_ops.get_assessment(db, org_id, assessment_id)
    if a is None:
        raise ServiceError("Assessment not found.", 404)
    inv = db_ops.get_invitation(db, org_id, assessment_id, invitation_id)
    if inv is None:
        raise ServiceError("Invitation not found.", 404)
    session = db_ops.get_session_for_invitation(db, inv.id)
    if session is not None or inv.status not in _PENDING_INVITE_STATUSES:
        raise ServiceError(
            "This candidate has already started. You can only email invites that are still pending.",
            409,
        )
    cand = db_ops.get_candidate(db, inv.candidate_id)
    if cand is None:
        raise ServiceError("Candidate not found.", 404)
    org = db_ops.get_organization(db, org_id)
    if not settings.mail.enabled:
        raise ServiceError("Mail is not enabled on this server.", 503)
    email_sent, email_error = _send_invite_email(db, a, org.name if org else "Your organization", cand, inv)
    if email_sent is False:
        raise ServiceError(email_error or "Failed to send invite email.", 502)
    _audit(db, actor, "CANDIDATE_INVITE_RESENT", "invitation", invitation_id, {"email": cand.email})
    return _invitation_response(inv, cand, None, None, email_sent=True, email_error=None)


# ---- Candidate batches -------------------------------------------------------------
def _batch_response(db: Session, batch: CandidateBatch, *, include_members: bool = False) -> CandidateBatchResponse:
    members = []
    if include_members:
        for _, cand in db_ops.list_batch_members(db, batch.id):
            members.append(CandidateBatchMemberResponse(
                candidate_id=cand.id, name=cand.name, email=cand.email, mobile=cand.mobile,
            ))
    return CandidateBatchResponse(
        id=batch.id, name=batch.name, member_count=db_ops.count_batch_members(db, batch.id),
        created_at=batch.created_at, members=members,
    )


def list_batches(db: Session, actor: CurrentUser) -> list[CandidateBatchResponse]:
    return [_batch_response(db, b) for b in db_ops.list_batches(db, _org_id(actor))]


def get_batch(db: Session, actor: CurrentUser, batch_id: str) -> CandidateBatchResponse:
    batch = db_ops.get_batch(db, _org_id(actor), batch_id)
    if batch is None:
        raise ServiceError("Batch not found.", 404)
    return _batch_response(db, batch, include_members=True)


def create_batch(db: Session, actor: CurrentUser, payload: CandidateBatchCreate, *, update_profiles: bool = True) -> CandidateBatchResponse:
    org_id = _org_id(actor)
    if not payload.candidates:
        raise ServiceError("Add at least one candidate to the batch.", 422)
    batch = CandidateBatch(org_id=org_id, name=payload.name.strip(), created_by=actor.id)
    db_ops.create(db, batch)
    for c in payload.candidates:
        email = str(c.email).lower()
        cand = db_ops.get_candidate_by_email(db, org_id, email)
        if cand is None:
            cand = Candidate(org_id=org_id, email=email, name=c.name.strip(), mobile=c.mobile)
            db_ops.create(db, cand)
        elif update_profiles:
            if c.mobile and cand.mobile != c.mobile:
                cand.mobile = c.mobile
            if c.name.strip():
                cand.name = c.name.strip()
            db_ops.create(db, cand)
        db_ops.create(db, CandidateBatchMember(batch_id=batch.id, candidate_id=cand.id))
    _audit(db, actor, "CANDIDATE_BATCH_CREATED", "candidate_batch", batch.id, {"members": len(payload.candidates)})
    return _batch_response(db, batch, include_members=True)


def create_batch_from_excel(
    db: Session, actor: CurrentUser, *, name: str, content: bytes, filename: str | None = None,
) -> CandidateBatchResponse:
    err = candidate_excel_module.validate_xlsx_upload(filename, content)
    if err:
        raise ServiceError(err, 422)
    rows, errors = candidate_excel_module.parse_candidates_workbook(content)
    if errors:
        raise ServiceError(errors[0] if len(errors) == 1 else "Fix the spreadsheet errors before uploading.", 422, {"errors": errors})
    from schemas.org_schema import InviteCandidateInput
    return create_batch(db, actor, CandidateBatchCreate(
        name=name.strip() or "Candidate batch",
        candidates=[InviteCandidateInput(name=r["name"], email=r["email"], mobile=r.get("mobile")) for r in rows],
    ), update_profiles=False)


def delete_batch(db: Session, actor: CurrentUser, batch_id: str) -> dict:
    org_id = _org_id(actor)
    batch = db_ops.get_batch(db, org_id, batch_id)
    if batch is None:
        raise ServiceError("Batch not found.", 404)
    db_ops.delete_batch(db, org_id, batch)
    _audit(db, actor, "CANDIDATE_BATCH_DELETED", "candidate_batch", batch_id, {"name": batch.name})
    return {"ok": True, "id": batch_id}


def candidate_sample_excel() -> tuple[bytes, str]:
    return candidate_excel_module.build_sample_workbook(), "candidate_batch_sample.xlsx"


# ---- Results & review -------------------------------------------------------------
def list_results(db: Session, actor: CurrentUser, assessment_id: str) -> list[ResultRow]:
    org_id = _org_id(actor)
    if db_ops.get_assessment(db, org_id, assessment_id) is None:
        raise ServiceError("Assessment not found.", 404)
    prompts = db_ops.prompt_counts(db, org_id)
    flags = db_ops.integrity_counts(db, org_id)
    rows = []
    for s, c, sc in db_ops.list_results(db, org_id, assessment_id):
        rows.append(ResultRow(
            session_id=s.id, candidate_name=c.name, candidate_email=c.email, status=s.status, phase=s.phase,
            total=sc.total if sc else None, prompt_quality=sc.prompt_quality if sc else None,
            prompt_improvement=sc.prompt_improvement if sc else None, test_cases=sc.test_cases if sc else None,
            debug_test_cases=sc.debug_test_cases if sc else None, tokens_used=s.tokens_used, token_budget=s.token_budget,
            tokens_saved=s.tokens_saved, prompts=prompts.get(s.id, 0), integrity_flags=flags.get(s.id, 0),
            started_at=s.started_at, submitted_at=s.submitted_at, reviewed_by=sc.reviewed_by if sc else None, review_decision=sc.review_decision if sc else None,
        ))
    return rows


def session_replay(db: Session, actor: CurrentUser, session_id: str) -> SessionReplay:
    org_id = _org_id(actor)
    s = db_ops.get_session(db, org_id, session_id)
    if s is None:
        raise ServiceError("Session not found.", 404)
    cand = db_ops.get_candidate(db, s.candidate_id)
    a = db_ops.get_assessment(db, org_id, s.assessment_id)
    ch = db_ops.get_challenge(db, a.challenge_id) if a else None
    score = db_ops.get_score(db, s.id)
    timeline: list[dict] = []
    for p in db_ops.list_prompts(db, s.id):
        timeline.append({"type": "prompt", "at": p.created_at, "seq": p.seq, "phase": p.phase, "text": p.text, "response": p.response_text,
                         "tokens_in": p.input_tokens, "tokens_out": p.output_tokens, "cached": p.cached_tokens, "naive": p.naive_tokens,
                         "similarity": p.similarity_to_prev, "hints": p.hints, "quality": p.quality, "provider": p.provider})
    for v in db_ops.list_code_versions(db, s.id):
        timeline.append({"type": "code", "at": v.created_at, "seq": v.seq, "source": v.source, "code": v.code, "prompt_id": v.prompt_id})
    for r in db_ops.list_test_runs(db, s.id):
        timeline.append({"type": "run", "at": r.created_at, "phase": r.phase, "scope": r.scope, "public": f"{r.public_pass}/{r.public_total}",
                         "hidden": f"{r.hidden_pass}/{r.hidden_total}", "debug": f"{r.debug_pass}/{r.debug_total}", "results": r.results})
    if s.bug_injected_at:
        timeline.append({"type": "bug", "at": s.bug_injected_at, "title": ch.bug.title if ch and ch.bug else "Bug injected"})
    if s.submitted_at:
        timeline.append({"type": "submit", "at": s.submitted_at})
    timeline.sort(key=lambda e: e["at"])
    cumulative = 0
    series = []
    for p in db_ops.list_prompts(db, s.id):
        cumulative += p.input_tokens + p.output_tokens
        series.append({"seq": p.seq, "tokens": p.input_tokens + p.output_tokens, "cumulative": cumulative, "naive": p.naive_tokens})
    return SessionReplay(
        session={"id": s.id, "status": s.status, "phase": s.phase, "started_at": s.started_at, "submitted_at": s.submitted_at,
                 "deadline_at": s.deadline_at, "token_budget": s.token_budget, "tokens_used": s.tokens_used, "tokens_saved": s.tokens_saved,
                 "cost_usd": round(db_ops.ledger_cost(db, s.id), 4), "final_code": s.current_code},
        candidate={"id": cand.id, "name": cand.name, "email": cand.email} if cand else {},
        challenge={"id": ch.id, "title": ch.title, "entrypoint": ch.entrypoint, "bug": ch.bug.title if ch.bug else None} if ch else {},
        score={"total": score.total, "prompt_quality": score.prompt_quality, "prompt_improvement": score.prompt_improvement,
               "test_cases": score.test_cases, "debug_test_cases": score.debug_test_cases, "explanation": score.explanation,
               "overrides": score.overrides, "reviewed_by": score.reviewed_by, "review_decision": score.review_decision,
               "review_notes": score.review_notes or "", "reviewed_at": score.reviewed_at.isoformat() if score.reviewed_at else None} if score else None,
        timeline=timeline, token_series=series,
        integrity=[{"type": e.event_type, "meta": e.meta, "at": e.created_at} for e in db_ops.list_integrity(db, s.id)],
    )


def override_score(db: Session, actor: CurrentUser, session_id: str, payload: ScoreOverride) -> dict:
    org_id = _org_id(actor)
    s = db_ops.get_session(db, org_id, session_id)
    if s is None:
        raise ServiceError("Session not found.", 404)
    score = db_ops.get_score(db, s.id)
    if score is None:
        raise ServiceError("This session has not been scored yet.", 422)
    a = db_ops.get_assessment(db, org_id, s.assessment_id)
    ch = db_ops.get_challenge(db, a.challenge_id)
    rubric = ch.rubric_weights or settings.platform_policy.default_rubric
    max_pts = rubric.get(payload.component, 0)
    if payload.new_score > max_pts:
        raise ServiceError(f"{payload.component} cannot exceed {max_pts} points.", 422)
    old = getattr(score, payload.component)
    setattr(score, payload.component, payload.new_score)
    overrides = dict(score.overrides or {})
    overrides[payload.component] = {"from": old, "to": payload.new_score, "comment": payload.comment, "by": actor.email, "at": _now().isoformat()}
    score.overrides = overrides
    score.total = round(score.prompt_quality + score.prompt_improvement + score.test_cases + score.debug_test_cases, 1)
    score.reviewed_by = actor.email
    db_ops.save(db, score)
    _audit(db, actor, "SCORE_OVERRIDDEN", "session", s.id, overrides[payload.component])
    return {"total": score.total, payload.component: payload.new_score, "overrides": score.overrides}


def review_session(db: Session, actor: CurrentUser, session_id: str, payload: ReviewDecision) -> dict:
    """Evaluator sign-off: a decision (advance / hold / reject) with notes, separate from any score override."""
    org_id = _org_id(actor)
    s = db_ops.get_session(db, org_id, session_id)
    if s is None:
        raise ServiceError("Session not found.", 404)
    score = db_ops.get_score(db, s.id)
    if score is None:
        raise ServiceError("This session has not been scored yet.", 422)
    score.review_decision = payload.decision
    score.review_notes = payload.notes.strip()
    score.reviewed_by = actor.email
    score.reviewed_at = _now()
    db_ops.save(db, score)
    _audit(db, actor, "SESSION_REVIEWED", "session", s.id, {"decision": payload.decision, "notes": score.review_notes[:200]})
    return {"review_decision": score.review_decision, "review_notes": score.review_notes, "reviewed_by": score.reviewed_by, "reviewed_at": score.reviewed_at.isoformat()}


# ---- Export & analytics -------------------------------------------------------------
def _explanation_blocks(explanation: dict | None) -> list[tuple[str, dict]]:
    """Score explanations come in two shapes: one flat block (single challenge) or {"challenges": [...]} with a block per
    challenge. Returns [(label prefix, {component: {...}})] for either."""
    explanation = explanation or {}
    challenges = explanation.get("challenges")
    if isinstance(challenges, list):
        return [(f"{p.get('title') or 'Challenge ' + str(i + 1)} · ", p.get("explanation") or {}) for i, p in enumerate(challenges) if isinstance(p, dict)]
    return [("", explanation)]


def export_assessment_xlsx(db: Session, actor: CurrentUser, assessment_id: str) -> tuple[bytes, str]:
    org_id = _org_id(actor)
    a = db_ops.get_assessment(db, org_id, assessment_id)
    if a is None:
        raise ServiceError("Assessment not found.", 404)
    scorecards, explanations, prompt_log, token_rows, integrity_rows = [], [], [], [], []
    totals = []
    for s, c, sc in db_ops.list_results(db, org_id, assessment_id):
        prompts = db_ops.list_prompts(db, s.id)
        naive = sum(p.naive_tokens for p in prompts)
        saved_pct = round(100 * s.tokens_saved / naive, 1) if naive else 0
        used_pct = round(100 * s.tokens_used / s.token_budget, 1) if s.token_budget else 0
        minutes = round(((s.submitted_at or _now()) - s.started_at).total_seconds() / 60, 1)
        scorecards.append([c.name, c.email, s.status, sc.total if sc else None, sc.prompt_quality if sc else None,
                           sc.prompt_improvement if sc else None, sc.test_cases if sc else None, sc.debug_test_cases if sc else None,
                           s.tokens_used, s.token_budget, used_pct, saved_pct, len(prompts), minutes, sc.reviewed_by if sc else None,
                           sc.review_decision if sc else None, (sc.review_notes or None) if sc else None])
        if sc:
            totals.append(sc.total)
            for label, block in _explanation_blocks(sc.explanation):
                for comp, data in block.items():
                    if not isinstance(data, dict):  # skips "meta" and anything else that is not a scored component
                        continue
                    for item in data.get("items", []):
                        explanations.append([c.name, f"{label}{comp}", item.get("criterion"), item.get("earned"), item.get("max"), item.get("evidence")])
        for p in prompts:
            prompt_log.append([c.name, p.seq, p.phase, p.text, p.input_tokens, p.output_tokens, p.cached_tokens, p.reasoning_tokens,
                               p.naive_tokens, round(p.similarity_to_prev, 2), ", ".join(h.get("id", "") for h in (p.hints or [])), p.provider,
                               p.created_at.strftime("%Y-%m-%d %H:%M:%S")])
        cost = db_ops.ledger_cost(db, s.id)
        eff = round(sc.total / (s.tokens_used / 1000), 2) if sc and s.tokens_used else None
        token_rows.append([c.name, s.tokens_used, s.token_budget, used_pct, naive, saved_pct, round(cost, 4), sc.total if sc else None, eff])
        for e in db_ops.list_integrity(db, s.id):
            integrity_rows.append([c.name, e.event_type, str(e.meta), e.created_at.strftime("%Y-%m-%d %H:%M:%S")])
    summary = [["Assessment", a.name], ["Candidates", len(scorecards)], ["Scored", len(totals)],
               ["Average score", round(sum(totals) / len(totals), 1) if totals else None],
               ["Highest", max(totals) if totals else None], ["Lowest", min(totals) if totals else None],
               ["Total tokens", sum(r[8] for r in scorecards)], ["Exported at", _now().strftime("%Y-%m-%d %H:%M UTC")]]
    data = report_module.build_assessment_workbook(scorecards=scorecards, explanations=explanations, prompt_log=prompt_log,
                                                   token_analytics=token_rows, integrity=integrity_rows, summary=summary)
    _audit(db, actor, "RESULTS_EXPORTED", "assessment", a.id, {"rows": len(scorecards)})
    filename = f"{a.name.replace(' ', '_')}_scorecards.xlsx"
    return data, filename


def analytics(db: Session, actor: CurrentUser) -> OrgAnalytics:
    org_id = _org_id(actor)
    summary = db_ops.org_summary(db, org_id)
    lim = _limits(db, org_id)
    org = db_ops.get_organization(db, org_id)
    since = _month_start()
    tokens_month = db_ops.tokens_used_since(db, org_id, since)
    by_purpose = db_ops.org_usage_by_purpose(db, org_id, since)
    by_candidate = db_ops.org_usage_by_candidate(db, org_id, since)
    admin_usage = db_ops.org_admin_ai_usage(db, org_id, since)
    admin_tokens = admin_usage.get("tokens", 0)
    cost_month = round(sum(p.get("cost_usd", 0.0) for p in by_purpose), 4)
    quota = lim.monthly_token_quota or 0
    return OrgAnalytics(
        **summary,
        tokens_month=tokens_month,
        monthly_token_quota=quota,
        efficiency=db_ops.efficiency_points(db, org_id),
        ai_mode=org.ai_mode if org else "MANAGED",
        quota_used_pct=round(100 * tokens_month / quota, 2) if quota else 0.0,
        candidate_tokens=max(0, tokens_month - admin_tokens),
        admin_tokens=admin_tokens,
        cost_month_usd=cost_month,
        by_purpose=by_purpose,
        by_candidate=by_candidate,
        admin_by_purpose=admin_usage.get("by_purpose") or [],
    )
