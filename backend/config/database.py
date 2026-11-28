"""SQLAlchemy engine and session configuration (SQLite by default).

db_operations/ modules import `get_session`/`SessionLocal` from here; nothing
else should open database sessions.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config.config import settings

logger = logging.getLogger(__name__)

_url = settings.database.url
_connect_args = {"check_same_thread": False} if _url.startswith("sqlite") else {}

if _url.startswith("sqlite:///"):
    Path(_url.replace("sqlite:///", "", 1)).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(_url, connect_args=_connect_args, future=True)

if _url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - driver hook
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def ensure_schema() -> None:
    """Lightweight additive migrations for SQLite (create_all does not alter existing tables)."""
    if not _url.startswith("sqlite"):
        return
    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(sessions)")).fetchall()}
        if "selected_language" not in cols:
            conn.execute(text("ALTER TABLE sessions ADD COLUMN selected_language VARCHAR(30) DEFAULT 'python'"))
            logger.info("Added sessions.selected_language column")

        ai_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(ai_connections)")).fetchall()}
        if ai_cols and "subscription_id" not in ai_cols:
            conn.execute(text("ALTER TABLE ai_connections ADD COLUMN subscription_id VARCHAR(120)"))
            logger.info("Added ai_connections.subscription_id column")

        user_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
        if user_cols:
            if "invite_token" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN invite_token VARCHAR(64)"))
                logger.info("Added users.invite_token column")
            if "invite_code" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN invite_code VARCHAR(20)"))
                logger.info("Added users.invite_code column")
            if "invite_expires_at" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN invite_expires_at DATETIME"))
                logger.info("Added users.invite_expires_at column")


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
