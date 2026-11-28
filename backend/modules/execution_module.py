"""Isolated code execution: runs candidate code against test cases and compares the results.

The untrusted code runs in a sandbox (modules/sandbox_module.py: Docker when available, otherwise a restricted process).
The sandbox receives test INPUTS only; the comparison with the expected answers happens HERE, on the trusted side, so a
candidate's code can never read or hard-code the hidden tests' answers.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from modules import sandbox_module

logger = logging.getLogger(__name__)


def _normalise(value):
    """Compare lists and tuples alike, sets as sorted lists, dict keys as strings (same rule the worker applies)."""
    if isinstance(value, (tuple, list)):
        return [_normalise(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _normalise(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        try:
            return sorted(_normalise(v) for v in value)
        except TypeError:
            return [_normalise(v) for v in value]
    return value


@dataclass
class ExecutionSummary:
    results: list[dict] = field(default_factory=list)
    load_error: str | None = None
    public_pass: int = 0
    public_total: int = 0
    hidden_pass: int = 0
    hidden_total: int = 0
    debug_pass: int = 0
    debug_total: int = 0
    runtime_error: str | None = None

    def counts(self) -> dict:
        return {
            "public_pass": self.public_pass, "public_total": self.public_total,
            "hidden_pass": self.hidden_pass, "hidden_total": self.hidden_total,
            "debug_pass": self.debug_pass, "debug_total": self.debug_total,
        }

    @property
    def all_public_pass(self) -> bool:
        return self.public_total > 0 and self.public_pass == self.public_total

    @property
    def all_debug_pass(self) -> bool:
        return self.debug_total > 0 and self.debug_pass == self.debug_total


def run_tests(code: str, entrypoint: str, tests: list[dict]) -> ExecutionSummary:
    """tests: [{"id","name","kind","args","expected"}] with kind in PUBLIC|HIDDEN|DEBUG."""
    summary = ExecutionSummary()
    for t in tests:
        kind = t.get("kind")
        if kind == "PUBLIC":
            summary.public_total += 1
        elif kind == "HIDDEN":
            summary.hidden_total += 1
        elif kind == "DEBUG":
            summary.debug_total += 1

    if not tests:
        return summary

    # Index by position: test ids can repeat or be missing in ad-hoc calls (e.g. admin validation).
    calls = [{"id": i, "args": t.get("args", [])} for i, t in enumerate(tests)]
    payload, runtime_error = sandbox_module.run(code, entrypoint, calls)  # NB: no expected values are sent
    if payload is None:
        summary.runtime_error = runtime_error
        summary.results = [
            {"id": t.get("id"), "name": t.get("name"), "kind": t.get("kind"), "passed": False,
             "expected": t.get("expected"), "actual": None, "error": runtime_error}
            for t in tests
        ]
        logger.warning("Execution failed: %s", runtime_error)
        return summary

    summary.load_error = payload.get("load_error")
    by_index = {r.get("id"): r for r in payload.get("results", [])}
    for i, t in enumerate(tests):
        r = by_index.get(i, {})
        ok = bool(r.get("ok"))
        actual = r.get("value") if ok else None
        entry = {"id": t.get("id"), "name": t.get("name"), "kind": t.get("kind"),
                 "passed": ok and _normalise(actual) == _normalise(t.get("expected")),
                 "expected": t.get("expected"), "actual": actual, "error": None if ok else (r.get("error") or "No result returned")}
        summary.results.append(entry)
        if not entry["passed"]:
            continue
        kind = t.get("kind")
        if kind == "PUBLIC":
            summary.public_pass += 1
        elif kind == "HIDDEN":
            summary.hidden_pass += 1
        elif kind == "DEBUG":
            summary.debug_pass += 1
    return summary


def explain_validation_failures(report: dict) -> list[str]:
    """Human-readable reasons/fix hints derived from a validation report."""
    reasons: list[str] = []
    if report.get("ok"):
        return reasons
    ref = report.get("reference") or {}
    bug = report.get("bug")
    if ref.get("runtime_error"):
        reasons.append(f"Reference solution crashed or timed out: {ref['runtime_error']}")
    failed = ref.get("failed") or []
    if failed:
        reasons.append(
            f"Reference solution failed tests: {', '.join(failed)}. "
            "Fix reference_solution and/or those tests' args/expected values so the correct solution passes every test."
        )
    elif not ref.get("ok", True) and not ref.get("runtime_error"):
        reasons.append("Reference solution must pass all PUBLIC, HIDDEN and DEBUG tests.")
    if bug is None:
        reasons.append("No buggy code is defined yet. Add a subtle bug that still passes PUBLIC tests but fails ≥1 DEBUG test.")
    else:
        if not bug.get("public_still_pass"):
            reasons.append(
                "Buggy code breaks PUBLIC tests (public still pass: no). "
                "Soften buggy_code so every PUBLIC test still passes — candidates must not see a broken workspace at injection."
            )
        if not (bug.get("failing_debug_tests") or []):
            reasons.append(
                "Buggy code does not fail any DEBUG test. "
                "Introduce a subtle regression that only DEBUG cases catch (e.g. an edge case PUBLIC does not cover)."
            )
    if not reasons:
        reasons.append("Validation failed. Review reference_solution, tests and buggy_code against the criteria.")
    return reasons


def validate_challenge(reference_code: str, buggy_code: str | None, entrypoint: str, tests: list[dict]) -> dict:
    """Admin-side validation: reference must pass everything; bug must fail at least one DEBUG test."""
    ref = run_tests(reference_code, entrypoint, tests)
    report: dict = {
        "reference": {**ref.counts(), "runtime_error": ref.runtime_error,
                       "failed": [r["name"] for r in ref.results if not r.get("passed")]},
        "bug": None,
        "ok": False,
    }
    ref_ok = (
        ref.runtime_error is None
        and ref.public_pass == ref.public_total
        and ref.hidden_pass == ref.hidden_total
        and ref.debug_pass == ref.debug_total
    )
    bug_ok = True
    if buggy_code:
        bug = run_tests(buggy_code, entrypoint, tests)
        failing_debug = [r["name"] for r in bug.results if r.get("kind") == "DEBUG" and not r.get("passed")]
        bug_ok = len(failing_debug) > 0 and bug.public_pass == bug.public_total
        # Include which PUBLIC tests the bug broke to guide AI/admin fixes.
        bug_failed_public = [r["name"] for r in bug.results if r.get("kind") == "PUBLIC" and not r.get("passed")]
        report["bug"] = {
            **bug.counts(),
            "failing_debug_tests": failing_debug,
            "failed_public_tests": bug_failed_public,
            "public_still_pass": bug.public_pass == bug.public_total,
            "ok": bug_ok,
            "runtime_error": bug.runtime_error,
        }
    else:
        report["bug"] = None
    report["ok"] = ref_ok and bug_ok
    report["reference"]["ok"] = ref_ok
    report["reasons"] = explain_validation_failures(report)
    return report
