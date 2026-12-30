import logging
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.security import hash_password
from backend.app.models.models import Department, User

logger = logging.getLogger("complain_solver.seed")

DEFAULT_SEED_USERS = [
    {
        "name": "Asha Patil (Demo Citizen)",
        "mobile": "9000000001",
        "role": "citizen",
        "env_attr": "seed_citizen_password",
        "department_id": None,
    },
    {
        "name": "Rajesh Deshmukh (Demo Officer - PWD)",
        "mobile": "9000000002",
        "role": "officer",
        "env_attr": "seed_officer_password",
        "department_id": "D001",
    },
    {
        "name": "Vikram Joshi (Demo Officer - Water)",
        "mobile": "9000000007",
        "role": "officer",
        "env_attr": "seed_officer_password",
        "department_id": "D002",
    },
    {
        "name": "Sunita Kale (Demo Officer - Sanitation)",
        "mobile": "9000000005",
        "role": "officer",
        "env_attr": "seed_officer_password",
        "department_id": "D003",
    },
    {
        "name": "Anil Pawar (Demo Officer - Electricity)",
        "mobile": "9000000008",
        "role": "officer",
        "env_attr": "seed_officer_password",
        "department_id": "D005",
    },
    {
        "name": "Priya Nair (Demo Officer - Women Support)",
        "mobile": "9000000006",
        "role": "officer",
        "env_attr": "seed_officer_password",
        "department_id": "D017",
    },
    {
        "name": "Meera Kulkarni (Demo Admin)",
        "mobile": "9000000003",
        "role": "admin",
        "env_attr": "seed_admin_password",
        "department_id": None,
    },
]


def seed_default_users(db: Session, passwords: dict[str, str] | None = None) -> dict[str, int]:
    """Idempotently seed one citizen, one officer, and one admin.

    Passwords are read from .env (SEED_CITIZEN_PASSWORD, SEED_OFFICER_PASSWORD,
    SEED_ADMIN_PASSWORD) or an explicit `passwords` dict (for tests). If an env
    variable is blank, a random ephemeral password is generated so no credentials
    are ever hardcoded in source control.
    """
    settings = get_settings()
    inserted = 0
    skipped = 0
    for item in DEFAULT_SEED_USERS:
        role = item["role"]
        explicit_password = (passwords or {}).get(role) or getattr(settings, item["env_attr"], "").strip()
        existing = db.execute(select(User).where(User.mobile == item["mobile"])).scalar_one_or_none()
        if existing is not None:
            if explicit_password:
                existing.password_hash = hash_password(explicit_password)
            skipped += 1
            continue

        raw_password = explicit_password
        if not raw_password:
            raw_password = secrets.token_urlsafe(12)
            logger.warning(
                "No %s set in .env; generated an ephemeral password for demo %s account. Set it in .env to use a fixed local login.",
                item["env_attr"].upper(),
                role,
            )

        dept_id = item["department_id"]
        if dept_id is not None and db.get(Department, dept_id) is None:
            dept_id = None

        user = User(
            name=item["name"],
            mobile=item["mobile"],
            password_hash=hash_password(raw_password),
            role=role,
            department_id=dept_id,
            is_active=True,
        )
        db.add(user)
        inserted += 1

    db.commit()
    return {"inserted": inserted, "skipped": skipped}


def seed_worker_users(db: Session, password: str | None = None) -> dict[str, int]:
    """Idempotently create login User accounts (role='worker') matching every seeded FieldWorker."""
    from backend.app.models.models import FieldWorker

    settings = get_settings()
    raw_password = (password or settings.seed_officer_password or "").strip()
    inserted = 0
    skipped = 0
    workers = db.execute(select(FieldWorker).order_by(FieldWorker.id)).scalars().all()
    for w in workers:
        existing = db.execute(select(User).where(User.mobile == w.mobile)).scalar_one_or_none()
        if existing is not None:
            if raw_password and existing.role == "worker":
                existing.password_hash = hash_password(raw_password)
            skipped += 1
            continue
        pw = raw_password or secrets.token_urlsafe(12)
        db.add(
            User(
                name=f"{w.name} (Field Worker)",
                mobile=w.mobile,
                password_hash=hash_password(pw),
                role="worker",
                department_id=w.department_id,
                is_active=True,
            )
        )
        inserted += 1
    db.commit()
    return {"inserted": inserted, "skipped": skipped}
