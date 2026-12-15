"""Password hashing, session management, and role-based access helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Iterable

from app import config


class AuthenticationError(Exception):
    """Raised when credentials or session tokens are invalid."""


class AuthorizationError(Exception):
    """Raised when an authenticated user lacks permission for an action."""


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256."""
    if not password or len(password) < 4:
        raise ValueError("Password must be at least 4 characters long.")
    salt_hex = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        config.PBKDF2_ITERATIONS,
    )
    return digest.hex(), salt_hex


def verify_password(password: str, expected_hash: str, salt_hex: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    if not password or not expected_hash or not salt_hex:
        return False
    candidate, _ = hash_password(password, salt=salt_hex)
    return hmac.compare_digest(candidate, expected_hash)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_session(conn: sqlite3.Connection, employee_id: int) -> str:
    """Create a persistent session token and return the raw bearer/cookie token."""
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    expires_at = (now + timedelta(hours=config.SESSION_TTL_HOURS)).isoformat()

    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(),))
    conn.execute(
        """
        INSERT INTO sessions (token_hash, employee_id, expires_at, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (token_hash, employee_id, expires_at, now.isoformat()),
    )
    return raw_token


def get_session_user(conn: sqlite3.Connection, raw_token: str | None) -> dict | None:
    """Look up an active employee from a session token, returning None if invalid/expired."""
    if not raw_token:
        return None
    token_hash = _hash_token(raw_token)
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    row = conn.execute(
        """
        SELECT e.id, e.employee_id, e.name, e.department, e.email, e.role, e.is_active, s.expires_at
        FROM sessions s
        JOIN employees e ON e.id = s.employee_id
        WHERE s.token_hash = ? AND s.expires_at >= ? AND e.is_active = 1
        """,
        (token_hash, now_iso),
    ).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "employee_id": row["employee_id"],
        "name": row["name"],
        "department": row["department"],
        "email": row["email"],
        "role": row["role"],
    }


def revoke_session(conn: sqlite3.Connection, raw_token: str | None) -> None:
    """Delete a session token on logout."""
    if not raw_token:
        return
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(raw_token),))


def require_roles(actor: dict | None, allowed_roles: Iterable[str]) -> dict:
    """Ensure actor is authenticated and holds one of the allowed roles."""
    if not actor:
        raise AuthenticationError("Authentication is required.")
    if actor.get("role") not in set(allowed_roles):
        raise AuthorizationError(
            f"Role '{actor.get('role')}' is not permitted to perform this action."
        )
    return actor
