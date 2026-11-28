"""Business rules for custom-created challenges (Super Admin and Org Admin).

Anything the Task and Tests sections of the create form hold is stored as
given in `custom_created_challenges`, tagged with who created it. Org Admins
need the `allow_org_challenges` entitlement, the same plan rule that already
governs their private challenges.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from db_operations import custom_challenge_db_operations as db_ops
from db_operations.models import (
    CREATED_BY_ORG_ADMIN,
    CREATED_BY_SUPER_ADMIN,
    AuditLog,
    CustomCreatedChallenge,
)
from schemas.auth_schema import CurrentUser
from schemas.custom_challenge_schema import (
    CustomChallengeDetail,
    CustomChallengeInput,
    CustomChallengeSummary,
)
from services.errors import ServiceError

logger = logging.getLogger(__name__)


def _editable(challenge: CustomCreatedChallenge, actor: CurrentUser) -> bool:
    if actor.role == CREATED_BY_SUPER_ADMIN:
        return challenge.created_by == CREATED_BY_SUPER_ADMIN
    return challenge.created_by == CREATED_BY_ORG_ADMIN and challenge.org_id == actor.org_id


def _summary_fields(challenge: CustomCreatedChallenge, creator_name: str | None, actor: CurrentUser) -> dict:
    tests = challenge.test_cases or []
    return {
        "id": challenge.id,
        "title": challenge.title,
        "entrypoint": challenge.entrypoint,
        "difficulty": challenge.difficulty,
        "language": challenge.language,
        "default_duration_min": challenge.default_duration_min,
        "default_token_budget": challenge.default_token_budget,
        "created_by": challenge.created_by,
        "created_by_name": creator_name,
        "org_id": challenge.org_id,
        "public_tests": sum(1 for t in tests if t.get("kind") == "PUBLIC"),
        "hidden_tests": sum(1 for t in tests if t.get("kind") == "HIDDEN"),
        "editable": _editable(challenge, actor),
        "created_at": challenge.created_at,
        "updated_at": challenge.updated_at,
    }


def _summary(challenge: CustomCreatedChallenge, creator_name: str | None, actor: CurrentUser) -> CustomChallengeSummary:
    return CustomChallengeSummary(**_summary_fields(challenge, creator_name, actor))


def _detail(challenge: CustomCreatedChallenge, creator_name: str | None, actor: CurrentUser) -> CustomChallengeDetail:
    return CustomChallengeDetail(
        **_summary_fields(challenge, creator_name, actor),
        statement=challenge.statement,
        starter_code=challenge.starter_code,
        test_cases=challenge.test_cases or [],
    )


def _audit(db: Session, actor: CurrentUser, action: str, challenge_id: str, meta: dict | None = None) -> None:
    db_ops.add_audit(
        db,
        AuditLog(
            actor_id=actor.id,
            actor_role=actor.role,
            org_id=actor.org_id,
            action=action,
            target_type="custom_challenge",
            target_id=challenge_id,
            meta=meta or {},
        ),
    )


def _require_authoring_rights(db: Session, actor: CurrentUser) -> None:
    if actor.role == CREATED_BY_ORG_ADMIN and not (
        actor.org_id and db_ops.org_allows_custom_challenges(db, actor.org_id)
    ):
        raise ServiceError("Your plan does not include creating or editing private challenges.", 403)


def _validate_payload(payload: CustomChallengeInput) -> None:
    names = [t.name.strip().lower() for t in payload.test_cases]
    if len(set(names)) != len(names):
        raise ServiceError("Test names must be unique within a challenge.", 422)


def _apply(challenge: CustomCreatedChallenge, payload: CustomChallengeInput) -> None:
    challenge.title = payload.title
    challenge.entrypoint = payload.entrypoint
    challenge.difficulty = payload.difficulty
    challenge.language = payload.language
    challenge.default_duration_min = payload.default_duration_min
    challenge.default_token_budget = payload.default_token_budget
    challenge.statement = payload.statement
    challenge.starter_code = payload.starter_code
    challenge.test_cases = [t.model_dump() for t in payload.test_cases]


def _load_visible(db: Session, actor: CurrentUser, challenge_id: str) -> tuple[CustomCreatedChallenge, str | None]:
    found = db_ops.get_visible(db, challenge_id, actor.role, actor.org_id)
    if found is None:
        raise ServiceError("Challenge not found.", 404)
    return found


def _load_editable(db: Session, actor: CurrentUser, challenge_id: str) -> CustomCreatedChallenge:
    challenge, _ = _load_visible(db, actor, challenge_id)
    if not _editable(challenge, actor):
        raise ServiceError("You can only change challenges created by your own role.", 403)
    return challenge


def list_challenges(db: Session, actor: CurrentUser) -> list[CustomChallengeSummary]:
    return [_summary(c, name, actor) for c, name in db_ops.list_visible(db, actor.role, actor.org_id)]


def get_challenge(db: Session, actor: CurrentUser, challenge_id: str) -> CustomChallengeDetail:
    challenge, name = _load_visible(db, actor, challenge_id)
    return _detail(challenge, name, actor)


def create_challenge(db: Session, actor: CurrentUser, payload: CustomChallengeInput) -> CustomChallengeDetail:
    _require_authoring_rights(db, actor)
    _validate_payload(payload)
    challenge = CustomCreatedChallenge(
        created_by=actor.role,
        created_by_user_id=actor.id,
        org_id=actor.org_id if actor.role == CREATED_BY_ORG_ADMIN else None,
    )
    _apply(challenge, payload)
    db_ops.save(db, challenge)
    _audit(db, actor, "CUSTOM_CHALLENGE_CREATED", challenge.id, {"title": challenge.title})
    logger.info("Custom challenge %s created by %s (%s)", challenge.id, actor.id, actor.role)
    return get_challenge(db, actor, challenge.id)


def update_challenge(
    db: Session, actor: CurrentUser, challenge_id: str, payload: CustomChallengeInput
) -> CustomChallengeDetail:
    _require_authoring_rights(db, actor)
    challenge = _load_editable(db, actor, challenge_id)
    _validate_payload(payload)
    _apply(challenge, payload)
    db_ops.save(db, challenge)
    _audit(db, actor, "CUSTOM_CHALLENGE_UPDATED", challenge.id, {"title": challenge.title})
    return get_challenge(db, actor, challenge.id)


def delete_challenge(db: Session, actor: CurrentUser, challenge_id: str) -> dict:
    _require_authoring_rights(db, actor)
    challenge = _load_editable(db, actor, challenge_id)
    title = challenge.title
    db_ops.delete(db, challenge)
    _audit(db, actor, "CUSTOM_CHALLENGE_DELETED", challenge_id, {"title": title})
    return {"deleted": challenge_id}
