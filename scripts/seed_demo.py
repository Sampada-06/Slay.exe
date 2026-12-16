"""Re-runnable demo data seeder for Complain Solver (synthetic scenarios run through the real pipeline)."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import uuid

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.agents.graph import run_grievance_pipeline
from backend.app.core.config import get_settings
from backend.app.core.security import hash_password
from backend.app.db.session import SessionLocal, init_db
from backend.app.models.models import Grievance, User
from backend.app.services.escalation_scheduler import scan_and_escalate_sla_risks
from scripts.import_data import run_import


DEMO_CITIZENS = [
    {"name": "Suresh Jadhav (Synthetic Demo Citizen 2)", "mobile": "9000000011"},
    {"name": "Priya Shinde (Synthetic Demo Citizen 3)", "mobile": "9000000012"},
]


def _ensure_extra_demo_citizens(db: Session, default_password: str) -> list[User]:
    users: list[User] = []
    primary = db.execute(select(User).where(User.mobile == "9000000001")).scalar_one()
    users.append(primary)
    for item in DEMO_CITIZENS:
        u = db.execute(select(User).where(User.mobile == item["mobile"])).scalar_one_or_none()
        if u is None:
            u = User(
                name=item["name"],
                mobile=item["mobile"],
                password_hash=hash_password(default_password),
                role="citizen",
                is_active=True,
            )
            db.add(u)
            db.flush()
        users.append(u)
    db.commit()
    return users


def seed_demo_scenarios(
    db: Session,
    *,
    embedding_model: str | None = None,
    enable_langfuse: bool = False,
) -> dict[str, object]:
    """Run the 3 synthetic hackathon demo scenarios through the real LangGraph pipeline."""
    settings = get_settings()
    emb_model = embedding_model or settings.embedding_model
    cit_pass = settings.seed_citizen_password.strip() or uuid.uuid4().hex[:12]
    citizens = _ensure_extra_demo_citizens(db, cit_pass)

    # Scenario 1: Routine auto-resolved (Marathi pothole in Bhokar -> RESOLUTION_SUBMITTED)
    s1 = Grievance(
        grievance_code=f"GRV-DEMO-S1-{uuid.uuid4().hex[:4].upper()}",
        citizen_id=citizens[0].id,
        complaint_text="[SYNTHETIC DEMO] भोकर तालुक्यातील मुख्य रस्त्यावर मोठे खड्डे पडले आहेत, रोज अपघात होत आहेत.",
        language="mr",
        category_id="C001",
        broad_location_taluka="Bhokar",
        broad_location_locality="Bhokar Town",
        status="SUBMITTED",
        urgency="HIGH",
        sentiment="URGENT",
        ai_summary="Large potholes on main road in Bhokar Town causing daily accidents.",
        confidence=0.92,
    )
    db.add(s1)
    db.commit()
    db.refresh(s1)
    out_s1 = run_grievance_pipeline(
        db,
        s1,
        affected_population="COMMUNITY_WIDE",
        embedding_model=emb_model,
        enable_langfuse=enable_langfuse,
    )

    # Scenario 2: Sensitive / Identity-Hiding (Marathi women safety in Nanded -> HUMAN_REVIEW, never auto-closed)
    s2 = Grievance(
        grievance_code=f"GRV-DEMO-S2-{uuid.uuid4().hex[:4].upper()}",
        citizen_id=citizens[0].id,
        complaint_text="[SYNTHETIC DEMO] नांदेड़ रेल्वे स्टेशन परिसरात महिलांना रोज छेडछाडीचा त्रास होत आहे, कृपया माझी ओळख गुप्त ठेवा.",
        language="mr",
        category_id="C017",
        broad_location_taluka="Nanded",
        broad_location_locality="Station Road",
        status="SUBMITTED",
        urgency="CRITICAL",
        sentiment="DISTRESSED",
        ai_summary="Confidential women safety and harassment concern near Nanded railway station.",
        confidence=0.95,
    )
    db.add(s2)
    db.commit()
    db.refresh(s2)
    out_s2 = run_grievance_pipeline(
        db,
        s2,
        affected_population="LOCALITY",
        embedding_model=emb_model,
        enable_langfuse=enable_langfuse,
    )

    # Scenario 3: Duplicate group (3 reporters in Ardhapur) + synthetic pre-breach SLA escalation
    dup_texts = [
        "[SYNTHETIC DEMO] Major water pipeline burst near Ardhapur Town market flooding the street since morning.",
        "[SYNTHETIC DEMO] Huge drinking water pipe burst near Ardhapur Town market has flooded the road since morning.",
        "[SYNTHETIC DEMO] Water supply pipeline burst near Ardhapur Town market flooding the whole street.",
    ]
    s3_outputs = []
    s3_rows = []
    for idx, txt in enumerate(dup_texts):
        g = Grievance(
            grievance_code=f"GRV-DEMO-S3{idx + 1}-{uuid.uuid4().hex[:4].upper()}",
            citizen_id=citizens[idx % len(citizens)].id,
            complaint_text=txt,
            language="en",
            category_id="C003",
            broad_location_taluka="Ardhapur",
            broad_location_locality="Ardhapur Town",
            status="SUBMITTED",
            urgency="HIGH",
            sentiment="FRUSTRATED",
            ai_summary="Water pipeline burst near Ardhapur Town market causing street flooding.",
            confidence=0.91,
        )
        db.add(g)
        db.commit()
        db.refresh(g)
        out = run_grievance_pipeline(
            db,
            g,
            affected_population="LOCALITY",
            embedding_model=emb_model,
            enable_langfuse=enable_langfuse,
        )
        db.refresh(g)
        s3_rows.append(g)
        s3_outputs.append(out)

    # Synthetic near-deadline case (3h remaining BEFORE deadline passes) -> pre-breach escalation alert
    near_g = Grievance(
        grievance_code=f"GRV-DEMO-SLA-{uuid.uuid4().hex[:4].upper()}",
        citizen_id=citizens[1].id,
        complaint_text="[SYNTHETIC DEMO] Broken footpath near Degloor Town market requiring inspection.",
        language="en",
        category_id="C002",
        broad_location_taluka="Degloor",
        broad_location_locality="Degloor Town",
        status="SUBMITTED",
        urgency="MEDIUM",
        sentiment="CONCERNED",
        ai_summary="Broken footpath near Degloor Town market.",
        confidence=0.65,  # held in ASSIGNED so pre-breach scanner escalates it
    )
    db.add(near_g)
    db.commit()
    db.refresh(near_g)
    run_grievance_pipeline(
        db,
        near_g,
        affected_population="LOCALITY",
        embedding_model=emb_model,
        enable_langfuse=enable_langfuse,
    )
    db.refresh(near_g)
    near_g.sla_deadline = datetime.now(timezone.utc) + timedelta(hours=3)
    db.commit()

    escalated = scan_and_escalate_sla_risks(db, near_deadline_hours=24.0, send_webhook_http=False)

    return {
        "scenario_1_routine": {
            "grievance_code": out_s1["grievance_code"],
            "status": out_s1["status"],
            "policy_decision": out_s1["policy_decision"],
            "cited_precedents": [p["grievance_id"] for p in out_s1.get("cited_precedents", [])],
            "trace_url": out_s1.get("trace_url"),
        },
        "scenario_2_sensitive": {
            "grievance_code": out_s2["grievance_code"],
            "status": out_s2["status"],
            "policy_decision": out_s2["policy_decision"],
            "policy_rule": out_s2["policy_rule"],
            "sensitive": out_s2["sensitive"],
            "trace_url": out_s2.get("trace_url"),
        },
        "scenario_3_duplicates": {
            "grievance_codes": [o["grievance_code"] for o in s3_outputs],
            "incident_code": s3_outputs[-1]["incident_code"],
            "statuses": [r.status for r in s3_rows],
        },
        "scenario_3_pre_breach_escalation": {
            "synthetic_case": near_g.grievance_code,
            "escalated_count": len(escalated),
            "escalated_codes": [e["grievance_code"] for e in escalated],
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed synthetic hackathon demo scenarios on a clean or existing DB.")
    parser.add_argument("--database-url", default=None, help="Optional override DATABASE_URL (e.g. sqlite:///./demo.db)")
    parser.add_argument("--embedding-model", default=None, help="Override EMBEDDING_MODEL")
    parser.add_argument("--langfuse", action="store_true", default=False, help="Also emit live Langfuse traces")
    args = parser.parse_args()

    if args.database_url:
        connect_args = {"check_same_thread": False} if args.database_url.startswith("sqlite") else {}
        eng = create_engine(args.database_url, connect_args=connect_args, future=True)
        init_db(eng)
        Sess = sessionmaker(autocommit=False, autoflush=False, bind=eng, future=True)
        with Sess() as db:
            run_import(db=db)
            summary = seed_demo_scenarios(db, embedding_model=args.embedding_model, enable_langfuse=args.langfuse)
        eng.dispose()
    else:
        init_db()
        with SessionLocal() as db:
            run_import(db=db)
            summary = seed_demo_scenarios(db, embedding_model=args.embedding_model, enable_langfuse=args.langfuse)

    import json

    print("=== DEMO SEED SUMMARY (SYNTHETIC) ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
