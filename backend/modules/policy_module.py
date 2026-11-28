"""Policy inheritance: platform policy caps org entitlements, which cap
assessment settings. The strictest value always wins."""
from __future__ import annotations

from dataclasses import dataclass

from config.config import settings


@dataclass(frozen=True)
class Limits:
    max_tokens_per_session: int
    max_duration_min: int
    max_candidates: int
    monthly_token_quota: int


def platform_limits() -> Limits:
    pol = settings.platform_policy
    return Limits(
        max_tokens_per_session=pol.max_tokens_per_session,
        max_duration_min=pol.max_duration_min,
        max_candidates=10_000,
        monthly_token_quota=1_000_000_000,
    )


def effective_org_limits(
    max_tokens_per_session: int,
    max_duration_min: int,
    max_candidates: int,
    monthly_token_quota: int,
) -> Limits:
    """Clamp an organisation's entitlement to the platform policy."""
    plat = platform_limits()
    return Limits(
        max_tokens_per_session=min(max_tokens_per_session, plat.max_tokens_per_session),
        max_duration_min=min(max_duration_min, plat.max_duration_min),
        max_candidates=min(max_candidates, plat.max_candidates),
        monthly_token_quota=min(monthly_token_quota, plat.monthly_token_quota),
    )


def validate_assessment_settings(limits: Limits, token_budget: int, duration_min: int) -> list[str]:
    """Return a list of human-readable violations (empty when valid).

    Assessment duration is not plan-capped — orgs set per-challenge minutes freely.
    """
    problems: list[str] = []
    if token_budget <= 0:
        problems.append("Token budget must be positive.")
    elif token_budget > limits.max_tokens_per_session:
        problems.append(
            f"Token budget {token_budget:,} exceeds your plan limit of {limits.max_tokens_per_session:,} tokens per session."
        )
    if duration_min <= 0:
        problems.append("Duration must be positive.")
    return problems
