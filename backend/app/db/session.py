from collections.abc import Generator
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def _build_engine(database_url: str):
    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql://", 1)
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    return create_engine(database_url, connect_args=connect_args, future=True)


settings = get_settings()
engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def _ensure_additive_columns(target_engine) -> None:
    """Safely add new nullable columns to existing SQLite/PostgreSQL tables (no Alembic needed)."""
    is_pg = str(target_engine.url).startswith("postgresql")
    json_type = "JSONB" if is_pg else "JSON"
    additions: dict[str, list[tuple[str, str]]] = {
        "users": [
            ("email", "VARCHAR(180)"),
        ],
        "grievances": [
            ("citizen_email", "VARCHAR(180)"),
            ("policy_version", "VARCHAR(20) DEFAULT 'V1'"),
            ("extra_fields_json", json_type),
            ("missing_schema_fields_json", json_type),
            ("client_request_id", "VARCHAR(100)"),
            ("reminder_count", "INTEGER DEFAULT 0"),
            ("last_citizen_reminder_at", "TIMESTAMP" if is_pg else "DATETIME"),
            ("escalation_level", "INTEGER DEFAULT 0"),
            ("current_owner_role", "VARCHAR(40) DEFAULT 'DUTY_OFFICER'"),
            ("needs_human_intervention", "BOOLEAN DEFAULT FALSE" if is_pg else "BOOLEAN DEFAULT 0"),
            ("escalation_deadline_history_json", json_type),
        ],
        "escalations": [
            ("trigger_key", "VARCHAR(160)"),
            ("level", "INTEGER DEFAULT 1"),
            ("owner_role", "VARCHAR(40) DEFAULT 'SUPERVISOR'"),
        ],
        "assignments": [
            ("idempotency_key", "VARCHAR(120)"),
            ("policy_version_applied", "VARCHAR(20)"),
        ],
        "worker_dispatches": [
            ("work_deadline", "TIMESTAMP" if is_pg else "DATETIME"),
        ],
    }
    inspector = inspect(target_engine)
    existing_tables = set(inspector.get_table_names())
    with target_engine.begin() as conn:
        for table, cols in additions.items():
            if table not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table)}
            for col_name, col_def in cols:
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))


def init_db(target_engine=None) -> None:
    import backend.app.models.models  # noqa: F401

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    _ensure_additive_columns(eng)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
