"""Configuration and domain constants for the Employee Expense Reimbursement system."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
_DEFAULT_STORAGE_ROOT = (
    os.environ.get("EXPENSE_STORAGE_DIR")
    or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    or os.environ.get("RENDER_DISK_PATH")
)
STORAGE_ROOT = Path(_DEFAULT_STORAGE_ROOT) if _DEFAULT_STORAGE_ROOT else BASE_DIR

DATA_DIR = Path(os.environ.get("EXPENSE_DATA_DIR", STORAGE_ROOT / "data"))
UPLOAD_DIR = Path(os.environ.get("EXPENSE_UPLOAD_DIR", STORAGE_ROOT / "uploads" / "receipts"))
EXPORT_DIR = Path(os.environ.get("EXPENSE_EXPORT_DIR", STORAGE_ROOT / "exports"))
DB_PATH = Path(os.environ.get("EXPENSE_DB_PATH", DATA_DIR / "expense_reimbursement.db"))
WEB_DIR = BASE_DIR / "app" / "web"

DEFAULT_HOST = os.environ.get(
    "EXPENSE_HOST",
    "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1",
)
DEFAULT_PORT = int(os.environ.get("PORT") or os.environ.get("EXPENSE_PORT") or "8000")
COOKIE_SECURE = os.environ.get("EXPENSE_COOKIE_SECURE", "").lower() in {"1", "true", "yes"}

VALID_STATUSES = ("Draft", "Submitted", "Approved", "Rejected", "Paid")
VALID_ROLES = ("employee", "manager", "finance")
VALID_CATEGORIES = ("Travel", "Meals", "Office Purchases")
VALID_PAYMENT_METHODS = (
    "Personal Card",
    "Corporate Card",
    "Cash",
    "Bank Transfer",
    "Digital Wallet",
)

DEFAULT_CATEGORY_LIMITS = {
    "Travel": 1500.00,
    "Meals": 400.00,
    "Office Purchases": 600.00,
}

SESSION_COOKIE_NAME = "exp_session"
SESSION_TTL_HOURS = 24
PBKDF2_ITERATIONS = 200_000
MAX_RECEIPT_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_RECEIPT_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".csv"}
