"""Extension 05 tests: Silent citizens, saved drafts & idempotent offline retry."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import get_db, init_db
from backend.app.main import app
from backend.app.models.models import Escalation, Grievance, Notification
from scripts.import_data import run_import


def _make_seeded_db(tmp_path: Path):
    db_file = tmp_path / "test_ext05.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    init_db(engine)
    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    passwords = {"citizen": "cit-pass", "officer": "off-pass", "admin": "adm-pass"}
    with SessionCls() as db:
        run_import(db=db, seed_passwords=passwords)
    return SessionCls, engine, passwords


def test_ext05_idempotent_offline_retry_creates_one_grievance(tmp_path: Path) -> None:
    """DEMO CHECK: Retrying submission after disconnect produces strictly ONE grievance & reference ID."""
    SessionCls, engine, passwords = _make_seeded_db(tmp_path)

    def override_get_db():
        db = SessionCls()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        cit_token = client.post(
            "/api/auth/login", json={"mobile": "9000000001", "password": passwords["citizen"]}
        ).json()["access_token"]
        cit_hdr = {"Authorization": f"Bearer {cit_token}"}

        payload = {
            "complaint_text": "Pothole outside Hadgaon bus stop causing accidents.",
            "category_id": "C001",
            "broad_location_taluka": "Hadgaon",
            "confidence": 0.90,
            "confirmed": True,
            "client_request_id": "offline-req-uuid-12345",
        }

        first = client.post("/api/grievances", headers=cit_hdr, json=payload)
        assert first.status_code == 201, first.text
        code = first.json()["grievance"]["grievance_code"]

        # Simulate 2 retries after reconnect with exact same client_request_id
        retry1 = client.post("/api/grievances", headers=cit_hdr, json=payload)
        retry2 = client.post("/api/grievances", headers=cit_hdr, json=payload)
        assert retry1.status_code == 201
        assert retry2.status_code == 201
        assert retry1.json()["grievance"]["grievance_code"] == code
        assert retry2.json()["grievance"]["grievance_code"] == code
        assert retry1.json()["idempotent_replay"] is True
        assert retry2.json()["idempotent_replay"] is True

        with SessionCls() as db:
            total = db.execute(select(func.count()).select_from(Grievance)).scalar_one()
            assert total == 1
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_ext05_saved_draft_and_silent_citizen_never_auto_closed(tmp_path: Path) -> None:
    """Saved drafts resume cleanly; silent citizens receive reminders, urgent flagged, NEVER auto-closed."""
    SessionCls, engine, passwords = _make_seeded_db(tmp_path)

    def override_get_db():
        db = SessionCls()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        cit_token = client.post(
            "/api/auth/login", json={"mobile": "9000000001", "password": passwords["citizen"]}
        ).json()["access_token"]
        adm_token = client.post(
            "/api/auth/login", json={"mobile": "9000000003", "password": passwords["admin"]}
        ).json()["access_token"]
        cit_hdr = {"Authorization": f"Bearer {cit_token}"}
        adm_hdr = {"Authorization": f"Bearer {adm_token}"}

        # 1. Save unfinished draft and resume later
        saved = client.put(
            "/api/drafts/current",
            headers=cit_hdr,
            json={
                "messages": [{"role": "user", "content": "No water in Kinwat market."}],
                "draft": {"category_id": "C004", "broad_location_taluka": "Kinwat", "urgency": "HIGH"},
                "urgency": "HIGH",
            },
        )
        assert saved.status_code == 200
        fetched = client.get("/api/drafts/current", headers=cit_hdr).json()
        assert fetched["draft"] is not None
        assert fetched["draft"]["urgency"] == "HIGH"
        assert fetched["draft"]["draft"]["broad_location_taluka"] == "Kinwat"

        # 2. Submit an urgent routine case that moves to RESOLUTION_SUBMITTED and stays unanswered
        g_resp = client.post(
            "/api/grievances",
            headers=cit_hdr,
            json={
                "complaint_text": "Major pipeline leakage in Nanded main bazaar.",
                "category_id": "C003",
                "broad_location_taluka": "Nanded",
                "urgency": "CRITICAL",
                "affected_population": "LOCALITY",
                "confidence": 0.92,
                "confirmed": True,
            },
        )
        assert g_resp.status_code == 201
        code = g_resp.json()["grievance"]["grievance_code"]

        with SessionCls() as db:
            g_db = db.execute(select(Grievance).where(Grievance.grievance_code == code)).scalar_one()
            g_db.status = "RESOLUTION_SUBMITTED"
            g_db.updated_at = datetime.now(timezone.utc) - timedelta(hours=30)
            db.commit()

        # Non-admin blocked from silence scan
        assert client.post("/api/admin/run-silence-scan", headers=cit_hdr).status_code == 403

        # 3. Admin runs silent-citizen scan -> reminder sent, urgent flagged, NEVER auto-closed!
        scan = client.post("/api/admin/run-silence-scan?silence_hours=24", headers=adm_hdr)
        assert scan.status_code == 200, scan.text
        body = scan.json()
        assert body["reminded_grievance_count"] == 1
        assert code in body["urgent_flagged_codes"]

        detail = client.get(f"/api/grievances/{code}", headers=adm_hdr).json()["grievance"]
        assert detail["status"] != "CLOSED"
        assert detail["status"] != "RESOLVED"
        assert detail["reminder_count"] == 1

        with SessionCls() as db:
            rem_notif = db.execute(
                select(func.count()).select_from(Notification).where(Notification.message.like("%never treated as agreement%"))
            ).scalar_one()
            assert rem_notif >= 1
            esc_count = db.execute(
                select(func.count()).select_from(Escalation).where(Escalation.reason.like("%Silent citizen%"))
            ).scalar_one()
            assert esc_count == 1
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
