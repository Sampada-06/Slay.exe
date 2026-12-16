from pathlib import Path
import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.agents.action import InvalidStatusTransitionError, transition_grievance_status
from backend.app.agents.graph import run_grievance_pipeline
from backend.app.agents.intake import run_intake_turn
from backend.app.agents.policy import evaluate_policy
from backend.app.agents.routing import route_grievance
from backend.app.core.config import get_settings
from backend.app.db.session import get_db, init_db
from backend.app.llm.manager import BaseLLMProvider, LLMCallResult, LLMManager
from backend.app.main import app
from backend.app.models.models import AuditLog, Dispute, Grievance, GrievanceCategory, IncidentGrievance, StatusHistory
from backend.app.services.vector_store import EmbeddingModelMismatchError, query_history_collection
from scripts.import_data import run_import


def _make_seeded_db(tmp_path: Path):
    db_file = tmp_path / "test_phase2.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    init_db(engine)
    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    passwords = {"citizen": "cit-pass", "officer": "off-pass", "admin": "adm-pass"}
    with SessionCls() as db:
        run_import(db=db, seed_passwords=passwords)
    return SessionCls, passwords


def test_sensitive_cases_never_auto_close_dedicated(tmp_path: Path) -> None:
    """NON-NEGOTIABLE: Every sensitive/identity-hiding category must NEVER auto-resolve or auto-close."""
    SessionCls, _ = _make_seeded_db(tmp_path)
    with SessionCls() as db:
        sensitive_cats = (
            db.execute(select(GrievanceCategory).where(GrievanceCategory.sensitive.is_(True)))
            .scalars()
            .all()
        )
        assert len(sensitive_cats) == 5

        for idx, cat in enumerate(sensitive_cats, start=1):
            pol = evaluate_policy(db, category_id=cat.category_id, confidence=1.0, urgency="CRITICAL")
            assert pol.decision == "HUMAN_REVIEW"
            assert pol.sensitive is True
            assert pol.auto_resolution_allowed is False
            assert pol.rule_id == "POLICY_SENSITIVE_MANDATORY_HUMAN_REVIEW"

            g = Grievance(
                grievance_code=f"GRV-SENS-{idx}",
                complaint_text=f"Confidential sensitive grievance for {cat.subcategory} in Bhokar.",
                language="en",
                category_id=cat.category_id,
                broad_location_taluka="Bhokar",
                status="SUBMITTED",
                urgency="CRITICAL",
                confidence=0.99,
            )
            db.add(g)
            db.commit()
            db.refresh(g)

            result = run_grievance_pipeline(
                db,
                g,
                embedding_model="sentence-transformers/all-MiniLM-L6-v2",
                dev_english_only=True,
                enable_langfuse=False,
            )
            db.refresh(g)
            assert result["policy_decision"] == "HUMAN_REVIEW"
            assert g.status not in {"RESOLUTION_SUBMITTED", "RESOLVED", "CLOSED"}
            assert g.draft_resolution is None
            assert g.sensitive is True


def test_policy_low_confidence_and_unknown_category(tmp_path: Path) -> None:
    SessionCls, _ = _make_seeded_db(tmp_path)
    with SessionCls() as db:
        low_conf = evaluate_policy(db, category_id="C001", confidence=0.50, broad_location_taluka="Bhokar")
        assert low_conf.decision == "HUMAN_REVIEW"
        assert low_conf.rule_id == "POLICY_LOW_CONFIDENCE"

        unknown = evaluate_policy(db, category_id="C999", confidence=0.99, broad_location_taluka="Bhokar")
        assert unknown.decision == "HUMAN_REVIEW"
        assert unknown.rule_id == "POLICY_UNKNOWN_CATEGORY"

        route = route_grievance(db, category_id="C999", broad_location_taluka="Bhokar")
        assert route.department_id is None
        assert route.needs_human_routing is True


def test_missing_location_policy_and_duplicate_skip(tmp_path: Path) -> None:
    """Regression test for E16-E18: missing taluka -> HUMAN_REVIEW and skip duplicate grouping."""
    SessionCls, _ = _make_seeded_db(tmp_path)
    with SessionCls() as db:
        pol = evaluate_policy(db, category_id="C001", confidence=0.95, broad_location_taluka=None)
        assert pol.decision == "HUMAN_REVIEW"
        assert pol.rule_id == "POLICY_MISSING_LOCATION"

        g1 = Grievance(
            grievance_code="GRV-NOLOC-1",
            complaint_text="Water tank leaking on main road.",
            language="en",
            category_id="C003",
            broad_location_taluka=None,
            status="SUBMITTED",
            confidence=0.92,
        )
        g2 = Grievance(
            grievance_code="GRV-NOLOC-2",
            complaint_text="Water tank leaking on main road.",
            language="en",
            category_id="C003",
            broad_location_taluka=None,
            status="SUBMITTED",
            confidence=0.92,
        )
        db.add_all([g1, g2])
        db.commit()
        db.refresh(g1)
        db.refresh(g2)

        res1 = run_grievance_pipeline(
            db, g1, embedding_model="sentence-transformers/all-MiniLM-L6-v2", dev_english_only=True, enable_langfuse=False
        )
        res2 = run_grievance_pipeline(
            db, g2, embedding_model="sentence-transformers/all-MiniLM-L6-v2", dev_english_only=True, enable_langfuse=False
        )
        assert res1["policy_decision"] == "HUMAN_REVIEW"
        assert res1["policy_rule"] == "POLICY_MISSING_LOCATION"
        assert res2["policy_decision"] == "HUMAN_REVIEW"
        assert res2["incident_code"] is None
        assert "missing" in res2["duplicate_explanation"].lower()


def test_sensitive_ui_review_label_and_honest_draft_text(tmp_path: Path) -> None:
    from backend.app.api.grievances import _serialize_grievance

    SessionCls, _ = _make_seeded_db(tmp_path)
    with SessionCls() as db:
        gs = Grievance(
            grievance_code="GRV-SENS-UI",
            complaint_text="Confidential women safety issue in Nanded.",
            language="en",
            category_id="C017",
            broad_location_taluka="Nanded",
            status="SUBMITTED",
            confidence=0.95,
        )
        gr = Grievance(
            grievance_code="GRV-ROUT-UI",
            complaint_text="Potholes near Bhokar Town bus stand.",
            language="en",
            category_id="C001",
            broad_location_taluka="Bhokar",
            status="SUBMITTED",
            confidence=0.95,
        )
        db.add_all([gs, gr])
        db.commit()
        db.refresh(gs)
        db.refresh(gr)

        run_grievance_pipeline(
            db, gs, embedding_model="sentence-transformers/all-MiniLM-L6-v2", dev_english_only=True, enable_langfuse=False
        )
        run_grievance_pipeline(
            db, gr, embedding_model="sentence-transformers/all-MiniLM-L6-v2", dev_english_only=True, enable_langfuse=False
        )
        db.refresh(gs)
        db.refresh(gr)

        ser_s = _serialize_grievance(gs, db)
        assert ser_s["awaiting_human_review"] is True
        assert "Awaiting human review" in ser_s["review_status_label"]

        ser_r = _serialize_grievance(gr, db)
        assert ser_r["review_status_label"] == "Awaiting citizen confirmation"
        assert "logged and routed" in (ser_r["draft_resolution"] or "").lower()
        assert "inspection is pending" in (ser_r["draft_resolution"] or "").lower()


def test_vector_store_refuses_mismatched_embedding_model() -> None:
    """Decision 1: Refuse to query a ChromaDB collection built with a different embedding model."""
    with pytest.raises(EmbeddingModelMismatchError):
        query_history_collection(
            "pothole on main road",
            top_k=3,
            model_name="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            collection_name="grievance_history_dev_english_only",
        )


def test_duplicate_grouping_preserves_individual_grievance_codes(tmp_path: Path) -> None:
    """Two similar grievances in same taluka/window share a Root Incident ID without deleting/merging."""
    SessionCls, _ = _make_seeded_db(tmp_path)
    with SessionCls() as db:
        g1 = Grievance(
            grievance_code="GRV-DUP-1",
            complaint_text="Huge potholes on the main road near Bhokar bus stand causing daily accidents.",
            language="en",
            category_id="C001",
            broad_location_taluka="Bhokar",
            broad_location_locality="Bhokar Town",
            status="SUBMITTED",
            urgency="HIGH",
            confidence=0.92,
        )
        db.add(g1)
        db.commit()
        db.refresh(g1)

        res1 = run_grievance_pipeline(
            db,
            g1,
            embedding_model="sentence-transformers/all-MiniLM-L6-v2",
            dev_english_only=True,
            enable_langfuse=False,
        )
        assert res1["policy_decision"] == "AUTO_RESOLVE_ELIGIBLE"
        assert res1["status"] == "RESOLUTION_SUBMITTED"  # AI never closes on its own!
        assert res1["incident_code"] is None
        assert len(res1["similar_cases"]) == 5

        g2 = Grievance(
            grievance_code="GRV-DUP-2",
            complaint_text="Deep potholes on main road near Bhokar bus stand are causing accidents every day.",
            language="en",
            category_id="C001",
            broad_location_taluka="Bhokar",
            broad_location_locality="Bhokar Town",
            status="SUBMITTED",
            urgency="HIGH",
            confidence=0.91,
        )
        db.add(g2)
        db.commit()
        db.refresh(g2)

        res2 = run_grievance_pipeline(
            db,
            g2,
            embedding_model="sentence-transformers/all-MiniLM-L6-v2",
            dev_english_only=True,
            enable_langfuse=False,
        )
        db.refresh(g1)
        db.refresh(g2)

        assert res2["incident_code"] is not None
        assert g1.incident_id == g2.incident_id
        # Both grievances keep their own reference numbers and rows!
        assert g1.grievance_code == "GRV-DUP-1"
        assert g2.grievance_code == "GRV-DUP-2"
        links = db.execute(select(IncidentGrievance).where(IncidentGrievance.incident_id == g1.incident_id)).scalars().all()
        assert len(links) == 2

        # Verify mandatory AI_SYSTEM audit log format
        audits = db.execute(select(AuditLog).where(AuditLog.grievance_id == g1.id)).scalars().all()
        assert any(a.actor == "AI_SYSTEM" and a.reasoning and a.timestamp for a in audits)


def test_status_transition_validation_and_confirm_dispute_api(tmp_path: Path, monkeypatch) -> None:
    from backend.app.core.config import get_settings

    monkeypatch.setenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    get_settings.cache_clear()
    SessionCls, passwords = _make_seeded_db(tmp_path)

    def override_get_db():
        db = SessionCls()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)

        # Login citizen, officer & admin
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

        # 1. Submitting without confirmed=True must be rejected (400)
        unconfirmed = client.post(
            "/api/grievances",
            headers=cit_hdr,
            json={
                "complaint_text": "Broken footpath near Nanded station.",
                "category_id": "C002",
                "broad_location_taluka": "Nanded",
                "confidence": 0.9,
                "confirmed": False,
            },
        )
        assert unconfirmed.status_code == 400

        # 2. Confirmed routine grievance -> RESOLUTION_SUBMITTED, then citizen confirms -> CLOSED
        created1 = client.post(
            "/api/grievances",
            headers=cit_hdr,
            json={
                "complaint_text": "Broken footpath near Nanded station.",
                "category_id": "C002",
                "broad_location_taluka": "Nanded",
                "confidence": 0.92,
                "confirmed": True,
            },
        )
        assert created1.status_code == 201, created1.text
        code1 = created1.json()["grievance"]["grievance_code"]
        assert created1.json()["grievance"]["status"] == "RESOLUTION_SUBMITTED"

        confirmed = client.post(f"/api/grievances/{code1}/confirm", headers=cit_hdr)
        assert confirmed.status_code == 200
        assert confirmed.json()["grievance"]["status"] == "CLOSED"

        # 3. Confirmed routine grievance -> RESOLUTION_SUBMITTED, then citizen disputes -> DISPUTED -> auto REOPENED
        created2 = client.post(
            "/api/grievances",
            headers=cit_hdr,
            json={
                "complaint_text": "Streetlight not working near Ardhapur market.",
                "category_id": "C005",
                "broad_location_taluka": "Ardhapur",
                "confidence": 0.90,
                "confirmed": True,
            },
        )
        assert created2.status_code == 201
        code2 = created2.json()["grievance"]["grievance_code"]
        assert created2.json()["grievance"]["status"] == "RESOLUTION_SUBMITTED"

        disputed = client.post(
            f"/api/grievances/{code2}/dispute",
            headers=cit_hdr,
            json={"reason": "The streetlight is still completely off at night."},
        )
        assert disputed.status_code == 200
        assert disputed.json()["grievance"]["status"] == "REOPENED"

        # 4. Admin invalid transition (REOPENED -> CLOSED directly) rejected with 409
        bad_trans = client.patch(
            f"/api/grievances/{code2}/status",
            headers=adm_hdr,
            json={"to_status": "CLOSED", "reason": "Trying invalid direct close"},
        )
        assert bad_trans.status_code == 409

        # 5. Real DB dashboard stats (admin sees all departments; officer sees only their department D001)
        stats = client.get("/api/dashboard/stats", headers=adm_hdr)
        assert stats.status_code == 200
        assert stats.json()["total_grievances"] == 2
        assert stats.json()["by_status"]["CLOSED"] == 1
        assert stats.json()["by_status"]["REOPENED"] == 1
        off_stats = client.get("/api/dashboard/stats", headers=off_hdr)
        assert off_stats.status_code == 200
        assert off_stats.json()["total_grievances"] == 1

        # 6. SSE event stream emits real agent started/finished events
        sse_resp = client.get(f"/api/grievances/{code1}/events")
        assert sse_resp.status_code == 200
        assert "text/event-stream" in sse_resp.headers["content-type"]
        body_text = sse_resp.text
        assert "event: agent_started" in body_text
        assert "event: agent_finished" in body_text
        assert "event: pipeline_finished" in body_text
        assert '"agent": "policy"' in body_text
        assert '"agent": "webhook"' in body_text
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


class CaptureThinkingProvider(BaseLLMProvider):
    provider_name = "gemini"

    def __init__(self, payload: dict) -> None:
        super().__init__(model="gemini-2.5-flash")
        self.payload = payload
        self.seen_thinking_budget = "NOT_SET"

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
        thinking_budget: int | None = None,
    ) -> LLMCallResult:
        self.seen_thinking_budget = thinking_budget
        return LLMCallResult(
            text=json.dumps(self.payload),
            provider="gemini",
            model=self.model,
            prompt_tokens=20,
            completion_tokens=20,
            total_tokens=40,
            latency_ms=50.0,
        )


def test_intake_sets_thinking_budget_zero_and_never_invents_location(tmp_path: Path) -> None:
    SessionCls, _ = _make_seeded_db(tmp_path)
    fake = CaptureThinkingProvider(
        {
            "language": "mr",
            "category_id": "C001",
            "category": "Roads and Infrastructure",
            "subcategory": "Potholes / damaged roads",
            "description": "Large potholes on road",
            "broad_location_taluka": "InventedCityNotInNanded",
            "broad_location_locality": None,
            "urgency": "HIGH",
            "affected_population": "LOCALITY",
            "sentiment": "FRUSTRATED",
            "missing_details": [],
            "confidence": 0.88,
            "ready_for_confirmation": True,
            "reply": "कृपया तुमचा तालुका आणि गावाचे नाव सांगा.",
        }
    )
    mgr = LLMManager(providers=[fake], cache_enabled=False, cache_dir=tmp_path)
    with SessionCls() as db:
        draft, _ = run_intake_turn(
            [{"role": "user", "content": "आमच्या रस्त्यावर खूप खड्डे आहेत"}],
            db,
            llm_manager=mgr,
        )
    assert fake.seen_thinking_budget == 0
    assert draft.broad_location_taluka is None  # Invalid/invented taluka stripped!
    assert draft.ready_for_confirmation is False
    assert any("location" in m.lower() for m in draft.missing_details)


def test_rag_precedents_only_from_resolved_rows() -> None:
    from backend.app.agents.action import select_resolved_precedents
    from backend.app.agents.rag import RAGResult

    rag = RAGResult(
        similar_cases=[
            {"id": "GRV-OPEN", "similarity": 0.95, "metadata": {"status": "In Progress", "resolution_text": ""}},
            {"id": "GRV-SUB", "similarity": 0.91, "metadata": {"status": "Submitted", "resolution_text": "   "}},
            {"id": "GRV-RES1", "similarity": 0.88, "metadata": {"status": "Resolved", "resolution_text": "Fixed road."}},
            {"id": "GRV-CLS2", "similarity": 0.84, "metadata": {"status": "Closed", "resolution_text": "Patched potholes."}},
        ]
    )
    cited = select_resolved_precedents(rag, limit=2)
    assert [c["grievance_id"] for c in cited] == ["GRV-RES1", "GRV-CLS2"]
    assert all(c["resolution_text"].strip() for c in cited)


def test_role_gating_citizen_isolation_and_officer_endpoints(tmp_path: Path) -> None:
    """Item 6: Citizen cannot call officer endpoints or read another citizen's grievance."""
    from backend.app.core.security import hash_password
    from backend.app.models.models import User

    SessionCls, passwords = _make_seeded_db(tmp_path)
    with SessionCls() as db:
        citizen_b = User(
            name="Other Citizen (Demo)",
            mobile="9000000099",
            password_hash=hash_password("citb-pass"),
            role="citizen",
            is_active=True,
        )
        db.add(citizen_b)
        db.commit()

    def override_get_db():
        db = SessionCls()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        tok_a = client.post("/api/auth/login", json={"mobile": "9000000001", "password": passwords["citizen"]}).json()["access_token"]
        tok_b = client.post("/api/auth/login", json={"mobile": "9000000099", "password": "citb-pass"}).json()["access_token"]
        hdr_a = {"Authorization": f"Bearer {tok_a}"}
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        # Citizen A creates a grievance
        created = client.post(
            "/api/grievances",
            headers=hdr_a,
            json={
                "complaint_text": "Pothole on Bhokar road near bus stand.",
                "category_id": "C001",
                "broad_location_taluka": "Bhokar",
                "confidence": 0.9,
                "confirmed": True,
            },
        )
        assert created.status_code == 201
        code_a = created.json()["grievance"]["grievance_code"]

        # Citizen A cannot call officer/admin endpoints
        assert client.get("/api/dashboard/stats", headers=hdr_a).status_code == 403
        assert client.get("/api/incidents", headers=hdr_a).status_code == 403
        assert client.post("/api/admin/run-sla-scan", headers=hdr_a).status_code == 403
        assert (
            client.patch(
                f"/api/grievances/{code_a}/status",
                headers=hdr_a,
                json={"to_status": "IN_PROGRESS", "reason": "Unauthorized citizen try"},
            ).status_code
            == 403
        )

        # Citizen B cannot read, confirm, or dispute Citizen A's grievance
        assert client.get(f"/api/grievances/{code_a}", headers=hdr_b).status_code == 403
        assert client.post(f"/api/grievances/{code_a}/confirm", headers=hdr_b).status_code == 403
        assert (
            client.post(f"/api/grievances/{code_a}/dispute", headers=hdr_b, json={"reason": "Not mine"}).status_code
            == 403
        )
        # Citizen B's list does NOT contain Citizen A's grievance
        list_b = client.get("/api/grievances", headers=hdr_b).json()
        assert all(item["grievance_code"] != code_a for item in list_b)
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


def test_scenario_c_three_reporters_grouped_and_pre_breach_escalation(tmp_path: Path) -> None:
    """Items 3, 4, 9: Three reporters grouped into one incident (distinct IDs) + pre-breach SLA escalation."""
    from datetime import datetime, timedelta, timezone
    from backend.app.models.models import Escalation, Notification
    from backend.app.services.escalation_scheduler import scan_and_escalate_sla_risks

    SessionCls, _ = _make_seeded_db(tmp_path)
    with SessionCls() as db:
        codes = []
        for idx, txt in enumerate(
            [
                "Major water pipeline burst near Ardhapur Town market flooding the street since morning.",
                "Huge drinking water pipe burst near Ardhapur Town market has flooded the road since morning.",
                "Water supply pipeline burst near Ardhapur Town market flooding the whole street.",
            ],
            start=1,
        ):
            g = Grievance(
                grievance_code=f"GRV-SCENC-{idx}",
                complaint_text=txt,
                language="en",
                category_id="C003",
                broad_location_taluka="Ardhapur",
                broad_location_locality="Ardhapur Town",
                status="SUBMITTED",
                urgency="HIGH",
                confidence=0.92,
            )
            db.add(g)
            db.commit()
            db.refresh(g)
            run_grievance_pipeline(
                db,
                g,
                embedding_model="sentence-transformers/all-MiniLM-L6-v2",
                dev_english_only=True,
                enable_langfuse=False,
            )
            db.refresh(g)
            codes.append(g.grievance_code)

        rows = db.execute(select(Grievance).where(Grievance.grievance_code.in_(codes))).scalars().all()
        assert len(rows) == 3
        incident_ids = {r.incident_id for r in rows}
        assert len(incident_ids) == 1 and None not in incident_ids
        assert len({r.grievance_code for r in rows}) == 3  # distinct IDs preserved

        # Simulate one case approaching its SLA deadline (4h left, synthetic) BEFORE deadline passes
        target = rows[0]
        target.sla_deadline = datetime.now(timezone.utc) + timedelta(hours=4)
        db.commit()

        escalated = scan_and_escalate_sla_risks(db, near_deadline_hours=24.0, send_webhook_http=False)
        assert any(e["grievance_code"] == target.grievance_code for e in escalated)
        db.refresh(target)
        assert target.status == "ESCALATED"

        esc_row = db.execute(select(Escalation).where(Escalation.grievance_id == target.id)).scalar_one_or_none()
        assert esc_row is not None and esc_row.escalated_by == "AI_SYSTEM"

        audit_row = (
            db.execute(
                select(AuditLog).where(
                    AuditLog.grievance_id == target.id,
                    AuditLog.action == "pre_breach_sla_escalation",
                )
            )
            .scalars()
            .first()
        )
        assert audit_row is not None and audit_row.actor == "AI_SYSTEM"

        wh_row = (
            db.execute(
                select(Notification).where(
                    Notification.grievance_id == target.id,
                    Notification.channel == "mock_webhook",
                    Notification.message.contains("grievance.pre_breach_escalation"),
                )
            )
            .scalars()
            .first()
        )
        assert wh_row is not None


def test_failure_drills_all_llms_down_and_embedding_failure(tmp_path: Path) -> None:
    """Failure drills (b) and (c): all LLMs down -> PENDING + retry; embedding failure -> HUMAN_REVIEW (not faked)."""
    from backend.app.llm.manager import AuthenticationError

    class AlwaysFailProvider(BaseLLMProvider):
        provider_name = "fake_down"

        def generate(self, messages, *, temperature=0.2, json_mode=False, thinking_budget=None):
            raise AuthenticationError("provider down")

    SessionCls, _ = _make_seeded_db(tmp_path)
    with SessionCls() as db:
        # Drill (b): All LLM providers down -> grievance saved, ai_status=PENDING, retry succeeds
        g_llm = Grievance(
            grievance_code="GRV-DRILL-LLM",
            complaint_text="Deep potholes on Bhokar main road.",
            language="en",
            status="SUBMITTED",
            ai_status="PENDING",
        )
        db.add(g_llm)
        db.commit()
        db.refresh(g_llm)

        down_mgr = LLMManager(providers=[AlwaysFailProvider("m1")], max_retries=0, cache_enabled=False, cache_dir=tmp_path)
        res_down = run_grievance_pipeline(
            db,
            g_llm,
            run_intake_in_pipeline=True,
            llm_manager=down_mgr,
            embedding_model="sentence-transformers/all-MiniLM-L6-v2",
            dev_english_only=True,
            enable_langfuse=False,
        )
        db.refresh(g_llm)
        assert g_llm.ai_status == "PENDING"
        assert g_llm.status == "SUBMITTED"
        assert res_down.get("retryable") is True

        # Retry with a working provider succeeds
        good_provider = CaptureThinkingProvider(
            {
                "language": "en",
                "category_id": "C001",
                "category": "Roads and Infrastructure",
                "subcategory": "Potholes / damaged roads",
                "description": "Deep potholes on Bhokar main road.",
                "broad_location_taluka": "Bhokar",
                "broad_location_locality": "Bhokar Town",
                "urgency": "HIGH",
                "affected_population": "LOCALITY",
                "sentiment": "FRUSTRATED",
                "missing_details": [],
                "confidence": 0.92,
                "ready_for_confirmation": True,
                "reply": "Confirm submission?",
            }
        )
        good_mgr = LLMManager(providers=[good_provider], max_retries=0, cache_enabled=False, cache_dir=tmp_path)
        res_retry = run_grievance_pipeline(
            db,
            g_llm,
            run_intake_in_pipeline=True,
            llm_manager=good_mgr,
            embedding_model="sentence-transformers/all-MiniLM-L6-v2",
            dev_english_only=True,
            enable_langfuse=False,
        )
        db.refresh(g_llm)
        assert g_llm.ai_status == "COMPLETED"
        assert res_retry["status"] == "RESOLUTION_SUBMITTED"

        # Drill (c): Embedding failure -> grievance saved, RAG & Duplicate marked failed (not faked), routed to HUMAN_REVIEW
        g_emb = Grievance(
            grievance_code="GRV-DRILL-EMB",
            complaint_text="Streetlights broken near Ardhapur bus stand.",
            language="en",
            category_id="C009",
            broad_location_taluka="Ardhapur",
            status="SUBMITTED",
            confidence=0.95,
            ai_status="PENDING",
        )
        db.add(g_emb)
        db.commit()
        db.refresh(g_emb)

        res_emb = run_grievance_pipeline(
            db,
            g_emb,
            embedding_model="gemini:nonexistent-broken-model-xyz",
            enable_langfuse=False,
        )
        db.refresh(g_emb)
        assert res_emb["rag_embedding_failed"] is True
        assert res_emb["duplicate_embedding_failed"] is True
        assert res_emb["policy_decision"] == "HUMAN_REVIEW"
        assert res_emb["policy_rule"] == "POLICY_EMBEDDING_FAILED_HUMAN_REVIEW"
        assert g_emb.status not in {"RESOLUTION_SUBMITTED", "RESOLVED", "CLOSED"}


def test_officer_department_isolation_and_admin_only_endpoints(tmp_path: Path) -> None:
    """Backend enforces officer department scoping and blocks officers from admin-only endpoints."""
    SessionLocal, passwords = _make_seeded_db(tmp_path)

    def override_get_db():
        db = SessionLocal()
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
        off_login = client.post(
            "/api/auth/login", json={"mobile": "9000000002", "password": passwords["officer"]}
        ).json()
        adm_token = client.post(
            "/api/auth/login", json={"mobile": "9000000003", "password": passwords["admin"]}
        ).json()["access_token"]

        assert off_login["user"]["department_id"] == "D001"
        assert off_login["user"]["department_name"]

        cit_hdr = {"Authorization": f"Bearer {cit_token}"}
        off_hdr = {"Authorization": f"Bearer {off_login['access_token']}"}
        adm_hdr = {"Authorization": f"Bearer {adm_token}"}

        # Grievance 1 -> C001 (D001 Public Works, officer's department)
        g1 = client.post(
            "/api/grievances",
            headers=cit_hdr,
            json={
                "complaint_text": "Deep pothole near Nanded station road.",
                "category_id": "C001",
                "broad_location_taluka": "Nanded",
                "confidence": 0.91,
                "confirmed": True,
            },
        )
        assert g1.status_code == 201, g1.text
        code_d001 = g1.json()["grievance"]["grievance_code"]
        assert g1.json()["grievance"]["department_id"] == "D001"
        assert g1.json()["grievance"]["department_name"]

        # Grievance 2 -> C005 (D003, another department)
        g2 = client.post(
            "/api/grievances",
            headers=cit_hdr,
            json={
                "complaint_text": "Streetlight not working near Ardhapur market.",
                "category_id": "C005",
                "broad_location_taluka": "Ardhapur",
                "confidence": 0.90,
                "confirmed": True,
            },
        )
        assert g2.status_code == 201, g2.text
        code_d003 = g2.json()["grievance"]["grievance_code"]
        assert g2.json()["grievance"]["department_id"] != "D001"

        # Officer list is strictly limited to D001 even if another department_id is requested
        off_list = client.get("/api/grievances", headers=off_hdr)
        assert off_list.status_code == 200
        assert [row["grievance_code"] for row in off_list.json()] == [code_d001]

        off_list_sneaky = client.get(
            f"/api/grievances?department_id={g2.json()['grievance']['department_id']}",
            headers=off_hdr,
        )
        assert off_list_sneaky.status_code == 200
        assert [row["grievance_code"] for row in off_list_sneaky.json()] == [code_d001]

        # Officer can view D001 detail but gets 403 on another department's grievance
        assert client.get(f"/api/grievances/{code_d001}", headers=off_hdr).status_code == 200
        assert client.get(f"/api/grievances/{code_d003}", headers=off_hdr).status_code == 403
        assert (
            client.patch(
                f"/api/grievances/{code_d003}/status",
                headers=off_hdr,
                json={"to_status": "ESCALATED", "reason": "Cross-dept attempt"},
            ).status_code
            == 403
        )

        # Officer dashboard stats are scoped to D001 and omit admin bottlenecks
        off_stats = client.get("/api/dashboard/stats", headers=off_hdr).json()
        assert off_stats["total_grievances"] == 1
        assert off_stats["department_bottlenecks"] == []

        # Officer is blocked (403) from all admin-only endpoints
        assert client.post("/api/admin/run-sla-scan", headers=off_hdr).status_code == 403
        assert client.get("/api/admin/audit-logs", headers=off_hdr).status_code == 403
        assert client.get("/api/admin/ai-monitoring", headers=off_hdr).status_code == 403

        # Admin sees all departments + admin-only endpoints
        adm_list = client.get("/api/grievances", headers=adm_hdr)
        assert adm_list.status_code == 200
        assert {row["grievance_code"] for row in adm_list.json()} == {code_d001, code_d003}

        adm_stats = client.get("/api/dashboard/stats", headers=adm_hdr).json()
        assert adm_stats["total_grievances"] == 2

        assert client.post("/api/admin/run-sla-scan", headers=adm_hdr).status_code == 200
        audit_resp = client.get("/api/admin/audit-logs", headers=adm_hdr)
        assert audit_resp.status_code == 200
        assert len(audit_resp.json()) >= 2

        mon_resp = client.get("/api/admin/ai-monitoring", headers=adm_hdr)
        assert mon_resp.status_code == 200
        mon = mon_resp.json()
        assert "llm_today" in mon and "fallback_events" in mon and "langfuse_project_url" in mon
    finally:
        app.dependency_overrides.clear()




