"""Comprehensive workflow, business rule, RBAC, reporting, and HTTP end-to-end tests."""

from __future__ import annotations

import base64
import csv
import http.cookiejar
import importlib
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from app import config, db, security, seed, server, services


class WorkflowDomainTests(unittest.TestCase):
    """Tests covering core business rules, permissions, audit trail, limits, and CSV reconciliation."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.db_path = self.base / "test.db"
        self.upload_dir = self.base / "uploads"
        self.export_dir = self.base / "exports"
        db.init_db(self.db_path)
        self.conn = db.get_connection(self.db_path)

        self.emp = services.create_employee(
            self.conn,
            employee_id="EMP-101",
            name="Alice Employee",
            department="Engineering",
            email="alice@test.example",
            role="employee",
            password="Password123!",
            enforce_auth=False,
        )
        self.mgr1 = services.create_employee(
            self.conn,
            employee_id="EMP-102",
            name="Bob Manager",
            department="Engineering",
            email="bob@test.example",
            role="manager",
            password="Password123!",
            enforce_auth=False,
        )
        self.mgr2 = services.create_employee(
            self.conn,
            employee_id="EMP-103",
            name="Carol Manager",
            department="Sales",
            email="carol@test.example",
            role="manager",
            password="Password123!",
            enforce_auth=False,
        )
        self.fin = services.create_employee(
            self.conn,
            employee_id="EMP-104",
            name="Frank Finance",
            department="Finance",
            email="frank@test.example",
            role="finance",
            password="Password123!",
            enforce_auth=False,
        )
        self.conn.commit()
        self.today = date(2026, 12, 8)

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def test_employee_profile_validation_and_rbca(self) -> None:
        # Employee cannot create profiles
        with self.assertRaises(security.AuthorizationError):
            services.create_employee(
                self.conn,
                employee_id="EMP-200",
                name="Blocked",
                department="HR",
                email="blocked@test.example",
                role="employee",
                actor=self.emp,
                enforce_auth=True,
            )

        # Duplicate employee_id or email rejected
        with self.assertRaises(services.ConflictError):
            services.create_employee(
                self.conn,
                employee_id="EMP-101",
                name="Dup",
                department="HR",
                email="unique@test.example",
                actor=self.fin,
            )
        with self.assertRaises(services.ValidationError):
            services.create_employee(
                self.conn,
                employee_id="EMP-201",
                name="Bad Email",
                department="HR",
                email="not-an-email",
                actor=self.fin,
            )

    def test_amount_and_future_date_constraints(self) -> None:
        for bad_amt in (0, -15.5, "abc"):
            with self.assertRaises(services.ValidationError):
                services.create_claim(
                    self.conn,
                    self.emp,
                    {
                        "expense_date": "2026-12-01",
                        "category": "Meals",
                        "description": "Invalid amount",
                        "amount": bad_amt,
                        "payment_method": "Personal Card",
                        "receipt_path": "RCPT-1",
                    },
                    submit=True,
                    today_override=self.today,
                )

        future_date = (self.today + timedelta(days=1)).isoformat()
        with self.assertRaises(services.ValidationError):
            services.create_claim(
                self.conn,
                self.emp,
                {
                    "expense_date": future_date,
                    "category": "Travel",
                    "description": "Future flight",
                    "amount": 120.00,
                    "payment_method": "Personal Card",
                    "receipt_path": "RCPT-2",
                },
                submit=True,
                today_override=self.today,
            )

        # Missing receipt blocked on submit
        with self.assertRaises(services.ValidationError):
            services.create_claim(
                self.conn,
                self.emp,
                {
                    "expense_date": "2026-12-01",
                    "category": "Meals",
                    "description": "No receipt",
                    "amount": 25.00,
                    "payment_method": "Cash",
                    "receipt_path": "",
                },
                submit=True,
                today_override=self.today,
            )

    def test_draft_excluded_from_approval_queue_until_submitted(self) -> None:
        draft = services.create_claim(
            self.conn,
            self.emp,
            {
                "expense_date": "2026-12-02",
                "category": "Meals",
                "description": "Draft team coffee",
                "amount": 18.50,
                "payment_method": "Cash",
                "receipt_path": "",
            },
            submit=False,
            today_override=self.today,
        )
        self.assertEqual(draft["status"], "Draft")

        # Manager approval queue must exclude Draft
        queue = services.get_approval_queue(self.conn, self.mgr1)
        self.assertEqual([c["id"] for c in queue], [])

        # Manager cannot approve a Draft directly
        with self.assertRaises(services.ConflictError):
            services.decide_claim(self.conn, self.mgr1, draft["id"], "Approved", "Attempt on draft")

        # Update draft with receipt and submit
        submitted = services.update_draft_claim(
            self.conn,
            self.emp,
            draft["id"],
            {
                "expense_date": "2026-12-02",
                "category": "Meals",
                "description": "Team coffee receipt attached",
                "amount": 22.00,
                "payment_method": "Personal Card",
                "receipt_path": "RCPT-COFFEE-01",
            },
            submit=True,
            today_override=self.today,
        )
        self.assertEqual(submitted["status"], "Submitted")

        queue_after = services.get_approval_queue(self.conn, self.mgr1)
        self.assertEqual([c["id"] for c in queue_after], [draft["id"]])

    def test_self_approval_blocked_and_peer_manager_allowed(self) -> None:
        mgr_claim = services.create_claim(
            self.conn,
            self.mgr1,
            {
                "expense_date": "2026-12-03",
                "category": "Travel",
                "description": "Manager client travel",
                "amount": 320.00,
                "payment_method": "Corporate Card",
                "receipt_path": "RCPT-MGR-1",
            },
            submit=True,
            today_override=self.today,
        )

        queue = services.get_approval_queue(self.conn, self.mgr1)
        self.assertEqual(len(queue), 1)
        self.assertFalse(queue[0]["can_decide"])

        with self.assertRaises(security.AuthorizationError):
            services.decide_claim(self.conn, self.mgr1, mgr_claim["id"], "Approved", "Self approve attempt")

        with self.assertRaises(security.AuthorizationError):
            services.decide_claim(self.conn, self.mgr1, mgr_claim["id"], "Rejected", "Self reject attempt")

        # Employee and finance also cannot approve
        with self.assertRaises(security.AuthorizationError):
            services.decide_claim(self.conn, self.emp, mgr_claim["id"], "Approved", "Employee approve attempt")
        with self.assertRaises(security.AuthorizationError):
            services.decide_claim(self.conn, self.fin, mgr_claim["id"], "Approved", "Finance approve attempt")

        # Another manager can approve
        approved = services.decide_claim(
            self.conn, self.mgr2, mgr_claim["id"], "Approved", "Verified hotel and travel itinerary."
        )
        self.assertEqual(approved["status"], "Approved")
        self.assertEqual(approved["decided_by"], self.mgr2["id"])

    def test_rejection_requires_note_and_preserves_history(self) -> None:
        claim = services.create_claim(
            self.conn,
            self.emp,
            {
                "expense_date": "2026-12-04",
                "category": "Office Purchases",
                "description": "Gaming mouse",
                "amount": 95.00,
                "payment_method": "Personal Card",
                "receipt_path": "RCPT-MOUSE",
            },
            submit=True,
            today_override=self.today,
        )

        with self.assertRaises(services.ValidationError):
            services.decide_claim(self.conn, self.mgr1, claim["id"], "Rejected", "   ")

        rejected = services.decide_claim(
            self.conn, self.mgr1, claim["id"], "Rejected", "Non-standard peripheral not pre-approved."
        )
        self.assertEqual(rejected["status"], "Rejected")
        self.assertEqual(rejected["decision_note"], "Non-standard peripheral not pre-approved.")
        self.assertEqual(len(rejected["audit_history"]), 2)
        self.assertEqual(rejected["audit_history"][1]["action"], "REJECTED")

        # Cannot mark rejected claim as Paid
        with self.assertRaises(services.ConflictError):
            services.mark_claim_paid(
                self.conn, self.fin, claim["id"], "2026-12-05", "ACH-999", today_override=self.today
            )

        # Rejected claim remains visible in history and reports
        report = services.query_claims_report(self.conn, self.fin, {"status": "Rejected"})
        self.assertEqual(report["summary"]["total_count"], 1)
        self.assertEqual(report["claims"][0]["id"], claim["id"])

    def test_finance_payout_and_full_audit_trail(self) -> None:
        c = services.create_claim(
            self.conn,
            self.emp,
            {
                "expense_date": "2026-12-01",
                "category": "Travel",
                "description": "Train ticket",
                "amount": 85.00,
                "payment_method": "Personal Card",
                "receipt_path": "RCPT-TRAIN",
            },
            submit=False,
            today_override=self.today,
        )
        services.submit_claim(self.conn, self.emp, c["id"], today_override=self.today)

        # Finance cannot pay Submitted claim before manager approval
        with self.assertRaises(services.ConflictError):
            services.mark_claim_paid(self.conn, self.fin, c["id"], "2026-12-05", "ACH-1", today_override=self.today)

        services.decide_claim(self.conn, self.mgr1, c["id"], "Approved", "Valid transit expense.")

        # Manager cannot mark Paid
        with self.assertRaises(security.AuthorizationError):
            services.mark_claim_paid(self.conn, self.mgr1, c["id"], "2026-12-05", "ACH-1", today_override=self.today)

        # Payment reference & non-future date required
        with self.assertRaises(services.ValidationError):
            services.mark_claim_paid(self.conn, self.fin, c["id"], "2026-12-05", " ", today_override=self.today)
        with self.assertRaises(services.ValidationError):
            services.mark_claim_paid(self.conn, self.fin, c["id"], "2026-12-20", "ACH-1", today_override=self.today)

        paid = services.mark_claim_paid(
            self.conn, self.fin, c["id"], "2026-12-06", "ACH-2026-501", today_override=self.today
        )
        self.assertEqual(paid["status"], "Paid")
        self.assertEqual(paid["payment_date"], "2026-12-06")
        self.assertEqual(paid["payment_reference"], "ACH-2026-501")
        actions = [a["action"] for a in paid["audit_history"]]
        self.assertEqual(actions, ["CREATED_DRAFT", "SUBMITTED", "APPROVED", "MARKED_PAID"])

    def test_monthly_category_spending_limit_warning(self) -> None:
        # Default Meals monthly limit is 400.00
        c1 = services.create_claim(
            self.conn,
            self.emp,
            {
                "expense_date": "2026-12-02",
                "category": "Meals",
                "description": "Lunch 1",
                "amount": 280.00,
                "payment_method": "Personal Card",
                "receipt_path": "RCPT-M1",
            },
            submit=True,
            today_override=self.today,
        )
        self.assertIsNone(c1["limit_warning"])

        c2 = services.create_claim(
            self.conn,
            self.emp,
            {
                "expense_date": "2026-12-04",
                "category": "Meals",
                "description": "Dinner 2",
                "amount": 160.00,
                "payment_method": "Personal Card",
                "receipt_path": "RCPT-M2",
            },
            submit=True,
            today_override=self.today,
        )
        self.assertIsNotNone(c2["limit_warning"])
        self.assertIn("440.00", c2["limit_warning"])

    def test_department_date_filters_and_csv_reconciliation(self) -> None:
        # Create claims in Engineering and Sales across two months
        services.create_claim(
            self.conn,
            self.emp,
            {
                "expense_date": "2026-11-15",
                "category": "Travel",
                "description": "Nov Eng Travel",
                "amount": 210.25,
                "payment_method": "Personal Card",
                "receipt_path": "R1",
            },
            submit=True,
            today_override=self.today,
        )
        services.create_claim(
            self.conn,
            self.emp,
            {
                "expense_date": "2026-12-03",
                "category": "Meals",
                "description": "Dec Eng Meal",
                "amount": 45.75,
                "payment_method": "Cash",
                "receipt_path": "R2",
            },
            submit=True,
            today_override=self.today,
        )
        services.create_claim(
            self.conn,
            self.mgr2,  # Sales
            {
                "expense_date": "2026-12-04",
                "category": "Meals",
                "description": "Dec Sales Meal",
                "amount": 90.00,
                "payment_method": "Corporate Card",
                "receipt_path": "R3",
            },
            submit=True,
            today_override=self.today,
        )

        filters = {"department": "Engineering", "start_date": "2026-12-01", "end_date": "2026-12-08"}
        report = services.query_claims_report(self.conn, self.fin, filters)
        csv_text, csv_summary = services.export_claims_csv(self.conn, self.fin, filters)

        rows = list(csv.DictReader(io.StringIO(csv_text)))
        csv_total = round(sum(float(r["amount"]) for r in rows), 2)
        self.assertEqual(len(rows), report["summary"]["total_count"])
        self.assertEqual(csv_total, report["summary"]["total_amount"])
        self.assertEqual(csv_total, csv_summary["total_amount"])
        self.assertEqual(csv_total, 45.75)

        # Printable summary permission check
        with self.assertRaises(security.AuthorizationError):
            services.get_printable_employee_summary(self.conn, self.emp, target_employee_id=self.mgr2["id"])

        printable = services.get_printable_employee_summary(self.conn, self.fin, target_employee_id=self.emp["id"])
        self.assertEqual(printable["employee"]["employee_id"], "EMP-101")
        self.assertEqual(printable["summary"]["total_count"], 2)

    def test_seed_25_person_company_and_sample_csv(self) -> None:
        seed_db = self.base / "seed_test.db"
        res = seed.seed_database(
            db_path=seed_db,
            upload_dir=self.upload_dir,
            export_dir=self.export_dir,
            reference_today=self.today,
        )
        self.assertEqual(res["employees"], 25)
        self.assertGreaterEqual(res["claims"], 9)

        sample_csv = self.export_dir / "sample_expense_report.csv"
        self.assertTrue(sample_csv.is_file())
        rows = list(csv.DictReader(io.StringIO(sample_csv.read_text(encoding="utf-8"))))
        with db.db_session(seed_db) as conn:
            fin_row = conn.execute("SELECT * FROM employees WHERE employee_id = 'EMP-001'").fetchone()
            fin_actor = dict(fin_row)
            report = services.query_claims_report(conn, fin_actor, {})
        self.assertEqual(len(rows), report["summary"]["total_count"])
        self.assertEqual(round(sum(float(r["amount"]) for r in rows), 2), report["summary"]["total_amount"])


class HttpEndToEndTests(unittest.TestCase):
    """End-to-end HTTP API and cookie-auth session workflow tests."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.db_path = self.base / "http_e2e.db"
        self.upload_dir = self.base / "uploads"
        self.export_dir = self.base / "exports"
        seed.seed_database(
            db_path=self.db_path,
            upload_dir=self.upload_dir,
            export_dir=self.export_dir,
            reference_today=date(2026, 12, 8),
        )
        self.httpd = server.create_server("127.0.0.1", 0, db_path=self.db_path, upload_dir=self.upload_dir)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def _new_client(self) -> urllib.request.OpenerDirector:
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def _req(
        self,
        opener: urllib.request.OpenerDirector,
        method: str,
        path: str,
        payload: dict | None = None,
    ) -> tuple[int, bytes, dict]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with opener.open(req, timeout=5) as resp:
                return resp.status, resp.read(), dict(resp.headers.items())
        except urllib.error.HTTPError as err:
            return err.code, err.read(), dict(err.headers.items())

    def test_full_http_reimbursement_lifecycle(self) -> None:
        emp_client = self._new_client()
        mgr_client = self._new_client()
        fin_client = self._new_client()

        # Unauthenticated access rejected
        status, _, _ = self._req(emp_client, "GET", "/api/claims")
        self.assertEqual(status, 401)

        # Login all 3 roles
        s1, _, _ = self._req(
            emp_client, "POST", "/api/auth/login", {"email": "maya.chen@northstar.example", "password": "Welcome123!"}
        )
        s2, _, _ = self._req(
            mgr_client, "POST", "/api/auth/login", {"email": "david.kim@northstar.example", "password": "Welcome123!"}
        )
        s3, _, _ = self._req(
            fin_client, "POST", "/api/auth/login", {"email": "elena.rostova@northstar.example", "password": "Welcome123!"}
        )
        self.assertEqual((s1, s2, s3), (200, 200, 200))

        # Upload receipt
        b64_receipt = base64.b64encode(b"Receipt #8812 - $55.00").decode("ascii")
        up_status, up_body, _ = self._req(
            emp_client,
            "POST",
            "/api/upload-receipt",
            {"filename": "taxi.txt", "content_base64": b64_receipt},
        )
        self.assertEqual(up_status, 201)
        receipt_path = json.loads(up_body)["receipt_path"]

        # Create Draft
        d_status, d_body, _ = self._req(
            emp_client,
            "POST",
            "/api/claims",
            {
                "expense_date": "2026-12-07",
                "category": "Travel",
                "description": "Late evening cab",
                "amount": 55.00,
                "payment_method": "Personal Card",
                "receipt_path": receipt_path,
                "submit": False,
            },
        )
        self.assertEqual(d_status, 201)
        claim_id = json.loads(d_body)["claim"]["id"]

        # Verify Draft not in manager approval queue
        _, q_body, _ = self._req(mgr_client, "GET", "/api/queues/approval")
        queue_ids = [c["id"] for c in json.loads(q_body)["claims"]]
        self.assertNotIn(claim_id, queue_ids)

        # Submit draft
        sub_status, _, _ = self._req(emp_client, "POST", f"/api/claims/{claim_id}/submit", {})
        self.assertEqual(sub_status, 200)

        # Manager approves
        dec_status, _, _ = self._req(
            mgr_client,
            "POST",
            f"/api/claims/{claim_id}/decide",
            {"decision": "Approved", "decision_note": "Approved late-night transit."},
        )
        self.assertEqual(dec_status, 200)

        # Finance marks Paid
        pay_status, pay_body, _ = self._req(
            fin_client,
            "POST",
            f"/api/claims/{claim_id}/pay",
            {"payment_date": "2026-12-08", "payment_reference": "ACH-E2E-777"},
        )
        self.assertEqual(pay_status, 200)
        self.assertEqual(json.loads(pay_body)["claim"]["status"], "Paid")

        # CSV export reconciles with JSON report
        _, rep_body, _ = self._req(fin_client, "GET", "/api/reports?department=Engineering")
        rep_data = json.loads(rep_body)
        csv_status, csv_body, csv_headers = self._req(fin_client, "GET", "/api/reports/csv?department=Engineering")
        self.assertEqual(csv_status, 200)
        csv_rows = list(csv.DictReader(io.StringIO(csv_body.decode("utf-8"))))
        self.assertEqual(len(csv_rows), rep_data["summary"]["total_count"])
        self.assertEqual(
            round(sum(float(r["amount"]) for r in csv_rows), 2),
            rep_data["summary"]["total_amount"],
        )
        self.assertEqual(csv_headers["X-Report-Total-Count"], str(rep_data["summary"]["total_count"]))

        # Printable summary returns HTML containing employee code
        pr_status, pr_body, _ = self._req(emp_client, "GET", "/reports/printable")
        self.assertEqual(pr_status, 200)
        self.assertIn(b"EMP-006", pr_body)

    def test_health_head_and_https_proxy_cookie(self) -> None:
        # GET /api/health and /health return 200 with database ok
        client = self._new_client()
        h_status, h_body, _ = self._req(client, "GET", "/api/health")
        self.assertEqual(h_status, 200)
        self.assertEqual(json.loads(h_body), {"status": "ok", "database": "ok"})

        # HEAD / and HEAD /api/health succeed without 501
        for head_path in ("/", "/api/health"):
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}{head_path}", method="HEAD")
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.read(), b"")

        # X-Forwarded-Proto: https adds Secure flag to session cookie
        login_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/auth/login",
            data=json.dumps({"email": "maya.chen@northstar.example", "password": "Welcome123!"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Forwarded-Proto": "https"},
            method="POST",
        )
        with urllib.request.urlopen(login_req, timeout=5) as resp:
            set_cookie = resp.headers.get("Set-Cookie", "")
            self.assertIn("HttpOnly", set_cookie)
            self.assertIn("Secure", set_cookie)

    def test_public_signup_and_immediate_access(self) -> None:
        new_client = self._new_client()

        # Public signup creates an 'employee' account (ignoring any role escalation attempt) and sets session cookie
        st, body, headers = self._req(
            new_client,
            "POST",
            "/api/auth/signup",
            {
                "employee_id": "EMP-099",
                "name": "Jordan Lee",
                "department": "Design",
                "email": "jordan.lee@northstar.example",
                "password": "MyPassword99!",
                "role": "finance",
            },
        )
        self.assertEqual(st, 201)
        user = json.loads(body)["user"]
        self.assertEqual(user["employee_id"], "EMP-099")
        self.assertEqual(user["role"], "employee")
        self.assertIn("HttpOnly", headers.get("Set-Cookie", ""))

        # Newly signed-up user is immediately authenticated and can submit a claim
        me_st, me_body, _ = self._req(new_client, "GET", "/api/auth/me")
        self.assertEqual(me_st, 200)
        self.assertEqual(json.loads(me_body)["user"]["email"], "jordan.lee@northstar.example")

        claim_st, _, _ = self._req(
            new_client,
            "POST",
            "/api/claims",
            {
                "expense_date": "2026-12-09",
                "category": "Meals",
                "description": "Design review lunch",
                "amount": 32.50,
                "payment_method": "Personal Card",
                "receipt_path": "RCPT-DESIGN-1",
                "submit": True,
            },
        )
        self.assertEqual(claim_st, 201)

        # Duplicate email or employee_id is rejected with 409
        dup_st, _, _ = self._req(
            self._new_client(),
            "POST",
            "/api/auth/signup",
            {
                "employee_id": "EMP-099",
                "name": "Duplicate User",
                "department": "Design",
                "email": "jordan.lee@northstar.example",
                "password": "MyPassword99!",
            },
        )
        self.assertEqual(dup_st, 409)


class CloudConfigTests(unittest.TestCase):
    """Tests for environment-driven host, port, and persistent-volume config."""

    def test_cloud_env_config_resolution(self) -> None:
        old_env = {k: os.environ.get(k) for k in ("PORT", "EXPENSE_STORAGE_DIR", "EXPENSE_HOST")}
        try:
            os.environ["PORT"] = "9090"
            os.environ["EXPENSE_STORAGE_DIR"] = "/tmp/expense_vol"
            os.environ.pop("EXPENSE_HOST", None)
            reloaded = importlib.reload(config)
            self.assertEqual(reloaded.DEFAULT_HOST, "0.0.0.0")
            self.assertEqual(reloaded.DEFAULT_PORT, 9090)
            self.assertEqual(reloaded.DB_PATH, Path("/tmp/expense_vol/data/expense_reimbursement.db"))
            self.assertEqual(reloaded.UPLOAD_DIR, Path("/tmp/expense_vol/uploads/receipts"))
        finally:
            for k, val in old_env.items():
                if val is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = val
            importlib.reload(config)


if __name__ == "__main__":
    unittest.main(verbosity=2)
