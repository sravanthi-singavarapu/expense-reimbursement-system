"""Database seeding script for the 25-person company, sample receipts, claims, and CSV report."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from app import config, db, services

COMPANY_EMPLOYEES = [
    ("EMP-001", "Elena Rostova", "Finance", "elena.rostova@northstar.example", "finance"),
    ("EMP-002", "David Kim", "Engineering", "david.kim@northstar.example", "manager"),
    ("EMP-003", "Priya Nair", "Sales", "priya.nair@northstar.example", "manager"),
    ("EMP-004", "Hannah Brooks", "Operations", "hannah.brooks@northstar.example", "manager"),
    ("EMP-005", "Marcus Vance", "Finance", "marcus.vance@northstar.example", "finance"),
    ("EMP-006", "Maya Chen", "Engineering", "maya.chen@northstar.example", "employee"),
    ("EMP-007", "Lucas Meyer", "Marketing", "lucas.meyer@northstar.example", "manager"),
    ("EMP-008", "Noah Patel", "Engineering", "noah.patel@northstar.example", "employee"),
    ("EMP-009", "Sofia Alvarez", "Engineering", "sofia.alvarez@northstar.example", "employee"),
    ("EMP-010", "Liam O'Connor", "Engineering", "liam.oconnor@northstar.example", "employee"),
    ("EMP-011", "Aisha Khan", "Engineering", "aisha.khan@northstar.example", "employee"),
    ("EMP-012", "Ethan Wright", "Engineering", "ethan.wright@northstar.example", "employee"),
    ("EMP-013", "Chloe Bennett", "Sales", "chloe.bennett@northstar.example", "employee"),
    ("EMP-014", "Mateo Silva", "Sales", "mateo.silva@northstar.example", "employee"),
    ("EMP-015", "Zoe Campbell", "Sales", "zoe.campbell@northstar.example", "employee"),
    ("EMP-016", "Daniel Park", "Sales", "daniel.park@northstar.example", "employee"),
    ("EMP-017", "Grace Lin", "Operations", "grace.lin@northstar.example", "employee"),
    ("EMP-018", "Samuel Boateng", "Operations", "samuel.boateng@northstar.example", "employee"),
    ("EMP-019", "Nora Lindqvist", "Operations", "nora.lindqvist@northstar.example", "employee"),
    ("EMP-020", "Owen Gallagher", "Marketing", "owen.gallagher@northstar.example", "employee"),
    ("EMP-021", "Layla Haddad", "Marketing", "layla.haddad@northstar.example", "employee"),
    ("EMP-022", "Victor Nguyen", "Marketing", "victor.nguyen@northstar.example", "employee"),
    ("EMP-023", "Clara Rossi", "HR", "clara.rossi@northstar.example", "employee"),
    ("EMP-024", "Benjamin Foster", "HR", "benjamin.foster@northstar.example", "employee"),
    ("EMP-025", "Tariq Mansoor", "Engineering", "tariq.mansoor@northstar.example", "employee"),
]


def _write_sample_receipts(upload_dir: Path) -> dict[str, str]:
    upload_dir.mkdir(parents=True, exist_ok=True)
    receipts = {
        "flight": ("EMP-006_flight_seattle.txt", "Northstar Receipt\nVendor: Pacific Air\nAmount: $640.00\nDate: 2026-11-12\n"),
        "lunch": ("EMP-013_client_lunch.txt", "Northstar Receipt\nVendor: Harbor Bistro\nAmount: $128.50\nDate: 2026-11-18\n"),
        "monitor": ("EMP-008_usb_dock_office.txt", "Northstar Receipt\nVendor: TechSupply Co\nAmount: $219.99\nDate: 2026-11-20\n"),
        "hotel": ("EMP-002_conference_hotel.txt", "Northstar Receipt\nVendor: Downtown Inn\nAmount: $485.00\nDate: 2026-11-25\n"),
        "dinner_over": ("EMP-006_team_dinner.txt", "Northstar Receipt\nVendor: Cedar Grill\nAmount: $310.00\nDate: 2026-12-03\n"),
        "dinner_extra": ("EMP-006_workshop_lunch.txt", "Northstar Receipt\nVendor: Metro Deli\nAmount: $145.00\nDate: 2026-12-05\n"),
        "supplies": ("EMP-017_ergonomic_chair.txt", "Northstar Receipt\nVendor: OfficePro\nAmount: $390.00\nDate: 2026-12-01\n"),
        "cab": ("EMP-014_airport_shuttle.txt", "Northstar Receipt\nVendor: CityRide\nAmount: $74.25\nDate: 2026-12-02\n"),
        "rejected": ("EMP-020_personal_headphones.txt", "Northstar Receipt\nVendor: AudioHub\nAmount: $249.00\nDate: 2026-11-28\n"),
        "draft": ("EMP-009_train_ticket.txt", "Northstar Receipt\nVendor: RailExpress\nAmount: $92.00\nDate: 2026-12-06\n"),
    }
    paths: dict[str, str] = {}
    for key, (filename, content) in receipts.items():
        (upload_dir / filename).write_text(content, encoding="utf-8")
        paths[key] = f"uploads/receipts/{filename}"
    return paths


def seed_database(
    db_path: Path | None = None,
    upload_dir: Path | None = None,
    export_dir: Path | None = None,
    reference_today: date | None = None,
) -> dict[str, int]:
    """Initialize and seed the database if empty, returning counts."""
    resolved_db = Path(db_path or config.DB_PATH)
    resolved_uploads = Path(upload_dir or config.UPLOAD_DIR)
    resolved_exports = Path(export_dir or config.EXPORT_DIR)
    today = reference_today or date(2026, 12, 8)

    db.init_db(resolved_db)

    with db.db_session(resolved_db) as conn:
        existing = conn.execute("SELECT COUNT(*) AS cnt FROM employees").fetchone()["cnt"]
        if existing > 0:
            claims_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM expense_claims").fetchone()["cnt"]
            return {"employees": existing, "claims": claims_cnt, "already_seeded": 1}

        emp_map: dict[str, dict] = {}
        for emp_id, name, dept, email, role in COMPANY_EMPLOYEES:
            emp = services.create_employee(
                conn,
                employee_id=emp_id,
                name=name,
                department=dept,
                email=email,
                role=role,
                password="Welcome123!",
                enforce_auth=False,
            )
            emp_map[emp_id] = emp

        receipts = _write_sample_receipts(resolved_uploads)
        finance_user = emp_map["EMP-001"]
        eng_mgr = emp_map["EMP-002"]
        sales_mgr = emp_map["EMP-003"]
        ops_mgr = emp_map["EMP-004"]

        # 1. Paid claim (Travel)
        c1 = services.create_claim(
            conn,
            emp_map["EMP-006"],
            {
                "expense_date": "2026-11-12",
                "category": "Travel",
                "description": "Round-trip flight for Seattle architecture summit",
                "amount": 640.00,
                "payment_method": "Personal Card",
                "receipt_path": receipts["flight"],
            },
            submit=True,
            today_override=today,
        )
        services.decide_claim(conn, eng_mgr, c1["id"], "Approved", "Pre-approved conference travel; airfare within policy.")
        services.mark_claim_paid(conn, finance_user, c1["id"], "2026-11-20", "ACH-2026-1104", today_override=today)

        # 2. Paid claim (Meals)
        c2 = services.create_claim(
            conn,
            emp_map["EMP-013"],
            {
                "expense_date": "2026-11-18",
                "category": "Meals",
                "description": "Client onboarding lunch with Acme Procurement",
                "amount": 128.50,
                "payment_method": "Personal Card",
                "receipt_path": receipts["lunch"],
            },
            submit=True,
            today_override=today,
        )
        services.decide_claim(conn, sales_mgr, c2["id"], "Approved", "Valid client meeting receipt verified.")
        services.mark_claim_paid(conn, finance_user, c2["id"], "2026-11-26", "ACH-2026-1129", today_override=today)

        # 3. Approved claim awaiting finance payout (Office Purchases)
        c3 = services.create_claim(
            conn,
            emp_map["EMP-008"],
            {
                "expense_date": "2026-11-20",
                "category": "Office Purchases",
                "description": "USB-C docking station for Engineering workstation",
                "amount": 219.99,
                "payment_method": "Personal Card",
                "receipt_path": receipts["monitor"],
            },
            submit=True,
            today_override=today,
        )
        services.decide_claim(conn, eng_mgr, c3["id"], "Approved", "Approved hardware accessory for remote setup.")

        # 4. Approved claim awaiting finance payout (Operations)
        c4 = services.create_claim(
            conn,
            emp_map["EMP-017"],
            {
                "expense_date": "2026-12-01",
                "category": "Office Purchases",
                "description": "Ergonomic lumbar support chair for operations desk",
                "amount": 390.00,
                "payment_method": "Bank Transfer",
                "receipt_path": receipts["supplies"],
            },
            submit=True,
            today_override=today,
        )
        services.decide_claim(conn, ops_mgr, c4["id"], "Approved", "Approved under workplace ergonomics allowance.")

        # 5. Rejected claim (remains visible in history!)
        c5 = services.create_claim(
            conn,
            emp_map["EMP-020"],
            {
                "expense_date": "2026-11-28",
                "category": "Office Purchases",
                "description": "Noise-canceling consumer headphones",
                "amount": 249.00,
                "payment_method": "Personal Card",
                "receipt_path": receipts["rejected"],
            },
            submit=True,
            today_override=today,
        )
        services.decide_claim(
            conn,
            emp_map["EMP-007"],
            c5["id"],
            "Rejected",
            "Personal audio equipment requires prior IT equipment request approval.",
        )

        # 6. Submitted claim in queue + triggers monthly Meals limit warning!
        services.create_claim(
            conn,
            emp_map["EMP-006"],
            {
                "expense_date": "2026-12-03",
                "category": "Meals",
                "description": "Sprint retrospective dinner for platform team",
                "amount": 310.00,
                "payment_method": "Personal Card",
                "receipt_path": receipts["dinner_over"],
            },
            submit=True,
            today_override=today,
        )
        services.create_claim(
            conn,
            emp_map["EMP-006"],
            {
                "expense_date": "2026-12-05",
                "category": "Meals",
                "description": "Architecture workshop working lunch",
                "amount": 145.00,
                "payment_method": "Personal Card",
                "receipt_path": receipts["dinner_extra"],
            },
            submit=True,
            today_override=today,
        )

        # 7. Submitted claim by Manager David Kim (to demonstrate self-approval block!)
        services.create_claim(
            conn,
            eng_mgr,
            {
                "expense_date": "2026-11-25",
                "category": "Travel",
                "description": "Hotel stay for leadership offsite",
                "amount": 485.00,
                "payment_method": "Corporate Card",
                "receipt_path": receipts["hotel"],
            },
            submit=True,
            today_override=today,
        )

        # 8. Submitted claim by Sales rep
        services.create_claim(
            conn,
            emp_map["EMP-014"],
            {
                "expense_date": "2026-12-02",
                "category": "Travel",
                "description": "Airport shuttle for regional customer visit",
                "amount": 74.25,
                "payment_method": "Digital Wallet",
                "receipt_path": receipts["cab"],
            },
            submit=True,
            today_override=today,
        )

        # 9. Draft claim (excluded from Manager Approval Queue!)
        services.create_claim(
            conn,
            emp_map["EMP-009"],
            {
                "expense_date": "2026-12-06",
                "category": "Travel",
                "description": "Regional commuter train ticket (draft pending return leg)",
                "amount": 92.00,
                "payment_method": "Cash",
                "receipt_path": receipts["draft"],
            },
            submit=False,
            today_override=today,
        )

        # Generate reconciled sample CSV report into exports/
        csv_text, _ = services.export_claims_csv(conn, finance_user, {})
        resolved_exports.mkdir(parents=True, exist_ok=True)
        (resolved_exports / "sample_expense_report.csv").write_text(csv_text, encoding="utf-8")

        claims_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM expense_claims").fetchone()["cnt"]
        return {"employees": len(COMPANY_EMPLOYEES), "claims": claims_cnt, "already_seeded": 0}


if __name__ == "__main__":
    summary = seed_database()
    print(f"Database initialized & seeded: {summary}")
