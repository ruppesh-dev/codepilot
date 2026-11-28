"""Programming-language helpers for challenges and candidate sessions."""
from __future__ import annotations

import re
import shutil

LANGUAGE_OPTIONS: dict[str, dict[str, str | bool]] = {
    "python": {"label": "Python", "ext": "py", "executable": True},
    "javascript": {"label": "JavaScript", "ext": "js", "executable": True},
    "java": {"label": "Java", "ext": "java", "executable": True},
}

ANY_LANGUAGE = "any"
VALID_CHALLENGE_LANGUAGES = (*LANGUAGE_OPTIONS.keys(), ANY_LANGUAGE)

# Order matters: javascript before java so "javascript" is not read as java.
_BRIEF_LANGUAGE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(javascript|typescript|node\.?js)\b|(?<![A-Za-z])js(?![A-Za-z])", re.I), "javascript"),
    (re.compile(r"\bjava\b", re.I), "java"),
    (re.compile(r"\b(python|pythonic)\b", re.I), "python"),
)


def normalize_language(value: str | None, *, default: str = "python") -> str:
    lang = (value or default).strip().lower()
    if lang in LANGUAGE_OPTIONS or lang == ANY_LANGUAGE:
        return lang
    return default


def detect_language_from_text(text: str | None) -> str:
    """Infer challenge language from an admin brief. Defaults to `any` when none is named."""
    blob = (text or "").strip()
    if not blob:
        return ANY_LANGUAGE
    for pattern, lang in _BRIEF_LANGUAGE_PATTERNS:
        if pattern.search(blob):
            return lang
    return ANY_LANGUAGE


def resolve_assist_language(explicit: str | None, brief: str | None) -> str:
    """Language for AI challenge authoring: explicit choice wins; else detect from brief; else any."""
    if explicit and str(explicit).strip():
        return normalize_language(explicit, default=ANY_LANGUAGE)
    return detect_language_from_text(brief)


DIFFICULTY_DEFAULTS: dict[str, dict[str, int]] = {
    "EASY": {"default_duration_min": 45, "default_token_budget": 12000},
    "MEDIUM": {"default_duration_min": 75, "default_token_budget": 20000},
    "HARD": {"default_duration_min": 105, "default_token_budget": 30000},
}


def detect_difficulty_from_text(text: str | None) -> str | None:
    """Return EASY|MEDIUM|HARD when the brief names one; otherwise None (AI / defaults decide)."""
    blob = (text or "").lower()
    if not blob:
        return None
    if re.search(r"\b(hard|difficult|advanced|expert|challenging)\b", blob):
        return "HARD"
    if re.search(r"\b(easy|beginner|simple|basic|introductory)\b", blob):
        return "EASY"
    if re.search(r"\b(medium|intermediate|moderate)\b", blob):
        return "MEDIUM"
    return None


def detect_duration_from_text(text: str | None) -> int | None:
    """Pick up an explicit duration like '90 min' / '60 minutes' from the brief."""
    blob = text or ""
    m = re.search(r"\b(\d{1,3})\s*(?:min(?:ute)?s?)\b", blob, re.I)
    if not m:
        return None
    minutes = int(m.group(1))
    if 15 <= minutes <= 240:
        return minutes
    return None


def defaults_for_difficulty(difficulty: str | None) -> dict[str, int]:
    key = (difficulty or "MEDIUM").upper()
    if key not in DIFFICULTY_DEFAULTS:
        key = "MEDIUM"
    return dict(DIFFICULTY_DEFAULTS[key])


def label_for(language: str) -> str:
    lang = normalize_language(language)
    if lang == ANY_LANGUAGE:
        return "Any (candidate chooses)"
    return str(LANGUAGE_OPTIONS.get(lang, {}).get("label") or lang)


def filename_for(language: str) -> str:
    lang = normalize_language(language)
    if lang == ANY_LANGUAGE:
        lang = "python"
    ext = LANGUAGE_OPTIONS.get(lang, {}).get("ext", "txt")
    return f"solution.{ext}"


def runtime_available(language: str) -> bool:
    """Whether this host can actually run automated tests for `language`."""
    lang = normalize_language(language)
    if lang == "python":
        return True
    if lang == "javascript":
        return bool(shutil.which("node"))
    if lang == "java":
        return bool(shutil.which("javac") and shutil.which("java"))
    return False


def is_executable(language: str) -> bool:
    lang = normalize_language(language)
    if lang == ANY_LANGUAGE:
        return False
    if not bool(LANGUAGE_OPTIONS.get(lang, {}).get("executable")):
        return False
    return runtime_available(lang)


def candidate_language_choices(challenge_language: str, org_allowed: list[str] | None) -> list[str]:
    """Languages a candidate may use for this challenge.

    For `any`, offer every org-allowed language among python / javascript / java.
    The workspace switches starter + entrypoint from language_variants; shared tests keep the same I/O.
    """
    challenge_language = normalize_language(challenge_language)
    allowed = [normalize_language(x) for x in (org_allowed or list(LANGUAGE_OPTIONS.keys()))]
    allowed = [x for x in allowed if x in LANGUAGE_OPTIONS]
    if not allowed:
        allowed = ["python"]
    if challenge_language == ANY_LANGUAGE:
        # Prefer a stable order matching LANGUAGE_OPTIONS.
        return [lang for lang in LANGUAGE_OPTIONS if lang in allowed] or ["python"]
    if challenge_language in allowed:
        return [challenge_language]
    # Platform challenge language outside org entitlement — still lock to challenge language.
    return [challenge_language]


def resolve_selected_language(
    challenge_language: str,
    selected: str | None,
    org_allowed: list[str] | None,
) -> str:
    choices = candidate_language_choices(challenge_language, org_allowed)
    if selected and normalize_language(selected) in choices:
        return normalize_language(selected)
    return choices[0]


def language_locked(challenge_language: str) -> bool:
    return normalize_language(challenge_language) != ANY_LANGUAGE


def starter_stub(language: str, entrypoint: str) -> str:
    """Minimal stub when a candidate switches language under 'any'."""
    lang = normalize_language(language)
    if lang == ANY_LANGUAGE:
        lang = "python"
    name = (entrypoint or "solve").strip() or "solve"
    if lang == "javascript":
        return f"function {name}(...args) {{\n  // TODO\n  return null;\n}}\n\nmodule.exports = {{ {name} }};\n"
    if lang == "java":
        return (
            "import java.util.*;\n\n"
            "public class Solution {\n"
            f"    public static Object {name}(Object... args) {{\n"
            "        // TODO\n"
            "        return null;\n"
            "    }\n"
            "}\n"
        )
    return f"def {name}(*args):\n    # TODO\n    pass\n"


def starter_for_challenge(
    challenge_language: str,
    selected_language: str,
    entrypoint: str,
    authored_starter: str | None,
    *,
    variant_starter: str | None = None,
) -> str:
    """Editor template shown to the candidate for the active language.

    Prefer the per-language variant starter when present (language=any).
    """
    selected = normalize_language(selected_language)
    if (variant_starter or "").strip():
        text = variant_starter.strip()
        return text if text.endswith("\n") else text + "\n"
    locked = language_locked(challenge_language)
    authored = (authored_starter or "").strip()
    if locked and normalize_language(challenge_language) == selected and authored:
        return authored_starter if authored_starter.endswith("\n") else authored_starter + "\n"
    if not locked and selected == "python" and authored:
        return authored_starter if authored_starter.endswith("\n") else authored_starter + "\n"
    return starter_stub(selected, entrypoint)
