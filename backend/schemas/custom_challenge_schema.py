"""Request/response contracts for custom-created challenges.

The create form has two sections, Task and Tests. Both are deliberately
free-form: `entrypoint` is any text (function, class method, class, command)
and each test's `input`/`output` is raw text in any notation.
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

# Trimmed, non-empty text. Built-in constraints (not custom validators) so
# failures stay JSON-serialisable in the app's 422 handler.
Name120 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Title200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
Entry200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class CustomTest(BaseModel):
    kind: str = Field(default="PUBLIC", pattern="^(PUBLIC|HIDDEN)$")
    name: Name120
    input: str = Field(default="", max_length=50_000)
    output: str = Field(default="", max_length=50_000)


class CustomChallengeInput(BaseModel):
    # Task section
    title: Title200
    entrypoint: Entry200
    difficulty: str = Field(default="MEDIUM", pattern="^(EASY|MEDIUM|HARD)$")
    language: str = Field(default="python", pattern="^(python|javascript|java|any)$")
    default_duration_min: int = Field(default=90, gt=0)
    default_token_budget: int = Field(default=20000, gt=0)
    statement: str = Field(min_length=10, max_length=50_000)
    starter_code: str = Field(default="", max_length=50_000)
    # Tests section
    test_cases: list[CustomTest] = Field(min_length=1, max_length=200)


class CustomChallengeSummary(BaseModel):
    id: str
    title: str
    entrypoint: str
    difficulty: str
    language: str
    default_duration_min: int
    default_token_budget: int
    created_by: str  # SUPER_ADMIN | ORG_ADMIN
    created_by_name: str | None = None
    org_id: str | None = None
    public_tests: int
    hidden_tests: int
    editable: bool  # may the calling user edit/delete it
    created_at: datetime
    updated_at: datetime


class CustomChallengeDetail(CustomChallengeSummary):
    statement: str
    starter_code: str
    test_cases: list[CustomTest]
