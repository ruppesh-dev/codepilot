"""Explainable scoring engine (100 points).

Prompt Quality 40 · Prompt Improvement 10 · Test Cases 30 · Debug Test Cases 20
Every component returns its points AND the evidence behind them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_RUBRIC = {"prompt_quality": 40, "prompt_improvement": 10, "test_cases": 30, "debug_test_cases": 20}

_ACTION_VERBS = ("write", "implement", "create", "fix", "return", "handle", "add", "change", "update", "make", "ensure", "refactor", "debug", "correct")
_IO_WORDS = ("input", "output", "return", "list", "int", "string", "dict", "tuple", "none", "empty", "format", "type", "sorted", "order", "o(")
_EDGE_WORDS = ("edge", "empty", "null", "none", "negative", "duplicate", "overlap", "single", "large", "boundary", "unsorted", "zero", "invalid", "test", "expected", "fails", "failing", "error")
_FUNC_RE = re.compile(r"\b[a-z_][a-z0-9_]*\s*\(", re.IGNORECASE)


@dataclass
class PromptFacts:
    seq: int
    phase: str
    text: str
    tokens: int
    hints: list[str]
    similarity_to_prev: float
    pass_rate_after: float | None  # public pass rate of the run that followed this prompt (None if never run)


def assess_prompt(text: str, entrypoint: str, failing_tests_present: bool) -> dict:
    """Heuristic per-prompt rubric (each item 0..1)."""
    lowered = text.lower()
    words = len(lowered.split())
    clarity = 0.0
    if any(v in lowered for v in _ACTION_VERBS):
        clarity += 0.4
    if entrypoint and entrypoint.lower() in lowered or _FUNC_RE.search(text):
        clarity += 0.4
    if "python" in lowered or "def " in lowered:
        clarity += 0.2
    io_constraints = min(1.0, sum(1 for w in _IO_WORDS if w in lowered) * 0.25)
    edge = min(1.0, sum(1 for w in _EDGE_WORDS if w in lowered) * 0.3)
    if failing_tests_present and ("expected" in lowered or "fail" in lowered or "test" in lowered):
        edge = max(edge, 0.8)
    if words <= 60:
        conciseness = 1.0
    elif words <= 120:
        conciseness = 0.7
    elif words <= 200:
        conciseness = 0.4
    else:
        conciseness = 0.15
    if words < 4:
        clarity = min(clarity, 0.2)
    return {"clarity": round(min(clarity, 1.0), 2), "io_constraints": round(io_constraints, 2),
            "edge_cases": round(edge, 2), "conciseness": round(conciseness, 2)}


def score_prompt_quality(prompts: list[PromptFacts], entrypoint: str, judge: dict | None, max_points: int) -> dict:
    """AI-only prompt quality. Test/debug parts stay automated elsewhere; no heuristic fallback here."""
    if not prompts:
        return {"score": 0, "max": max_points, "items": [{"criterion": "No prompts", "earned": 0, "max": max_points, "evidence": "The candidate did not use the AI assistant."}], "judge_used": False}
    weights = {"clarity": 0.28, "io_constraints": 0.28, "edge_cases": 0.22, "conciseness": 0.22}
    labels = {"clarity": "Task clarity (names function, action, language)", "io_constraints": "I/O format & constraints",
              "edge_cases": "Edge cases / references failing tests", "conciseness": "Conciseness"}
    if not judge or not (judge.get("prompts") or []):
        return {"score": 0, "max": max_points, "items": [{"criterion": "AI judge unavailable", "earned": 0, "max": max_points,
                "evidence": "Prompt quality is scored by AI only; the judge could not run for this submission."}],
                "judge_used": False, "per_prompt": []}

    judge_by_seq = {int(j.get("seq", 0)): j for j in judge.get("prompts", []) if isinstance(j, dict)}
    criterion_totals = {k: 0.0 for k in weights}
    scored = 0
    per_prompt = []
    for p in prompts:
        j = judge_by_seq.get(p.seq)
        if not j:
            continue
        facts = {}
        for k in weights:
            raw = j.get(k)
            if isinstance(raw, (int, float)):
                facts[k] = max(0.0, min(1.0, float(raw) / 10.0))
            else:
                facts[k] = 0.0
            criterion_totals[k] += facts[k]
        scored += 1
        per_prompt.append((p, {**facts, "note": j.get("note")}))
    if scored == 0:
        return {"score": 0, "max": max_points, "items": [{"criterion": "AI judge unavailable", "earned": 0, "max": max_points,
                "evidence": "Prompt quality is scored by AI only; no per-prompt judge scores were returned."}],
                "judge_used": False, "per_prompt": []}

    items = []
    total = 0.0
    for k, w in weights.items():
        avg = criterion_totals[k] / scored
        earned = round(avg * w * max_points, 1)
        total += earned
        best = max(per_prompt, key=lambda pf: pf[1][k])
        worst = min(per_prompt, key=lambda pf: pf[1][k])
        evidence = f"AI judge — best: prompt {best[0].seq} ({int(best[1][k]*100)}%). Weakest: prompt {worst[0].seq} ({int(worst[1][k]*100)}%)."
        items.append({"criterion": labels[k], "earned": earned, "max": round(w * max_points, 1), "evidence": evidence})
    return {"score": round(min(total, max_points), 1), "max": max_points, "items": items,
            "per_prompt": [{"seq": p.seq, **facts} for p, facts in per_prompt], "judge_used": True}


def score_prompt_improvement(prompts: list[PromptFacts], max_points: int) -> dict:
    build = [p for p in prompts if p.phase == "BUILD" and p.pass_rate_after is not None]
    if not build:
        return {"score": 0, "max": max_points, "items": [{"criterion": "Iterations", "earned": 0, "max": max_points, "evidence": "No prompt was followed by a test run."}]}
    if len(build) == 1:
        if build[0].pass_rate_after >= 1.0:
            return {"score": max_points, "max": max_points, "items": [{"criterion": "First-time right", "earned": max_points, "max": max_points, "evidence": "All public tests passed after the first prompt."}]}
        return {"score": round(max_points * 0.2, 1), "max": max_points, "items": [{"criterion": "Iterations", "earned": round(max_points * 0.2, 1), "max": max_points, "evidence": "Only one prompt; no refinement observed."}]}

    improving = regressions = targeted = 0
    for prev, cur in zip(build, build[1:]):
        if cur.pass_rate_after > prev.pass_rate_after:
            improving += 1
        elif cur.pass_rate_after < prev.pass_rate_after:
            regressions += 1
        low = cur.text.lower()
        if any(w in low for w in ("test", "expected", "fail", "error", "case", "returns")):
            targeted += 1
    transitions = len(build) - 1
    p_improve = max_points * 0.6 * (improving / transitions)
    p_target = max_points * 0.2 * (targeted / transitions)
    first_pass_idx = next((i for i, p in enumerate(build) if p.pass_rate_after >= 1.0), None)
    if first_pass_idx is None:
        p_conv = 0.0
        conv_ev = "Never reached all public tests passing."
    elif first_pass_idx + 1 <= 3:
        p_conv = max_points * 0.2
        conv_ev = f"All public tests passed by prompt {first_pass_idx + 1}."
    elif first_pass_idx + 1 <= 5:
        p_conv = max_points * 0.1
        conv_ev = f"All public tests passed by prompt {first_pass_idx + 1} (slow convergence)."
    else:
        p_conv = 0.0
        conv_ev = f"Needed {first_pass_idx + 1} prompts to pass all public tests."
    penalty = min(regressions, 2) * (max_points * 0.1)
    total = max(0.0, p_improve + p_target + p_conv - penalty)
    items = [
        {"criterion": "Refinements raised pass rate", "earned": round(p_improve, 1), "max": round(max_points * 0.6, 1), "evidence": f"{improving} of {transitions} refinements improved the public pass rate."},
        {"criterion": "Refinements targeted failures", "earned": round(p_target, 1), "max": round(max_points * 0.2, 1), "evidence": f"{targeted} of {transitions} refinements mentioned tests, expected values or errors."},
        {"criterion": "Convergence speed", "earned": round(p_conv, 1), "max": round(max_points * 0.2, 1), "evidence": conv_ev},
    ]
    if penalty:
        items.append({"criterion": "Regressions", "earned": -round(penalty, 1), "max": 0, "evidence": f"{regressions} refinement(s) lowered the pass rate."})
    return {"score": round(min(total, max_points), 1), "max": max_points, "items": items}


def score_test_cases(public_pass: int, public_total: int, hidden_pass: int, hidden_total: int, max_points: int) -> dict:
    pub_share, hid_share = max_points / 3, max_points * 2 / 3
    pub = pub_share * (public_pass / public_total if public_total else 0)
    hid = hid_share * (hidden_pass / hidden_total if hidden_total else 0)
    return {"score": round(pub + hid, 1), "max": max_points, "items": [
        {"criterion": "Public tests", "earned": round(pub, 1), "max": round(pub_share, 1), "evidence": f"{public_pass}/{public_total} public tests pass on the final code."},
        {"criterion": "Hidden tests", "earned": round(hid, 1), "max": round(hid_share, 1), "evidence": f"{hidden_pass}/{hidden_total} hidden tests pass on the final code."},
    ]}


def score_debug(debug_pass: int, debug_total: int, bug_injected: bool, fix_seconds: float | None,
                debug_tokens: int, changed_lines: int | None, max_points: int) -> dict:
    """Debug Test Cases. The debug round is solved by hand (the coding AI is switched off), so token use is NOT scored here.
    Split: debug tests 60%, time to fix 25%, size of the fix 15%. (`debug_tokens` is kept in the signature for callers.)"""
    if not bug_injected or debug_total == 0:
        return {"score": 0, "max": max_points, "items": [{"criterion": "Debug tests", "earned": 0, "max": max_points, "evidence": "The debug round was never started."}]}
    ratio = debug_pass / debug_total
    p_tests = max_points * 0.60 * ratio
    # time to fix: full / 75% / 50% / 25% of the time share (5 / 10 / 15 minutes)
    if fix_seconds is None:
        t_frac, t_ev = 0.0, "Bug was not fully fixed."
    elif fix_seconds <= 300:
        t_frac, t_ev = 1.0, f"Fixed in {int(fix_seconds // 60)}m {int(fix_seconds % 60)}s."
    elif fix_seconds <= 600:
        t_frac, t_ev = 0.75, f"Fixed in {int(fix_seconds // 60)}m {int(fix_seconds % 60)}s."
    elif fix_seconds <= 900:
        t_frac, t_ev = 0.5, f"Fixed in {int(fix_seconds // 60)}m."
    else:
        t_frac, t_ev = 0.25, f"Fixed in {int(fix_seconds // 60)}m (slow)."
    if changed_lines is None:
        d_frac, d_ev = 0.0, "No fix recorded."
    elif changed_lines <= 3:
        d_frac, d_ev = 1.0, f"Minimal fix: {changed_lines} line(s) changed."
    elif changed_lines <= 10:
        d_frac, d_ev = 0.5, f"{changed_lines} lines changed."
    else:
        d_frac, d_ev = 0.0, f"Large change: {changed_lines} lines."
    time_max, size_max = max_points * 0.25, max_points * 0.15
    p_time, p_diff = time_max * t_frac * ratio, size_max * d_frac * ratio
    return {"score": round(min(p_tests + p_time + p_diff, max_points), 1), "max": max_points, "items": [
        {"criterion": "Debug tests", "earned": round(p_tests, 1), "max": round(max_points * 0.6, 1), "evidence": f"{debug_pass}/{debug_total} debug tests pass."},
        {"criterion": "Time to fix", "earned": round(p_time, 1), "max": round(time_max, 1), "evidence": t_ev},
        {"criterion": "Size of fix", "earned": round(p_diff, 1), "max": round(size_max, 1), "evidence": d_ev},
    ]}


def compute_total(parts: dict[str, dict]) -> float:
    return round(sum(p["score"] for p in parts.values()), 1)


def changed_line_count(before: str, after: str) -> int:
    import difflib
    diff = difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0)
    return sum(1 for line in diff if (line.startswith("+") or line.startswith("-")) and not line.startswith(("+++", "---")))
