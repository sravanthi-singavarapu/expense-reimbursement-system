"""Threaded HTTP server, REST API endpoints, receipt uploads, and printable report."""

from __future__ import annotations

import base64
import html
import json
import mimetypes
import os
import re
import secrets
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from app import config, db, security, services


def _extract_session_token(handler: BaseHTTPRequestHandler) -> str | None:
    auth_header = handler.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[len("Bearer ") :].strip()
    cookie_header = handler.headers.get("Cookie", "")
    if cookie_header:
        jar = cookies.SimpleCookie()
        jar.load(cookie_header)
        morsel = jar.get(config.SESSION_COOKIE_NAME)
        if morsel is not None:
            return morsel.value
    return None


def _render_printable_html(summary_data: dict[str, Any]) -> str:
    emp = summary_data["employee"]
    summary = summary_data["summary"]
    claims = summary_data["claims"]
    filters = summary_data["filters"]

    period_label = "All Dates"
    if filters["start_date"] or filters["end_date"]:
        period_label = f"{filters['start_date'] or 'Beginning'} to {filters['end_date'] or 'Present'}"

    rows_html = []
    for c in claims:
        warning_badge = (
            f'<div class="warn-note">{html.escape(c["limit_warning"])}</div>'
            if c.get("limit_warning")
            else ""
        )
        decision_info = ""
        if c.get("decided_by_name"):
            decision_info = f'{html.escape(c["decided_by_name"])}: {html.escape(c.get("decision_note") or "")}'
        payment_info = ""
        if c.get("payment_reference"):
            payment_info = f'{html.escape(c.get("payment_date") or "")} ({html.escape(c["payment_reference"])})'
        rows_html.append(
            f"""
            <tr>
              <td>{html.escape(c["claim_number"])}</td>
              <td>{html.escape(c["expense_date"])}</td>
              <td>{html.escape(c["category"])}</td>
              <td>{html.escape(c["description"])}{warning_badge}</td>
              <td>{html.escape(c["payment_method"])}</td>
              <td>{html.escape(c["status"])}</td>
              <td class="num">${c["amount"]:,.2f}</td>
              <td>{decision_info or "-"}</td>
              <td>{payment_info or "-"}</td>
            </tr>
            """
        )

    if not rows_html:
        rows_html.append('<tr><td colspan="9" class="empty">No claims recorded for this period.</td></tr>')

    status_cards = []
    for status_name in config.VALID_STATUSES:
        bucket = summary["by_status"][status_name]
        status_cards.append(
            f"""
            <div class="stat-box">
              <div class="stat-label">{html.escape(status_name)} ({bucket["count"]})</div>
              <div class="stat-val">${bucket["amount"]:,.2f}</div>
            </div>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Expense Summary - {html.escape(emp["employee_id"])} {html.escape(emp["name"])}</title>
  <style>
    body {{
      font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
      color: #1e293b;
      margin: 0;
      padding: 32px;
      background: #f8fafc;
    }}
    .sheet {{
      max-width: 1020px;
      margin: 0 auto;
      background: #ffffff;
      padding: 32px;
      border: 1px solid #cbd5e1;
      border-radius: 8px;
    }}
    .top-bar {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      border-bottom: 2px solid #0f172a;
      padding-bottom: 16px;
      margin-bottom: 20px;
    }}
    h1 {{ margin: 0 0 4px; font-size: 22px; }}
    .sub {{ color: #475569; font-size: 13px; }}
    .actions {{ display: flex; gap: 8px; }}
    .btn {{
      background: #0f172a;
      color: #fff;
      border: none;
      padding: 8px 14px;
      border-radius: 6px;
      cursor: pointer;
      font-size: 13px;
      text-decoration: none;
    }}
    .btn.secondary {{ background: #e2e8f0; color: #0f172a; }}
    .meta-grid {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 12px;
      margin-bottom: 20px;
      font-size: 13px;
    }}
    .meta-card {{
      background: #f1f5f9;
      padding: 10px 12px;
      border-radius: 6px;
    }}
    .meta-card strong {{ display: block; font-size: 11px; text-transform: uppercase; color: #64748b; margin-bottom: 4px; }}
    .stats-row {{
      display: grid;
      grid-template-columns: repeat(6, 1fr);
      gap: 10px;
      margin-bottom: 20px;
    }}
    .stat-box {{
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      padding: 10px;
    }}
    .stat-label {{ font-size: 11px; color: #64748b; text-transform: uppercase; }}
    .stat-val {{ font-size: 16px; font-weight: 700; margin-top: 4px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
    th, td {{ border: 1px solid #cbd5e1; padding: 8px; text-align: left; vertical-align: top; }}
    th {{ background: #f1f5f9; font-weight: 600; }}
    td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    tfoot td {{ font-weight: 700; background: #f8fafc; }}
    .warn-note {{ color: #b45309; font-size: 11px; margin-top: 4px; }}
    .empty {{ text-align: center; color: #64748b; padding: 20px; }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      .sheet {{ border: none; padding: 0; max-width: 100%; }}
      .no-print {{ display: none !important; }}
    }}
  </style>
</head>
<body>
  <div class="sheet">
    <div class="top-bar">
      <div>
        <h1>Employee Expense Reimbursement Summary</h1>
        <div class="sub">Generated: {html.escape(summary_data["generated_at"])} | Period: {html.escape(period_label)}</div>
      </div>
      <div class="actions no-print">
        <button class="btn" onclick="window.print()">Print / Save PDF</button>
        <a class="btn secondary" href="/">Back to App</a>
      </div>
    </div>

    <div class="meta-grid">
      <div class="meta-card"><strong>Employee ID</strong>{html.escape(emp["employee_id"])}</div>
      <div class="meta-card"><strong>Name</strong>{html.escape(emp["name"])}</div>
      <div class="meta-card"><strong>Department</strong>{html.escape(emp["department"])}</div>
      <div class="meta-card"><strong>Email</strong>{html.escape(emp["email"])}</div>
    </div>

    <div class="stats-row">
      <div class="stat-box">
        <div class="stat-label">Total Claims ({summary["total_count"]})</div>
        <div class="stat-val">${summary["total_amount"]:,.2f}</div>
      </div>
      {"".join(status_cards)}
    </div>

    <table>
      <thead>
        <tr>
          <th>Claim #</th>
          <th>Expense Date</th>
          <th>Category</th>
          <th>Description</th>
          <th>Method</th>
          <th>Status</th>
          <th class="num">Amount</th>
          <th>Manager Decision</th>
          <th>Payment Details</th>
        </tr>
      </thead>
      <tbody>
        {"".join(rows_html)}
      </tbody>
      <tfoot>
        <tr>
          <td colspan="6">Reconciled Total ({summary["total_count"]} claims)</td>
          <td class="num">${summary["total_amount"]:,.2f}</td>
          <td colspan="2"></td>
        </tr>
      </tfoot>
    </table>
  </div>
</body>
</html>
"""


def make_handler_class(db_path: Path | None = None, upload_dir: Path | None = None) -> type[BaseHTTPRequestHandler]:
    """Create a request handler class bound to a specific database and upload directory."""
    resolved_db = Path(db_path or config.DB_PATH)
    resolved_uploads = Path(upload_dir or config.UPLOAD_DIR)

    class ExpenseRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep test output clean unless explicitly debugging.
            return

        def _is_https_request(self) -> bool:
            if config.COOKIE_SECURE:
                return True
            forwarded_proto = self.headers.get("X-Forwarded-Proto", "")
            return forwarded_proto.split(",")[0].strip().lower() == "https"

        def _session_cookie_header(self, token: str, max_age: int) -> str:
            secure_flag = "; Secure" if self._is_https_request() else ""
            return (
                f"{config.SESSION_COOKIE_NAME}={token}; HttpOnly; Path=/; "
                f"Max-Age={max_age}; SameSite=Lax{secure_flag}"
            )

        def _send_bytes(
            self,
            status: int,
            body: bytes,
            content_type: str,
            extra_headers: dict[str, str] | None = None,
            *,
            head_only: bool = False,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if extra_headers:
                for key, val in extra_headers.items():
                    self.send_header(key, val)
            self.end_headers()
            if not head_only and body:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    return

        def _send_json(
            self,
            status: int,
            payload: dict[str, Any],
            extra_headers: dict[str, str] | None = None,
            *,
            head_only: bool = False,
        ) -> None:
            data = json.dumps(payload).encode("utf-8")
            self._send_bytes(
                status,
                data,
                "application/json; charset=utf-8",
                extra_headers,
                head_only=head_only,
            )

        def _read_json_body(self) -> dict[str, Any]:
            length_raw = self.headers.get("Content-Length", "0")
            try:
                length = int(length_raw)
            except ValueError as exc:
                raise services.ValidationError("Invalid Content-Length header.") from exc
            if length <= 0:
                return {}
            if length > 10 * 1024 * 1024:
                raise services.ValidationError("Request payload too large.")
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise services.ValidationError("Malformed JSON request body.") from exc
            if not isinstance(parsed, dict):
                raise services.ValidationError("JSON body must be an object.")
            return parsed

        def _serve_static(self, rel_path: str, *, head_only: bool = False) -> None:
            target = (config.WEB_DIR / rel_path).resolve()
            if not str(target).startswith(str(config.WEB_DIR.resolve())) or not target.is_file():
                self._send_json(404, {"error": "Static asset not found."}, head_only=head_only)
                return
            ctype, _ = mimetypes.guess_type(str(target))
            self._send_bytes(
                200,
                target.read_bytes(),
                f"{ctype or 'application/octet-stream'}; charset=utf-8",
                head_only=head_only,
            )

        def _current_user(self, conn: Any) -> dict[str, Any] | None:
            token = _extract_session_token(self)
            return security.get_session_user(conn, token)

        def _require_auth(self, conn: Any) -> dict[str, Any]:
            user = self._current_user(conn)
            if user is None:
                raise security.AuthenticationError("Authentication required. Please log in.")
            return user

        def _handle_exception(self, exc: Exception) -> None:
            if isinstance(exc, security.AuthenticationError):
                self._send_json(401, {"error": str(exc)})
            elif isinstance(exc, security.AuthorizationError):
                self._send_json(403, {"error": str(exc)})
            elif isinstance(exc, services.ValidationError):
                self._send_json(400, {"error": str(exc)})
            elif isinstance(exc, services.NotFoundError):
                self._send_json(404, {"error": str(exc)})
            elif isinstance(exc, services.ConflictError):
                self._send_json(409, {"error": str(exc)})
            else:
                self._send_json(500, {"error": f"Internal server error: {exc}"})

        def do_HEAD(self) -> None:
            path = urlparse(self.path).path
            try:
                if path in ("/", "/index.html"):
                    self._serve_static("index.html", head_only=True)
                    return
                if path == "/styles.css":
                    self._serve_static("styles.css", head_only=True)
                    return
                if path == "/app.js":
                    self._serve_static("app.js", head_only=True)
                    return
                if path in ("/health", "/api/health"):
                    with db.db_session(resolved_db) as conn:
                        conn.execute("SELECT 1").fetchone()
                    self._send_json(200, {"status": "ok", "database": "ok"}, head_only=True)
                    return
                self._send_json(404, {"error": f"Endpoint {path} not found."}, head_only=True)
            except Exception as exc:
                self._handle_exception(exc)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            try:
                if path in ("/", "/index.html"):
                    self._serve_static("index.html")
                    return
                if path == "/styles.css":
                    self._serve_static("styles.css")
                    return
                if path == "/app.js":
                    self._serve_static("app.js")
                    return

                with db.db_session(resolved_db) as conn:
                    if path in ("/health", "/api/health"):
                        conn.execute("SELECT 1").fetchone()
                        self._send_json(200, {"status": "ok", "database": "ok"})
                        return
                    if path == "/api/auth/me":
                        user = self._require_auth(conn)
                        self._send_json(200, {"user": user})
                        return

                    if path == "/api/meta":
                        self._require_auth(conn)
                        self._send_json(
                            200,
                            {
                                "statuses": list(config.VALID_STATUSES),
                                "roles": list(config.VALID_ROLES),
                                "categories": services.get_category_limits(conn),
                                "payment_methods": list(config.VALID_PAYMENT_METHODS),
                                "departments": [
                                    r["department"]
                                    for r in conn.execute(
                                        "SELECT DISTINCT department FROM employees WHERE is_active = 1 ORDER BY department"
                                    ).fetchall()
                                ],
                            },
                        )
                        return

                    if path == "/api/employees":
                        user = self._require_auth(conn)
                        if user["role"] == "employee":
                            employees = [services.get_employee(conn, user["id"])]
                        else:
                            dept = query.get("department", [None])[0]
                            employees = services.list_employees(conn, department=dept)
                        self._send_json(200, {"employees": employees})
                        return

                    if path == "/api/limits":
                        self._require_auth(conn)
                        self._send_json(200, {"limits": services.get_category_limits(conn)})
                        return

                    if path == "/api/claims":
                        user = self._require_auth(conn)
                        self._send_json(200, {"claims": services.list_my_claims(conn, user)})
                        return

                    if path == "/api/queues/approval":
                        user = self._require_auth(conn)
                        self._send_json(200, {"claims": services.get_approval_queue(conn, user)})
                        return

                    if path == "/api/queues/payment":
                        user = self._require_auth(conn)
                        self._send_json(200, {"claims": services.get_payment_queue(conn, user)})
                        return

                    if path == "/api/reports":
                        user = self._require_auth(conn)
                        filters = {
                            "employee_id": query.get("employee_id", [""])[0],
                            "department": query.get("department", [""])[0],
                            "category": query.get("category", [""])[0],
                            "status": query.get("status", [""])[0],
                            "start_date": query.get("start_date", [""])[0],
                            "end_date": query.get("end_date", [""])[0],
                        }
                        report = services.query_claims_report(conn, user, filters)
                        self._send_json(200, report)
                        return

                    if path == "/api/reports/csv":
                        user = self._require_auth(conn)
                        filters = {
                            "employee_id": query.get("employee_id", [""])[0],
                            "department": query.get("department", [""])[0],
                            "category": query.get("category", [""])[0],
                            "status": query.get("status", [""])[0],
                            "start_date": query.get("start_date", [""])[0],
                            "end_date": query.get("end_date", [""])[0],
                        }
                        csv_text, summary = services.export_claims_csv(conn, user, filters)
                        self._send_bytes(
                            200,
                            csv_text.encode("utf-8"),
                            "text/csv; charset=utf-8",
                            {
                                "Content-Disposition": 'attachment; filename="expense_report.csv"',
                                "X-Report-Total-Count": str(summary["total_count"]),
                                "X-Report-Total-Amount": f"{summary['total_amount']:.2f}",
                            },
                        )
                        return

                    if path == "/reports/printable":
                        user = self._require_auth(conn)
                        target_emp = query.get("employee_id", [None])[0]
                        start_date = query.get("start_date", [None])[0]
                        end_date = query.get("end_date", [None])[0]
                        summary_data = services.get_printable_employee_summary(
                            conn, user, target_emp, start_date, end_date
                        )
                        html_doc = _render_printable_html(summary_data)
                        self._send_bytes(200, html_doc.encode("utf-8"), "text/html; charset=utf-8")
                        return

                    if path.startswith("/uploads/receipts/"):
                        self._require_auth(conn)
                        safe_name = Path(unquote(path[len("/uploads/receipts/") :])).name
                        target = (resolved_uploads / safe_name).resolve()
                        if not str(target).startswith(str(resolved_uploads.resolve())) or not target.is_file():
                            self._send_json(404, {"error": "Receipt file not found."})
                            return
                        ctype, _ = mimetypes.guess_type(str(target))
                        self._send_bytes(200, target.read_bytes(), ctype or "application/octet-stream")
                        return

                    claim_match = re.fullmatch(r"/api/claims/(\d+)", path)
                    if claim_match:
                        user = self._require_auth(conn)
                        claim = services.get_claim(conn, user, int(claim_match.group(1)))
                        self._send_json(200, {"claim": claim})
                        return

                self._send_json(404, {"error": f"Endpoint {path} not found."})
            except Exception as exc:
                self._handle_exception(exc)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            try:
                body = self._read_json_body()
                status: int | None = None
                payload: dict[str, Any] = {}
                extra_headers: dict[str, str] | None = None

                with db.db_session(resolved_db) as conn:
                    if path == "/api/auth/login":
                        user, token = services.authenticate_user(
                            conn, body.get("email", ""), body.get("password", "")
                        )
                        cookie = self._session_cookie_header(token, config.SESSION_TTL_HOURS * 3600)
                        status, payload, extra_headers = 200, {"user": user}, {"Set-Cookie": cookie}
                    elif path == "/api/auth/signup":
                        user, token = services.register_employee(
                            conn,
                            employee_id=body.get("employee_id", ""),
                            name=body.get("name", ""),
                            department=body.get("department", ""),
                            email=body.get("email", ""),
                            password=body.get("password", ""),
                        )
                        cookie = self._session_cookie_header(token, config.SESSION_TTL_HOURS * 3600)
                        status, payload, extra_headers = 201, {"user": user}, {"Set-Cookie": cookie}
                    elif path == "/api/auth/logout":
                        token = _extract_session_token(self)
                        security.revoke_session(conn, token)
                        cookie = self._session_cookie_header("", 0)
                        status, payload, extra_headers = 200, {"ok": True}, {"Set-Cookie": cookie}
                    else:
                        user = self._require_auth(conn)

                        if path == "/api/employees":
                            emp = services.create_employee(
                                conn,
                                employee_id=body.get("employee_id", ""),
                                name=body.get("name", ""),
                                department=body.get("department", ""),
                                email=body.get("email", ""),
                                role=body.get("role", "employee"),
                                password=body.get("password", "Welcome123!"),
                                actor=user,
                                enforce_auth=True,
                            )
                            status, payload = 201, {"employee": emp}
                        elif path == "/api/limits/check":
                            amount = services._parse_positive_amount(body.get("amount"))
                            parsed_date = services._parse_iso_date(body.get("expense_date"), "Expense date")
                            category = services._require_non_empty(body.get("category"), "Category")
                            exclude_id = body.get("exclude_claim_id")
                            result = services.evaluate_monthly_limit(
                                conn,
                                employee_pk=user["id"],
                                category=category,
                                expense_date_str=parsed_date.isoformat(),
                                amount=amount,
                                exclude_claim_id=int(exclude_id) if exclude_id else None,
                            )
                            status, payload = 200, result
                        elif path == "/api/upload-receipt":
                            filename = services._require_non_empty(body.get("filename"), "Filename")
                            content_b64 = services._require_non_empty(body.get("content_base64"), "File content")
                            if "," in content_b64 and content_b64.startswith("data:"):
                                content_b64 = content_b64.split(",", 1)[1]
                            raw_bytes = base64.b64decode(content_b64, validate=True)
                            if len(raw_bytes) == 0 or len(raw_bytes) > config.MAX_RECEIPT_BYTES:
                                raise services.ValidationError("Receipt file must be between 1 byte and 5 MB.")
                            ext = Path(filename).suffix.lower()
                            if ext not in config.ALLOWED_RECEIPT_EXTENSIONS:
                                raise services.ValidationError(
                                    f"Unsupported receipt file type '{ext}'. Allowed: {', '.join(sorted(config.ALLOWED_RECEIPT_EXTENSIONS))}"
                                )
                            stem = re.sub(r"[^A-Za-z0-9_-]", "_", Path(filename).stem)[:40] or "receipt"
                            unique_name = f"{user['employee_id']}_{stem}_{secrets.token_hex(4)}{ext}"
                            resolved_uploads.mkdir(parents=True, exist_ok=True)
                            dest = resolved_uploads / unique_name
                            dest.write_bytes(raw_bytes)
                            rel_path = f"uploads/receipts/{unique_name}"
                            status, payload = 201, {"receipt_path": rel_path, "filename": unique_name}
                        elif path == "/api/claims":
                            submit_flag = bool(body.get("submit", False))
                            claim = services.create_claim(conn, user, body, submit=submit_flag)
                            status, payload = 201, {"claim": claim}
                        elif (submit_match := re.fullmatch(r"/api/claims/(\d+)/submit", path)):
                            claim = services.submit_claim(conn, user, int(submit_match.group(1)))
                            status, payload = 200, {"claim": claim}
                        elif (decide_match := re.fullmatch(r"/api/claims/(\d+)/decide", path)):
                            claim = services.decide_claim(
                                conn,
                                user,
                                int(decide_match.group(1)),
                                body.get("decision", ""),
                                body.get("decision_note", ""),
                            )
                            status, payload = 200, {"claim": claim}
                        elif (pay_match := re.fullmatch(r"/api/claims/(\d+)/pay", path)):
                            claim = services.mark_claim_paid(
                                conn,
                                user,
                                int(pay_match.group(1)),
                                body.get("payment_date", ""),
                                body.get("payment_reference", ""),
                            )
                            status, payload = 200, {"claim": claim}

                if status is not None:
                    self._send_json(status, payload, extra_headers)
                else:
                    self._send_json(404, {"error": f"Endpoint {path} not found."})
            except Exception as exc:
                self._handle_exception(exc)

        def do_PUT(self) -> None:
            path = urlparse(self.path).path
            try:
                body = self._read_json_body()
                status: int | None = None
                payload: dict[str, Any] = {}

                with db.db_session(resolved_db) as conn:
                    user = self._require_auth(conn)

                    claim_match = re.fullmatch(r"/api/claims/(\d+)", path)
                    limit_match = re.fullmatch(r"/api/limits/(.+)", path)
                    if claim_match:
                        submit_flag = bool(body.get("submit", False))
                        claim = services.update_draft_claim(
                            conn, user, int(claim_match.group(1)), body, submit=submit_flag
                        )
                        status, payload = 200, {"claim": claim}
                    elif limit_match:
                        cat_name = unquote(limit_match.group(1))
                        updated = services.update_category_limit(
                            conn, user, cat_name, body.get("monthly_limit")
                        )
                        status, payload = 200, {"limit": updated}

                if status is not None:
                    self._send_json(status, payload)
                else:
                    self._send_json(404, {"error": f"Endpoint {path} not found."})
            except Exception as exc:
                self._handle_exception(exc)

    return ExpenseRequestHandler


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer configured for clean cloud restarts and concurrent requests."""

    # On Windows, SO_REUSEADDR permits silent double-binding on an active port;
    # enable it only on POSIX systems where it cleanly reuses TIME_WAIT sockets.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: Path | None = None,
    upload_dir: Path | None = None,
) -> ThreadingHTTPServer:
    """Create and return a configured ReusableThreadingHTTPServer instance."""
    db.init_db(db_path)
    handler_cls = make_handler_class(db_path=db_path, upload_dir=upload_dir)
    return ReusableThreadingHTTPServer((host, port), handler_cls)
