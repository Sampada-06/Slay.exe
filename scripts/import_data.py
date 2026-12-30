"""Idempotent importer for department_directory.csv, grievance_category_master.csv, and seed users."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db.session import SessionLocal, init_db
from backend.app.models.models import Department, GrievanceCategory, User
from backend.app.services.seed_users import seed_default_users, seed_worker_users
from backend.app.services.worker_dispatch import seed_field_workers


EXPECTED_DEPT_COLS = [
    "department_id",
    "department_name",
    "service_scope",
    "jurisdiction_type",
    "jurisdiction_mapping",
    "contact_email_demo",
    "contact_channel",
    "mock_webhook_id",
    "is_real_contact",
    "notes",
]

EXPECTED_CAT_COLS = [
    "category_id",
    "category",
    "subcategory",
    "responsible_department_id",
    "responsible_department",
    "default_assignee",
    "sla_days",
    "sensitive",
    "identity_hiding",
    "default_priority",
    "auto_resolution_allowed",
    "policy_note",
]


def _parse_bool(value: str) -> bool:
    v = value.strip().lower()
    if v == "true":
        return True
    if v == "false":
        return False
    raise ValueError(f"Invalid boolean value: {value!r}")


def import_departments(db: Session, csv_path: Path) -> dict[str, int]:
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != EXPECTED_DEPT_COLS:
            raise ValueError(
                f"Unexpected columns in {csv_path.name}: {reader.fieldnames} != {EXPECTED_DEPT_COLS}"
            )
        rows = list(reader)

    inserted = 0
    updated = 0
    for row in rows:
        dept_id = row["department_id"].strip()
        existing = db.get(Department, dept_id)
        data = {
            "department_name": row["department_name"].strip(),
            "service_scope": row["service_scope"].strip(),
            "jurisdiction_type": row["jurisdiction_type"].strip(),
            "jurisdiction_mapping": row["jurisdiction_mapping"].strip(),
            "contact_email_demo": row["contact_email_demo"].strip(),
            "contact_channel": row["contact_channel"].strip(),
            "mock_webhook_id": row["mock_webhook_id"].strip(),
            "is_real_contact": _parse_bool(row["is_real_contact"]),
            "notes": row["notes"].strip(),
        }
        if existing is None:
            db.add(Department(department_id=dept_id, **data))
            inserted += 1
        else:
            for k, v in data.items():
                setattr(existing, k, v)
            updated += 1

    db.commit()
    total = db.execute(select(func.count()).select_from(Department)).scalar_one()
    return {"csv_rows": len(rows), "inserted": inserted, "updated": updated, "db_total": total}


def import_categories(db: Session, csv_path: Path) -> dict[str, int]:
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != EXPECTED_CAT_COLS:
            raise ValueError(
                f"Unexpected columns in {csv_path.name}: {reader.fieldnames} != {EXPECTED_CAT_COLS}"
            )
        rows = list(reader)

    valid_dept_ids = set(db.execute(select(Department.department_id)).scalars().all())
    missing_fks: list[str] = []
    inserted = 0
    updated = 0

    for row in rows:
        cat_id = row["category_id"].strip()
        dept_id = row["responsible_department_id"].strip()
        if dept_id not in valid_dept_ids:
            missing_fks.append(f"{cat_id}->{dept_id}")
            continue

        existing = db.get(GrievanceCategory, cat_id)
        data = {
            "category": row["category"].strip(),
            "subcategory": row["subcategory"].strip(),
            "responsible_department_id": dept_id,
            "responsible_department": row["responsible_department"].strip(),
            "default_assignee": row["default_assignee"].strip(),
            "sla_days": int(row["sla_days"].strip()),
            "sensitive": _parse_bool(row["sensitive"]),
            "identity_hiding": _parse_bool(row["identity_hiding"]),
            "default_priority": row["default_priority"].strip(),
            "auto_resolution_allowed": _parse_bool(row["auto_resolution_allowed"]),
            "policy_note": row["policy_note"].strip(),
        }
        if existing is None:
            db.add(GrievanceCategory(category_id=cat_id, **data))
            inserted += 1
        else:
            for k, v in data.items():
                setattr(existing, k, v)
            updated += 1

    if missing_fks:
        db.rollback()
        raise ValueError(f"Foreign key violations in category master: {missing_fks}")

    db.commit()
    total = db.execute(select(func.count()).select_from(GrievanceCategory)).scalar_one()
    return {"csv_rows": len(rows), "inserted": inserted, "updated": updated, "db_total": total}


def run_import(
    db: Session | None = None,
    raw_dir: Path | None = None,
    seed_passwords: dict[str, str] | None = None,
) -> dict[str, dict[str, int]]:
    raw = raw_dir or (PROJECT_ROOT / "data" / "raw")
    owns_session = db is None
    if owns_session:
        init_db()
        db = SessionLocal()
    try:
        dept_report = import_departments(db, raw / "department_directory.csv")
        cat_report = import_categories(db, raw / "grievance_category_master.csv")
        user_report = seed_default_users(db, passwords=seed_passwords)
        worker_report = seed_field_workers(db)
        worker_users_report = seed_worker_users(db)
        user_total = db.execute(select(func.count()).select_from(User)).scalar_one()
        user_report["db_total"] = user_total
        return {
            "departments": dept_report,
            "grievance_categories": cat_report,
            "users": user_report,
            "field_workers": worker_report,
            "worker_users": worker_users_report,
        }
    finally:
        if owns_session:
            db.close()


if __name__ == "__main__":
    report = run_import()
    print("=== Data Import Validation Report ===")
    for table, stats in report.items():
        print(f"  {table}: {stats}")
