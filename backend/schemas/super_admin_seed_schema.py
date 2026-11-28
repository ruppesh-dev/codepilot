"""Response contracts for the "generally available" challenges (seed table)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class AvailableTest(BaseModel):
    """One dataset test. `input`/`output` are the original text; `args`,
    `arg_names` and `expected` are a best-effort parse (`parsed` says whether
    both sides parsed cleanly)."""

    kind: str  # PUBLIC | HIDDEN
    name: str
    input: str
    output: str
    args: list[Any] | None = None
    arg_names: list[str] | None = None
    expected: Any | None = None
    parsed: bool = False


class AvailableChallengeSummary(BaseModel):
    id: str
    task_id: str
    question_id: int
    title: str
    difficulty: str  # EASY | MEDIUM | HARD
    tags: list[str]
    language: str
    entrypoint: str
    split: str
    test_count: int


class AvailableChallengeDetail(AvailableChallengeSummary):
    statement: str
    starter_code: str
    tests: list[AvailableTest]


class AvailableChallengePage(BaseModel):
    items: list[AvailableChallengeSummary]
    total: int
    limit: int
    offset: int


class TagCount(BaseModel):
    tag: str
    count: int


class AvailableChallengeFilters(BaseModel):
    total: int
    difficulties: list[str]
    tags: list[TagCount]
