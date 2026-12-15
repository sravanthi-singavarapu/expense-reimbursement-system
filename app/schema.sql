PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    department TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    role TEXT NOT NULL CHECK (role IN ('employee', 'manager', 'finance')),
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS category_limits (
    category TEXT PRIMARY KEY,
    monthly_limit REAL NOT NULL CHECK (monthly_limit > 0),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expense_claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_number TEXT NOT NULL UNIQUE,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    expense_date TEXT NOT NULL,
    category TEXT NOT NULL REFERENCES category_limits(category) ON DELETE RESTRICT,
    description TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    payment_method TEXT NOT NULL,
    receipt_path TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Draft', 'Submitted', 'Approved', 'Rejected', 'Paid')),
    submitted_at TEXT,
    decided_by INTEGER REFERENCES employees(id) ON DELETE RESTRICT,
    decision_note TEXT,
    decided_at TEXT,
    paid_by INTEGER REFERENCES employees(id) ON DELETE RESTRICT,
    payment_date TEXT,
    payment_reference TEXT,
    paid_at TEXT,
    limit_warning TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS claim_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id INTEGER NOT NULL REFERENCES expense_claims(id) ON DELETE RESTRICT,
    actor_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    action TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT NOT NULL,
    note TEXT,
    metadata_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_claims_status ON expense_claims(status);
CREATE INDEX IF NOT EXISTS idx_claims_employee ON expense_claims(employee_id);
CREATE INDEX IF NOT EXISTS idx_claims_date ON expense_claims(expense_date);
CREATE INDEX IF NOT EXISTS idx_claims_category ON expense_claims(category);
CREATE INDEX IF NOT EXISTS idx_audit_claim ON claim_audit_log(claim_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
