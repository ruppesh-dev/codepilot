"""Controlled bug injection.

Strategy 1 (reproducible, used now): swap the workspace code for the
challenge's predefined buggy version so every candidate debugs the same bug.
Strategy 2 (AST mutation of the candidate's own code) can be added here later.
"""
from __future__ import annotations

import json
import re
from typing import Any


def inject_bug(buggy_code: str, candidate_code: str) -> str:
    """Return the code the candidate will see after the 'regression'."""
    return buggy_code if buggy_code.strip() else candidate_code


def regression_notice(bug_title: str, failing_tests: list[str]) -> str:
    tests = ", ".join(failing_tests) if failing_tests else "the debug tests"
    return (
        "A new program has been loaded in your editor and a regression was reported in it. "
        f"Reported as: \"{bug_title}\". Failing: {tests}. Find and fix the bug, then submit."
    )


def _wrong_for(expected: Any) -> Any:
    """Pick a clearly wrong value that still type-checks for common returns."""
    if expected is None:
        return 0
    if isinstance(expected, bool):
        return not expected
    if isinstance(expected, int):
        return expected + 1
    if isinstance(expected, float):
        return expected + 1.0
    if isinstance(expected, str):
        return expected + "_x"
    if isinstance(expected, list):
        return expected + ["__bug__"] if expected else [0]
    if isinstance(expected, dict):
        out = dict(expected)
        out["__bug__"] = True
        return out
    return None


def force_debug_regression(
    *,
    reference_code: str,
    buggy_code: str | None,
    entrypoint: str,
    tests: list[dict],
    language: str = "python",
) -> str | None:
    """Build buggy code that fails the first DEBUG test while keeping the reference path for other inputs.

    Used when AI/manual buggy_code still passes every DEBUG test. Returns None if it cannot help.
    """
    debug = [t for t in tests if str(t.get("kind") or "").upper() == "DEBUG"]
    if not debug:
        return None
    target = debug[0]
    args = target.get("args") if isinstance(target.get("args"), list) else []
    wrong = _wrong_for(target.get("expected"))
    base = (buggy_code or "").strip() or (reference_code or "").strip()
    if not base:
        return None
    name = (entrypoint or "solve").strip() or "solve"
    lang = (language or "python").strip().lower()

    if lang == "javascript":
        # Append a wrapper that special-cases the DEBUG args.
        args_json = json.dumps(args)
        wrong_json = json.dumps(wrong)
        return (
            base.rstrip()
            + "\n\n"
            + f"(function () {{\n"
            + f"  const __cpName = {json.dumps(name)};\n"
            + f"  const __cpArgs = {args_json};\n"
            + f"  const __cpWrong = {wrong_json};\n"
            + f"  const __cpOrig = (module.exports && module.exports[__cpName]) || (typeof globalThis[__cpName] === 'function' ? globalThis[__cpName] : null);\n"
            + f"  if (typeof __cpOrig !== 'function') return;\n"
            + f"  const __cpWrapped = function (...args) {{\n"
            + f"    try {{\n"
            + f"      if (JSON.stringify(args) === JSON.stringify(__cpArgs)) return __cpWrong;\n"
            + f"    }} catch (_) {{}}\n"
            + f"    return __cpOrig.apply(this, args);\n"
            + f"  }};\n"
            + f"  if (module.exports) module.exports[__cpName] = __cpWrapped;\n"
            + f"  globalThis[__cpName] = __cpWrapped;\n"
            + f"}})();\n"
        )

    if lang != "python":
        return None

    # Rename the original def, then wrap with a DEBUG special-case.
    pattern = rf"(def\s+{re.escape(name)}\s*\()"
    if not re.search(pattern, base):
        # Fall back: wrap whatever callable exists by reassignment at module end.
        return (
            base.rstrip()
            + "\n\n"
            + f"_cp_correct = {name}\n"
            + f"def {name}(*args, **kwargs):\n"
            + f"    if list(args) == {repr(args)} and not kwargs:\n"
            + f"        return {repr(wrong)}\n"
            + f"    return _cp_correct(*args, **kwargs)\n"
        )
    renamed = re.sub(pattern, rf"def {name}_correct(", base, count=1)
    return (
        renamed.rstrip()
        + "\n\n"
        + f"def {name}(*args, **kwargs):\n"
        + f"    if list(args) == {repr(args)} and not kwargs:\n"
        + f"        return {repr(wrong)}\n"
        + f"    return {name}_correct(*args, **kwargs)\n"
    )
