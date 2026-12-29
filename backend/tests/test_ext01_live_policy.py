"""Extension 01 tests: Live policy & schema changes (V1 -> V2 -> V3 -> V4, idempotent, zero restarts)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import get_db, init_db
from backend.app.main import app
from backend.app.models.models import Assignment, Grievance, PolicyVersion
from scripts.import_data import run_import


def _make_seeded_db(tmp_path: Path):
    db_file = tmp_path / "test_ext01.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    init_db(engine)
    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    passwords = {"citizen": "cit-pass", "officer": "off-pass", "admin": "adm-pass"}
    with SessionCls() as db:
        run_import(db=db, seed_passwords=passwords)
    return SessionCls, engine, passwords


def test_ext01_live_policy_v2_to_v4_demo_check(tmp_path: Path) -> None:
    """DEMO CHECK: Open Nanded pothole -> apply V2 live -> new dept, 4d SLA from original submission, landmark question, idempotent."""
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
        off_token = client.post(
            "/api/auth/login", json={"mobile": "9000000002", "password": passwords["officer"]}
        ).json()["access_token"]
        adm_token = client.post(
            "/api/auth/login", json={"mobile": "9000000003", "password": passwords["admin"]}
        ).json()["access_token"]
        cit_hdr = {"Authorization": f"Bearer {cit_token}"}
        off_hdr = {"Authorization": f"Bearer {off_token}"}
        adm_hdr = {"Authorization": f"Bearer {adm_token}"}

        # 1. Create open pothole complaint in Nanded under V1 (Public Works D001, 5-day SLA)
        c1 = client.post(
            "/api/grievances",
            headers=cit_hdr,
            json={
                "complaint_text": "Large pothole on main road in Nanded.",
                "category_id": "C001",
                "broad_location_taluka": "Nanded",
                "confidence": 0.90,
                "confirmed": True,
            },
        )
        assert c1.status_code == 201, c1.text
        code1 = c1.json()["grievance"]["grievance_code"]
        assert c1.json()["grievance"]["department_id"] == "D001"
        assert c1.json()["grievance"]["sla_days"] == 5
        assert c1.json()["grievance"]["policy_version"] == "V1"

        # Backdate original submission by 1 day so we prove SLA counts from ORIGINAL created_at!
        orig_created = datetime.now(timezone.utc) - timedelta(days=1)
        with SessionCls() as db:
            g_db = db.execute(select(Grievance).where(Grievance.grievance_code == code1)).scalar_one()
            g_db.created_at = orig_created
            db.commit()

        # 2. Citizen and Officer are blocked (403) from applying live policies
        assert client.post("/api/policies/apply", headers=cit_hdr, json={"preset": "V2"}).status_code == 403
        assert client.post("/api/policies/apply", headers=off_hdr, json={"preset": "V2"}).status_code == 403

        # 3. Admin applies V2 live (no restart!)
        v2 = client.post("/api/policies/apply", headers=adm_hdr, json={"preset": "V2"})
        assert v2.status_code == 200, v2.text
        assert v2.json()["status"] == "APPLIED"
        assert v2.json()["version"] == "V2"
        assert v2.json()["updated_open_cases"] == 1
        assert v2.json()["work_orders_created"] == 1
        assert code1 in v2.json()["affected_grievance_codes"]

        # Verify open case kept SAME code, switched to D021 Road Inspection, 4d SLA from ORIGINAL submission, asks nearest_landmark
        detail = client.get(f"/api/grievances/{code1}", headers=adm_hdr).json()
        g_after = detail["grievance"]
        assert g_after["grievance_code"] == code1
        assert g_after["department_id"] == "D021"
        assert g_after["department_name"] == "Road Inspection Department"
        assert g_after["sla_days"] == 4
        assert g_after["policy_version"] == "V2"
        assert g_after["missing_schema_fields"] == ["nearest_landmark"]
        assert len(g_after["missing_schema_prompts"]) == 1

        new_deadline = datetime.fromisoformat(g_after["sla_deadline"])
        if new_deadline.tzinfo is None:
            new_deadline = new_deadline.replace(tzinfo=timezone.utc)
        expected_deadline = orig_created + timedelta(days=4)
        assert abs((new_deadline - expected_deadline).total_seconds()) < 5

        # 4. Idempotency: applying V2 again creates 0 new work orders!
        v2_again = client.post("/api/policies/apply", headers=adm_hdr, json={"preset": "V2"})
        assert v2_again.status_code == 200
        assert v2_again.json()["status"] == "ALREADY_APPLIED"
        assert v2_again.json()["work_orders_created"] == 0
        with SessionCls() as db:
            assign_count = db.execute(
                select(func.count()).select_from(Assignment).where(Assignment.policy_version_applied == "V2")
            ).scalar_one()
            assert assign_count == 1

        # 5. Citizen answers ONLY the missing detail without starting over
        upd = client.post(
            f"/api/grievances/{code1}/fields",
            headers=cit_hdr,
            json={"fields": {"nearest_landmark": "Near SGGS College Gate"}},
        )
        assert upd.status_code == 200
        assert upd.json()["grievance_code"] == code1
        assert upd.json()["missing_schema_fields"] == []
        assert upd.json()["extra_fields"]["nearest_landmark"] == "Near SGGS College Gate"

        # 6. New complaint immediately follows V2 rules (Road Inspection D021, 4d SLA, nearest_landmark required)
        schema_resp = client.get("/api/policies/schema?category_id=C001&taluka=Nanded")
        assert schema_resp.status_code == 200
        assert schema_resp.json()["active_version"] == "V2"
        assert [f["field_key"] for f in schema_resp.json()["fields"]] == ["nearest_landmark"]

        c2 = client.post(
            "/api/grievances",
            headers=cit_hdr,
            json={
                "complaint_text": "Second pothole near Vazirabad circle in Nanded.",
                "category_id": "C001",
                "broad_location_taluka": "Nanded",
                "confidence": 0.91,
                "confirmed": True,
                "extra_fields": {"nearest_landmark": "Vazirabad Signal"},
            },
        )
        assert c2.status_code == 201
        assert c2.json()["grievance"]["department_id"] == "D021"
        assert c2.json()["grievance"]["sla_days"] == 4
        assert c2.json()["grievance"]["missing_schema_fields"] == []

        # 7. Skipping V3 -> V4 rejected; INVALID update rejected & keeps V2 active!
        skip_v4 = client.post("/api/policies/apply", headers=adm_hdr, json={"preset": "V4"})
        assert skip_v4.status_code == 400
        assert "expected V3" in str(skip_v4.json())

        bad = client.post("/api/policies/apply", headers=adm_hdr, json={"preset": "INVALID"})
        assert bad.status_code == 400
        assert "sla_days" in str(bad.json())
        assert "sensitive" in str(bad.json()).lower()

        vers = client.get("/api/policies/versions", headers=adm_hdr).json()
        assert vers["active_version"] == "V2"
        assert any(v["status"] == "REJECTED" for v in vers["versions"])

        # 8. Applying V3 then V4 in order succeeds
        assert client.post("/api/policies/apply", headers=adm_hdr, json={"preset": "V3"}).status_code == 200
        assert client.post("/api/policies/apply", headers=adm_hdr, json={"preset": "V4"}).status_code == 200
        with SessionCls() as db:
            active_pv = db.execute(select(PolicyVersion).where(PolicyVersion.status == "ACTIVE")).scalar_one()
            assert active_pv.version == "V4"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
