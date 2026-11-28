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
    """Language for top-level starter/reference/bug bodies. `any` authors primary in Python."""
    lang = language_module.normalize_language(challenge_language)
    if lang == language_module.ANY_LANGUAGE:
        return "python"
    return lang


def _mock_js_java_from_python(draft: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Deterministic JS/Java shells when AI variants are unavailable (stubs + mirrored bug metadata)."""
    from modules import language_variants_module

    entry = str(draft.get("entrypoint") or "solve")
    bug = draft.get("bug") if isinstance(draft.get("bug"), dict) else None
    out: dict[str, dict[str, Any]] = {}
    for lang in ("javascript", "java"):
        row = language_variants_module.empty_variant(lang, entry)
        # Without a real translation, leave reference empty so validation surfaces the gap
        # when the runtime exists; mock provider still returns starter so the UI is usable.
        row["reference_solution"] = ""
        if bug:
            row["bug"] = {
                "title": str(bug.get("title") or "Injected regression"),
                "description": str(bug.get("description") or ""),
                "buggy_code": language_module.starter_stub(lang, entry),
                "hint": str(bug.get("hint") or ""),
            }
        out[lang] = row
    return out


def _normalize_variant_bundle(raw: Any, *, entrypoint: str, bug_meta: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    from modules import language_variants_module

    src = raw if isinstance(raw, dict) else {}
    out: dict[str, dict[str, Any]] = {}
    for lang in ("javascript", "java"):
        row = src.get(lang) if isinstance(src.get(lang), dict) else {}
        ep = str(row.get("entrypoint") or entrypoint).strip() or entrypoint
        starter = str(row.get("starter_code") or "").strip() or language_module.starter_stub(lang, ep)
        ref = str(row.get("reference_solution") or "").strip()
        bug_raw = row.get("bug") if isinstance(row.get("bug"), dict) else None
        bug = None
        if bug_raw and str(bug_raw.get("buggy_code") or "").strip():
            bug = {
                "title": str(bug_raw.get("title") or (bug_meta or {}).get("title") or "Injected regression").strip(),
                "description": str(bug_raw.get("description") or (bug_meta or {}).get("description") or "").strip(),
                "buggy_code": str(bug_raw.get("buggy_code")).rstrip() + "\n",
                "hint": str(bug_raw.get("hint") or (bug_meta or {}).get("hint") or "").strip(),
            }
        out[lang] = {
            "entrypoint": ep,
            "starter_code": starter if starter.endswith("\n") else starter + "\n",
            "reference_solution": ref if not ref or ref.endswith("\n") else ref + "\n",
            "bug": bug,
        }
    # Always include python key from primary fields when building a full bundle elsewhere.
    _ = language_variants_module  # keep import used for type stability in callers
    return out


def ensure_language_variants_on_draft(
    draft: dict[str, Any],
    *,
    provider=None,
    max_output_tokens: int = 5000,
) -> tuple[dict[str, Any], LLMResult | None]:
    """When language=any, ensure draft['language_variants'] has python + javascript + java.

    Python comes from top-level starter/reference/bug. JS/Java are AI-translated (or mock shells).
    """
    language = language_module.normalize_language(
        str(draft.get("language") or language_module.ANY_LANGUAGE),
        default=language_module.ANY_LANGUAGE,
    )
    if language != language_module.ANY_LANGUAGE:
        draft.pop("language_variants", None)
        return draft, None

    from modules import language_variants_module

    entry = str(draft.get("entrypoint") or "solve")
    py_bug = draft.get("bug") if isinstance(draft.get("bug"), dict) else None
    python_row = language_variants_module.variant_from_challenge_fields(
        entrypoint=entry,
        starter_code=str(draft.get("starter_code") or ""),
        reference_solution=str(draft.get("reference_solution") or ""),
        bug=py_bug,
    )
    existing = draft.get("language_variants") if isinstance(draft.get("language_variants"), dict) else {}
    js_ok = isinstance(existing.get("javascript"), dict) and str(
        (existing.get("javascript") or {}).get("reference_solution") or ""
    ).strip()
    java_ok = isinstance(existing.get("java"), dict) and str(
        (existing.get("java") or {}).get("reference_solution") or ""
    ).strip()
    if js_ok and java_ok:
        variants = language_variants_module.normalize_variants(
            {**existing, "python": python_row},
            fallback=python_row,
        )
        draft["language_variants"] = variants
        return draft, None

    translated, result = generate_language_variants(draft, provider=provider, max_output_tokens=max_output_tokens)
    variants = language_variants_module.normalize_variants(
        {"python": python_row, **translated},
        fallback=python_row,
    )
    draft["language_variants"] = variants
    return draft, result


def generate_language_variants(
    draft: dict[str, Any],
    *,
    provider=None,
    max_output_tokens: int = 5000,
) -> tuple[dict[str, dict[str, Any]], LLMResult]:
    """Ask the LLM to produce javascript + java variants of a Python-authored challenge."""
    entry = str(draft.get("entrypoint") or "solve")
    bug_meta = draft.get("bug") if isinstance(draft.get("bug"), dict) else None
    system = PROMPTS["challenge_variants"]
    user = (
        f"Entrypoint: {entry}\n"
        f"Statement (do not rewrite):\n{str(draft.get('statement') or '')[:800]}\n\n"
        f"Python starter_code:\n{str(draft.get('starter_code') or '')[:1500]}\n\n"
        f"Python reference_solution:\n{str(draft.get('reference_solution') or '')[:2500]}\n\n"
        f"Python bug:\n{json.dumps(bug_meta or {}, ensure_ascii=False)[:2000]}\n\n"
        f"Shared tests (args/expected must stay valid for all languages):\n"
        f"{json.dumps(draft.get('test_cases') or [], ensure_ascii=False)[:2500]}\n\n"
        "Return JSON with javascript and java variants now."
    )
    meta = {"json_object": True, "purpose": "challenge_variants"}
    result = generate(
        "challenge_variants", system, [{"role": "user", "content": user}],
        max_output_tokens=max_output_tokens, meta=meta, provider=provider,
    )
    raw = parse_json_object(result.text) if result.text else None
    bundle = _normalize_variant_bundle(raw, entrypoint=entry, bug_meta=bug_meta) if raw is not None else None
    js_ref = str((bundle or {}).get("javascript", {}).get("reference_solution") or "").strip() if bundle else ""
    java_ref = str((bundle or {}).get("java", {}).get("reference_solution") or "").strip() if bundle else ""
    if not js_ref or not java_ref:
        ref = str(draft.get("reference_solution") or "")
        if "two_sum" in entry or "for i, n in enumerate" in ref or "nums[i] + nums[j]" in ref or "seen" in ref.lower():
            fallback = _hardcoded_two_sum_variants(entry, bug_meta)
        else:
            fallback = _mock_js_java_from_python(draft)
        if bundle is None:
            bundle = fallback
        else:
            if not js_ref:
                bundle["javascript"] = fallback["javascript"]
            if not java_ref:
                bundle["java"] = fallback["java"]
    return bundle, result


def _hardcoded_two_sum_variants(entrypoint: str, bug_meta: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    name = entrypoint or "two_sum"
    js_ref = (
        f"function {name}(nums, target) {{\n"
        "  const seen = new Map();\n"
        "  for (let i = 0; i < nums.length; i++) {\n"
        "    const need = target - nums[i];\n"
        "    if (seen.has(need)) return [seen.get(need), i];\n"
        "    seen.set(nums[i], i);\n"
        "  }\n"
        "  return [];\n"
        "}\n"
        f"module.exports = {{ {name} }};\n"
    )
    js_bug = (
        f"function {name}(nums, target) {{\n"
        "  const seen = new Map();\n"
        "  for (let i = 0; i < nums.length; i++) {\n"
        "    const need = target - nums[i];\n"
        "    if (seen.has(need)) return [seen.get(need), i];\n"
        "    seen.set(nums[i], i);\n"
        "  }\n"
        "  return [0, 1];\n"
        "}\n"
        f"module.exports = {{ {name} }};\n"
    )
    java_ref = (
        "import java.util.*;\n\n"
        "public class Solution {\n"
        f"    public static int[] {name}(int[] nums, int target) {{\n"
        "        Map<Integer, Integer> seen = new HashMap<>();\n"
        "        for (int i = 0; i < nums.length; i++) {\n"
        "            int need = target - nums[i];\n"
        "            if (seen.containsKey(need)) return new int[]{seen.get(need), i};\n"
        "            seen.put(nums[i], i);\n"
        "        }\n"
        "        return new int[]{};\n"
        "    }\n"
        "}\n"
    )
    java_bug = (
        "import java.util.*;\n\n"
        "public class Solution {\n"
        f"    public static int[] {name}(int[] nums, int target) {{\n"
        "        Map<Integer, Integer> seen = new HashMap<>();\n"
        "        for (int i = 0; i < nums.length; i++) {\n"
        "            int need = target - nums[i];\n"
        "            if (seen.containsKey(need)) return new int[]{seen.get(need), i};\n"
        "            seen.put(nums[i], i);\n"
        "        }\n"
        "        return new int[]{0, 1};\n"
        "    }\n"
        "}\n"
    )
    title = (bug_meta or {}).get("title") or "False pair when none exists"
    desc = (bug_meta or {}).get("description") or ""
    hint = (bug_meta or {}).get("hint") or "Check the empty-result path."
    return {
        "javascript": {
            "entrypoint": name,
            "starter_code": language_module.starter_stub("javascript", name),
            "reference_solution": js_ref,
            "bug": {"title": title, "description": desc, "buggy_code": js_bug, "hint": hint},
        },
        "java": {
            "entrypoint": name,
            "starter_code": language_module.starter_stub("java", name),
            "reference_solution": java_ref,
            "bug": {"title": title, "description": desc, "buggy_code": java_bug, "hint": hint},
        },
    }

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
        "but still write those three code fields in Python (primary). A follow-up step will add "
        "javascript and java variants; do NOT invent a language_variants key here.\n"
    ),
    "challenge_variants": (
        "You translate a coding challenge into JavaScript and Java for a multi-language assessment platform.\n"
        "Return ONLY one compact JSON object. No markdown fences, no commentary.\n"
        "Schema:\n"
        '{{"javascript":{{"entrypoint":str,"starter_code":str,"reference_solution":str,'
        '"bug":{{"title":str,"description":str,"buggy_code":str,"hint":str}}}},'
        '"java":{{"entrypoint":str,"starter_code":str,"reference_solution":str,'
        '"bug":{{"title":str,"description":str,"buggy_code":str,"hint":str}}}}}}}\n'
        "Rules:\n"
        "1) Keep the SAME algorithm and I/O semantics as the Python reference. Shared tests call "
        "entrypoint(*args) with identical args/expected across languages.\n"
        "2) javascript: CommonJS — define the function and `module.exports = {{ name }}`.\n"
        "3) java: `public class Solution` with a `public static` method named like entrypoint. "
        "Use concrete parameter types matching the Python args (lists → int[]/List, ints → int, etc.).\n"
        "4) bug.buggy_code must mirror the same subtle regression as Python (pass PUBLIC, fail ≥1 DEBUG).\n"
        "5) Prefer the same entrypoint name across languages when valid; Java may keep snake_case method names.\n"
        "6) Do not change the problem statement or invent new tests.\n"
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
        "2) Always include bug.buggy_code. It must pass ALL PUBLIC tests but fail >=1 DEBUG test.\n"
        "3) Prefer minimal edits: fix expected values / args / reference / buggy_code; keep the SAME problem intent.\n"
        "4) Keep the SAME title, statement, language and entrypoint unless a reason lists them as wrong.\n"
        "5) Do NOT invent a different problem (no Two Sum / parentheses swap-outs).\n"
        "6) Keep statement under 800 chars; write code in the challenge's code language "
        "(Python when language is any).\n"
        "7) Include fix_summary: one short sentence describing what you changed.\n"
        "Bug design tip: make buggy_code nearly identical to reference_solution, changing only an edge path "
        "covered by DEBUG (e.g. special-case one DEBUG input). Never change the happy-path used by PUBLIC tests.\n"
        "If failure says buggy code does not fail any DEBUG test: you MUST change buggy_code so at least one "
        "DEBUG case returns the wrong value (special-case that DEBUG input). Do not leave buggy_code identical "
        "to a correct solution on DEBUG inputs.\n"
    ),
    "challenge_fix_chat": (
        "You help an admin repair a coding challenge that failed validation.\n"
        "You may explain, ask a clarifying question, or apply a concrete patch.\n"
        "Return ONLY one JSON object (no markdown):\n"
        '{{"reply":str,"apply_changes":bool,'
        '"patch":{{"starter_code":str|null,"reference_solution":str|null,'
        '"bug":{{"title":str,"description":str,"buggy_code":str,"hint":str}}|null,'
        '"test_cases":list|null,"language_variants":object|null}}|null,'
        '"fix_summary":str}}\n'
        "Rules:\n"
        "1) reply: short, concrete guidance (what is wrong / what you changed).\n"
        "2) When the admin asks you to fix, or when the fix is clear, set apply_changes=true and fill patch.\n"
        "3) Prefer minimal edits. Keep title/statement/language/entrypoint unless they are wrong.\n"
        "4) bug.buggy_code must pass ALL PUBLIC tests and fail ≥1 DEBUG test.\n"
        "5) If language is any and language_variants exist, patch those too when the failure names javascript/python/java.\n"
        "6) If you only need to talk (clarify), set apply_changes=false and patch=null.\n"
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
        elif purpose == "challenge_fix_chat":
            text = json.dumps(_mock_challenge_fix_chat(meta))
        elif purpose == "challenge_variants":
            # Offline: empty shell — generate_language_variants falls back to hardcoded/two-sum helpers.
            text = json.dumps({"javascript": {}, "java": {}})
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
            "challenge_author", "challenge_fix", "challenge_fix_chat", "challenge_variants", "prompt_judge",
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


def _apply_surgical_debug_bug(draft: dict[str, Any]) -> dict[str, Any]:
    """If buggy_code is missing/weak, inject a DEBUG-only regression from the reference."""
    from modules import bug_module

    tests = draft.get("test_cases") if isinstance(draft.get("test_cases"), list) else []
    entry = str(draft.get("entrypoint") or "solve")
    ref = str(draft.get("reference_solution") or "")
    bug = draft.get("bug") if isinstance(draft.get("bug"), dict) else {}
    code_lang = _authoring_code_language(str(draft.get("language") or "python"))
    injected = bug_module.force_debug_regression(
        reference_code=ref,
        buggy_code=str(bug.get("buggy_code") or ""),
        entrypoint=entry,
        tests=tests,
        language=code_lang,
    )
    out = dict(draft)
    if injected:
        out["bug"] = {
            "title": str(bug.get("title") or "Injected regression").strip() or "Injected regression",
            "description": str(bug.get("description") or "Subtle edge-case bug for DEBUG tests.").strip(),
            "buggy_code": injected if injected.endswith("\n") else injected + "\n",
            "hint": str(bug.get("hint") or "Check edge cases covered only by DEBUG tests.").strip(),
        }
    variants = out.get("language_variants") if isinstance(out.get("language_variants"), dict) else None
    if isinstance(variants, dict):
        updated = dict(variants)
        for lang in ("python", "javascript"):
            row = updated.get(lang) if isinstance(updated.get(lang), dict) else None
            if not row:
                continue
            row = dict(row)
            lang_bug = row.get("bug") if isinstance(row.get("bug"), dict) else {}
            lang_injected = bug_module.force_debug_regression(
                reference_code=str(row.get("reference_solution") or (ref if lang == "python" else "")),
                buggy_code=str(lang_bug.get("buggy_code") or ""),
                entrypoint=str(row.get("entrypoint") or entry),
                tests=tests,
                language=lang,
            )
            if lang_injected:
                row["bug"] = {
                    "title": str(lang_bug.get("title") or (out.get("bug") or {}).get("title") or "Injected regression"),
                    "description": str(lang_bug.get("description") or (out.get("bug") or {}).get("description") or ""),
                    "buggy_code": lang_injected if lang_injected.endswith("\n") else lang_injected + "\n",
                    "hint": str(lang_bug.get("hint") or (out.get("bug") or {}).get("hint") or ""),
                }
                updated[lang] = row
                if lang == "python":
                    out["bug"] = row["bug"]
        out["language_variants"] = updated
    return out


def _mock_challenge_fix(meta: dict | None = None) -> dict[str, Any]:
    """Offline repair used only by the mock provider — surgical overlay on the current draft."""
    meta = meta or {}
    current = meta.get("current") if isinstance(meta.get("current"), dict) else {}
    report = meta.get("validation_report") if isinstance(meta.get("validation_report"), dict) else {}
    if not current:
        base = _mock_challenge_draft({
            "brief": "two sum",
            "difficulty": "MEDIUM",
            "language": "python",
        })
        base["fix_summary"] = "Built a known-good draft (no current challenge provided)."
        return base
    # Keep problem identity; only patch fields that failed validation.
    draft = dict(current)
    reasons = " ".join(str(r) for r in (report.get("reasons") or [])).lower()
    ref = str(current.get("reference_solution") or "")
    bug = current.get("bug") if isinstance(current.get("bug"), dict) else None
    if "reference" in reasons or "crashed" in reasons or "failed tests" in reasons:
        draft["reference_solution"] = ref
    if bug and str(bug.get("buggy_code") or "").strip():
        draft["bug"] = bug
    elif current.get("test_cases"):
        draft["bug"] = {
            "title": "Injected regression",
            "description": "Subtle edge-case bug for DEBUG tests.",
            "buggy_code": ref or "def solve(*args):\n    return None\n",
            "hint": "Check edge cases covered only by DEBUG tests.",
        }
    if "debug" in reasons or "buggy" in reasons or not (draft.get("bug") or {}).get("buggy_code"):
        draft = _apply_surgical_debug_bug(draft)
    draft["fix_summary"] = "Preserved problem intent; injected a DEBUG-only regression where needed (mock provider)."
    return draft


def _mock_challenge_fix_chat(meta: dict | None = None) -> dict[str, Any]:
    """Offline chat repair: explain + apply surgical DEBUG bug when that is the failure."""
    meta = meta or {}
    current = meta.get("current") if isinstance(meta.get("current"), dict) else {}
    report = meta.get("validation_report") if isinstance(meta.get("validation_report"), dict) else {}
    reasons = [str(r) for r in (report.get("reasons") or [])]
    blob = " ".join(reasons).lower()
    msg = str(meta.get("message") or "").lower()
    wants_fix = any(w in msg for w in ("fix", "repair", "apply", "bug", "debug", "please", "yes")) or not msg
    if ("debug" in blob or "buggy" in blob) and wants_fix and current:
        patched = _apply_surgical_debug_bug(dict(current))
        return {
            "reply": (
                "The reference already passes. The buggy version still passed every DEBUG test, "
                "so I injected a DEBUG-only special-case regression. Re-validate to confirm."
            ),
            "apply_changes": True,
            "patch": {
                "starter_code": patched.get("starter_code"),
                "reference_solution": patched.get("reference_solution"),
                "bug": patched.get("bug"),
                "test_cases": patched.get("test_cases"),
                "language_variants": patched.get("language_variants"),
            },
            "fix_summary": "Injected a DEBUG-only regression into buggy_code.",
        }
    return {
        "reply": (
            "Validation needs the buggy code to fail at least one DEBUG test while still passing PUBLIC. "
            "Tell me to fix the bug (or paste what you want changed) and I will apply a patch."
        ),
        "apply_changes": False,
        "patch": None,
        "fix_summary": "",
    }


def _merge_repair_onto_current(current: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
    """Keep problem identity from `current`; take executable fixes from `draft`."""
    merged = dict(draft)
    # Never let the model silently change identity fields.
    for key in ("title", "statement", "language", "entrypoint", "difficulty"):
        if current.get(key) not in (None, ""):
            merged[key] = current[key]
    # Duration / budget: prefer current when draft omitted them.
    for key in ("default_duration_min", "default_token_budget"):
        if draft.get(key) in (None, "") and current.get(key) not in (None, ""):
            merged[key] = current[key]
    # Never drop the bug if the current challenge had one.
    cur_bug = current.get("bug") if isinstance(current.get("bug"), dict) else None
    new_bug = draft.get("bug") if isinstance(draft.get("bug"), dict) else None
    if cur_bug and str(cur_bug.get("buggy_code") or "").strip():
        if not (new_bug and str(new_bug.get("buggy_code") or "").strip()):
            merged["bug"] = cur_bug
    # Keep at least PUBLIC+DEBUG coverage if the model returned a thin suite.
    cur_tests = current.get("test_cases") if isinstance(current.get("test_cases"), list) else []
    new_tests = draft.get("test_cases") if isinstance(draft.get("test_cases"), list) else []
    cur_kinds = {str(t.get("kind") or "").upper() for t in cur_tests if isinstance(t, dict)}
    new_kinds = {str(t.get("kind") or "").upper() for t in new_tests if isinstance(t, dict)}
    if "DEBUG" in cur_kinds and "DEBUG" not in new_kinds and cur_tests:
        merged["test_cases"] = cur_tests
    if not new_tests and cur_tests:
        merged["test_cases"] = cur_tests
    if not str(merged.get("reference_solution") or "").strip() and current.get("reference_solution"):
        merged["reference_solution"] = current["reference_solution"]
    if not str(merged.get("starter_code") or "").strip() and current.get("starter_code"):
        merged["starter_code"] = current["starter_code"]
    return merged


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
    if not (bug_raw and str(bug_raw.get("buggy_code") or "").strip()):
        # Prefer a bug carried via defaults (current challenge) so Fix with AI cannot delete it.
        fallback_bug = defaults.get("bug") if isinstance(defaults.get("bug"), dict) else None
        if fallback_bug and str(fallback_bug.get("buggy_code") or "").strip():
            bug_raw = fallback_bug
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
    out = {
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
    if language == language_module.ANY_LANGUAGE and isinstance(raw.get("language_variants"), dict):
        out["language_variants"] = raw["language_variants"]
    return out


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
            "When language is `any`, still author executable Python for the top-level code fields; "
            "JavaScript and Java variants are generated in a follow-up step and stored for candidates."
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
        draft, variant_result = ensure_language_variants_on_draft(draft, provider=provider)
        if variant_result is not None:
            result = _merge_llm_usage(result, variant_result)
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
            draft = normalize_challenge_draft(raw, defaults=defaults)
            draft, variant_result = ensure_language_variants_on_draft(draft, provider=provider)
            if variant_result is not None:
                result = _merge_llm_usage(result, variant_result)
            return draft, result
        except ValueError:
            logger.warning("Challenge draft JSON parsed but failed normalization; using template fallback.")

    draft = _template_challenge_from_brief(
        brief=brief, difficulty=fallback_difficulty, language=language,
        title_hint=title_hint, entrypoint_hint=entrypoint_hint,
    )
    draft, variant_result = ensure_language_variants_on_draft(draft, provider=provider)
    if variant_result is not None:
        result = _merge_llm_usage(result, variant_result)
    result.provider = f"{result.provider}-template-fallback"
    result.error = "AI reply was incomplete; filled a starter template from your brief. Review and edit before Validate."
    logger.warning("challenge_author fell back to template (brief=%r provider=%s)", brief[:80], result.provider)
    return draft, result


def repair_challenge(
    *,
    current: dict[str, Any],
    validation_report: dict[str, Any],
    max_output_tokens: int = 7000,
    provider=None,
) -> tuple[dict[str, Any], str, LLMResult]:
    """Ask the LLM to repair a failing challenge draft. Returns (draft, fix_summary, llm_result).

    Preserves problem identity (title/statement/language/entrypoint/bug). Does **not**
    replace the challenge with an unrelated template when the model fails — raises ValueError instead.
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
        "instructions": (
            "Keep the same problem. Fix only what the failure_reasons require. "
            "Always return a bug with buggy_code. Never switch to a different example problem."
        ),
    }
    messages = [{
        "role": "user",
        "content": (
            "Validation failed. Return one complete fixed JSON object so validation passes.\n\n"
            + json.dumps(payload, default=str)[:24000]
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
        "bug": current.get("bug"),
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
                    "Keep the same title/statement/language/entrypoint. Always include bug.buggy_code. "
                    f"Fix these issues: {'; '.join(reasons)[:1200]}"
                ),
            }],
            max_output_tokens=max_output_tokens,
            meta=meta,
            provider=provider,
        )
        result = _merge_llm_usage(result, retry)
        raw = parse_json_object(retry.text)

    # Mock provider may return a structured repair via meta-driven path when text is empty.
    if raw is None and result.provider == "mock":
        raw = _mock_challenge_fix(meta)

    if raw is not None:
        fix_summary = str(raw.pop("fix_summary", "") or "").strip() or "Applied AI repairs to make validation pass."
        try:
            draft = normalize_challenge_draft(raw, defaults=defaults)
            draft = _merge_repair_onto_current(current, draft)
            reasons_blob = " ".join(str(r) for r in reasons).lower()
            if "debug" in reasons_blob or "buggy" in reasons_blob:
                draft = _apply_surgical_debug_bug(draft)
                if "debug" not in fix_summary.lower():
                    fix_summary = (fix_summary + " Ensured buggy_code fails at least one DEBUG test.").strip()
            return draft, fix_summary, result
        except ValueError as exc:
            logger.warning("challenge_fix JSON normalized failed: %s", exc)
            result.error = str(exc)
            raise ValueError(f"AI fix returned an invalid challenge draft: {exc}") from exc

    result.error = result.error or "AI fix reply was incomplete or not valid JSON."
    raise ValueError(
        "AI could not produce a usable fix for this challenge. "
        "Edit the reference solution, tests or buggy code manually, then Validate again."
    )


def fix_challenge_chat(
    *,
    current: dict[str, Any],
    validation_report: dict[str, Any],
    message: str,
    history: list[dict[str, str]] | None = None,
    max_output_tokens: int = 5000,
    provider=None,
) -> tuple[dict[str, Any], LLMResult]:
    """Conversational repair. Returns (chat_payload, llm_result).

    chat_payload: {reply, apply_changes, patch|None, fix_summary}
    """
    system = PROMPTS["challenge_fix_chat"]
    reasons = validation_report.get("reasons") or []
    history = history or []
    transcript = []
    for turn in history[-8:]:
        role = str(turn.get("role") or "user")
        if role not in {"user", "assistant"}:
            role = "user"
        content = str(turn.get("content") or "").strip()
        if content:
            transcript.append({"role": role, "content": content[:2000]})
    context = {
        "failure_reasons": reasons,
        "validation": {
            "ok": validation_report.get("ok"),
            "reference": validation_report.get("reference"),
            "bug": validation_report.get("bug"),
            "variants": validation_report.get("variants"),
        },
        "current_challenge": {
            "title": current.get("title"),
            "statement": (current.get("statement") or "")[:800],
            "difficulty": current.get("difficulty"),
            "language": current.get("language"),
            "entrypoint": current.get("entrypoint"),
            "starter_code": (current.get("starter_code") or "")[:1500],
            "reference_solution": (current.get("reference_solution") or "")[:2500],
            "bug": current.get("bug"),
            "test_cases": current.get("test_cases"),
            "language_variants": current.get("language_variants"),
        },
        "admin_message": message,
    }
    messages = list(transcript)
    messages.append({
        "role": "user",
        "content": (
            "Help fix this challenge. Prefer apply_changes=true with a concrete patch when the fix is clear.\n\n"
            + json.dumps(context, default=str)[:22000]
        ),
    })
    meta = {
        "json_object": True,
        "current": current,
        "validation_report": validation_report,
        "message": message,
    }
    result = generate(
        "challenge_fix_chat", system, messages, max_output_tokens=max_output_tokens, meta=meta, provider=provider,
    )
    raw = parse_json_object(result.text) if result.text else None
    if raw is None:
        raw = _mock_challenge_fix_chat(meta)
        if result.provider not in {"mock", "mock-fallback"}:
            result = _merge_llm_usage(result, LLMResult(text=json.dumps(raw), provider="mock-fallback"))

    reply = str(raw.get("reply") or "").strip() or "I looked at the validation failure."
    apply_changes = bool(raw.get("apply_changes"))
    patch = raw.get("patch") if isinstance(raw.get("patch"), dict) else None
    fix_summary = str(raw.get("fix_summary") or "").strip()

    # If the model talked but the failure is clearly a DEBUG bug miss, force a surgical patch.
    reasons_blob = " ".join(str(r) for r in reasons).lower()
    if (not apply_changes or not patch) and ("does not fail any debug" in reasons_blob or "failing debug tests: none" in reasons_blob):
        if any(w in message.lower() for w in ("fix", "repair", "apply", "bug", "please", "yes", "do it")) or not history:
            patched = _apply_surgical_debug_bug(dict(current))
            apply_changes = True
            patch = {
                "starter_code": patched.get("starter_code"),
                "reference_solution": patched.get("reference_solution"),
                "bug": patched.get("bug"),
                "test_cases": patched.get("test_cases"),
                "language_variants": patched.get("language_variants"),
            }
            fix_summary = fix_summary or "Injected a DEBUG-only regression into buggy_code."
            reply = reply + " I also prepared a DEBUG-only bug patch to apply."

    return {
        "reply": reply,
        "apply_changes": apply_changes,
        "patch": patch,
        "fix_summary": fix_summary,
    }, result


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
