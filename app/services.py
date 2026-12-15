"""Core domain services, validation rules, audit logging, and reporting."""

from __future__ import annotations

import csv
import io
import json
import math
import re
import sqlite3
from datetime import date
from typing import Any

from app import config, db, security

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ValidationError(Exception):
    """Raised when input data violates business or schema rules."""


class NotFoundError(Exception):
    """Raised when a requested entity does not exist."""


class ConflictError(Exception):
    """Raised on duplicate keys or invalid workflow state transitions."""


def _parse_iso_date(value: Any, field_name: str) -> date:
    if not isinstance(value, str) or not DATE_RE.match(value.strip()):
        raise ValidationError(f"{field_name} must be a valid date in YYYY-MM-DD format.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValidationError(f"{field_name} is not a valid calendar date.") from exc


def _parse_positive_amount(value: Any) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Amount must be a valid number.") from exc
    if not math.isfinite(num) or num <= 0:
        raise ValidationError("Amount must be greater than zero.")
    rounded = round(num, 2)
    if rounded <= 0:
        raise ValidationError("Amount must be greater than zero.")
    return rounded


def _require_non_empty(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} is required.")
    return value.strip()


def _record_audit(
    conn: sqlite3.Connection,
    claim_id: int,
    actor_id: int,
    action: str,
    from_status: str | None,
    to_status: str,
    note: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO claim_audit_log (
            claim_id, actor_id, action, from_status, to_status, note, metadata_json, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            claim_id,
            actor_id,
            action,
            from_status,
            to_status,
            note,
            json.dumps(metadata) if metadata else None,
            db.utc_now_iso(),
        ),
    )


def _next_claim_number(conn: sqlite3.Connection, expense_date: date) -> str:
    row = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM expense_claims").fetchone()
    next_id = int(row["next_id"])
    return f"CLM-{expense_date.year}-{next_id:04d}"


def _row_to_employee(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "employee_id": row["employee_id"],
        "name": row["name"],
        "department": row["department"],
        "email": row["email"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
    }


def _row_to_claim(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "claim_number": row["claim_number"],
        "employee_id": row["employee_id"],
        "employee_code": row["employee_code"],
        "employee_name": row["employee_name"],
        "department": row["department"],
        "employee_email": row["employee_email"],
        "expense_date": row["expense_date"],
        "category": row["category"],
        "description": row["description"],
        "amount": round(float(row["amount"]), 2),
        "payment_method": row["payment_method"],
        "receipt_path": row["receipt_path"],
        "status": row["status"],
        "submitted_at": row["submitted_at"],
        "decided_by": row["decided_by"],
        "decided_by_name": row["decided_by_name"],
        "decision_note": row["decision_note"],
        "decided_at": row["decided_at"],
        "paid_by": row["paid_by"],
        "paid_by_name": row["paid_by_name"],
        "payment_date": row["payment_date"],
        "payment_reference": row["payment_reference"],
        "paid_at": row["paid_at"],
        "limit_warning": row["limit_warning"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


CLAIM_SELECT_SQL = """
SELECT
    c.*,
    e.employee_id AS employee_code,
    e.name AS employee_name,
    e.department AS department,
    e.email AS employee_email,
    d.name AS decided_by_name,
    p.name AS paid_by_name
FROM expense_claims c
JOIN employees e ON e.id = c.employee_id
LEFT JOIN employees d ON d.id = c.decided_by
LEFT JOIN employees p ON p.id = c.paid_by
"""


def authenticate_user(conn: sqlite3.Connection, email: str, password: str) -> tuple[dict[str, Any], str]:
    """Verify email/password and return (employee_dict, raw_session_token)."""
    clean_email = _require_non_empty(email, "Email").lower()
    if not password:
        raise security.AuthenticationError("Email and password are required.")

    row = conn.execute(
        "SELECT * FROM employees WHERE email = ? COLLATE NOCASE AND is_active = 1",
        (clean_email,),
    ).fetchone()
    if row is None or not security.verify_password(password, row["password_hash"], row["password_salt"]):
        raise security.AuthenticationError("Invalid email or password.")

    token = security.create_session(conn, row["id"])
    return _row_to_employee(row), token


def register_employee(
    conn: sqlite3.Connection,
    *,
    employee_id: str,
    name: str,
    department: str,
    email: str,
    password: str,
) -> tuple[dict[str, Any], str]:
    """Self-register a new employee account (always 'employee' role) and start a session."""
    employee = create_employee(
        conn,
        employee_id=employee_id,
        name=name,
        department=department,
        email=email,
        role="employee",
        password=password,
        actor=None,
        enforce_auth=False,
    )
    token = security.create_session(conn, employee["id"])
    return employee, token


def create_employee(
    conn: sqlite3.Connection,
    *,
    employee_id: str,
    name: str,
    department: str,
    email: str,
    role: str = "employee",
    password: str = "Welcome123!",
    actor: dict[str, Any] | None = None,
    enforce_auth: bool = True,
) -> dict[str, Any]:
    """Create a new employee profile with unique employee_id and email."""
    if enforce_auth:
        security.require_roles(actor, ("manager", "finance"))

    emp_code = _require_non_empty(employee_id, "Employee ID").upper()
    clean_name = _require_non_empty(name, "Name")
    clean_dept = _require_non_empty(department, "Department")
    clean_email = _require_non_empty(email, "Email").lower()
    if not EMAIL_RE.match(clean_email):
        raise ValidationError("Email must be a valid email address.")
    if role not in config.VALID_ROLES:
        raise ValidationError(f"Role must be one of: {', '.join(config.VALID_ROLES)}.")

    try:
        pw_hash, pw_salt = security.hash_password(password)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc

    now = db.utc_now_iso()
    try:
        cursor = conn.execute(
            """
            INSERT INTO employees (
                employee_id, name, department, email, role, password_hash, password_salt, is_active, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (emp_code, clean_name, clean_dept, clean_email, role, pw_hash, pw_salt, now),
        )
    except sqlite3.IntegrityError as exc:
        raise ConflictError("An employee with that Employee ID or email already exists.") from exc

    row = conn.execute("SELECT * FROM employees WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _row_to_employee(row)


def list_employees(conn: sqlite3.Connection, department: str | None = None) -> list[dict[str, Any]]:
    """Return active employee profiles ordered by employee_id."""
    if department:
        rows = conn.execute(
            "SELECT * FROM employees WHERE is_active = 1 AND department = ? ORDER BY employee_id",
            (department,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM employees WHERE is_active = 1 ORDER BY employee_id").fetchall()
    return [_row_to_employee(r) for r in rows]


def get_employee(conn: sqlite3.Connection, employee_pk: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM employees WHERE id = ?", (employee_pk,)).fetchone()
    if row is None:
        raise NotFoundError(f"Employee {employee_pk} not found.")
    return _row_to_employee(row)


def get_category_limits(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT category, monthly_limit, updated_at FROM category_limits ORDER BY category").fetchall()
    return [
        {
            "category": r["category"],
            "monthly_limit": round(float(r["monthly_limit"]), 2),
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]


def update_category_limit(
    conn: sqlite3.Connection,
    actor: dict[str, Any],
    category: str,
    monthly_limit: float,
) -> dict[str, Any]:
    """Allow finance users to adjust monthly category spending limits."""
    security.require_roles(actor, ("finance",))
    clean_category = _require_non_empty(category, "Category")
    limit_val = _parse_positive_amount(monthly_limit)
    now = db.utc_now_iso()

    existing = conn.execute("SELECT category FROM category_limits WHERE category = ?", (clean_category,)).fetchone()
    if existing is None:
        raise NotFoundError(f"Category '{clean_category}' not found.")

    conn.execute(
        "UPDATE category_limits SET monthly_limit = ?, updated_at = ? WHERE category = ?",
        (limit_val, now, clean_category),
    )
    return {"category": clean_category, "monthly_limit": limit_val, "updated_at": now}


def evaluate_monthly_limit(
    conn: sqlite3.Connection,
    *,
    employee_pk: int,
    category: str,
    expense_date_str: str,
    amount: float,
    exclude_claim_id: int | None = None,
) -> dict[str, Any]:
    """Check whether adding `amount` exceeds the employee's monthly category limit."""
    limit_row = conn.execute(
        "SELECT monthly_limit FROM category_limits WHERE category = ?",
        (category,),
    ).fetchone()
    if limit_row is None:
        raise ValidationError(f"Unsupported category '{category}'.")

    monthly_limit = round(float(limit_row["monthly_limit"]), 2)
    month_prefix = expense_date_str[:7]  # YYYY-MM

    params: list[Any] = [employee_pk, category, f"{month_prefix}%"]
    exclude_sql = ""
    if exclude_claim_id is not None:
        exclude_sql = "AND id != ?"
        params.append(exclude_claim_id)

    sum_row = conn.execute(
        f"""
        SELECT COALESCE(SUM(amount), 0) AS total
        FROM expense_claims
        WHERE employee_id = ?
          AND category = ?
          AND expense_date LIKE ?
          AND status != 'Rejected'
          {exclude_sql}
        """,
        params,
    ).fetchone()
    existing_total = round(float(sum_row["total"]), 2)
    projected_total = round(existing_total + amount, 2)
    exceeded = projected_total > monthly_limit

    warning = None
    if exceeded:
        warning = (
            f"Monthly {category} limit (${monthly_limit:,.2f}) exceeded for {month_prefix}: "
            f"projected ${projected_total:,.2f} (prior ${existing_total:,.2f} + claim ${amount:,.2f})."
        )

    return {
        "category": category,
        "month": month_prefix,
        "monthly_limit": monthly_limit,
        "existing_total": existing_total,
        "projected_total": projected_total,
        "exceeded": exceeded,
        "warning": warning,
    }


def _validate_claim_payload(
    conn: sqlite3.Connection,
    data: dict[str, Any],
    *,
    submit: bool,
    today_override: date | None = None,
) -> dict[str, Any]:
    today = today_override or date.today()
    parsed_date = _parse_iso_date(data.get("expense_date"), "Expense date")
    if parsed_date > today:
        raise ValidationError("Expense date cannot be in the future.")

    category = _require_non_empty(data.get("category"), "Category")
    cat_row = conn.execute("SELECT category FROM category_limits WHERE category = ?", (category,)).fetchone()
    if cat_row is None:
        raise ValidationError(f"Category must be one of the configured categories.")

    description = _require_non_empty(data.get("description"), "Description")
    amount = _parse_positive_amount(data.get("amount"))
    payment_method = _require_non_empty(data.get("payment_method"), "Payment method")
    if payment_method not in config.VALID_PAYMENT_METHODS:
        raise ValidationError(
            f"Payment method must be one of: {', '.join(config.VALID_PAYMENT_METHODS)}."
        )

    raw_receipt = data.get("receipt_path")
    receipt_path = raw_receipt.strip() if isinstance(raw_receipt, str) else ""
    if submit and not receipt_path:
        raise ValidationError("Receipt file path or attachment reference is required when submitting a claim.")

    return {
        "expense_date": parsed_date.isoformat(),
        "parsed_date": parsed_date,
        "category": category,
        "description": description,
        "amount": amount,
        "payment_method": payment_method,
        "receipt_path": receipt_path,
    }


def create_claim(
    conn: sqlite3.Connection,
    actor: dict[str, Any],
    data: dict[str, Any],
    *,
    submit: bool = False,
    today_override: date | None = None,
) -> dict[str, Any]:
    """Create a Draft or immediately Submitted expense claim for the authenticated actor."""
    security.require_roles(actor, config.VALID_ROLES)
    clean = _validate_claim_payload(conn, data, submit=submit, today_override=today_override)

    limit_info = evaluate_monthly_limit(
        conn,
        employee_pk=actor["id"],
        category=clean["category"],
        expense_date_str=clean["expense_date"],
        amount=clean["amount"],
    )

    now = db.utc_now_iso()
    status = "Submitted" if submit else "Draft"
    submitted_at = now if submit else None
    claim_number = _next_claim_number(conn, clean["parsed_date"])

    cursor = conn.execute(
        """
        INSERT INTO expense_claims (
            claim_number, employee_id, expense_date, category, description, amount,
            payment_method, receipt_path, status, submitted_at, limit_warning, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            claim_number,
            actor["id"],
            clean["expense_date"],
            clean["category"],
            clean["description"],
            clean["amount"],
            clean["payment_method"],
            clean["receipt_path"],
            status,
            submitted_at,
            limit_info["warning"],
            now,
            now,
        ),
    )
    claim_id = int(cursor.lastrowid)

    if submit:
        _record_audit(
            conn,
            claim_id,
            actor["id"],
            "SUBMITTED",
            None,
            "Submitted",
            note="Claim created and submitted for manager approval.",
            metadata={"limit_warning": limit_info["warning"]} if limit_info["warning"] else None,
        )
    else:
        _record_audit(
            conn,
            claim_id,
            actor["id"],
            "CREATED_DRAFT",
            None,
            "Draft",
            note="Claim saved as draft.",
            metadata={"limit_warning": limit_info["warning"]} if limit_info["warning"] else None,
        )

    return get_claim(conn, actor, claim_id)


def update_draft_claim(
    conn: sqlite3.Connection,
    actor: dict[str, Any],
    claim_id: int,
    data: dict[str, Any],
    *,
    submit: bool = False,
    today_override: date | None = None,
) -> dict[str, Any]:
    """Update an existing Draft claim owned by `actor`, optionally submitting it."""
    security.require_roles(actor, config.VALID_ROLES)
    row = conn.execute("SELECT * FROM expense_claims WHERE id = ?", (claim_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Claim {claim_id} not found.")
    if row["employee_id"] != actor["id"]:
        raise security.AuthorizationError("Only the claim owner can edit a draft claim.")
    if row["status"] != "Draft":
        raise ConflictError(f"Only Draft claims can be edited (current status: {row['status']}).")

    clean = _validate_claim_payload(conn, data, submit=submit, today_override=today_override)
    limit_info = evaluate_monthly_limit(
        conn,
        employee_pk=actor["id"],
        category=clean["category"],
        expense_date_str=clean["expense_date"],
        amount=clean["amount"],
        exclude_claim_id=claim_id,
    )

    now = db.utc_now_iso()
    new_status = "Submitted" if submit else "Draft"
    submitted_at = now if submit else None

    conn.execute(
        """
        UPDATE expense_claims
        SET expense_date = ?, category = ?, description = ?, amount = ?,
            payment_method = ?, receipt_path = ?, status = ?, submitted_at = ?,
            limit_warning = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            clean["expense_date"],
            clean["category"],
            clean["description"],
            clean["amount"],
            clean["payment_method"],
            clean["receipt_path"],
            new_status,
            submitted_at,
            limit_info["warning"],
            now,
            claim_id,
        ),
    )

    _record_audit(
        conn,
        claim_id,
        actor["id"],
        "SUBMITTED" if submit else "UPDATED_DRAFT",
        "Draft",
        new_status,
        note="Draft updated and submitted for approval." if submit else "Draft claim updated.",
        metadata={"limit_warning": limit_info["warning"]} if limit_info["warning"] else None,
    )
    return get_claim(conn, actor, claim_id)


def submit_claim(
    conn: sqlite3.Connection,
    actor: dict[str, Any],
    claim_id: int,
    *,
    today_override: date | None = None,
) -> dict[str, Any]:
    """Transition an existing Draft claim to Submitted after re-validating rules."""
    security.require_roles(actor, config.VALID_ROLES)
    row = conn.execute("SELECT * FROM expense_claims WHERE id = ?", (claim_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Claim {claim_id} not found.")
    if row["employee_id"] != actor["id"]:
        raise security.AuthorizationError("Only the claim owner can submit their draft claim.")
    if row["status"] != "Draft":
        raise ConflictError(f"Only Draft claims can be submitted (current status: {row['status']}).")

    clean = _validate_claim_payload(
        conn,
        {
            "expense_date": row["expense_date"],
            "category": row["category"],
            "description": row["description"],
            "amount": row["amount"],
            "payment_method": row["payment_method"],
            "receipt_path": row["receipt_path"],
        },
        submit=True,
        today_override=today_override,
    )
    limit_info = evaluate_monthly_limit(
        conn,
        employee_pk=actor["id"],
        category=clean["category"],
        expense_date_str=clean["expense_date"],
        amount=clean["amount"],
        exclude_claim_id=claim_id,
    )

    now = db.utc_now_iso()
    conn.execute(
        """
        UPDATE expense_claims
        SET status = 'Submitted', submitted_at = ?, limit_warning = ?, updated_at = ?
        WHERE id = ?
        """,
        (now, limit_info["warning"], now, claim_id),
    )
    _record_audit(
        conn,
        claim_id,
        actor["id"],
        "SUBMITTED",
        "Draft",
        "Submitted",
        note="Claim submitted for manager approval.",
        metadata={"limit_warning": limit_info["warning"]} if limit_info["warning"] else None,
    )
    return get_claim(conn, actor, claim_id)


def decide_claim(
    conn: sqlite3.Connection,
    actor: dict[str, Any],
    claim_id: int,
    decision: str,
    decision_note: str,
) -> dict[str, Any]:
    """Allow a manager to approve or reject a Submitted claim with a mandatory decision note."""
    security.require_roles(actor, ("manager",))

    clean_decision = _require_non_empty(decision, "Decision")
    if clean_decision not in ("Approved", "Rejected"):
        raise ValidationError("Decision must be 'Approved' or 'Rejected'.")
    clean_note = _require_non_empty(decision_note, "Decision note")

    row = conn.execute("SELECT * FROM expense_claims WHERE id = ?", (claim_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Claim {claim_id} not found.")
    if row["employee_id"] == actor["id"]:
        raise security.AuthorizationError("Employees and managers cannot approve or reject their own claims.")
    if row["status"] != "Submitted":
        raise ConflictError(
            f"Only Submitted claims can be approved or rejected (current status: {row['status']})."
        )

    now = db.utc_now_iso()
    conn.execute(
        """
        UPDATE expense_claims
        SET status = ?, decided_by = ?, decision_note = ?, decided_at = ?, updated_at = ?
        WHERE id = ?
        """,
        (clean_decision, actor["id"], clean_note, now, now, claim_id),
    )
    _record_audit(
        conn,
        claim_id,
        actor["id"],
        "APPROVED" if clean_decision == "Approved" else "REJECTED",
        "Submitted",
        clean_decision,
        note=clean_note,
    )
    return get_claim(conn, actor, claim_id)


def mark_claim_paid(
    conn: sqlite3.Connection,
    actor: dict[str, Any],
    claim_id: int,
    payment_date: str,
    payment_reference: str,
    *,
    today_override: date | None = None,
) -> dict[str, Any]:
    """Allow finance users to mark an Approved claim as Paid with payment date and reference."""
    security.require_roles(actor, ("finance",))

    today = today_override or date.today()
    parsed_payment_date = _parse_iso_date(payment_date, "Payment date")
    if parsed_payment_date > today:
        raise ValidationError("Payment date cannot be in the future.")
    clean_reference = _require_non_empty(payment_reference, "Payment reference")

    row = conn.execute("SELECT * FROM expense_claims WHERE id = ?", (claim_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Claim {claim_id} not found.")
    if row["status"] != "Approved":
        raise ConflictError(f"Only Approved claims can be marked Paid (current status: {row['status']}).")

    now = db.utc_now_iso()
    conn.execute(
        """
        UPDATE expense_claims
        SET status = 'Paid', paid_by = ?, payment_date = ?, payment_reference = ?, paid_at = ?, updated_at = ?
        WHERE id = ?
        """,
        (actor["id"], parsed_payment_date.isoformat(), clean_reference, now, now, claim_id),
    )
    _record_audit(
        conn,
        claim_id,
        actor["id"],
        "MARKED_PAID",
        "Approved",
        "Paid",
        note=f"Reimbursed on {parsed_payment_date.isoformat()} (Ref: {clean_reference}).",
        metadata={
            "payment_date": parsed_payment_date.isoformat(),
            "payment_reference": clean_reference,
        },
    )
    return get_claim(conn, actor, claim_id)


def get_claim(conn: sqlite3.Connection, actor: dict[str, Any], claim_id: int) -> dict[str, Any]:
    """Fetch a single claim with its chronological audit history, enforcing visibility."""
    security.require_roles(actor, config.VALID_ROLES)
    row = conn.execute(f"{CLAIM_SELECT_SQL} WHERE c.id = ?", (claim_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Claim {claim_id} not found.")

    if actor["role"] == "employee" and row["employee_id"] != actor["id"]:
        raise security.AuthorizationError("Employees can only view their own claims.")

    audit_rows = conn.execute(
        """
        SELECT a.*, e.name AS actor_name, e.employee_id AS actor_code, e.role AS actor_role
        FROM claim_audit_log a
        JOIN employees e ON e.id = a.actor_id
        WHERE a.claim_id = ?
        ORDER BY a.id ASC
        """,
        (claim_id,),
    ).fetchall()

    claim = _row_to_claim(row)
    claim["audit_history"] = [
        {
            "id": a["id"],
            "action": a["action"],
            "from_status": a["from_status"],
            "to_status": a["to_status"],
            "note": a["note"],
            "metadata": json.loads(a["metadata_json"]) if a["metadata_json"] else None,
            "actor_id": a["actor_id"],
            "actor_code": a["actor_code"],
            "actor_name": a["actor_name"],
            "actor_role": a["actor_role"],
            "created_at": a["created_at"],
        }
        for a in audit_rows
    ]
    return claim


def list_my_claims(conn: sqlite3.Connection, actor: dict[str, Any]) -> list[dict[str, Any]]:
    security.require_roles(actor, config.VALID_ROLES)
    rows = conn.execute(
        f"{CLAIM_SELECT_SQL} WHERE c.employee_id = ? ORDER BY c.expense_date DESC, c.id DESC",
        (actor["id"],),
    ).fetchall()
    return [_row_to_claim(r) for r in rows]


def get_approval_queue(conn: sqlite3.Connection, actor: dict[str, Any]) -> list[dict[str, Any]]:
    """Return ONLY Submitted claims for manager review (Draft claims are strictly excluded)."""
    security.require_roles(actor, ("manager",))
    rows = conn.execute(
        f"""
        {CLAIM_SELECT_SQL}
        WHERE c.status = 'Submitted'
        ORDER BY c.submitted_at ASC, c.id ASC
        """
    ).fetchall()
    results = []
    for row in rows:
        item = _row_to_claim(row)
        item["can_decide"] = item["employee_id"] != actor["id"]
        results.append(item)
    return results


def get_payment_queue(conn: sqlite3.Connection, actor: dict[str, Any]) -> list[dict[str, Any]]:
    """Return Approved claims awaiting finance payout."""
    security.require_roles(actor, ("finance",))
    rows = conn.execute(
        f"""
        {CLAIM_SELECT_SQL}
        WHERE c.status = 'Approved'
        ORDER BY c.decided_at ASC, c.id ASC
        """
    ).fetchall()
    return [_row_to_claim(r) for r in rows]


def query_claims_report(
    conn: sqlite3.Connection,
    actor: dict[str, Any],
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Filter claims by employee, department, category, date range, and status with totals."""
    security.require_roles(actor, config.VALID_ROLES)
    filters = filters or {}

    clauses: list[str] = []
    params: list[Any] = []

    if actor["role"] == "employee":
        clauses.append("c.employee_id = ?")
        params.append(actor["id"])
    else:
        emp_filter = filters.get("employee_id")
        if emp_filter not in (None, ""):
            if str(emp_filter).isdigit():
                clauses.append("c.employee_id = ?")
                params.append(int(emp_filter))
            else:
                clauses.append("e.employee_id = ?")
                params.append(str(emp_filter).strip().upper())

        dept = filters.get("department")
        if dept:
            clauses.append("e.department = ?")
            params.append(dept.strip())

    category = filters.get("category")
    if category:
        clauses.append("c.category = ?")
        params.append(category.strip())

    status = filters.get("status")
    if status:
        if status not in config.VALID_STATUSES:
            raise ValidationError(f"Invalid status filter '{status}'.")
        clauses.append("c.status = ?")
        params.append(status)

    start_date = filters.get("start_date")
    if start_date:
        parsed_start = _parse_iso_date(start_date, "Start date")
        clauses.append("c.expense_date >= ?")
        params.append(parsed_start.isoformat())

    end_date = filters.get("end_date")
    if end_date:
        parsed_end = _parse_iso_date(end_date, "End date")
        clauses.append("c.expense_date <= ?")
        params.append(parsed_end.isoformat())

    if start_date and end_date and start_date > end_date:
        raise ValidationError("Start date cannot be after end date.")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"{CLAIM_SELECT_SQL} {where_sql} ORDER BY c.expense_date DESC, c.id DESC",
        params,
    ).fetchall()

    claims = [_row_to_claim(r) for r in rows]

    by_status: dict[str, dict[str, Any]] = {
        s: {"count": 0, "amount": 0.0} for s in config.VALID_STATUSES
    }
    by_category: dict[str, dict[str, Any]] = {}
    by_department: dict[str, dict[str, Any]] = {}
    total_amount = 0.0

    for claim in claims:
        amt = claim["amount"]
        total_amount = round(total_amount + amt, 2)

        st_bucket = by_status[claim["status"]]
        st_bucket["count"] += 1
        st_bucket["amount"] = round(st_bucket["amount"] + amt, 2)

        cat_bucket = by_category.setdefault(claim["category"], {"count": 0, "amount": 0.0})
        cat_bucket["count"] += 1
        cat_bucket["amount"] = round(cat_bucket["amount"] + amt, 2)

        dept_bucket = by_department.setdefault(claim["department"], {"count": 0, "amount": 0.0})
        dept_bucket["count"] += 1
        dept_bucket["amount"] = round(dept_bucket["amount"] + amt, 2)

    return {
        "claims": claims,
        "summary": {
            "total_count": len(claims),
            "total_amount": round(total_amount, 2),
            "by_status": by_status,
            "by_category": by_category,
            "by_department": by_department,
        },
        "filters": {
            "employee_id": filters.get("employee_id") or "",
            "department": filters.get("department") or "",
            "category": filters.get("category") or "",
            "status": filters.get("status") or "",
            "start_date": filters.get("start_date") or "",
            "end_date": filters.get("end_date") or "",
        },
    }


CSV_COLUMNS = [
    "claim_number",
    "employee_code",
    "employee_name",
    "department",
    "employee_email",
    "expense_date",
    "category",
    "description",
    "amount",
    "payment_method",
    "receipt_path",
    "status",
    "submitted_at",
    "decided_by_name",
    "decision_note",
    "decided_at",
    "payment_date",
    "payment_reference",
    "limit_warning",
]


def export_claims_csv(
    conn: sqlite3.Connection,
    actor: dict[str, Any],
    filters: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Generate a CSV string strictly reconciled with `query_claims_report`."""
    report = query_claims_report(conn, actor, filters)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for claim in report["claims"]:
        row = dict(claim)
        row["amount"] = f"{claim['amount']:.2f}"
        writer.writerow(row)
    return buffer.getvalue(), report["summary"]


def get_printable_employee_summary(
    conn: sqlite3.Connection,
    actor: dict[str, Any],
    target_employee_id: int | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Build structured data for an employee's printable expense summary."""
    security.require_roles(actor, config.VALID_ROLES)

    if target_employee_id in (None, ""):
        emp_pk = actor["id"]
    elif str(target_employee_id).isdigit():
        emp_pk = int(target_employee_id)
    else:
        row = conn.execute(
            "SELECT id FROM employees WHERE employee_id = ?",
            (str(target_employee_id).strip().upper(),),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Employee '{target_employee_id}' not found.")
        emp_pk = row["id"]

    if actor["role"] == "employee" and emp_pk != actor["id"]:
        raise security.AuthorizationError("Employees can only view their own printable expense summary.")

    employee = get_employee(conn, emp_pk)
    report = query_claims_report(
        conn,
        actor,
        {
            "employee_id": employee["id"],
            "start_date": start_date,
            "end_date": end_date,
        },
    )
    return {
        "employee": employee,
        "claims": report["claims"],
        "summary": report["summary"],
        "filters": report["filters"],
        "generated_at": db.utc_now_iso(),
    }
