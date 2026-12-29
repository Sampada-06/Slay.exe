"""Extension 03 tests: Linked department tasks, dependency blocking, closure guard & A->B->A hand-off loop detection."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import get_db, init_db
from backend.app.main import app
from backend.app.models.models import Escalation, Grievance
from scripts.import_data import run_import


def _make_seeded_db(tmp_path: Path):
    db_file = tmp_path / "test_ext03.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    init_db(engine)
    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    passwords = {"citizen": "cit-pass", "officer": "off-pass", "admin": "adm-pass"}
    with SessionCls() as db:
        run_import(db=db, seed_passwords=passwords)
    return SessionCls, engine, passwords


def test_ext03_dependencies_closure_guard_and_handoff_loop(tmp_path: Path) -> None:
    """DEMO CHECK: Road repair blocked until pipe fixed; A->B->A unchanged transfer stops & assigns SENIOR_OFFICER."""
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
        adm_token = client.post(
            "/api/auth/login", json={"mobile": "9000000003", "password": passwords["admin"]}
        ).json()["access_token"]
        adm_hdr = {"Authorization": f"Bearer {adm_token}"}

        with SessionCls() as db:
            g = Grievance(
                grievance_code="GRV-EXT03-PIPE",
                citizen_id=1,
                complaint_text="Burst pipe damaged road and streetlight in Nanded.",
                language="en",
                category_id="C003",
                department_id="D002",
                broad_location_taluka="Nanded",
                status="IN_PROGRESS",
                confidence=0.92,
                ai_status="COMPLETED",
            )
            db.add(g)
            db.commit()

        # 1. Spawn burst_pipe preset: Water Supply (READY), Electricity (READY parallel), Road Repair (BLOCKED)
        spawn = client.post(
            "/api/grievances/GRV-EXT03-PIPE/tasks",
            headers=adm_hdr,
            json={"preset": "burst_pipe"},
        )
        assert spawn.status_code == 201, spawn.text
        tasks = spawn.json()["tasks"]
        assert len(tasks) == 3
        t_pipe, t_light, t_road = tasks
        assert t_pipe["can_start_now"] is True and t_pipe["status"] == "READY"
        assert t_light["can_start_now"] is True and t_light["status"] == "READY"
        assert t_road["can_start_now"] is False and t_road["status"] == "BLOCKED"

        # 2. Road repair CANNOT start or complete while pipe task is incomplete (409)
        assert (
            client.patch(
                f"/api/tasks/{t_road['id']}/status", headers=adm_hdr, json={"status": "IN_PROGRESS"}
            ).status_code
            == 409
        )

        # 3. Parent grievance CANNOT be marked RESOLVED while required tasks are incomplete (409)
        close_blocked = client.patch(
            "/api/grievances/GRV-EXT03-PIPE/status",
            headers=adm_hdr,
            json={"to_status": "RESOLVED", "reason": "Premature close attempt"},
        )
        assert close_blocked.status_code == 409
        assert "incomplete" in close_blocked.text.lower()

        # 4. Complete Water Supply pipe task -> Road Repair auto-unblocks to READY!
        done_pipe = client.patch(
            f"/api/tasks/{t_pipe['id']}/status", headers=adm_hdr, json={"status": "COMPLETED"}
        )
        assert done_pipe.status_code == 200
        assert "Road surface repair" in done_pipe.json()["unblocked_tasks"][0]

        # 5. Send unchanged Electricity task A -> B -> A -> LOOP STOPPED, SENIOR_OFFICER takes ownership!
        orig_dept = t_light["department_id"]
        other_dept = "D001" if orig_dept != "D001" else "D003"
        tr1 = client.post(
            f"/api/tasks/{t_light['id']}/transfer",
            headers=adm_hdr,
            json={"to_department_id": other_dept, "reason": "Not our wire", "progress_made": False},
        )
        assert tr1.status_code == 200
        assert tr1.json()["status"] == "TRANSFERRED"

        tr2 = client.post(
            f"/api/tasks/{t_light['id']}/transfer",
            headers=adm_hdr,
            json={"to_department_id": orig_dept, "reason": "Returning unchanged", "progress_made": False},
        )
        assert tr2.status_code == 200
        assert tr2.json()["status"] == "LOOP_DETECTED_STOPPED"
        assert tr2.json()["escalated_owner"] == "SENIOR_OFFICER"
        assert tr2.json()["task"]["loop_stopped"] is True
        assert len(tr2.json()["task"]["transfer_history"]) == 2

        with SessionCls() as db:
            esc_cnt = db.execute(
                select(func.count()).select_from(Escalation).where(Escalation.owner_role == "SENIOR_OFFICER")
            ).scalar_one()
            assert esc_cnt == 1

        # 6. Complete remaining tasks -> parent grievance can now be RESOLVED!
        client.patch(f"/api/tasks/{t_light['id']}/status", headers=adm_hdr, json={"status": "COMPLETED"})
        client.patch(f"/api/tasks/{t_road['id']}/status", headers=adm_hdr, json={"status": "COMPLETED"})
        resolve_ok = client.patch(
            "/api/grievances/GRV-EXT03-PIPE/status",
            headers=adm_hdr,
            json={"to_status": "RESOLVED", "reason": "All 3 linked tasks complete"},
        )
        assert resolve_ok.status_code == 200
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
