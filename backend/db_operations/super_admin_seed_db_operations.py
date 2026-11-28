"""Database access for the Super Admin challenge-seed dataset table.

Holds only data-access operations for `super_admin_challenges_seed`; the
import workflow itself lives in services/super_admin_seed_service.py.
"""
from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterable

from sqlalchemy import String, cast, delete, func, insert, or_, select, text
from sqlalchemy.orm import Session

from db_operations.models import SuperAdminChallengeSeed


def count_seeds(db: Session) -> int:
    """Total number of imported dataset rows."""
    return int(db.scalar(select(func.count()).select_from(SuperAdminChallengeSeed)) or 0)


def count_seeds_by_split(db: Session) -> dict[str, int]:
    """Row count per dataset split, e.g. {"train": 1951, "test": 175}."""
    rows = db.execute(
        select(SuperAdminChallengeSeed.split, func.count()).group_by(SuperAdminChallengeSeed.split)
    ).all()
    return {split: count for split, count in rows}


def list_task_ids(db: Session) -> set[str]:
    """All `task_id` values already present (used to skip duplicates)."""
    return set(db.scalars(select(SuperAdminChallengeSeed.task_id)))


def get_seed_by_task_id(db: Session, task_id: str) -> SuperAdminChallengeSeed | None:
    return db.scalar(select(SuperAdminChallengeSeed).where(SuperAdminChallengeSeed.task_id == task_id))


def list_seeds(
    db: Session,
    *,
    split: str | None = None,
    difficulty: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[SuperAdminChallengeSeed]:
    """Page through imported rows, optionally filtered by split/difficulty."""
    stmt = select(SuperAdminChallengeSeed)
    if split:
        stmt = stmt.where(SuperAdminChallengeSeed.split == split)
    if difficulty:
        stmt = stmt.where(SuperAdminChallengeSeed.difficulty == difficulty)
    stmt = stmt.order_by(SuperAdminChallengeSeed.question_id).limit(limit).offset(offset)
    return list(db.scalars(stmt))


def insert_seed_batch(db: Session, rows: Iterable[dict]) -> int:
    """Bulk-insert a batch of row dicts; returns the number inserted.

    Uses a Core executemany insert because the dataset rows are large
    (the `trajectory` column dominates) and ORM instance tracking would
    hold the whole import in memory.
    """
    payload = list(rows)
    if not payload:
        return 0
    db.execute(insert(SuperAdminChallengeSeed), payload)
    db.commit()
    return len(payload)


def delete_all_seeds(db: Session) -> int:
    """Remove every imported row; returns how many were deleted."""
    removed = db.execute(delete(SuperAdminChallengeSeed)).rowcount or 0
    db.commit()
    return int(removed)


# ---- Browsing the seed as "generally available" challenges -------------------
# Per the team's decision, converting dataset rows into the challenge shape
# the UI uses (title, level, tests, ...) is done here, next to the queries.
# The dataset's reference solution (`completion`) and the LLM columns
# (`prompt`, `query`, `response`) are never returned by these functions.

SEED_LANGUAGE = "python"  # every row of newfacade/LeetCodeDataset is Python
PUBLIC_TEST_COUNT = 3  # first N dataset tests are PUBLIC, the rest HIDDEN

_SMALL_WORDS = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with"}
_ROMAN = {"ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"}
_NAME_VALUE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*(.*?)\s*$", re.DOTALL)


def title_from_task_id(task_id: str) -> str:
    """'add-two-numbers' -> 'Add Two Numbers'; 'swap-nodes-ii' -> 'Swap Nodes II'."""
    words = [w for w in task_id.split("-") if w]
    out: list[str] = []
    for index, word in enumerate(words):
        if word in _ROMAN:
            out.append(word.upper())
        elif index > 0 and word in _SMALL_WORDS:
            out.append(word)
        else:
            out.append(word[:1].upper() + word[1:])
    return " ".join(out) or task_id


def _split_top_level(text_value: str) -> list[str]:
    """Split on commas that are not inside brackets or quotes."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    escaped = False
    for ch in text_value:
        if quote:
            buf.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch in "([{":
            depth += 1
            buf.append(ch)
        elif ch in ")]}":
            depth = max(depth - 1, 0)
            buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return [p for p in parts if p.strip()]


def _parse_value(raw: str) -> tuple[bool, object]:
    """Best-effort parse of one value written as JSON or as a Python literal."""
    candidate = raw.strip()
    if not candidate:
        return False, None
    try:
        return True, json.loads(candidate)
    except ValueError:
        pass
    try:
        return True, ast.literal_eval(candidate)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return False, None


def parse_test_input(raw: str) -> tuple[list | None, list[str] | None, bool]:
    """Turn a test input written in any notation into positional arguments.

    Returns (args, arg_names, fully_parsed):
    * `nums = [2,7], target = 9`  -> ([[2,7], 9], ["nums","target"], True)
    * `[[1,2],3]` (a JSON/Python list) -> ([[1,2],3], None, True), read as the
      positional argument list, the same convention the challenge form used.
    * anything else (plain text, constructor calls, ...) -> (None, None, False);
      the raw text is always kept alongside, so nothing is lost.
    """
    segments = _split_top_level(raw)
    if segments and all(_NAME_VALUE.match(seg) for seg in segments):
        names: list[str] = []
        args: list = []
        all_ok = True
        for seg in segments:
            match = _NAME_VALUE.match(seg)
            names.append(match.group(1))
            ok, value = _parse_value(match.group(2))
            all_ok = all_ok and ok
            args.append(value if ok else match.group(2))
        return args, names, all_ok
    ok, value = _parse_value(raw)
    if ok and isinstance(value, list):
        return value, None, True
    return None, None, False


def build_test_views(input_output: list | None) -> list[dict]:
    """Dataset `input_output` pairs -> test dicts (raw text + best-effort parsed)."""
    views: list[dict] = []
    for index, pair in enumerate(input_output or [], start=1):
        raw_in = str(pair.get("input", ""))
        raw_out = str(pair.get("output", ""))
        args, arg_names, input_ok = parse_test_input(raw_in)
        output_ok, expected = _parse_value(raw_out)
        views.append(
            {
                "kind": "PUBLIC" if index <= PUBLIC_TEST_COUNT else "HIDDEN",
                "name": f"test_{index}",
                "input": raw_in,
                "output": raw_out,
                "args": args,
                "arg_names": arg_names,
                "expected": expected if output_ok else None,
                "parsed": bool(input_ok and output_ok),
            }
        )
    return views


def _summary_view(row, test_count: int) -> dict:
    """`row` is a seed ORM object or a column-subset result row."""
    return {
        "id": row.id,
        "task_id": row.task_id,
        "question_id": row.question_id,
        "title": title_from_task_id(row.task_id),
        "difficulty": row.difficulty.upper(),
        "tags": list(row.tags or []),
        "language": SEED_LANGUAGE,
        "entrypoint": row.entry_point,
        "split": row.split,
        "test_count": int(test_count or 0),
    }


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_seed_challenges(
    db: Session,
    *,
    search: str | None = None,
    difficulty: str | None = None,
    tag: str | None = None,
    split: str | None = None,
    limit: int = 25,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """One page of challenge summaries plus the total number of matches.

    Only light columns are read; the large text columns stay on disk.
    """
    conditions = []
    if search and search.strip():
        term = search.strip().lower()
        like = f"%{_escape_like(term.replace(' ', '-'))}%"
        clause = SuperAdminChallengeSeed.task_id.like(like, escape="\\")
        if term.isdigit():
            clause = or_(clause, SuperAdminChallengeSeed.question_id == int(term))
        conditions.append(clause)
    if difficulty:
        conditions.append(func.lower(SuperAdminChallengeSeed.difficulty) == difficulty.strip().lower())
    if tag:
        needle = f'%"{_escape_like(json.dumps(tag)[1:-1])}"%'
        conditions.append(cast(SuperAdminChallengeSeed.tags, String).like(needle, escape="\\"))
    if split:
        conditions.append(SuperAdminChallengeSeed.split == split)

    total = int(
        db.scalar(select(func.count()).select_from(SuperAdminChallengeSeed).where(*conditions)) or 0
    )
    stmt = (
        select(
            SuperAdminChallengeSeed.id,
            SuperAdminChallengeSeed.task_id,
            SuperAdminChallengeSeed.question_id,
            SuperAdminChallengeSeed.difficulty,
            SuperAdminChallengeSeed.tags,
            SuperAdminChallengeSeed.split,
            SuperAdminChallengeSeed.entry_point,
            func.json_array_length(SuperAdminChallengeSeed.input_output).label("test_count"),
        )
        .where(*conditions)
        .order_by(SuperAdminChallengeSeed.question_id, SuperAdminChallengeSeed.task_id)
        .limit(limit)
        .offset(offset)
    )
    return [_summary_view(row, row.test_count) for row in db.execute(stmt)], total


def get_seed_challenge(db: Session, seed_id: str) -> dict | None:
    """Full challenge view of one seed row, or None when the id is unknown."""
    seed = db.get(SuperAdminChallengeSeed, seed_id)
    if seed is None:
        return None
    view = _summary_view(seed, len(seed.input_output or []))
    view["statement"] = (seed.problem_description or "").replace("\xa0", " ")
    view["starter_code"] = seed.starter_code or ""
    view["tests"] = build_test_views(seed.input_output)
    return view


def list_seed_filters(db: Session) -> dict:
    """Values for the filter controls: difficulties and tags with counts."""
    difficulties = [
        d.upper()
        for d in db.scalars(
            select(SuperAdminChallengeSeed.difficulty).distinct().order_by(SuperAdminChallengeSeed.difficulty)
        )
    ]
    order = {"EASY": 0, "MEDIUM": 1, "HARD": 2}
    difficulties.sort(key=lambda value: order.get(value, 99))
    tag_rows = db.execute(
        text(
            "SELECT je.value AS tag, COUNT(*) AS n "
            "FROM super_admin_challenges_seed s, json_each(s.tags) je "
            "GROUP BY je.value ORDER BY n DESC, je.value"
        )
    ).all()
    return {
        "total": count_seeds(db),
        "difficulties": difficulties,
        "tags": [{"tag": tag, "count": int(n)} for tag, n in tag_rows],
    }
