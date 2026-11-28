"""Business workflow for importing the Super Admin challenge-seed dataset.

Orchestrates modules/super_admin_seed_module.py (download + row shaping) and
db_operations/super_admin_seed_db_operations.py (persistence) to fill the
`super_admin_challenges_seed` table with the HuggingFace dataset
`newfacade/LeetCodeDataset`.

Can be run as a one-off loader:

    cd backend && .venv/bin/python -m services.super_admin_seed_service
    cd backend && .venv/bin/python -m services.super_admin_seed_service --reload
"""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy.orm import Session

from db_operations import super_admin_seed_db_operations as seed_db_ops
from modules import super_admin_seed_module as seed_module
from services.errors import ServiceError

logger = logging.getLogger(__name__)

# Parquet downloads are cached here; gitignored, like the SQLite files.
CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "dataset_cache"


def get_seed_summary(db: Session) -> dict:
    """Current contents of the seed table."""
    by_split = seed_db_ops.count_seeds_by_split(db)
    return {
        "dataset": seed_module.DATASET_REPO,
        "config": seed_module.DATASET_CONFIG,
        "total": seed_db_ops.count_seeds(db),
        "by_split": by_split,
    }


# ---- Browsing: the "generally available" challenges ---------------------------
_DIFFICULTIES = {"EASY", "MEDIUM", "HARD"}


def list_available_challenges(
    db: Session,
    *,
    search: str | None,
    difficulty: str | None,
    tag: str | None,
    split: str | None,
    limit: int,
    offset: int,
) -> dict:
    """One page of generally available challenges (seed table), filtered."""
    if difficulty and difficulty.upper() not in _DIFFICULTIES:
        raise ServiceError("difficulty must be EASY, MEDIUM or HARD.", 422)
    if split and split not in seed_module.SPLITS:
        raise ServiceError("split must be train or test.", 422)
    items, total = seed_db_ops.search_seed_challenges(
        db, search=search, difficulty=difficulty, tag=tag, split=split, limit=limit, offset=offset
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def get_available_challenge(db: Session, seed_id: str) -> dict:
    challenge = seed_db_ops.get_seed_challenge(db, seed_id)
    if challenge is None:
        raise ServiceError("Challenge not found.", 404)
    return challenge


def get_available_filters(db: Session) -> dict:
    return seed_db_ops.list_seed_filters(db)


def import_dataset(
    db: Session,
    *,
    splits: tuple[str, ...] = seed_module.SPLITS,
    reload: bool = False,
    cache_dir: Path | None = None,
) -> dict:
    """Import every dataset row into `super_admin_challenges_seed`.

    `reload=True` clears the table first; otherwise rows whose `task_id` is
    already stored are skipped, so the import is safe to re-run.
    """
    for split in splits:
        if split not in seed_module.SPLITS:
            raise ServiceError(f"Unknown dataset split '{split}'", status_code=422)

    target_cache = cache_dir or CACHE_DIR

    if reload:
        removed = seed_db_ops.delete_all_seeds(db)
        logger.info("Cleared %d existing seed rows before reload", removed)

    known_task_ids = seed_db_ops.list_task_ids(db)
    report: dict = {
        "dataset": seed_module.DATASET_REPO,
        "config": seed_module.DATASET_CONFIG,
        "reload": reload,
        "splits": {},
        "inserted": 0,
        "skipped": 0,
    }

    for split in splits:
        try:
            parquet_path = seed_module.download_split(split, target_cache)
        except OSError as exc:  # network/filesystem failure
            raise ServiceError(
                f"Could not download dataset split '{split}': {exc}", status_code=503
            ) from exc

        expected = seed_module.count_rows(parquet_path)
        inserted = skipped = 0

        for batch in seed_module.iter_seed_batches(parquet_path, split):
            fresh = [row for row in batch if row["task_id"] not in known_task_ids]
            skipped += len(batch) - len(fresh)
            if not fresh:
                continue
            inserted += seed_db_ops.insert_seed_batch(db, fresh)
            known_task_ids.update(row["task_id"] for row in fresh)

        report["splits"][split] = {
            "dataset_rows": expected,
            "inserted": inserted,
            "skipped": skipped,
        }
        report["inserted"] += inserted
        report["skipped"] += skipped
        logger.info(
            "Split %s: %d dataset rows → %d inserted, %d already present",
            split,
            expected,
            inserted,
            skipped,
        )

    report["total_in_table"] = seed_db_ops.count_seeds(db)
    report["by_split"] = seed_db_ops.count_seeds_by_split(db)
    return report


def _main() -> None:
    """One-off command-line loader (see module docstring)."""
    import argparse

    from config.database import Base, SessionLocal, engine
    from config.logger_config import setup_logging

    parser = argparse.ArgumentParser(description="Import the Super Admin challenge-seed dataset.")
    parser.add_argument("--reload", action="store_true", help="clear the table before importing")
    parser.add_argument("--split", action="append", dest="splits", choices=list(seed_module.SPLITS))
    args = parser.parse_args()

    setup_logging()
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        result = import_dataset(
            db,
            splits=tuple(args.splits) if args.splits else seed_module.SPLITS,
            reload=args.reload,
        )
    finally:
        db.close()

    print(
        f"{result['dataset']} ({result['config']}): "
        f"{result['inserted']} inserted, {result['skipped']} skipped, "
        f"{result['total_in_table']} rows in table {result['by_split']}"
    )


if __name__ == "__main__":
    _main()
