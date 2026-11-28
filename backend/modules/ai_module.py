"""AI gateway core: provider adapters, prompt templates, context builder,
token estimation, similarity and prompt-efficiency hints.

One Azure AI Foundry deployment (GPT-5.3 Codex) serves every purpose; each
purpose has its own prompt template below. When no key is configured, or the
call fails and fallback is enabled, a deterministic MockProvider answers so the
workflow still runs end to end.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from config.config import settings
from modules import language_module

logger = logging.getLogger(__name__)


def _authoring_code_language(challenge_language: str) -> str:
    """Language for starter/reference/bug bodies. `any` still authors in Python (test harness)."""
    lang = language_module.normalize_language(challenge_language)
    if lang == language_module.ANY_LANGUAGE:
        return "python"
    return lang

# --------------------------------------------------------------------------
# Token estimation & text similarity (no network, no cost)
# --------------------------------------------------------------------------

def estimate_tokens(text: str) -> int:
    """Cheap pre-call estimate (~4 chars per token). Real usage comes from the provider."""
    if not text:
        return 0
    return max(1, len(text) // 4)


_WORD_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*|\d+")


def _word_set(text: str) -> set[str]:
    return {w.lower() for w in _WORD_RE.findall(text or "")}


def jaccard_similarity(a: str, b: str) -> float:
    sa, sb = _word_set(a), _word_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def overlap_ratio(text: str, reference: str) -> float:
    """Share of `text` words that also occur in `reference`."""
    st, sr = _word_set(text), _word_set(reference)
    if not st:
        return 0.0
    return len(st & sr) / len(st)


# --------------------------------------------------------------------------
# Prompt templates: one per purpose, all sent to the same deployment
# --------------------------------------------------------------------------

PROMPTS: dict[str, str] = {
    "coding_assistant": (
        "You are the AI pair-programmer inside a timed coding assessment.\n"
        "Rules:\n"
        "- Generate code only for a clear candidate request about this task. Do not infer an unstated objective, "
        "input format or return value from TASK, editor code or previous turns. Vague, irrelevant or policy-bypassing "
        "requests must receive a brief clarification/refusal with NO code or solution details.\n"
        "- Language: {language}. The solution must define `{entrypoint}` with the signature given in the task.\n"
        "- Reply with ONE fenced ```{language} code block containing the COMPLETE file, then at most 3 short lines of explanation.\n"
        "- Do not add tests, prints, or input() calls. Do not restate the task.\n"
        "- Be concise; the candidate has a limited token budget.\n\n"
        "TASK\n{statement}\n"
    ),
    "debug_assistant": (
        "You are the AI pair-programmer inside a timed coding assessment. The candidate is now DEBUGGING a regression.\n"
        "Rules:\n"
        "- Language: {language}. Keep the function `{entrypoint}` and its signature.\n"
        "- Prefer the smallest fix. Reply with ONE fenced ```{language} block containing the COMPLETE corrected file, then ONE line naming the root cause.\n"
        "- Do not rewrite unrelated code. Be concise.\n\n"
        "TASK\n{statement}\n"
    ),
    "prompt_judge": (
        "You are a strict assessor of how well a developer prompts an AI coding assistant.\n"
        "Score each prompt 0-10 on: clarity, io_constraints, edge_cases, conciseness. "
        "Return ONLY JSON: {{\"prompts\": [{{\"seq\": n, \"clarity\": x, \"io_constraints\": x, \"edge_cases\": x, \"conciseness\": x, \"note\": \"...\"}}]}}."
    ),
    "connection_test": "Reply with exactly: pong",
    "challenge_author": (
        "You author coding challenges. Respond with a single JSON object only "
        "(no markdown, no prose before/after).\n"
        "Required keys: title, statement, difficulty, language, entrypoint, starter_code, "
        "reference_solution, default_duration_min, default_token_budget, test_cases, bug.\n"
        "test_cases: exactly 7 items — 3 PUBLIC, 2 HIDDEN, 2 DEBUG; each "
        "{{kind,name,args,expected,weight:1}}. args is a JSON array for entrypoint(*args).\n"
        "bug: {{title,description,buggy_code,hint}}.\n"
        "Rules: statement < 600 chars; code short; pure function; "
        "reference_solution passes all tests; buggy_code passes all PUBLIC and fails >=1 DEBUG "
        "(subtle edge-case bug). difficulty EASY|MEDIUM|HARD; "
        "language must be one of python|javascript|java|any.\n"
        "Prefill sizing from the problem you write:\n"
        "- Choose difficulty from the brief and problem complexity (do not default everything to MEDIUM).\n"
        "- default_duration_min: minutes a typical candidate needs "
        "(EASY ~30-50, MEDIUM ~60-90, HARD ~90-120; honour an explicit minutes value in the brief).\n"
        "- default_token_budget: AI tokens for the session "
        "(EASY ~10000-15000, MEDIUM ~18000-25000, HARD ~25000-35000).\n"
        "- entrypoint: a clear snake_case function name matching the task.\n"
        "Code language: write starter_code, reference_solution, and buggy_code in the code language "
        "named in the user message (not mixed). If challenge language is any, set language to any "
        "but still write those three code fields in Python.\n"
    ),
    "challenge_fix": (
        "You repair coding-challenge drafts for an AI-assisted assessment platform after validation failed.\n"
        "Return ONLY one compact JSON object (same schema as challenge authoring). No markdown fences, no commentary.\n"
        "Schema:\n"
        '{{"title":str,"statement":str,"difficulty":"EASY"|"MEDIUM"|"HARD",'
        '"language":"python"|"javascript"|"java"|"any",'
        '"entrypoint":str,"starter_code":str,"reference_solution":str,'
        '"default_duration_min":int,"default_token_budget":int,'
        '"test_cases":[{{"kind":"PUBLIC"|"HIDDEN"|"DEBUG","name":str,"args":array,"expected":any,"weight":1}}],'
        '"bug":{{"title":str,"description":str,"buggy_code":str,"hint":str}},'
        '"fix_summary":str}}\n'
        "Goals:\n"
        "1) reference_solution must pass ALL tests (PUBLIC+HIDDEN+DEBUG) when language is python or any.\n"
        "2) buggy_code must pass ALL PUBLIC tests but fail >=1 DEBUG test.\n"
        "3) Prefer minimal edits: fix expected values / args / reference / buggy_code; keep the problem intent.\n"
        "4) Keep exactly the same entrypoint name unless it is clearly wrong.\n"
        "5) Keep statement under 800 chars; keep code in the challenge's code language.\n"
        "6) Include fix_summary: one short sentence describing what you changed.\n"
        "Bug design tip: make buggy_code nearly identical to reference_solution, changing only an edge path "
        "covered by DEBUG (e.g. special-case one DEBUG input). Never change the happy-path used by PUBLIC tests.\n"
    ),
}


# --------------------------------------------------------------------------
# Provider adapters
# --------------------------------------------------------------------------

@dataclass
class LLMResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    latency_ms: int = 0
    provider: str = "mock"
    model: str = ""
    error: str | None = None

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class MockProvider:
    """Deterministic offline provider. `meta` may carry a `fallback_code` to return."""

    name = "mock"

    def generate(self, system: str, messages: list[dict], max_output_tokens: int, meta: dict | None = None) -> LLMResult:
        meta = meta or {}
        purpose = meta.get("purpose", "coding_assistant")
        if purpose == "connection_test":
            text = "pong"
        elif purpose == "prompt_judge":
            seqs = meta.get("seqs", [1])
            text = json.dumps({"prompts": [
                {"seq": s, "clarity": 6, "io_constraints": 5, "edge_cases": 4, "conciseness": 7, "note": "mock judge"} for s in seqs
            ]})
        elif purpose == "challenge_author":
            text = json.dumps(_mock_challenge_draft(meta))
        elif purpose == "challenge_fix":
            text = json.dumps(_mock_challenge_fix(meta))
        elif purpose == "platform_help":
            text = meta.get("fallback_answer", "I can help with using the CodePilot application.")
        elif purpose == "candidate_prompt_check":
            text = json.dumps({
                "relevant": False, "request_type": "other", "objective": False, "inputs": False,
                "outputs": False, "specific_change": False, "test_details": False,
            })
        elif purpose in {"coding_assistant", "debug_assistant"}:
            text = "Coding AI is unavailable. You can still edit your code, run tests and submit."
        else:
            code = meta.get("fallback_code") or "# No reference available\n"
            lang = meta.get("language", "python")
            text = f"```{lang}\n{code.rstrip()}\n```\nImplemented per the task statement (mock provider)."
        in_tok = estimate_tokens(system) + sum(estimate_tokens(m.get("content", "")) for m in messages)
        out_tok = estimate_tokens(text)
        return LLMResult(text=text, input_tokens=in_tok, output_tokens=out_tok, provider=self.name, model="mock", latency_ms=5)


class AzureProvider:
    """Azure AI Foundry / Azure OpenAI adapter using the official `openai` SDK."""

    name = "azure"

    def __init__(self, endpoint: str, api_key: str, deployment: str, api_version: str, api_mode: str, reasoning_effort: str):
        from openai import AzureOpenAI, OpenAI  # imported lazily so the mock path has no SDK dependency

        self.deployment = deployment
        self.api_mode = api_mode or "responses"
        self.reasoning_effort = reasoning_effort
        # Accept either the resource root (https://<res>.openai.azure.com) or the full v1 route
        # (https://<res>.services.ai.azure.com/openai/v1/) in AZURE_OPENAI_ENDPOINT.
        endpoint = re.sub(r"/openai/v1/?$", "", endpoint.rstrip("/"))
        if api_version:
            self.client = AzureOpenAI(api_key=api_key, api_version=api_version, azure_endpoint=endpoint)
        else:
            # Foundry "v1" route: works like OpenAI with the deployment as model name.
            self.client = OpenAI(api_key=api_key, base_url=f"{endpoint}/openai/v1")

    def generate(self, system: str, messages: list[dict], max_output_tokens: int, meta: dict | None = None) -> LLMResult:
        started = time.perf_counter()
        meta = meta or {}
        want_json = bool(meta.get("json_object")) or meta.get("purpose") in {
            "challenge_author", "challenge_fix", "prompt_judge",
        }
        if self.api_mode == "chat":
            kwargs: dict[str, Any] = dict(
                model=self.deployment,
                messages=[{"role": "system", "content": system}, *messages],
                max_completion_tokens=max_output_tokens,
            )
            if want_json:
                kwargs["response_format"] = {"type": "json_object"}
            resp = self.client.chat.completions.create(**kwargs)
            text = (resp.choices[0].message.content or "") if resp.choices else ""
            usage = resp.usage
            in_tok = getattr(usage, "prompt_tokens", 0) or 0
            out_tok = getattr(usage, "completion_tokens", 0) or 0
            cached = getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0) or 0
            reasoning = getattr(getattr(usage, "completion_tokens_details", None), "reasoning_tokens", 0) or 0
        else:
            kwargs = dict(
                model=self.deployment,
                instructions=system,
                input=messages,
                max_output_tokens=max_output_tokens,
            )
            # Only reasoning models (gpt-5*, o-series) accept `reasoning`; gpt-4.1* rejects it with a 400.
            if self.reasoning_effort and re.match(r"^(gpt-5|o\d)", self.deployment.lower()):
                kwargs["reasoning"] = {"effort": self.reasoning_effort}
            if want_json:
                # Responses API JSON mode (ignored by older SDKs that reject unknown fields — see fallback below).
                kwargs["text"] = {"format": {"type": "json_object"}}
            try:
                resp = self.client.responses.create(**kwargs)
            except Exception as exc:
                # Retry without JSON format if the deployment/SDK rejects it.
                if want_json and "text" in kwargs:
                    logger.warning("Responses JSON mode unsupported (%s); retrying without it.", exc)
                    kwargs.pop("text", None)
                    resp = self.client.responses.create(**kwargs)
                else:
                    raise
            text = getattr(resp, "output_text", "") or ""
            usage = resp.usage
            in_tok = getattr(usage, "input_tokens", 0) or 0
            out_tok = getattr(usage, "output_tokens", 0) or 0
            cached = getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", 0) or 0
            reasoning = getattr(getattr(usage, "output_tokens_details", None), "reasoning_tokens", 0) or 0
        latency = int((time.perf_counter() - started) * 1000)
        return LLMResult(
            text=text, input_tokens=in_tok, output_tokens=out_tok, cached_tokens=cached,
            reasoning_tokens=reasoning, latency_ms=latency, provider=self.name, model=self.deployment,
        )


_provider_cache: dict[str, Any] = {}


def azure_configured() -> bool:
    ai = settings.ai
    return ai.provider == "azure" and bool(ai.api_key) and bool(ai.endpoint)


def get_provider():
    """Return the configured platform provider (cached). Mock when Azure is not configured."""
    if "provider" in _provider_cache:
        return _provider_cache["provider"]
    ai = settings.ai
    if azure_configured():
        try:
            provider = AzureProvider(ai.endpoint, ai.api_key, ai.deployment, ai.api_version, ai.api_mode, ai.reasoning_effort)
        except Exception as exc:  # SDK import/config failure
            logger.error("Azure provider init failed, using mock: %s", exc)
            provider = MockProvider()
    else:
        logger.warning("AI provider not configured (AZURE_OPENAI_API_KEY/ENDPOINT missing). Using MockProvider.")
        provider = MockProvider()
    _provider_cache["provider"] = provider
    return provider


def provider_from_connection(
    *,
    endpoint: str,
    api_key: str,
    deployment: str,
    api_version: str = "",
    api_mode: str = "responses",
) -> AzureProvider | MockProvider:
    """Build a one-off Azure provider from org BYOM credentials (not cached)."""
    if not endpoint or not api_key or not deployment:
        return MockProvider()
    try:
        return AzureProvider(
            endpoint, api_key, deployment, api_version or "", api_mode or "responses", settings.ai.reasoning_effort,
        )
    except Exception as exc:
        logger.error("BYOM Azure provider init failed, using mock: %s", exc)
        return MockProvider()


def generate(
    purpose: str,
    system: str,
    messages: list[dict],
    max_output_tokens: int | None = None,
    meta: dict | None = None,
    provider=None,
) -> LLMResult:
    """Single entry point for every LLM call in the application.

    Pass `provider` to use an org BYOM connection; otherwise the Hexaware platform model is used.
    """
    meta = dict(meta or {})
    meta["purpose"] = purpose
    max_out = max_output_tokens or settings.ai.max_output_tokens
    active = provider or get_provider()
    try:
        result = active.generate(system, messages, max_out, meta)
        if not result.text.strip() and purpose != "connection_test":
            raise RuntimeError("Empty response from provider")
        return result
    except Exception as exc:
        logger.error("LLM call failed (purpose=%s, provider=%s): %s", purpose, getattr(active, "name", "?"), exc)
        if settings.ai.fallback_to_mock and not isinstance(active, MockProvider):
            result = MockProvider().generate(system, messages, max_out, meta)
            result.provider = "mock-fallback"
            result.error = str(exc)
            return result
        return LLMResult(text="", provider=getattr(active, "name", "?"), error=str(exc))


def estimate_cost_usd(input_tokens: int, output_tokens: int, *, price_in_per_1m: float | None = None, price_out_per_1m: float | None = None) -> float:
    ai = settings.ai
    pin = ai.price_in_per_1m if price_in_per_1m is None else price_in_per_1m
    pout = ai.price_out_per_1m if price_out_per_1m is None else price_out_per_1m
    return round(input_tokens / 1e6 * pin + output_tokens / 1e6 * pout, 6)


# --------------------------------------------------------------------------
# Response parsing
# --------------------------------------------------------------------------

_CODE_BLOCK_RE = re.compile(r"```[a-zA-Z0-9_+-]*\s*\n(.*?)```", re.DOTALL)


def extract_code(text: str) -> str | None:
    blocks = _CODE_BLOCK_RE.findall(text or "")
    if not blocks:
        return None
    return max(blocks, key=len).strip("\n") + "\n"


def _strip_code_fences(text: str) -> str:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json|JSON)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```\s*$", "", cleaned)
    return cleaned.strip()


def _close_truncated_json(fragment: str) -> str:
    """Best-effort closer for truncated JSON objects produced by max_token cutoffs."""
    s = fragment.rstrip()
    if not s:
        return s
    # Close an open string if we ended mid-value.
    in_string = False
    escape = False
    for ch in s:
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
    if in_string:
        s += '"'
    # Drop a trailing dangling comma / colon before closing.
    s = re.sub(r"[,:\s]+$", "", s)
    stack: list[str] = []
    in_string = False
    escape = False
    for ch in s:
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack and stack[-1] == ch:
            stack.pop()
    while stack:
        s += stack.pop()
    return s


def parse_json_object(text: str) -> dict | None:
    """Parse a JSON object from model output, including fenced / truncated replies."""
    if not text:
        return None
    cleaned = _strip_code_fences(text)
    candidates = [cleaned]
    # Prefer the largest {...} slice when prose surrounds the JSON.
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        candidates.append(match.group(0))
    # Also try from the first brace to EOF (common when truncated).
    brace = cleaned.find("{")
    if brace >= 0:
        candidates.append(cleaned[brace:])
        candidates.append(_close_truncated_json(cleaned[brace:]))

    seen: set[str] = set()
    for cand in candidates:
        if not cand or cand in seen:
            continue
        seen.add(cand)
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def _mock_challenge_draft(meta: dict | None = None) -> dict[str, Any]:
    """Deterministic offline draft used by MockProvider for challenge_author."""
    meta = meta or {}
    brief = (meta.get("brief") or "two sum").lower()
    difficulty = (meta.get("difficulty") or "MEDIUM").upper()
    if "parenthes" in brief or "bracket" in brief:
        title = "Valid Parentheses"
        entry = "is_valid"
        statement = (
            "## Valid Parentheses\n\n"
            "Given a string `s` containing just the characters `(`, `)`, `{`, `}`, `[` and `]`, "
            "return `true` if the input string is valid.\n\n"
            "A string is valid when brackets are closed by the same type in the correct order.\n\n"
            "### Examples\n- `\"()\"` → `true`\n- `\"()[]{}\"` → `true`\n- `\"(]\"` → `false`\n"
        )
        starter = "def is_valid(s):\n    # TODO\n    pass\n"
        reference = (
            "def is_valid(s):\n"
            "    pairs = {')': '(', ']': '[', '}': '{'}\n"
            "    stack = []\n"
            "    for ch in s:\n"
            "        if ch in pairs:\n"
            "            if not stack or stack[-1] != pairs[ch]:\n"
            "                return False\n"
            "            stack.pop()\n"
            "        else:\n"
            "            stack.append(ch)\n"
            "    return not stack\n"
        )
        buggy = (
            "def is_valid(s):\n"
            "    pairs = {')': '(', ']': '[', '}': '{'}\n"
            "    stack = []\n"
            "    for ch in s:\n"
            "        if ch in pairs:\n"
            "            if not stack or stack[-1] != pairs[ch]:\n"
            "                return False\n"
            "            stack.pop()\n"
            "        else:\n"
            "            stack.append(ch)\n"
            "    return True\n"
        )
        tests = [
            {"kind": "PUBLIC", "name": "simple", "args": ["()"], "expected": True, "weight": 1},
            {"kind": "PUBLIC", "name": "mixed", "args": ["()[]{}"], "expected": True, "weight": 1},
            {"kind": "PUBLIC", "name": "mismatch", "args": ["(]"], "expected": False, "weight": 1},
            {"kind": "HIDDEN", "name": "nested", "args": ["({[]})"], "expected": True, "weight": 1},
            {"kind": "HIDDEN", "name": "empty", "args": [""], "expected": True, "weight": 1},
            {"kind": "DEBUG", "name": "unclosed", "args": ["((("], "expected": False, "weight": 1},
            {"kind": "DEBUG", "name": "extra_close", "args": [")("], "expected": False, "weight": 1},
        ]
        bug = {
            "title": "Always true when stack empty at end check skipped",
            "description": "Returns True instead of checking remaining open brackets.",
            "buggy_code": buggy,
            "hint": "Empty stack at the end still means unclosed opens if you never check it.",
        }
    else:
        title = "Two Sum"
        entry = "two_sum"
        statement = (
            "## Two Sum\n\n"
            "Given an array of integers `nums` and an integer `target`, return the indices of the "
            "two numbers such that they add up to `target`.\n\n"
            "You may assume exactly one solution and you may not use the same element twice. "
            "Return the indices in ascending order.\n\n"
            "### Examples\n- `nums = [2,7,11,15], target = 9` → `[0,1]`\n"
            "- `nums = [3,2,4], target = 6` → `[1,2]`\n"
        )
        starter = "def two_sum(nums, target):\n    # TODO\n    pass\n"
        reference = (
            "def two_sum(nums, target):\n"
            "    seen = {}\n"
            "    for i, n in enumerate(nums):\n"
            "        need = target - n\n"
            "        if need in seen:\n"
            "            a, b = seen[need], i\n"
            "            return [a, b] if a < b else [b, a]\n"
            "        seen[n] = i\n"
            "    return []\n"
        )
        buggy = (
            "def two_sum(nums, target):\n"
            "    for i in range(len(nums)):\n"
            "        for j in range(i + 1, len(nums)):\n"
            "            if nums[i] + nums[j] == target:\n"
            "                return [i, j]\n"
            "    return [0, 1]\n"
        )
        tests = [
            {"kind": "PUBLIC", "name": "basic", "args": [[2, 7, 11, 15], 9], "expected": [0, 1], "weight": 1},
            {"kind": "PUBLIC", "name": "middle", "args": [[3, 2, 4], 6], "expected": [1, 2], "weight": 1},
            {"kind": "PUBLIC", "name": "duplicates", "args": [[3, 3], 6], "expected": [0, 1], "weight": 1},
            {"kind": "HIDDEN", "name": "negatives", "args": [[-1, -2, -3, -4, -5], -8], "expected": [2, 4], "weight": 1},
            {"kind": "HIDDEN", "name": "large", "args": [[1, 5, 3, 7, 2], 9], "expected": [1, 3], "weight": 1},
            {"kind": "DEBUG", "name": "no_pair_guard", "args": [[1, 2, 3], 100], "expected": [], "weight": 1},
            {"kind": "DEBUG", "name": "far_pair", "args": [[10, 1, 2, 3, 7], 17], "expected": [0, 4], "weight": 1},
        ]
        # buggy returns [0,1] when no pair — fails DEBUG no_pair_guard; far_pair still works
        bug = {
            "title": "False pair when none exists",
            "description": "Returns [0,1] instead of [] when no two numbers sum to target.",
            "buggy_code": buggy,
            "hint": "Check the empty-result path.",
        }
    language = language_module.normalize_language(
        str(meta.get("language") or language_module.ANY_LANGUAGE),
        default=language_module.ANY_LANGUAGE,
    )
    code_lang = _authoring_code_language(language)
    if code_lang != "python":
        starter = language_module.starter_stub(code_lang, entry)
    brief_diff = language_module.detect_difficulty_from_text(brief)
    resolved_difficulty = brief_diff or (difficulty if difficulty in {"EASY", "MEDIUM", "HARD"} else "MEDIUM")
    sizing = language_module.defaults_for_difficulty(resolved_difficulty)
    duration = language_module.detect_duration_from_text(brief) or sizing["default_duration_min"]
    return {
        "title": title,
        "statement": statement,
        "difficulty": resolved_difficulty,
        "language": language,
        "entrypoint": entry,
        "starter_code": starter,
        "reference_solution": reference,
        "default_duration_min": duration,
        "default_token_budget": sizing["default_token_budget"],
        "test_cases": tests,
        "bug": bug,
    }


def _mock_challenge_fix(meta: dict | None = None) -> dict[str, Any]:
    """Offline repair: rebuild a known-good draft, preserving title/entrypoint when provided."""
    meta = meta or {}
    current = meta.get("current") if isinstance(meta.get("current"), dict) else {}
    base = _mock_challenge_draft({
        "brief": str(current.get("title") or current.get("entrypoint") or "two sum"),
        "difficulty": current.get("difficulty") or "MEDIUM",
        "language": current.get("language") or "python",
    })
    if current.get("title"):
        base["title"] = current["title"]
    if current.get("entrypoint"):
        # Keep mock code entrypoints consistent with mock draft functions.
        pass
    base["fix_summary"] = "Rebuilt reference solution, tests and a PUBLIC-safe bug so validation can pass."
    return base


def normalize_challenge_draft(raw: dict[str, Any], *, defaults: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate/normalize an AI-produced challenge draft into ChallengeInput-shaped data."""
    defaults = defaults or {}
    if not isinstance(raw, dict):
        raise ValueError("Challenge draft must be a JSON object.")
    title = str(raw.get("title") or defaults.get("title") or "").strip()
    statement = str(raw.get("statement") or "").strip()
    entrypoint = str(raw.get("entrypoint") or defaults.get("entrypoint") or "").strip()
    if len(title) < 2:
        raise ValueError("AI draft is missing a usable title.")
    if len(statement) < 10:
        raise ValueError("AI draft is missing a usable problem statement.")
    if not entrypoint:
        raise ValueError("AI draft is missing an entrypoint function name.")
    difficulty = str(raw.get("difficulty") or defaults.get("difficulty") or "MEDIUM").upper()
    if difficulty not in {"EASY", "MEDIUM", "HARD"}:
        difficulty = "MEDIUM"
    requested = language_module.normalize_language(
        str(defaults.get("language") or raw.get("language") or language_module.ANY_LANGUAGE),
        default=language_module.ANY_LANGUAGE,
    )
    language = language_module.normalize_language(
        str(raw.get("language") or requested),
        default=language_module.ANY_LANGUAGE,
    )
    # Prefer the resolved assist language (detected / explicit) when the model drifts.
    if requested in language_module.VALID_CHALLENGE_LANGUAGES:
        language = requested
    code_lang = _authoring_code_language(language)
    tests_in = raw.get("test_cases") or []
    if not isinstance(tests_in, list) or not tests_in:
        raise ValueError("AI draft must include test_cases.")
    tests: list[dict[str, Any]] = []
    for i, t in enumerate(tests_in):
        if not isinstance(t, dict):
            continue
        kind = str(t.get("kind") or "PUBLIC").upper()
        if kind not in {"PUBLIC", "HIDDEN", "DEBUG"}:
            kind = "PUBLIC"
        name = str(t.get("name") or f"test_{i + 1}").strip() or f"test_{i + 1}"
        args = t.get("args", [])
        if not isinstance(args, list):
            args = [args]
        tests.append({
            "kind": kind,
            "name": name,
            "args": args,
            "expected": t.get("expected"),
            "weight": int(t.get("weight") or 1),
        })
    kinds = {t["kind"] for t in tests}
    if "PUBLIC" not in kinds:
        raise ValueError("AI draft needs at least one PUBLIC test.")
    bug_raw = raw.get("bug") if isinstance(raw.get("bug"), dict) else None
    bug = None
    if bug_raw and str(bug_raw.get("buggy_code") or "").strip():
        bug = {
            "title": str(bug_raw.get("title") or "Injected regression").strip() or "Injected regression",
            "description": str(bug_raw.get("description") or "").strip(),
            "buggy_code": str(bug_raw.get("buggy_code")).rstrip() + "\n",
            "hint": str(bug_raw.get("hint") or "").strip(),
        }
    sizing = language_module.defaults_for_difficulty(difficulty)
    brief_for_hints = str(defaults.get("brief") or "")
    hinted_duration = language_module.detect_duration_from_text(brief_for_hints)
    try:
        duration = int(
            raw.get("default_duration_min")
            if raw.get("default_duration_min") not in (None, "")
            else (defaults.get("default_duration_min") or hinted_duration or sizing["default_duration_min"])
        )
    except (TypeError, ValueError):
        duration = hinted_duration or sizing["default_duration_min"]
    try:
        budget = int(
            raw.get("default_token_budget")
            if raw.get("default_token_budget") not in (None, "")
            else (defaults.get("default_token_budget") or sizing["default_token_budget"])
        )
    except (TypeError, ValueError):
        budget = sizing["default_token_budget"]
    duration = max(15, min(240, duration))
    budget = max(5000, min(100000, budget))
    starter = str(raw.get("starter_code") or "").strip()
    if not starter:
        starter = language_module.starter_stub(code_lang, entrypoint)
    return {
        "title": title,
        "statement": statement,
        "difficulty": difficulty,
        "language": language,
        "entrypoint": entrypoint,
        "starter_code": starter if starter.endswith("\n") else starter + "\n",
        "reference_solution": str(raw.get("reference_solution") or ""),
        "default_duration_min": duration,
        "default_token_budget": budget,
        "test_cases": tests,
        "bug": bug,
    }


def _merge_llm_usage(primary: LLMResult, extra: LLMResult) -> LLMResult:
    return LLMResult(
        text=extra.text or primary.text,
        input_tokens=primary.input_tokens + extra.input_tokens,
        output_tokens=primary.output_tokens + extra.output_tokens,
        cached_tokens=primary.cached_tokens + extra.cached_tokens,
        reasoning_tokens=primary.reasoning_tokens + extra.reasoning_tokens,
        latency_ms=primary.latency_ms + extra.latency_ms,
        provider=extra.provider or primary.provider,
        model=extra.model or primary.model,
        error=extra.error or primary.error,
    )


def _template_challenge_from_brief(
    *,
    brief: str,
    difficulty: str,
    language: str,
    title_hint: str | None,
    entrypoint_hint: str | None,
) -> dict[str, Any]:
    """Always-available draft so admins never get a hard JSON failure in the UI."""
    raw = _mock_challenge_draft({"brief": brief, "difficulty": difficulty, "language": language})
    if title_hint and title_hint.strip():
        raw["title"] = title_hint.strip()
    elif brief.strip():
        # Use the first line/sentence of the brief as a readable title when possible.
        first = re.split(r"[\n.]", brief.strip(), maxsplit=1)[0].strip()
        if 3 < len(first) <= 80:
            raw["title"] = first[:80]
    if entrypoint_hint and entrypoint_hint.strip():
        # Keep mock code entrypoints consistent; only override if it already matches style.
        raw["entrypoint"] = entrypoint_hint.strip()
    return normalize_challenge_draft(
        raw,
        defaults={"difficulty": difficulty, "language": language, "title": title_hint, "entrypoint": entrypoint_hint},
    )


def draft_challenge(
    *,
    brief: str,
    difficulty: str | None = None,
    language: str | None = None,
    title_hint: str | None = None,
    entrypoint_hint: str | None = None,
    max_output_tokens: int = 6000,
    provider=None,
) -> tuple[dict[str, Any], LLMResult]:
    """Ask the LLM to author a challenge draft; always returns a usable draft.

    Recovery order: parse → truncated repair → compact retry → safe template fallback.
    Never raises for malformed JSON (admins must not hit a dead-end in the challenge UI).
    Language / difficulty: explicit values win; otherwise detect from the brief; else AI chooses
    (language defaults to `any`, difficulty to MEDIUM only for template fallback).
    Duration and token budget are sized from the generated problem (and brief hints).
    """
    language = language_module.resolve_assist_language(language, brief)
    detected_difficulty = None
    if difficulty and str(difficulty).strip():
        detected_difficulty = str(difficulty).strip().upper()
        if detected_difficulty not in {"EASY", "MEDIUM", "HARD"}:
            detected_difficulty = language_module.detect_difficulty_from_text(brief)
    else:
        detected_difficulty = language_module.detect_difficulty_from_text(brief)
    fallback_difficulty = detected_difficulty or "MEDIUM"
    sizing = language_module.defaults_for_difficulty(fallback_difficulty)
    hinted_duration = language_module.detect_duration_from_text(brief)
    code_lang = _authoring_code_language(language)
    system = PROMPTS["challenge_author"]
    user_parts = [
        f"Challenge language setting (JSON field `language`): {language}",
        f"Code language for starter_code / reference_solution / buggy_code: {code_lang}",
        (
            "Write those three code fields entirely in the code language above "
            "(e.g. Python uses def, JavaScript uses function/module.exports, Java uses a Solution class). "
            "Do not leave Python `def` code when the code language is javascript or java. "
            "When language is `any`, still author executable Python for tests; candidates may pick another language later."
        ),
        (
            f"Suggested difficulty from the brief: {detected_difficulty}."
            if detected_difficulty
            else "No difficulty named in the brief — choose EASY, MEDIUM, or HARD from the problem complexity."
        ),
        (
            f"If useful, suggested duration_min≈{hinted_duration} from the brief; "
            f"otherwise size default_duration_min and default_token_budget for the problem "
            f"(rough guide for {fallback_difficulty}: {sizing['default_duration_min']} min / "
            f"{sizing['default_token_budget']} tokens)."
        ),
        "Fill every field: title, statement, difficulty, language, entrypoint, starter_code, "
        "reference_solution, default_duration_min, default_token_budget, test_cases, bug.",
        f"Author brief:\n{brief.strip()[:1500]}",
    ]
    if title_hint:
        user_parts.append(f"Preferred title: {title_hint}")
    if entrypoint_hint:
        user_parts.append(f"Preferred entrypoint: {entrypoint_hint}")
    user_parts.append("Return the complete JSON object now.")
    messages = [{"role": "user", "content": "\n\n".join(user_parts)}]
    meta = {
        "brief": brief,
        "difficulty": fallback_difficulty,
        "language": language,
        "json_object": True,
    }
    defaults = {
        "difficulty": detected_difficulty or fallback_difficulty,
        "language": language,
        "title": title_hint,
        "entrypoint": entrypoint_hint,
        "brief": brief,
        "default_duration_min": hinted_duration or sizing["default_duration_min"],
        "default_token_budget": sizing["default_token_budget"],
    }

    result = generate("challenge_author", system, messages, max_output_tokens=max_output_tokens, meta=meta, provider=provider)
    if result.error and not result.text:
        # Provider hard-failed; still return a template so the admin can continue.
        draft = _template_challenge_from_brief(
            brief=brief, difficulty=fallback_difficulty, language=language,
            title_hint=title_hint, entrypoint_hint=entrypoint_hint,
        )
        result.provider = f"{result.provider or 'mock'}-template-fallback"
        result.error = "AI unavailable; filled a starter template from your brief."
        return draft, result

    raw = parse_json_object(result.text)
    if raw is None:
        retry_messages = [
            {
                "role": "user",
                "content": (
                    f"Language: {language}\n"
                    f"Difficulty hint: {detected_difficulty or 'choose from problem'}\n"
                    f"Brief: {brief.strip()[:800]}\n"
                    "Previous output was invalid/truncated. Return ONE complete minified JSON object with keys "
                    "title,statement,difficulty,language,entrypoint,starter_code,reference_solution,"
                    "default_duration_min,default_token_budget,test_cases(7),bug. No markdown. "
                    "Size duration and token_budget to the problem."
                ),
            }
        ]
        retry = generate("challenge_author", system, retry_messages, max_output_tokens=max_output_tokens, meta=meta, provider=provider)
        result = _merge_llm_usage(result, retry)
        raw = parse_json_object(retry.text)

    if raw is not None:
        try:
            return normalize_challenge_draft(raw, defaults=defaults), result
        except ValueError:
            logger.warning("Challenge draft JSON parsed but failed normalization; using template fallback.")

    draft = _template_challenge_from_brief(
        brief=brief, difficulty=fallback_difficulty, language=language,
        title_hint=title_hint, entrypoint_hint=entrypoint_hint,
    )
    result.provider = f"{result.provider}-template-fallback"
    result.error = "AI reply was incomplete; filled a starter template from your brief. Review and edit before Validate."
    logger.warning("challenge_author fell back to template (brief=%r provider=%s)", brief[:80], result.provider)
    return draft, result


def repair_challenge(
    *,
    current: dict[str, Any],
    validation_report: dict[str, Any],
    max_output_tokens: int = 6000,
    provider=None,
) -> tuple[dict[str, Any], str, LLMResult]:
    """Ask the LLM to repair a failing challenge draft. Returns (draft, fix_summary, llm_result).

    Always returns a usable draft (template fallback if model JSON is unusable).
    """
    system = PROMPTS["challenge_fix"]
    reasons = validation_report.get("reasons") or []
    payload = {
        "current_challenge": {
            "title": current.get("title"),
            "statement": current.get("statement"),
            "difficulty": current.get("difficulty"),
            "language": current.get("language"),
            "entrypoint": current.get("entrypoint"),
            "starter_code": current.get("starter_code"),
            "reference_solution": current.get("reference_solution"),
            "default_duration_min": current.get("default_duration_min"),
            "default_token_budget": current.get("default_token_budget"),
            "test_cases": current.get("test_cases"),
            "bug": current.get("bug"),
        },
        "failure_reasons": reasons,
    }
    messages = [{
        "role": "user",
        "content": (
            "Validation failed. Return one complete fixed JSON object so validation passes.\n\n"
            + json.dumps(payload, default=str)[:10000]
        ),
    }]
    meta = {"current": current, "validation_report": validation_report, "json_object": True, "brief": current.get("title") or ""}
    defaults = {
        "difficulty": current.get("difficulty"),
        "language": current.get("language"),
        "title": current.get("title"),
        "entrypoint": current.get("entrypoint"),
        "default_duration_min": current.get("default_duration_min"),
        "default_token_budget": current.get("default_token_budget"),
    }

    result = generate("challenge_fix", system, messages, max_output_tokens=max_output_tokens, meta=meta, provider=provider)
    raw = parse_json_object(result.text) if result.text else None
    if raw is None and not (result.error and not result.text):
        retry = generate(
            "challenge_fix",
            system,
            [{
                "role": "user",
                "content": (
                    "Return ONLY a complete minified JSON challenge with keys "
                    "title,statement,difficulty,language,entrypoint,starter_code,reference_solution,"
                    "default_duration_min,default_token_budget,test_cases,bug,fix_summary. "
                    f"Fix these issues: {'; '.join(reasons)[:800]}"
                ),
            }],
            max_output_tokens=max_output_tokens,
            meta=meta,
            provider=provider,
        )
        result = _merge_llm_usage(result, retry)
        raw = parse_json_object(retry.text)

    if raw is not None:
        fix_summary = str(raw.pop("fix_summary", "") or "").strip() or "Applied AI repairs to make validation pass."
        try:
            return normalize_challenge_draft(raw, defaults=defaults), fix_summary, result
        except ValueError:
            logger.warning("challenge_fix JSON normalized failed; using template fallback.")

    draft = _template_challenge_from_brief(
        brief=str(current.get("title") or current.get("entrypoint") or "two sum"),
        difficulty=str(current.get("difficulty") or "MEDIUM"),
        language=str(current.get("language") or "python"),
        title_hint=current.get("title"),
        entrypoint_hint=None,
    )
    result.provider = f"{result.provider or 'mock'}-template-fallback"
    result.error = "AI fix reply was incomplete; applied a known-good starter template."
    return draft, "Rebuilt challenge from a safe template after AI JSON was unusable.", result


# --------------------------------------------------------------------------
# Context builder (context-reduction techniques)
# --------------------------------------------------------------------------

@dataclass
class BuiltContext:
    system: str
    messages: list[dict]
    actual_tokens_est: int
    naive_tokens_est: int
    techniques: list[str] = field(default_factory=list)

    @property
    def saved_tokens_est(self) -> int:
        return max(0, self.naive_tokens_est - self.actual_tokens_est)


def summarize_history(prior_prompts: list[dict]) -> str:
    """Deterministic (zero-token) rolling summary of older turns."""
    if not prior_prompts:
        return ""
    lines = []
    for p in prior_prompts:
        text = re.sub(r"\s+", " ", p.get("text", "")).strip()
        outcome = p.get("outcome")
        tail = f" -> {outcome}" if outcome else ""
        lines.append(f"- Turn {p.get('seq')}: {text[:110]}{tail}")
    return "Earlier conversation (summarised):\n" + "\n".join(lines)


def build_context(
    *,
    challenge: dict,
    phase: str,
    prompt_text: str,
    current_code: str,
    history: list[dict],
    failing_tests: list[dict],
    all_code_versions_chars: int,
    keep_verbatim_turns: int = 2,
) -> BuiltContext:
    """Assemble a compact request and estimate what a naive full-history request would cost.

    history items: {seq, text, response_text, outcome}
    failing_tests items: {name, expected, actual, error}
    """
    template = PROMPTS["debug_assistant" if phase == "DEBUG" else "coding_assistant"]
    system = template.format(
        language=challenge.get("language", "python"),
        entrypoint=challenge.get("entrypoint", "solve"),
        statement=challenge.get("statement", ""),
    )
    techniques = ["reusable_system_prefix", "current_state_only"]

    older, recent = history[:-keep_verbatim_turns] if keep_verbatim_turns else history, history[-keep_verbatim_turns:] if keep_verbatim_turns else []
    parts: list[str] = []
    if older:
        parts.append(summarize_history(older))
        techniques.append("rolling_summary")

    if current_code.strip():
        if phase == "DEBUG":
            focus = focus_function(current_code, challenge.get("entrypoint", ""))
            parts.append(f"Current code (focus on `{challenge.get('entrypoint')}`):\n```{challenge.get('language','python')}\n{focus}\n```")
            techniques.append("debug_focus")
        else:
            parts.append(f"Current code:\n```{challenge.get('language','python')}\n{current_code.rstrip()}\n```")

    if failing_tests:
        ft_lines = []
        for t in failing_tests[:4]:
            detail = f"error={t.get('error')}" if t.get("error") else f"expected={t.get('expected')} actual={t.get('actual')}"
            ft_lines.append(f"- {t.get('name')}: {detail}")
        parts.append("Latest failing tests:\n" + "\n".join(ft_lines))

    parts.append(f"Request:\n{prompt_text.strip()}")
    user_content = "\n\n".join(parts)

    messages: list[dict] = []
    for turn in recent:
        messages.append({"role": "user", "content": turn.get("text", "")})
        if turn.get("response_text"):
            messages.append({"role": "assistant", "content": _trim_response(turn["response_text"])})
    messages.append({"role": "user", "content": user_content})

    actual = estimate_tokens(system) + sum(estimate_tokens(m["content"]) for m in messages)
    # Naive: full statement + every prior turn verbatim + every code version ever produced + prompt.
    naive = estimate_tokens(system)
    for turn in history:
        naive += estimate_tokens(turn.get("text", "")) + estimate_tokens(turn.get("response_text", ""))
    naive += all_code_versions_chars // 4
    naive += estimate_tokens(prompt_text)
    naive = max(naive, actual)
    return BuiltContext(system=system, messages=messages, actual_tokens_est=actual, naive_tokens_est=naive, techniques=techniques)


def _trim_response(text: str, max_chars: int = 1200) -> str:
    """Keep assistant turns short: drop the code block (candidate already has the code) and cap length."""
    without_code = _CODE_BLOCK_RE.sub("[code applied to editor]", text or "")
    return without_code[:max_chars]


def focus_function(code: str, entrypoint: str) -> str:
    """Return only the target function (plus imports) from a Python file, if it can be located."""
    if not entrypoint:
        return code
    lines = code.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(rf"\s*def\s+{re.escape(entrypoint)}\s*\(", l)), None)
    if start is None:
        return code
    indent = len(lines[start]) - len(lines[start].lstrip())
    end = len(lines)
    for j in range(start + 1, len(lines)):
        l = lines[j]
        if l.strip() and (len(l) - len(l.lstrip())) <= indent and not l.lstrip().startswith(("#", "@")):
            end = j
            break
    imports = [l for l in lines[:start] if l.startswith(("import ", "from "))]
    body = lines[start:end]
    return "\n".join(imports + ([""] if imports else []) + body).rstrip()


# --------------------------------------------------------------------------
# Prompt-efficiency hints (rule based, zero tokens)
# --------------------------------------------------------------------------

REWRITE_WORDS = ("rewrite", "from scratch", "entire", "whole thing", "start over")


def compute_hints(
    *,
    prompt_text: str,
    statement: str,
    current_code: str,
    previous_prompts: list[str],
    failing_tests: list[dict],
    estimated_tokens: int,
) -> tuple[list[dict], float]:
    """Return (hints, similarity_to_previous). Each hint: {id, level, message}."""
    hints: list[dict] = []
    similarity = max((jaccard_similarity(prompt_text, p) for p in previous_prompts), default=0.0)

    if statement and len(prompt_text) > 120 and overlap_ratio(prompt_text, statement) > 0.5 and len(_word_set(prompt_text)) > 25:
        hints.append({"id": "H1", "level": "warn", "message": "The AI already has the problem statement. Don't paste it; reference it."})
    if current_code.strip() and len(prompt_text) > 150 and overlap_ratio(prompt_text, current_code) > 0.6:
        hints.append({"id": "H2", "level": "warn", "message": "Your current code is already shared with the AI. Refer to the function by name instead of pasting it."})
    if similarity > 0.85:
        hints.append({"id": "H3", "level": "warn", "message": f"This prompt is {int(similarity*100)}% similar to a previous one. Say what is different."})
    lowered = prompt_text.lower()
    if failing_tests and any(w in lowered for w in REWRITE_WORDS):
        hints.append({"id": "H4", "level": "info", "message": "Tests are partially passing. Ask for a targeted fix rather than a full rewrite."})
    if failing_tests:
        mentions = any(
            (t.get("name", "") and t["name"].lower() in lowered)
            or (str(t.get("expected")) and str(t.get("expected")).lower() in lowered)
            or (t.get("error") and str(t["error"]).split(":")[0].lower() in lowered)
            for t in failing_tests
        )
        if not mentions and ("test" not in lowered and "fail" not in lowered and "expected" not in lowered):
            hints.append({"id": "H5", "level": "info", "message": "Include the failing test's input and expected output; it usually fixes it in one go."})
    if estimated_tokens > 500:
        hints.append({"id": "H6", "level": "warn", "message": f"Long prompt (~{estimated_tokens} tokens). Trim it or split it into focused asks."})
    return hints, similarity


def budget_state(tokens_used: int, budget: int) -> dict:
    ratio = tokens_used / budget if budget else 1.0
    level = "normal"
    if ratio >= 1.0:
        level = "exhausted"
    elif ratio >= 0.9:
        level = "critical"
    elif ratio >= 0.7:
        level = "warning"
    return {"used": tokens_used, "budget": budget, "remaining": max(0, budget - tokens_used), "ratio": round(ratio, 4), "level": level}
