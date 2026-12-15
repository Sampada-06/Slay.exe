from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.security import hash_password
from backend.app.models.models import Department, User


DEFAULT_SEED_USERS = [
    {
        "name": "Asha Patil (Demo Citizen)",
        "mobile": "9000000001",
        "password": "citizen123",
        "role": "citizen",
        "department_id": None,
    },
    {
        "name": "Rajesh Deshmukh (Demo Officer)",
        "mobile": "9000000002",
        "password": "officer123",
        "role": "officer",
        "department_id": "D001",
    },
    {
        "name": "Meera Kulkarni (Demo Admin)",
        "mobile": "9000000003",
        "password": "admin123",
        "role": "admin",
        "department_id": None,
    },
]


def seed_default_users(db: Session) -> dict[str, int]:
    """Idempotently seed one citizen, one officer, and one admin."""
    inserted = 0
    skipped = 0
    for item in DEFAULT_SEED_USERS:
        existing = db.execute(select(User).where(User.mobile == item["mobile"])).scalar_one_or_none()
        if existing is not None:
            skipped += 1
            continue

        dept_id = item["department_id"]
        if dept_id is not None:
            dept_exists = db.get(Department, dept_id)
            if dept_exists is None:
                dept_id = None

        user = User(
            name=item["name"],
            mobile=item["mobile"],
            password_hash=hash_password(item["password"]),
            role=item["role"],
            department_id=dept_id,
            is_active=True,
        )
        db.add(user)
        inserted += 1

    db.commit()
    return {"inserted": inserted, "skipped": skipped}
