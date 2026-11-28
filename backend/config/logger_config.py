"""Centralised logging configuration.

Every other file obtains its logger with `logging.getLogger(__name__)`.
Only this module creates handlers. Log files are written to backend/logger/
as backend_YYYY-MM-DD.log, rotated daily and kept for 30 days.
"""
from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from config.config import BACKEND_DIR, settings

_CONFIGURED = False
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def _rotated_name(default_name: str) -> str:
    """Turn 'backend.log.2026-11-27' into 'backend_2026-11-27.log'."""
    path = Path(default_name)
    stem, _, date_part = path.name.partition(".log.")
    if date_part:
        return str(path.with_name(f"{stem}_{date_part}.log"))
    return default_name


def setup_logging() -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return

    log_dir = BACKEND_DIR / settings.logging.directory
    log_dir.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, settings.logging.level.upper(), logging.INFO)
    formatter = logging.Formatter(LOG_FORMAT)

    file_handler = logging.handlers.TimedRotatingFileHandler(
        filename=log_dir / "backend.log",
        when="midnight",
        interval=1,
        backupCount=settings.logging.retention_days,
        encoding="utf-8",
        utc=False,
    )
    file_handler.suffix = "%Y-%m-%d"
    file_handler.namer = _rotated_name
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(level)
    # Replace any handlers that uvicorn or a previous call registered.
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.addHandler(file_handler)
    root.addHandler(console_handler)

    # Route uvicorn loggers through the same handlers.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers = []
        uv_logger.propagate = True

    _CONFIGURED = True
    logging.getLogger(__name__).info("Logging initialised (level=%s, dir=%s)", settings.logging.level, log_dir)
