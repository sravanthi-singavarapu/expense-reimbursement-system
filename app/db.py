"""SQLite database connection, initialization, and transaction helpers."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app import config


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys, busy timeout, and Row factory enabled."""
    target = Path(db_path or config.DB_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a database connection inside a transaction."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    """Create tables, indexes, and default category spending limits if absent."""
    schema_file = Path(__file__).resolve().parent / "schema.sql"
    schema_sql = schema_file.read_text(encoding="utf-8")
    now = utc_now_iso()

    with db_session(db_path) as conn:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(schema_sql)
        for category, limit_amount in config.DEFAULT_CATEGORY_LIMITS.items():
            conn.execute(
                """
                INSERT INTO category_limits (category, monthly_limit, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(category) DO NOTHING
                """,
                (category, limit_amount, now),
            )
