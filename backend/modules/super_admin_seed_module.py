"""Core processing for the Super Admin challenge-seed dataset import.

Downloads the HuggingFace dataset `newfacade/LeetCodeDataset` as Parquet and
streams it as plain row dicts shaped for the `super_admin_challenges_seed`
table.

Parquet is read directly (rather than the datasets-server JSON rows API)
because that API truncates large cells, which would silently corrupt the
prompt, solution and test fields.

No database access here by design; services/super_admin_seed_service.py
persists what this module yields.
"""
from __future__ import annotations

import logging
import urllib.request
from collections.abc import Iterator
from pathlib import Path

logger = logging.getLogger(__name__)

DATASET_REPO = "newfacade/LeetCodeDataset"
DATASET_CONFIG = "default"
SPLITS = ("train", "test")

# Parquet conversion branch published by HuggingFace for every dataset.
_PARQUET_URL = (
    "https://huggingface.co/datasets/{repo}/resolve/refs%2Fconvert%2Fparquet"
    "/{config}/{split}/0000.parquet"
)

# Dataset feature names, in dataset order. Each becomes a column of the same
# name; `split` and the surrogate `id` are added by the service/model.
DATASET_FIELDS = (
    "task_id",
    "question_id",
    "difficulty",
    "tags",
    "problem_description",
    "starter_code",
    "estimated_date",
    "prompt",
    "completion",
    "entry_point",
    "test",
    "input_output",
    "query",
    "response",
)

# Rows average ~10 KB, so moderately sized batches are fine.
BATCH_SIZE = 100


def parquet_url(split: str) -> str:
    return _PARQUET_URL.format(repo=DATASET_REPO, config=DATASET_CONFIG, split=split)


def download_split(split: str, cache_dir: Path) -> Path:
    """Fetch one split's Parquet file into `cache_dir`, reusing any cached copy."""
    if split not in SPLITS:
        raise ValueError(f"unknown dataset split: {split!r}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"leetcode_{split}.parquet"
    if target.exists() and target.stat().st_size > 0:
        logger.info("Using cached Parquet for split %s (%d bytes)", split, target.stat().st_size)
        return target

    url = parquet_url(split)
    logger.info("Downloading dataset split %s from %s", split, url)
    partial = target.with_suffix(".partial")
    with urllib.request.urlopen(url, timeout=600) as response, partial.open("wb") as handle:
        while chunk := response.read(1 << 20):
            handle.write(chunk)
    partial.replace(target)
    logger.info("Downloaded split %s (%d bytes)", split, target.stat().st_size)
    return target


def count_rows(parquet_path: Path) -> int:
    """Row count straight from the Parquet footer (no data read)."""
    import pyarrow.parquet as pq  # imported lazily: only the importer needs it

    return pq.ParquetFile(parquet_path).metadata.num_rows


def iter_seed_rows(parquet_path: Path, split: str) -> Iterator[dict]:
    """Yield one dict per dataset record, keyed by the dataset's field names.

    Values are passed through unchanged: scalars stay scalars, `estimated_date`
    arrives as a datetime, and list/struct features arrive as Python lists of
    dicts that SQLAlchemy stores as JSON.
    """
    import pyarrow.parquet as pq  # imported lazily: only the importer needs it

    parquet_file = pq.ParquetFile(parquet_path)
    for batch in parquet_file.iter_batches(batch_size=BATCH_SIZE):
        for record in batch.to_pylist():
            row = {field: record[field] for field in DATASET_FIELDS}
            row["split"] = split
            yield row


def iter_seed_batches(parquet_path: Path, split: str, batch_size: int = BATCH_SIZE) -> Iterator[list[dict]]:
    """Group `iter_seed_rows` output into lists for bulk insertion."""
    batch: list[dict] = []
    for row in iter_seed_rows(parquet_path, split):
        batch.append(row)
        if len(batch) >= batch_size:
            yield batch
            batch = []
    if batch:
        yield batch
