"""Extension 07 tests: Reopening & 3-level escalation ladder with simulated clock (same ID)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import get_db, init_db
from backend.app.main import app
from backend.app.models.models import Escalation, Grievance
from backend.app.services.escalation_scheduler import escalate_one_level
from scripts.import_data import run_import


def _make_seeded_db(tmp_path: Path):
    db_file = tmp_path / "test_ext07.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    init_db(engine)
    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    passwords = {"citizen": "cit-pass", "officer": "off-pass", "admin": "adm-pass"}
    with SessionCls() as db:
        run_import(db=db, seed_passwords=passwords)
    return SessionCls, engine, passwords


def test_ext07_dispute_and_simulated_clock_escalation_ladder(tmp_path: Path) -> None:
    """DEMO CHECK: Dispute reopens & escalates to SUPERVISOR; simulated clock misses escalate to SENIOR_OFFICER -> HUMAN_INTERVENTION under ONE ID."""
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

        # 1. Create grievance at RESOLUTION_SUBMITTED (L0 DUTY_OFFICER)
        orig_created = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        with SessionCls() as db:
            g = Grievance(
                grievance_code="GRV-EXT07-001",
                citizen_id=1,
                complaint_text="Water pipe leak not repaired in Loha market.",
                language="en",
                category_id="C003",
                department_id="D002",
                broad_location_taluka="Loha",
                status="RESOLUTION_SUBMITTED",
                confidence=0.92,
                ai_status="COMPLETED",
                sla_days=3,
                sla_deadline=orig_created + timedelta(days=3),
                created_at=orig_created,
            )
            db.add(g)
            db.commit()

        # 2. Citizen disputes -> REOPENED + escalates ONE level to L1 SUPERVISOR
        disp = client.post(
            "/api/grievances/GRV-EXT07-001/dispute",
            headers=cit_hdr,
            json={"reason": "Leak restarted next morning."},
        )
        assert disp.status_code == 200, disp.text
        g1 = disp.json()["grievance"]
        assert g1["grievance_code"] == "GRV-EXT07-001"
        assert g1["status"] == "REOPENED"
        assert g1["escalation_level"] == 1
        assert g1["current_owner_role"] == "SUPERVISOR"
        assert g1["needs_human_intervention"] is False

        # Trigger deduplication check: same trigger_key cannot escalate twice!
        with SessionCls() as db:
            g_db = db.execute(select(Grievance).where(Grievance.grievance_code == "GRV-EXT07-001")).scalar_one()
            dup_res = escalate_one_level(
                db,
                g_db,
                trigger_key=f"dispute:GRV-EXT07-001:{disp.json()['dispute_id']}",
                reason="Duplicate trigger replay",
            )
            assert dup_res["status"] == "ALREADY_PROCESSED"
            assert g_db.escalation_level == 1

        # 3. Simulated clock misses SUPERVISOR's deadline -> escalates to L2 SENIOR_OFFICER
        sup_dl = datetime.fromisoformat(g1["sla_deadline"].replace("Z", "+00:00"))
        sim_t2 = (sup_dl + timedelta(hours=5)).isoformat()
        scan2 = client.post(
            f"/api/admin/run-sla-scan?simulated_now={sim_t2}",
            headers=adm_hdr,
        )
        assert scan2.status_code == 200, scan2.text
        assert scan2.json()["escalated_count"] == 1
        assert scan2.json()["escalated"][0]["owner_role"] == "SENIOR_OFFICER"

        d2 = client.get("/api/grievances/GRV-EXT07-001", headers=adm_hdr).json()["grievance"]
        assert d2["escalation_level"] == 2
        assert d2["current_owner_role"] == "SENIOR_OFFICER"
        assert d2["needs_human_intervention"] is False
        assert d2["created_at"].startswith("2026-12-01")  # original age preserved!

        # 4. Simulated clock misses SENIOR_OFFICER's deadline -> L3 HUMAN_INTERVENTION flagged
        sr_dl = datetime.fromisoformat(d2["sla_deadline"].replace("Z", "+00:00"))
        sim_t3 = (sr_dl + timedelta(hours=5)).isoformat()
        scan3 = client.post(
            f"/api/admin/run-sla-scan?simulated_now={sim_t3}",
            headers=adm_hdr,
        )
        assert scan3.status_code == 200
        assert scan3.json()["escalated"][0]["owner_role"] == "HUMAN_INTERVENTION"

        d3 = client.get("/api/grievances/GRV-EXT07-001", headers=adm_hdr).json()
        assert d3["grievance"]["escalation_level"] == 3
        assert d3["grievance"]["needs_human_intervention"] is True
        assert len(d3["grievance"]["escalation_deadline_history"]) == 3
        with SessionCls() as db:
            esc_count = db.execute(select(func.count()).select_from(Escalation)).scalar_one()
            assert esc_count == 3
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
