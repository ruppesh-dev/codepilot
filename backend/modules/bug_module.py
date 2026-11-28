"""Controlled bug injection.

Strategy 1 (reproducible, used now): swap the workspace code for the
challenge's predefined buggy version so every candidate debugs the same bug.
Strategy 2 (AST mutation of the candidate's own code) can be added here later.
"""
from __future__ import annotations


def inject_bug(buggy_code: str, candidate_code: str) -> str:
    """Return the code the candidate will see after the 'regression'."""
    return buggy_code if buggy_code.strip() else candidate_code


def regression_notice(bug_title: str, failing_tests: list[str]) -> str:
    tests = ", ".join(failing_tests) if failing_tests else "the debug tests"
    return (
        "A new program has been loaded in your editor and a regression was reported in it. "
        f"Reported as: \"{bug_title}\". Failing: {tests}. Find and fix the bug, then submit."
    )
