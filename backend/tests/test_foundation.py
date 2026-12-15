from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import Base, get_db, init_db
from backend.app.main import app
from backend.app.models.models import Department, GrievanceCategory, User
from scripts.import_data import run_import


def _make_test_session(tmp_path: Path):
    db_file = tmp_path / "test_foundation.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    init_db(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return engine, TestingSessionLocal


def test_idempotent_csv_import_and_seed(tmp_path: Path) -> None:
    _, SessionCls = _make_test_session(tmp_path)
    with SessionCls() as db:
        first = run_import(db=db)
        second = run_import(db=db)

        assert first["departments"]["db_total"] == 20
        assert second["departments"]["db_total"] == 20
        assert second["departments"]["inserted"] == 0

        assert first["grievance_categories"]["db_total"] == 30
        assert second["grievance_categories"]["db_total"] == 30
        assert second["grievance_categories"]["inserted"] == 0

        assert first["users"]["db_total"] == 3
        assert second["users"]["db_total"] == 3
        assert second["users"]["inserted"] == 0

        # Verify sensitive categories exist and have auto_resolution_allowed=False
        sensitive_cats = (
            db.execute(select(GrievanceCategory).where(GrievanceCategory.sensitive.is_(True)))
            .scalars()
            .all()
        )
        assert len(sensitive_cats) == 5
        assert all(c.auto_resolution_allowed is False for c in sensitive_cats)
        assert db.execute(select(func.count()).select_from(Department)).scalar_one() == 20
        assert db.execute(select(func.count()).select_from(User)).scalar_one() == 3


def test_health_and_jwt_auth_flow(tmp_path: Path) -> None:
    _, SessionCls = _make_test_session(tmp_path)
    test_passwords = {
        "citizen": "test-citizen-pass",
        "officer": "test-officer-pass",
        "admin": "test-admin-pass",
    }
    with SessionCls() as db:
        run_import(db=db, seed_passwords=test_passwords)

    def override_get_db():
        db = SessionCls()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)

        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # Valid logins for citizen, officer, admin
        for mobile, password, expected_role in [
            ("9000000001", test_passwords["citizen"], "citizen"),
            ("9000000002", test_passwords["officer"], "officer"),
            ("9000000003", test_passwords["admin"], "admin"),
        ]:
            resp = client.post("/api/auth/login", json={"mobile": mobile, "password": password})
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["user"]["role"] == expected_role
            token = body["access_token"]

            me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
            assert me.status_code == 200
            assert me.json()["mobile"] == mobile

        # Wrong password rejected
        bad = client.post("/api/auth/login", json={"mobile": "9000000001", "password": "wrong"})
        assert bad.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_pii_redaction_for_langfuse() -> None:
    from backend.app.services.observability import redact_pii

    sample = {
        "prompt": "Call me on +91 9876543210, my OTP is 482910 and password=supersecret",
        "mobile": "9000000001",
        "nested": {"otp": "123456", "note": "Bearer abc.def.ghi"},
    }
    redacted = redact_pii(sample)
    assert "9876543210" not in redacted["prompt"]
    assert "482910" not in redacted["prompt"]
    assert "supersecret" not in redacted["prompt"]
    assert redacted["mobile"] == "[REDACTED]"
    assert redacted["nested"]["otp"] == "[REDACTED]"
    assert "abc.def.ghi" not in redacted["nested"]["note"]

