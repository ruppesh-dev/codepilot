"""Platform (Super Admin) feature: organisations, entitlements, org admins,
platform challenge library, assignments, AI connection and analytics."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from config.config import settings
from db_operations import platform_db_operations as db_ops
from db_operations.models import (
    AI_MODE_MANAGED,
    ROLE_ORG_ADMIN,
    AuditLog,
    Bug,
    Challenge,
    ChallengeAssignment,
    OrgEntitlement,
    Organization,
    TestCase,
    TokenLedger,
    User,
)
from db_operations.models import AiConnection
from modules import ai_module, auth_module, crypto_module, execution_module, policy_module, sandbox_module
from schemas.auth_schema import CurrentUser
from schemas.platform_schema import (
    AiConnectionResponse,
    BugResponse,
    ChallengeAssistRequest,
    ChallengeAssistResponse,
    ChallengeDetail,
    ChallengeFixChatRequest,
    ChallengeFixChatResponse,
    ChallengeFixResponse,
    ChallengeInput,
    ChallengeSummary,
    EntitlementInput,
    EntitlementResponse,
    OrgAdminCreate,
    OrgAdminResponse,
    OrgAiConnectionSummary,
    OrganizationCreate,
    OrganizationResponse,
    OrganizationUpdate,
    PlatformAnalytics,
    TestCaseResponse,
)
from schemas.platform_schema import (
    ManagedAiAnalytics,
    ManagedCandidateUsage,
    ManagedDailyPoint,
    ManagedOrgUsage,
    ManagedPurposeUsage,
    ManagedUsageSummary,
    PlatformHexawareUsage,
)
from services.errors import ServiceError

logger = logging.getLogger(__name__)


def _month_start() -> datetime:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]


def _audit(db: Session, actor: CurrentUser, action: str, target_type: str = "", target_id: str = "", meta: dict | None = None, org_id: str | None = None) -> None:
    db_ops.add_audit(db, AuditLog(actor_id=actor.id, actor_role=actor.role, org_id=org_id, action=action,
                                  target_type=target_type, target_id=target_id, meta=meta or {}))


# ---- Organisations -----------------------------------------------------------
def _entitlement_response(ent: OrgEntitlement | None) -> EntitlementResponse | None:
    if ent is None:
        return None
    eff = policy_module.effective_org_limits(ent.max_tokens_per_session, ent.max_duration_min, ent.max_candidates, ent.monthly_token_quota)
    return EntitlementResponse(
        max_tokens_per_session=ent.max_tokens_per_session, max_duration_min=ent.max_duration_min,
        monthly_token_quota=ent.monthly_token_quota, max_candidates=ent.max_candidates,
        allow_org_challenges=ent.allow_org_challenges, allowed_languages=ent.allowed_languages or ["python"],
        effective_max_tokens_per_session=eff.max_tokens_per_session, effective_max_duration_min=eff.max_duration_min,
    )


def _ai_connection_summary(conn: AiConnection | None) -> OrgAiConnectionSummary | None:
    if conn is None:
        return None
    return OrgAiConnectionSummary(
        provider=conn.provider_type,
        endpoint_masked=_mask(conn.endpoint),
        deployment=conn.deployment,
        api_mode=conn.api_mode,
        api_version=conn.api_version or "",
        subscription_id=conn.subscription_id,
        status=conn.status,
        configured=bool(conn.api_key_enc),
        api_key_hint=crypto_module.last4(crypto_module.decrypt_secret(conn.api_key_enc)),
    )


def _org_response(db: Session, org: Organization, admins: dict, assessments: dict, candidates: dict, tokens: dict, assignments: dict, connections: dict) -> OrganizationResponse:
    return OrganizationResponse(
        id=org.id, name=org.name, slug=org.slug, status=org.status, ai_mode=org.ai_mode, created_at=org.created_at,
        entitlement=_entitlement_response(org.entitlement),
        ai_connection=_ai_connection_summary(connections.get(org.id)),
        admin_count=admins.get(org.id, 0), assessment_count=assessments.get(org.id, 0),
        candidate_count=candidates.get(org.id, 0), tokens_used_month=tokens.get(org.id, {}).get("tokens", 0),
        assigned_challenge_ids=assignments.get(org.id, []),
    )


def list_organizations(db: Session) -> list[OrganizationResponse]:
    orgs = db_ops.list_organizations(db)
    admins = db_ops.count_admins_by_org(db)
    assessments = db_ops.count_assessments_by_org(db)
    candidates = db_ops.count_candidates_by_org(db)
    tokens = db_ops.tokens_by_org_since(db, _month_start())
    assignments = db_ops.assignments_by_org(db)
    connections = db_ops.org_connections_map(db)
    return [_org_response(db, o, admins, assessments, candidates, tokens, assignments, connections) for o in orgs]


def get_organization(db: Session, org_id: str) -> OrganizationResponse:
    org = db_ops.get_organization(db, org_id)
    if org is None:
        raise ServiceError("Organisation not found.", 404)
    connections = {org_id: db_ops.get_org_connection(db, org_id)} if db_ops.get_org_connection(db, org_id) else {}
    return _org_response(db, org, db_ops.count_admins_by_org(db), db_ops.count_assessments_by_org(db),
                         db_ops.count_candidates_by_org(db), db_ops.tokens_by_org_since(db, _month_start()),
                         db_ops.assignments_by_org(db), connections)


def _check_entitlement_against_policy(ent: EntitlementInput) -> None:
    plat = policy_module.platform_limits()
    problems = []
    if ent.max_tokens_per_session > plat.max_tokens_per_session:
        problems.append(f"max_tokens_per_session cannot exceed platform policy ({plat.max_tokens_per_session:,}).")
    if ent.monthly_token_quota <= 0:
        problems.append("monthly_token_quota must be greater than zero for Hexaware-managed organisations.")
    if problems:
        raise ServiceError(" ".join(problems), 422, {"violations": problems})


def create_organization(db: Session, actor: CurrentUser, payload: OrganizationCreate) -> OrganizationResponse:
    slug = _slugify(payload.name)
    if db_ops.get_organization_by_slug(db, slug):
        raise ServiceError("An organisation with this name already exists.", 409)
    # BYOM: no Hexaware monthly quota — the org admin configures their own model later.
    # Ignore any byom credentials on create; keys are never set by Super Admin.
    if payload.ai_mode == "BYOM":
        ent_input = EntitlementInput(
            max_tokens_per_session=payload.entitlement.max_tokens_per_session,
            monthly_token_quota=0,
            allowed_languages=payload.entitlement.allowed_languages or ["python"],
        )
    else:
        ent_input = payload.entitlement
        _check_entitlement_against_policy(ent_input)

    org = Organization(name=payload.name.strip(), slug=slug, ai_mode=payload.ai_mode)
    ent = OrgEntitlement(
        max_tokens_per_session=ent_input.max_tokens_per_session,
        monthly_token_quota=ent_input.monthly_token_quota,
        allowed_languages=ent_input.allowed_languages or ["python"],
    )
    db_ops.create_organization(db, org, ent)

    _audit(db, actor, "ORG_CREATED", "organization", org.id,
           {"name": org.name, "ai_mode": org.ai_mode, "byom_configured": False}, org.id)
    logger.info("Organisation created: %s (%s)", org.name, org.ai_mode)
    return get_organization(db, org.id)


def update_organization(db: Session, actor: CurrentUser, org_id: str, payload: OrganizationUpdate) -> OrganizationResponse:
    org = db_ops.get_organization(db, org_id)
    if org is None:
        raise ServiceError("Organisation not found.", 404)
    if payload.status:
        org.status = payload.status
    if payload.ai_mode:
        org.ai_mode = payload.ai_mode
    db_ops.save(db, org)
    _audit(db, actor, "ORG_UPDATED", "organization", org.id, payload.model_dump(exclude_none=True), org.id)
    return get_organization(db, org.id)


def delete_organization(db: Session, actor: CurrentUser, org_id: str) -> dict:
    """Delete a suspended organisation and free its admin emails for reuse."""
    org = db_ops.get_organization(db, org_id)
    if org is None:
        raise ServiceError("Organisation not found.", 404)
    if org.status != "SUSPENDED":
        raise ServiceError("Suspend the organisation first, then delete it.", 409)
    name = org.name
    _audit(db, actor, "ORG_DELETED", "organization", org_id, {"name": name}, org_id)
    db_ops.delete_organization_cascade(db, org_id)
    logger.info("Organisation deleted: %s (%s)", name, org_id)
    return {"ok": True, "id": org_id, "name": name}


def update_entitlement(db: Session, actor: CurrentUser, org_id: str, payload: EntitlementInput) -> OrganizationResponse:
    org = db_ops.get_organization(db, org_id)
    ent = db_ops.get_entitlement(db, org_id)
    if org is None or ent is None:
        raise ServiceError("Organisation not found.", 404)
    if org.ai_mode == "BYOM":
        raise ServiceError(
            "Bring-your-own-model organisations have no Hexaware monthly quota. "
            "The organisation admin sets candidate session limits and configures their own model.",
            422,
        )
    _check_entitlement_against_policy(payload)
    for key, value in payload.model_dump().items():
        setattr(ent, key, value)
    db_ops.save(db, ent)
    _audit(db, actor, "ENTITLEMENT_UPDATED", "organization", org_id, payload.model_dump(), org_id)
    return get_organization(db, org_id)


def list_org_admins(db: Session, org_id: str) -> list[OrgAdminResponse]:
    if db_ops.get_organization(db, org_id) is None:
        raise ServiceError("Organisation not found.", 404)
    return [OrgAdminResponse(id=u.id, email=u.email, name=u.name, role=u.role, status=u.status) for u in db_ops.list_org_admins(db, org_id)]


def create_org_admin(db: Session, actor: CurrentUser, org_id: str, payload: OrgAdminCreate) -> OrgAdminResponse:
    """Invite an org admin by name + email; they set their own password via emailed link + code."""
    from services import admin_invite_service

    return admin_invite_service.invite_org_admin(db, actor, org_id, payload.name, str(payload.email))


# ---- Challenges --------------------------------------------------------------
def _counts(ch: Challenge) -> tuple[int, int, int]:
    pub = sum(1 for t in ch.test_cases if t.kind == "PUBLIC")
    hid = sum(1 for t in ch.test_cases if t.kind == "HIDDEN")
    dbg = sum(1 for t in ch.test_cases if t.kind == "DEBUG")
    return pub, hid, dbg


def _summary(db: Session, ch: Challenge) -> ChallengeSummary:
    pub, hid, dbg = _counts(ch)
    return ChallengeSummary(
        id=ch.id, owner_type=ch.owner_type, owner_org_id=ch.owner_org_id, source_challenge_id=ch.source_challenge_id,
        version=ch.version, status=ch.status, title=ch.title, difficulty=ch.difficulty, language=ch.language,
        entrypoint=ch.entrypoint, default_duration_min=ch.default_duration_min, default_token_budget=ch.default_token_budget,
        public_tests=pub, hidden_tests=hid, debug_tests=dbg, has_bug=ch.bug is not None,
        validated=bool(ch.validation_report and ch.validation_report.get("ok")),
        assigned_org_ids=db_ops.assignments_for_challenge(db, ch.id), updated_at=ch.updated_at,
    )


def _detail(db: Session, ch: Challenge) -> ChallengeDetail:
    base = _summary(db, ch).model_dump()
    return ChallengeDetail(
        **base, statement=ch.statement, starter_code=ch.starter_code, reference_solution=ch.reference_solution,
        language_variants=getattr(ch, "language_variants", None),
        rubric_weights=ch.rubric_weights or settings.platform_policy.default_rubric, validation_report=ch.validation_report,
        test_cases=[TestCaseResponse(id=t.id, kind=t.kind, name=t.name, args=t.args, expected=t.expected, weight=t.weight)
                    for t in sorted(ch.test_cases, key=lambda x: x.order_index)],
        bug=BugResponse(title=ch.bug.title, description=ch.bug.description, buggy_code=ch.bug.buggy_code, hint=ch.bug.hint) if ch.bug else None,
    )


def list_challenges(db: Session) -> list[ChallengeSummary]:
    return [_summary(db, c) for c in db_ops.list_platform_challenges(db)]


def get_challenge(db: Session, challenge_id: str) -> ChallengeDetail:
    ch = db_ops.get_challenge(db, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    return _detail(db, ch)


def _tests_from_input(payload: ChallengeInput) -> list[TestCase]:
    return [TestCase(kind=t.kind, name=t.name, args=t.args, expected=t.expected, weight=t.weight, order_index=i)
            for i, t in enumerate(payload.test_cases)]


def _bug_from_input(payload: ChallengeInput) -> Bug | None:
    if payload.bug is None:
        return None
    return Bug(title=payload.bug.title, description=payload.bug.description, buggy_code=payload.bug.buggy_code, hint=payload.bug.hint)


def _rubric_or_default(weights: dict[str, int] | None) -> dict[str, int]:
    rubric = weights or settings.platform_policy.default_rubric
    if sum(rubric.values()) != 100:
        raise ServiceError("Rubric weights must add up to 100.", 422)
    return rubric


def assist_challenge(db: Session, actor: CurrentUser, payload: ChallengeAssistRequest) -> ChallengeAssistResponse:
    """AI helper that drafts a platform challenge from an admin brief. Does not save — admin reviews first."""
    try:
        draft, result = ai_module.draft_challenge(
            brief=payload.brief,
            difficulty=payload.difficulty,
            language=payload.language,
            title_hint=payload.title_hint,
            entrypoint_hint=payload.entrypoint_hint,
        )
    except Exception as exc:
        logger.exception("Unexpected platform challenge assist failure")
        raise ServiceError("Could not generate a challenge draft right now. Please try again.", 503) from exc
    db_ops.add_ledger(
        db,
        TokenLedger(
            org_id="PLATFORM",
            mode="MANAGED",
            purpose="CHALLENGE_AUTHOR",
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cached_tokens=result.cached_tokens,
            reasoning_tokens=result.reasoning_tokens,
            cost_usd=ai_module.estimate_cost_usd(result.input_tokens, result.output_tokens),
        ),
    )
    _audit(db, actor, "CHALLENGE_AI_ASSIST", "challenge", "", {"title": draft.get("title"), "provider": result.provider})
    logger.info("Platform AI challenge assist provider=%s in=%s out=%s", result.provider, result.input_tokens, result.output_tokens)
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
            "cost_usd": ai_module.estimate_cost_usd(result.input_tokens, result.output_tokens),
        },
        note=note,
    )


def create_challenge(db: Session, actor: CurrentUser, payload: ChallengeInput) -> ChallengeDetail:
    from modules import language_variants_module
    ch = Challenge(
        owner_type="PLATFORM", title=payload.title, statement=payload.statement, difficulty=payload.difficulty,
        language=payload.language, entrypoint=payload.entrypoint, starter_code=payload.starter_code,
        reference_solution=payload.reference_solution, default_duration_min=payload.default_duration_min,
        default_token_budget=payload.default_token_budget, rubric_weights=_rubric_or_default(payload.rubric_weights),
    )
    language_variants_module.apply_variants_to_challenge(ch, language_variants_module.variants_from_payload(payload))
    db_ops.create_challenge(db, ch, _tests_from_input(payload), _bug_from_input(payload))
    _audit(db, actor, "CHALLENGE_CREATED", "challenge", ch.id, {"title": ch.title})
    return _detail(db, ch)


def update_challenge(db: Session, actor: CurrentUser, challenge_id: str, payload: ChallengeInput) -> ChallengeDetail:
    from modules import language_variants_module
    ch = db_ops.get_challenge(db, challenge_id)
    if ch is None or ch.owner_type != "PLATFORM":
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
    _audit(db, actor, "CHALLENGE_UPDATED", "challenge", ch.id, {"version": ch.version})
    return _detail(db, ch)


def _run_validation(db: Session, ch: Challenge) -> dict:
    if not (ch.reference_solution or "").strip():
        raise ServiceError("Add a reference solution before validating.", 422)
    from modules import language_module, language_variants_module
    lang = language_module.normalize_language(ch.language)
    tests = [{"id": t.id, "name": t.name, "kind": t.kind, "args": t.args, "expected": t.expected} for t in ch.test_cases]

    if lang == language_module.ANY_LANGUAGE:
        variants = language_variants_module.ensure_variants_for_challenge(ch)
        # Fill missing JS/Java references via AI when possible.
        needs_fill = any(
            not str((variants.get(L) or {}).get("reference_solution") or "").strip()
            for L in ("javascript", "java")
        )
        if needs_fill:
            draft = {
                "title": ch.title, "statement": ch.statement, "difficulty": ch.difficulty, "language": ch.language,
                "entrypoint": ch.entrypoint, "starter_code": ch.starter_code, "reference_solution": ch.reference_solution,
                "test_cases": [
                    {"kind": t.kind, "name": t.name, "args": t.args, "expected": t.expected, "weight": t.weight}
                    for t in sorted(ch.test_cases, key=lambda x: x.order_index)
                ],
                "bug": (
                    {"title": ch.bug.title, "description": ch.bug.description, "buggy_code": ch.bug.buggy_code, "hint": ch.bug.hint}
                    if ch.bug else None
                ),
                "language_variants": variants,
            }
            filled, _ = ai_module.ensure_language_variants_on_draft(draft)
            variants = filled.get("language_variants") or variants
            language_variants_module.apply_variants_to_challenge(ch, variants)
            db_ops.save(db, ch)
        report = execution_module.validate_language_variants(tests=tests, variants=variants)
        # Also keep a python-shaped summary at the top level for existing UI.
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


def validate_challenge(db: Session, actor: CurrentUser, challenge_id: str) -> ChallengeDetail:
    ch = db_ops.get_challenge(db, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    report = _run_validation(db, ch)
    _audit(db, actor, "CHALLENGE_VALIDATED", "challenge", ch.id, {"ok": report["ok"]})
    return _detail(db, ch)


def fix_challenge_with_ai(db: Session, actor: CurrentUser, challenge_id: str) -> ChallengeFixResponse:
    ch = db_ops.get_challenge(db, challenge_id)
    if ch is None or ch.owner_type != "PLATFORM":
        raise ServiceError("Challenge not found.", 404)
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
    from modules import language_variants_module
    try:
        for attempt in range(3):
            current = {
                "title": ch.title, "statement": ch.statement, "difficulty": ch.difficulty, "language": ch.language,
                "entrypoint": ch.entrypoint, "starter_code": ch.starter_code, "reference_solution": ch.reference_solution,
                "default_duration_min": ch.default_duration_min, "default_token_budget": ch.default_token_budget,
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
            try:
                draft, fix_summary, result = ai_module.repair_challenge(current=current, validation_report=active_report)
            except ValueError as exc:
                last_error = str(exc)
                logger.warning("AI repair attempt %s failed for platform challenge %s: %s", attempt + 1, challenge_id, exc)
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
            # Re-generate JS/Java after python repair when language=any.
            draft, _ = ai_module.ensure_language_variants_on_draft(draft)
            payload = ChallengeInput(**draft)
            was_published = ch.status == "PUBLISHED"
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
        logger.exception("Unexpected platform challenge fix failure for %s", challenge_id)
        raise ServiceError("Could not AI-fix this challenge right now. Edit manually or try again.", 503) from exc

    if not summaries and last_error:
        raise ServiceError(last_error, 422)

    db_ops.add_ledger(
        db,
        TokenLedger(
            org_id="PLATFORM",
            mode="MANAGED",
            purpose="CHALLENGE_FIX",
            input_tokens=total_in,
            output_tokens=total_out,
            cached_tokens=total_cached,
            reasoning_tokens=total_reason,
            cost_usd=ai_module.estimate_cost_usd(total_in, total_out),
        ),
    )
    fix_summary = " ".join(summaries) if summaries else (last_error or "No changes applied.")
    _audit(db, actor, "CHALLENGE_AI_FIXED", "challenge", ch.id, {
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
        challenge=_detail(db, ch),
        fix_summary=fix_summary,
        provider=provider,
        usage={
            "input_tokens": total_in, "output_tokens": total_out,
            "cached_tokens": total_cached, "reasoning_tokens": total_reason,
            "latency_ms": total_lat,
            "cost_usd": ai_module.estimate_cost_usd(total_in, total_out),
        },
        validation_ok=bool(new_report.get("ok")),
        note=note,
    )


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


def _apply_ai_patch_to_challenge(db: Session, ch: Challenge, patch: dict) -> None:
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
    ch = db_ops.get_challenge(db, challenge_id)
    if ch is None or ch.owner_type != "PLATFORM":
        raise ServiceError("Challenge not found.", 404)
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
        )
    except Exception as exc:
        logger.exception("Platform challenge fix chat failed for %s", challenge_id)
        raise ServiceError("Could not chat-fix this challenge right now. Try again.", 503) from exc

    db_ops.add_ledger(
        db,
        TokenLedger(
            org_id="PLATFORM",
            mode="MANAGED",
            purpose="CHALLENGE_FIX",
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cached_tokens=result.cached_tokens,
            reasoning_tokens=result.reasoning_tokens,
            cost_usd=ai_module.estimate_cost_usd(result.input_tokens, result.output_tokens),
        ),
    )
    applied = False
    if payload.apply and chat.get("apply_changes") and isinstance(chat.get("patch"), dict):
        _apply_ai_patch_to_challenge(db, ch, chat["patch"])
        report = _run_validation(db, ch)
        applied = True
        _audit(db, actor, "CHALLENGE_AI_CHAT_FIXED", "challenge", ch.id, {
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
            "cost_usd": ai_module.estimate_cost_usd(result.input_tokens, result.output_tokens),
        },
        challenge=_detail(db, ch),
        note=note,
    )


def publish_challenge(db: Session, actor: CurrentUser, challenge_id: str) -> ChallengeDetail:
    ch = db_ops.get_challenge(db, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    if not (ch.validation_report and ch.validation_report.get("ok")):
        raise ServiceError("Validate the challenge successfully before publishing.", 422)
    pub, _, dbg = _counts(ch)
    if pub == 0 or dbg == 0 or ch.bug is None:
        raise ServiceError("A publishable challenge needs public tests, debug tests and a bug definition.", 422)
    ch.status = "PUBLISHED"
    db_ops.save(db, ch)
    # Org visibility is opt-in via assign/unassign checkboxes — do not auto-assign every org.
    _audit(db, actor, "CHALLENGE_PUBLISHED", "challenge", ch.id, {"version": ch.version})
    return _detail(db, ch)


def assign_challenge(db: Session, actor: CurrentUser, challenge_id: str, org_id: str) -> ChallengeDetail:
    ch = db_ops.get_challenge(db, challenge_id)
    if ch is None or ch.owner_type != "PLATFORM":
        raise ServiceError("Challenge not found.", 404)
    if ch.status != "PUBLISHED":
        raise ServiceError("Only published challenges can be assigned.", 422)
    if db_ops.get_organization(db, org_id) is None:
        raise ServiceError("Organisation not found.", 404)
    if db_ops.get_assignment(db, challenge_id, org_id) is None:
        db_ops.add_assignment(db, ChallengeAssignment(challenge_id=challenge_id, org_id=org_id, assigned_by=actor.id))
        _audit(db, actor, "CHALLENGE_ASSIGNED", "challenge", challenge_id, {"org_id": org_id}, org_id)
    return _detail(db, ch)


def unassign_challenge(db: Session, actor: CurrentUser, challenge_id: str, org_id: str) -> ChallengeDetail:
    ch = db_ops.get_challenge(db, challenge_id)
    if ch is None:
        raise ServiceError("Challenge not found.", 404)
    assignment = db_ops.get_assignment(db, challenge_id, org_id)
    if assignment:
        db_ops.remove_assignment(db, assignment)
        _audit(db, actor, "CHALLENGE_UNASSIGNED", "challenge", challenge_id, {"org_id": org_id}, org_id)
    return _detail(db, ch)


# ---- AI connection -------------------------------------------------------------
def _mask(value: str) -> str:
    if not value:
        return ""
    return re.sub(r"https?://([^./]{3})[^./]*", r"https://\1****", value)


def ai_connection_status(db: Session) -> AiConnectionResponse:
    conn = db_ops.get_platform_connection(db)
    ai = settings.ai
    return AiConnectionResponse(
        provider="azure" if ai_module.azure_configured() else "mock", configured=ai_module.azure_configured(),
        endpoint_masked=_mask(ai.endpoint), deployment=ai.deployment, api_mode=ai.api_mode,
        status=conn.status if conn else "UNTESTED", last_tested_at=conn.last_tested_at if conn else None,
        last_test_result=conn.last_test_result if conn else None,
    )


def test_ai_connection(db: Session, actor: CurrentUser) -> AiConnectionResponse:
    conn = db_ops.get_platform_connection(db)
    result = ai_module.generate("connection_test", ai_module.PROMPTS["connection_test"], [{"role": "user", "content": "ping"}], max_output_tokens=64)
    ok = result.error is None and "pong" in result.text.lower()
    payload = {"ok": ok, "provider": result.provider, "model": result.model, "latency_ms": result.latency_ms,
               "input_tokens": result.input_tokens, "output_tokens": result.output_tokens, "reply": result.text[:80], "error": result.error}
    if conn:
        conn.status = "OK" if ok else "FAILED"
        conn.last_tested_at = datetime.now(timezone.utc).replace(tzinfo=None)
        conn.last_test_result = payload
        db_ops.save(db, conn)
    db_ops.add_ledger(db, TokenLedger(org_id="PLATFORM", purpose="CONNECTION_TEST", input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                                      cached_tokens=result.cached_tokens, reasoning_tokens=result.reasoning_tokens,
                                      cost_usd=ai_module.estimate_cost_usd(result.input_tokens, result.output_tokens)))
    _audit(db, actor, "AI_CONNECTION_TESTED", "ai_connection", conn.id if conn else "", payload)
    return ai_connection_status(db)


# ---- Analytics -----------------------------------------------------------------
def analytics(db: Session) -> PlatformAnalytics:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    orgs = db_ops.list_organizations(db)
    tokens = db_ops.tokens_by_org_since(db, _month_start())
    candidates = db_ops.count_candidates_by_org(db)
    assessments = db_ops.count_assessments_by_org(db)
    avg_scores = db_ops.avg_score_by_org(db)
    total, live = db_ops.count_sessions(db)
    by_org = []
    for o in orgs:
        t = tokens.get(o.id, {})
        quota = o.entitlement.monthly_token_quota if o.entitlement else 0
        managed_tok = t.get("managed_tokens", 0) if o.ai_mode == AI_MODE_MANAGED else 0
        # Super Admin only meters Hexaware-managed usage; BYOM stays on the org analytics page.
        cost = round(t.get("cost_usd", 0.0), 4) if o.ai_mode == AI_MODE_MANAGED else 0.0
        by_org.append({
            "org_id": o.id, "name": o.name, "ai_mode": o.ai_mode, "status": o.status,
            "tokens": managed_tok, "managed_tokens": managed_tok, "byom_tokens": 0,
            "cost_usd": cost, "quota": quota if o.ai_mode == AI_MODE_MANAGED else 0,
            "quota_used_pct": round(100 * managed_tok / quota, 2) if (o.ai_mode == AI_MODE_MANAGED and quota) else 0,
            "candidates": candidates.get(o.id, 0), "assessments": assessments.get(o.id, 0), "avg_score": avg_scores.get(o.id),
        })
    managed_rows = [b for b in by_org if b["ai_mode"] == AI_MODE_MANAGED]
    return PlatformAnalytics(
        organizations=len(orgs), active_assessments=db_ops.count_active_assessments(db, now), sessions_total=total, sessions_live=live,
        tokens_month=sum(b["tokens"] for b in managed_rows),
        cost_month_usd=round(sum(b["cost_usd"] for b in managed_rows), 4),
        by_org=by_org, policy=settings.platform_policy.model_dump(),
    )


def audit_log(db: Session, limit: int = 100) -> list[dict]:
    return [{"id": a.id, "actor_id": a.actor_id, "actor_role": a.actor_role, "org_id": a.org_id, "action": a.action,
             "target_type": a.target_type, "target_id": a.target_id, "meta": a.meta, "created_at": a.created_at}
            for a in db_ops.list_audit(db, limit)]


# ---- Managed-AI analytics ------------------------------------------------------
def _mask_email(email: str | None, name: str | None = None) -> str:
    """Privacy-preserving label: 'jo***@example.com'. Never the full local part."""
    if not email or "@" not in email:
        return name or "Candidate"
    local, _, domain = email.partition("@")
    head = local[:2] if len(local) > 2 else local[:1]
    return f"{head}***@{domain}"


def managed_ai_analytics(db: Session) -> ManagedAiAnalytics:
    """Usage of the Hexaware-managed AI that the platform provides to organisations.

    Deliberately scoped to MANAGED orgs: BYOM organisations run on their own
    model and key, so Hexaware does not meter or bill their consumption here
    (those orgs see usage on their own admin analytics page).

    Also surfaces Super Admin (platform) Hexaware usage for challenge authoring.
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    since = _month_start()
    orgs = db_ops.list_organizations(db)
    managed = [o for o in orgs if o.ai_mode == AI_MODE_MANAGED]
    byom_count = sum(1 for o in orgs if o.ai_mode != AI_MODE_MANAGED)
    managed_ids = [o.id for o in managed]

    usage = db_ops.managed_usage_by_org(db, since, managed_ids)
    served = db_ops.managed_candidates_served_by_org(db, since, managed_ids)
    avg_scores = db_ops.avg_score_by_org(db)
    purpose_rows = db_ops.managed_usage_by_purpose(db, since, managed_ids)
    candidate_rows = db_ops.managed_usage_by_candidate(db, since, managed_ids, limit=12)
    daily_rows = db_ops.managed_usage_daily(db, since, managed_ids)
    tokens_saved = db_ops.managed_tokens_saved(db, since, managed_ids)
    platform_raw = db_ops.platform_managed_usage(db, since)

    by_org: list[ManagedOrgUsage] = []
    total_tokens = total_requests = total_cached = total_quota = 0
    total_cost = 0.0
    for o in managed:
        u = usage.get(o.id, {})
        tok, cost, req = u.get("tokens", 0), u.get("cost_usd", 0.0), u.get("requests", 0)
        admin_tokens = u.get("admin_tokens", 0)
        candidate_tokens = u.get("candidate_tokens", max(0, tok - admin_tokens))
        served_count = served.get(o.id, 0)
        quota = o.entitlement.monthly_token_quota if o.entitlement else 0
        total_tokens += tok
        total_cost += cost
        total_requests += req
        total_cached += u.get("cached", 0)
        total_quota += quota
        by_org.append(ManagedOrgUsage(
            org_id=o.id, name=o.name, status=o.status, tokens=tok,
            candidate_tokens=candidate_tokens, admin_tokens=admin_tokens,
            cost_usd=round(cost, 4), requests=req,
            quota=quota, quota_used_pct=round(100 * tok / quota, 2) if quota else 0.0,
            candidates_served=served_count,
            avg_tokens_per_candidate=(candidate_tokens // served_count if served_count else 0),
            avg_score=avg_scores.get(o.id),
        ))
    by_org.sort(key=lambda x: x.tokens, reverse=True)

    # Include platform Hexaware usage in the overall metered total (not against org quotas).
    platform_tokens = platform_raw.get("tokens", 0)
    platform_cost = platform_raw.get("cost_usd", 0.0)
    platform_requests = platform_raw.get("requests", 0)

    candidates_total = sum(served.values())
    summary = ManagedUsageSummary(
        managed_orgs=len(managed), byom_orgs=byom_count,
        tokens_month=total_tokens + platform_tokens, cost_month_usd=round(total_cost + platform_cost, 4),
        candidates_served=candidates_total,
        avg_tokens_per_candidate=(total_tokens // candidates_total if candidates_total else 0),
        requests=total_requests + platform_requests, cached_tokens=total_cached, tokens_saved=tokens_saved,
        quota_total=total_quota, quota_used_pct=round(100 * total_tokens / total_quota, 2) if total_quota else 0.0,
    )

    by_purpose = [
        ManagedPurposeUsage(
            purpose=r["purpose"], tokens=r["tokens"], cost_usd=round(r["cost_usd"], 4), requests=r["requests"],
            share_pct=round(100 * r["tokens"] / total_tokens, 1) if total_tokens else 0.0,
        )
        for r in sorted(purpose_rows, key=lambda x: x["tokens"], reverse=True)
    ]

    top_candidates = [
        ManagedCandidateUsage(
            org_name=r["org_name"], candidate_label=_mask_email(r["candidate_email"], r["candidate_name"]),
            tokens=r["tokens"], cost_usd=round(r["cost_usd"], 4), sessions=r["sessions"], requests=r["requests"],
            avg_tokens_per_session=(r["tokens"] // r["sessions"] if r["sessions"] else 0),
        )
        for r in candidate_rows
    ]

    daily = [ManagedDailyPoint(day=d["day"], tokens=d["tokens"], cost_usd=round(d["cost_usd"], 4)) for d in daily_rows]

    platform_usage = PlatformHexawareUsage(
        tokens=platform_tokens,
        cost_usd=round(platform_cost, 4),
        requests=platform_requests,
        by_purpose=[
            ManagedPurposeUsage(
                purpose=r["purpose"], tokens=r["tokens"], cost_usd=round(r["cost_usd"], 4),
                requests=r["requests"],
                share_pct=round(100 * r["tokens"] / platform_tokens, 1) if platform_tokens else 0.0,
            )
            for r in sorted(platform_raw.get("by_purpose") or [], key=lambda x: x["tokens"], reverse=True)
        ],
    )

    return ManagedAiAnalytics(
        generated_at=now, window="This month", summary=summary,
        by_org=by_org, by_purpose=by_purpose, top_candidates=top_candidates, daily=daily,
        platform_usage=platform_usage,
    )


def sandbox_status() -> dict:
    """Which runner executes candidate code (Docker container, restricted process, or none) and what it enforces."""
    return sandbox_module.status()
