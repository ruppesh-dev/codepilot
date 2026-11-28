"""Per-language challenge payloads when challenge.language == 'any'.

Shared across languages: title, statement, difficulty, test I/O (args/expected).
Per language: entrypoint, starter_code, reference_solution, bug.
"""
from __future__ import annotations

from typing import Any

from modules import language_module

VARIANT_LANGS = ("python", "javascript", "java")


def empty_variant(language: str, entrypoint: str = "solve") -> dict[str, Any]:
    lang = language_module.normalize_language(language, default="python")
    if lang == language_module.ANY_LANGUAGE:
        lang = "python"
    name = (entrypoint or "solve").strip() or "solve"
    return {
        "entrypoint": name,
        "starter_code": language_module.starter_stub(lang, name),
        "reference_solution": "",
        "bug": None,
    }


def variant_from_challenge_fields(
    *,
    entrypoint: str,
    starter_code: str,
    reference_solution: str,
    bug: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "entrypoint": (entrypoint or "solve").strip() or "solve",
        "starter_code": starter_code or "",
        "reference_solution": reference_solution or "",
        "bug": bug if isinstance(bug, dict) and str(bug.get("buggy_code") or "").strip() else None,
    }


def normalize_variants(raw: Any, *, fallback: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Return a dict keyed by python/javascript/java with required fields."""
    out: dict[str, dict[str, Any]] = {}
    src = raw if isinstance(raw, dict) else {}
    fb = fallback or {}
    base_ep = str(fb.get("entrypoint") or "solve")
    for lang in VARIANT_LANGS:
        row = src.get(lang) if isinstance(src.get(lang), dict) else {}
        ep = str(row.get("entrypoint") or fb.get("entrypoint") or base_ep).strip() or "solve"
        starter = str(row.get("starter_code") or "").strip()
        if not starter and lang == "python":
            starter = str(fb.get("starter_code") or "")
        if not starter:
            starter = language_module.starter_stub(lang, ep)
        ref = str(row.get("reference_solution") or "").strip()
        if not ref and lang == "python":
            ref = str(fb.get("reference_solution") or "")
        bug = row.get("bug") if isinstance(row.get("bug"), dict) else None
        if not (bug and str(bug.get("buggy_code") or "").strip()) and lang == "python":
            bug = fb.get("bug") if isinstance(fb.get("bug"), dict) else None
        if bug and not str(bug.get("buggy_code") or "").strip():
            bug = None
        if bug:
            bug = {
                "title": str(bug.get("title") or "Injected regression").strip() or "Injected regression",
                "description": str(bug.get("description") or "").strip(),
                "buggy_code": str(bug.get("buggy_code")).rstrip() + "\n",
                "hint": str(bug.get("hint") or "").strip(),
            }
        out[lang] = {
            "entrypoint": ep,
            "starter_code": starter if starter.endswith("\n") else starter + "\n",
            "reference_solution": ref if not ref or ref.endswith("\n") else ref + "\n",
            "bug": bug,
        }
    return out


def ensure_variants_for_challenge(ch) -> dict[str, dict[str, Any]]:
    """Build/normalize language_variants from ORM challenge (+ existing JSON).

    For language=any, returns python/javascript/java. For a locked language, still
    returns a full dict but the locked language is filled from top-level columns.
    """
    bug = None
    if getattr(ch, "bug", None) is not None:
        bug = {
            "title": ch.bug.title,
            "description": ch.bug.description,
            "buggy_code": ch.bug.buggy_code,
            "hint": ch.bug.hint,
        }
    primary = variant_from_challenge_fields(
        entrypoint=ch.entrypoint,
        starter_code=ch.starter_code,
        reference_solution=ch.reference_solution,
        bug=bug,
    )
    locked = language_module.normalize_language(getattr(ch, "language", None), default="python")
    existing = getattr(ch, "language_variants", None) or {}
    if locked != language_module.ANY_LANGUAGE:
        # Locked challenge: top-level columns ARE that language's payload.
        merged = dict(existing) if isinstance(existing, dict) else {}
        merged[locked if locked in VARIANT_LANGS else "python"] = primary
        return normalize_variants(merged, fallback=primary if locked == "python" else empty_variant("python", primary["entrypoint"]))
    return normalize_variants(existing, fallback=primary)


def get_variant(ch, language: str) -> dict[str, Any]:
    lang = language_module.normalize_language(language, default="python")
    if lang == language_module.ANY_LANGUAGE:
        lang = "python"
    locked = language_module.normalize_language(getattr(ch, "language", None), default="python")
    if locked != language_module.ANY_LANGUAGE:
        # Always prefer top-level columns for a locked challenge.
        bug = None
        if getattr(ch, "bug", None) is not None:
            bug = {
                "title": ch.bug.title,
                "description": ch.bug.description,
                "buggy_code": ch.bug.buggy_code,
                "hint": ch.bug.hint,
            }
        return variant_from_challenge_fields(
            entrypoint=ch.entrypoint,
            starter_code=ch.starter_code,
            reference_solution=ch.reference_solution,
            bug=bug,
        )
    variants = ensure_variants_for_challenge(ch)
    return variants.get(lang) or variants["python"]


def active_entrypoint(ch, language: str) -> str:
    return str(get_variant(ch, language).get("entrypoint") or ch.entrypoint or "solve")


def active_starter(ch, language: str) -> str:
    return str(get_variant(ch, language).get("starter_code") or "")


def active_reference(ch, language: str) -> str:
    return str(get_variant(ch, language).get("reference_solution") or "")


def active_bug_code(ch, language: str) -> str | None:
    bug = get_variant(ch, language).get("bug")
    if isinstance(bug, dict) and str(bug.get("buggy_code") or "").strip():
        return str(bug["buggy_code"])
    # Fall back to ORM bug for python / locked challenges
    if getattr(ch, "bug", None) is not None and language_module.normalize_language(language) in ("python", ch.language):
        return ch.bug.buggy_code
    return None


def sync_primary_from_python_variant(variants: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Map python variant back onto top-level challenge columns."""
    py = variants.get("python") or empty_variant("python")
    return {
        "entrypoint": py["entrypoint"],
        "starter_code": py["starter_code"],
        "reference_solution": py["reference_solution"],
        "bug": py.get("bug"),
    }


def variants_from_payload(payload) -> dict[str, dict[str, Any]] | None:
    """Build language_variants JSON from a ChallengeInput-like object (or None if not any)."""
    lang = language_module.normalize_language(getattr(payload, "language", None), default="python")
    if lang != language_module.ANY_LANGUAGE:
        return None
    bug = None
    if getattr(payload, "bug", None) is not None:
        bug = {
            "title": payload.bug.title,
            "description": payload.bug.description,
            "buggy_code": payload.bug.buggy_code,
            "hint": payload.bug.hint,
        }
    fallback = variant_from_challenge_fields(
        entrypoint=payload.entrypoint,
        starter_code=payload.starter_code,
        reference_solution=payload.reference_solution,
        bug=bug,
    )
    raw = getattr(payload, "language_variants", None)
    if raw is None:
        return normalize_variants({"python": fallback}, fallback=fallback)
    as_dict: dict[str, Any] = {}
    if isinstance(raw, dict):
        for key, val in raw.items():
            if hasattr(val, "model_dump"):
                as_dict[key] = val.model_dump()
            elif isinstance(val, dict):
                as_dict[key] = val
    as_dict.setdefault("python", fallback)
    return normalize_variants(as_dict, fallback=fallback)


def apply_variants_to_challenge(ch, variants: dict[str, dict[str, Any]] | None) -> None:
    """Persist variants on the ORM challenge and keep top-level python columns in sync."""
    if not variants:
        ch.language_variants = None
        return
    normalized = normalize_variants(variants)
    ch.language_variants = normalized
    primary = sync_primary_from_python_variant(normalized)
    ch.entrypoint = primary["entrypoint"]
    ch.starter_code = primary["starter_code"]
    ch.reference_solution = primary["reference_solution"]
