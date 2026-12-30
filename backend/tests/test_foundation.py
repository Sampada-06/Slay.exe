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

        assert first["users"]["db_total"] == 7
        assert second["users"]["db_total"] == 7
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
        assert db.execute(select(func.count()).select_from(User)).scalar_one() == 7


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


def test_citizen_registration_flow(tmp_path: Path) -> None:
    """Public registration creates role='citizen' only, prevents duplicates, and blocks privilege escalation."""
    _, SessionCls = _make_test_session(tmp_path)

    def override_get_db():
        db = SessionCls()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)

        # Even if client tries to inject role='admin' / department_id='D001', backend forces 'citizen'
        reg = client.post(
            "/api/auth/register",
            json={
                "name": "Priya Deshmukh",
                "mobile": "9876543210",
                "password": "strong-password-1",
                "role": "admin",
                "department_id": "D001",
            },
        )
        assert reg.status_code == 201, reg.text
        data = reg.json()
        assert data["user"]["role"] == "citizen"
        assert data["user"]["department_id"] is None
        assert data["user"]["name"] == "Priya Deshmukh"

        # Returned JWT immediately authenticates /api/auth/me
        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"})
        assert me.status_code == 200
        assert me.json()["role"] == "citizen"

        # Duplicate mobile is rejected with 409
        dup = client.post(
            "/api/auth/register",
            json={"name": "Another User", "mobile": "9876543210", "password": "strong-password-2"},
        )
        assert dup.status_code == 409

        # Invalid mobile / short password rejected
        assert (
            client.post(
                "/api/auth/register", json={"name": "Short Pass", "mobile": "9123456789", "password": "123"}
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/auth/register", json={"name": "Bad Mobile", "mobile": "12345abcde", "password": "strong-password-1"}
            ).status_code
            == 400
        )

        # Registered citizen can subsequently log in with their password
        login_resp = client.post(
            "/api/auth/login", json={"mobile": "9876543210", "password": "strong-password-1"}
        )
        assert login_resp.status_code == 200
        assert login_resp.json()["user"]["role"] == "citizen"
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

