# Northstar ExpenseFlow — Employee Expense Reimbursement System

A full-stack, zero-external-dependency Python 3 + SQLite web application replacing ad-hoc chat expense messages with a transparent, auditable reimbursement workflow for a 25-person company.

---

## 1. Business Case & Project Objective
- **Business Case:** A 25-person company reimburses employees for Travel, Meals, and Office Purchases. Chat-based submissions caused lost receipts, unclear approval status, and difficulty reconciling payouts.
- **Objective:** Provide a centralized, role-based system where employees submit claims with receipt attachments, managers approve or reject claims with mandatory decision notes, and finance records reimbursements and exports reconciled reports.

---

## 2. Submission Package Structure
```text
expense-reimbursement-system/
├── run.py                          # One-command database init/seed + web server launcher
├── README.md                       # Documentation, credentials, rules, and workspace instructions
├── app/
│   ├── __init__.py
│   ├── config.py                   # Paths, statuses, roles, categories, payment methods, limits
│   ├── db.py                       # SQLite connection, foreign-key PRAGMA, transaction manager
│   ├── schema.sql                  # Relational database schema + constraints + indexes
│   ├── security.py                 # PBKDF2-HMAC-SHA256 password hashing, sessions, RBAC
│   ├── services.py                 # Domain validation, workflow transitions, audit log, CSV/printable reports
│   ├── server.py                   # ThreadingHTTPServer, REST JSON API, receipt upload, printable HTML
│   ├── seed.py                     # Seeds 25 employees, 10 sample claims, receipts, and CSV export
│   └── web/
│       ├── index.html              # Responsive single-page UI
│       ├── styles.css              # Modern styling
│       └── app.js                  # Frontend logic, live limit check, modals, role views
├── data/
│   └── expense_reimbursement.db    # Seeded SQLite relational database
├── uploads/
│   └── receipts/                   # Sample and user-uploaded receipt files
├── exports/
│   └── sample_expense_report.csv   # Pre-generated reconciled CSV report
└── tests/
    └── test_workflow.py            # Automated domain + HTTP end-to-end workflow test suite
```

---

## 3. Core Requirements & Verification Matrix

| Requirement / Rule | Implementation | Verified By |
|---|---|---|
| Employee profiles (`employee_id`, `name`, `department`, `email`) | `employees` table with unique `employee_id` & `email`, profile creation form & API | `test_employee_profile_validation_and_rbca` |
| Claim fields (`expense_date`, `category`, `description`, `amount`, `payment_method`, `receipt_path`) | `expense_claims` table + UI form + `/api/upload-receipt` file uploader | `test_full_http_reimbursement_lifecycle` |
| Status lifecycle (`Draft`, `Submitted`, `Approved`, `Rejected`, `Paid`) | DB `CHECK` constraint + state machine in `app/services.py` | `test_finance_payout_and_full_audit_trail` |
| Amount > 0 & no future expense dates | Validated in `services.py` and DB `CHECK (amount > 0)` | `test_amount_and_future_date_constraints` |
| Drafts excluded from Manager Approval Queue | `get_approval_queue()` filters strictly `WHERE status = 'Submitted'` | `test_draft_excluded_from_approval_queue_until_submitted` |
| Self-approval / self-rejection blocked | `decide_claim()` enforces `actor.id != claim.employee_id`; UI disables buttons | `test_self_approval_blocked_and_peer_manager_allowed` |
| Mandatory decision note & rejected claims preserved | `decide_claim()` requires non-empty note; no delete endpoint; audit log uses `ON DELETE RESTRICT` | `test_rejection_requires_note_and_preserves_history` |
| Finance payout requires `payment_date` & `payment_reference` | `mark_claim_paid()` restricted to `finance` role and `Approved` status only | `test_finance_payout_and_full_audit_trail` |
| Audit trail of status changes & notes | `claim_audit_log` table records every creation, edit, submission, decision, and payout | `test_finance_payout_and_full_audit_trail` |
| Reports & reconciled CSV export | `query_claims_report()` and `export_claims_csv()` share identical query logic & totals | `test_department_date_filters_and_csv_reconciliation` |

### Optional Stretch Goals Implemented
1. **Monthly Spending Limits by Category:** Configured in `category_limits` (`Travel: $1,500`, `Meals: $400`, `Office Purchases: $600`). Live warnings appear in the claim form and are persisted (`limit_warning`) for manager review; finance users can adjust limits.
2. **Printable Employee Expense Summary:** Dedicated `/reports/printable` HTML report with `@media print` styling, employee metadata, status breakdown, itemized claims, and reconciled total.
3. **Secure Login & Role-Based Permissions (RBAC):** PBKDF2-HMAC-SHA256 salted password hashes, `HttpOnly` session cookies in `sessions`, and strict role separation (`employee`, `manager`, `finance`).

---

## 4. Test Accounts (25-Person Company Seed)
All seeded accounts (`EMP-001` through `EMP-025`) use password: **`Welcome123!`**

| Role | Employee ID | Name | Department | Email |
|---|---|---|---|---|
| **Employee** | `EMP-006` | Maya Chen | Engineering | `maya.chen@northstar.example` |
| **Manager** | `EMP-002` | David Kim | Engineering | `david.kim@northstar.example` |
| **Manager** | `EMP-003` | Priya Nair | Sales | `priya.nair@northstar.example` |
| **Finance** | `EMP-001` | Elena Rostova | Finance | `elena.rostova@northstar.example` |

> **Tip:** Sign in as **David Kim** (`manager`) and open **Approval Queue** to verify that his own submitted hotel claim displays `"Own Claim — Self-Approval Blocked"` while Maya Chen's claims (including the Meals limit warning) can be approved or rejected.

---

## 5. Core Skills Demonstrated

| Core Skill | Where & How Implemented |
|---|---|
| **Business Rules** | State-machine transitions (`Draft -> Submitted -> Approved/Rejected -> Paid`), non-self-approval, mandatory decision notes, and non-deletion of rejected claims in `app/services.py` |
| **Role Permissions** | PBKDF2-HMAC-SHA256 authentication, `HttpOnly` session cookies, and `require_roles()` RBAC across `employee`, `manager`, and `finance` in `app/security.py` & `app/server.py` |
| **Database Relations** | Foreign keys (`PRAGMA foreign_keys = ON`), `ON DELETE RESTRICT`, `CHECK` constraints, and indexed joins across `employees`, `category_limits`, `expense_claims`, `claim_audit_log`, and `sessions` in `app/schema.sql` |
| **Audit Trail** | Chronological `claim_audit_log` capturing actor, action, status transition, timestamp, notes, and limit-warning metadata |
| **Reporting** | Multi-filter SQL queries (`employee`, `department`, `category`, `date range`, `status`), reconciled CSV export (`exports/sample_expense_report.csv`), and `@media print` employee summaries |
| **Validation** | Positive amount (`> 0`), non-future expense & payment dates, email format, allowed payment methods, receipt upload size/extension checks, and mandatory submission/decision/payout fields |

---

## 6. How to Open in Workspace & Run

### Open Project in Antigravity / VS Code Workspace
1. Open **File → Open Folder...** (`Ctrl+K Ctrl+O`)
2. Select:
   ```text
   C:\Users\DELL\.antigravity-ide\expense-reimbursement-system
   ```
   *(Or from terminal: `agy C:\Users\DELL\.antigravity-ide\expense-reimbursement-system`)*

### Start the Application
From inside `expense-reimbursement-system`:
```powershell
python run.py
```
Then open **http://127.0.0.1:8000** in your browser. (Use the one-click Quick Demo Sign-In cards on the login screen.)

### Run Automated Workflow Tests
```powershell
python -m unittest discover -s tests -v
```

### Re-seed Database (Optional Clean Reset)
Delete `data\expense_reimbursement.db` and run:
```powershell
python -m app.seed
```

---

## 7. Deploy as a Separate Public Website (Run Anytime, Anywhere)

The application is pre-configured for zero-dependency cloud hosting (`0.0.0.0:$PORT` binding, `/api/health` readiness check, `HEAD` support, SQLite WAL + `busy_timeout`, `X-Forwarded-Proto: https` Secure cookies, and automatic persistent-volume storage).

### Included Deployment Files
- `Dockerfile` & `.dockerignore` — container image for any Docker host
- `railway.json` — Railway deployment & `/api/health` config
- `render.yaml` — Render Blueprint with a persistent 1 GB disk at `/var/data`
- `Procfile` — `web: python run.py` for PaaS hosts

### Environment Variables (Optional Overrides)
| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `8000` | Listening port injected by cloud hosts (switches default bind host to `0.0.0.0`) |
| `EXPENSE_HOST` | `127.0.0.1` (or `0.0.0.0` when `PORT` is set) | Explicit host bind address |
| `EXPENSE_STORAGE_DIR` | Project root (auto-uses `RAILWAY_VOLUME_MOUNT_PATH` or `RENDER_DISK_PATH` if present) | Root directory for `data/`, `uploads/receipts/`, and `exports/` |
| `EXPENSE_COOKIE_SECURE` | `false` (auto-enabled behind `X-Forwarded-Proto: https`) | Force `Secure` attribute on session cookies |

### Option A: Deploy to Render (Free / Starter Blueprint)
1. Push this folder to a GitHub repository.
2. Open [Render Dashboard](https://dashboard.render.com) → **New +** → **Blueprint** and select the repo (`render.yaml` is detected automatically).
3. Render builds `Dockerfile`, mounts persistent storage at `/var/data`, and exposes a permanent `https://<your-app>.onrender.com` URL.

### Option B: Deploy to Railway
1. Push this folder to GitHub (or connect via Railway CLI / Antigravity Railway plugin).
2. Create a new Railway project from the repo (`railway.json` + `Dockerfile` are detected automatically).
3. Attach a Railway Volume mounted at `/data` (auto-detected via `RAILWAY_VOLUME_MOUNT_PATH`) so claims and uploaded receipts persist across redeploys.
4. Generate a public domain in Railway Settings → Networking to access your website anywhere.

### Option C: Deploy Anywhere with Docker
```bash
docker build -t expenseflow .
docker run -d -p 8000:8000 -e PORT=8000 -e EXPENSE_STORAGE_DIR=/var/data -v expenseflow_data:/var/data expenseflow
```
