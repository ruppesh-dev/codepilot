"""Lightweight schema upgrades for existing SQLite databases (no Alembic yet).

`Base.metadata.create_all` creates missing tables but never adds columns to existing ones,
so additive column changes are applied here at startup.
"""
from __future__ import annotations

import logging

from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from db_operations.models import Invitation

logger = logging.getLogger(__name__)


def _add_column_if_missing(conn, table: str, column: str, ddl: str) -> None:
    cols = {c["name"] for c in inspect(conn).get_columns(table)} if inspect(conn).has_table(table) else set()
    # inspect(conn) may not work the same — use PRAGMA for sqlite
    if not hasattr(conn, "execute"):
        return
    try:
        rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        cols = {row[1] for row in rows}
    except Exception:  # noqa: BLE001
        return
    if column not in cols:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))
        logger.info("Added %s.%s", table, column)


def ensure_schema(engine: Engine) -> None:
    with engine.begin() as conn:
        inv_columns = {row[1] for row in conn.execute(text("PRAGMA table_info(invitations)")).fetchall()} if _table_exists(conn, "invitations") else set()
        if "access_code" not in inv_columns:
            conn.execute(text("ALTER TABLE invitations ADD COLUMN access_code VARCHAR(32)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_invitations_access_code ON invitations (access_code)"))

        if _table_exists(conn, "sessions"):
            _alter(conn, "sessions", "selected_language", "selected_language VARCHAR(30) DEFAULT 'python'")
            _alter(conn, "sessions", "current_challenge_index", "current_challenge_index INTEGER DEFAULT 0")
            _alter(conn, "sessions", "challenge_started_at", "challenge_started_at DATETIME")
            _alter(conn, "sessions", "challenge_progress", "challenge_progress JSON DEFAULT '[]'")
            _alter(conn, "sessions", "webcam_ok", "webcam_ok BOOLEAN DEFAULT 0")
            _alter(conn, "sessions", "mic_ok", "mic_ok BOOLEAN DEFAULT 0")
            _alter(conn, "sessions", "proctor_checked_at", "proctor_checked_at DATETIME")
            _alter(conn, "sessions", "ready_to_start", "ready_to_start BOOLEAN DEFAULT 0")

        if _table_exists(conn, "scores"):
            _alter(conn, "scores", "review_decision", "review_decision VARCHAR(20)")
            _alter(conn, "scores", "review_notes", "review_notes TEXT DEFAULT ''")
            _alter(conn, "scores", "reviewed_at", "reviewed_at DATETIME")

        if _table_exists(conn, "candidates"):
            _alter(conn, "candidates", "mobile", "mobile VARCHAR(40)")

        if _table_exists(conn, "assessments"):
            _alter(conn, "assessments", "instructions", "instructions TEXT DEFAULT ''")
            _alter(conn, "assessments", "require_webcam", "require_webcam BOOLEAN DEFAULT 1")
            _alter(conn, "assessments", "require_mic", "require_mic BOOLEAN DEFAULT 1")

        if _table_exists(conn, "challenges"):
            _alter(conn, "challenges", "language_variants", "language_variants JSON")


def _table_exists(conn, name: str) -> bool:
    row = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name=:n"), {"n": name}).fetchone()
    return row is not None


def _alter(conn, table: str, column: str, ddl_fragment: str) -> None:
    cols = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
    if column not in cols:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl_fragment}"))
        logger.info("Added %s.%s", table, column)


def list_invitations_without_code(db: Session) -> list[Invitation]:
    return list(db.scalars(select(Invitation).where(Invitation.access_code.is_(None))))


def save_all(db: Session, objs: list) -> None:
    db.add_all(objs)
    db.commit()
