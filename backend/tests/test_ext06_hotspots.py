"""Extension 06 tests: Recurring hotspots vs single-incident duplicate reports."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import init_db
from backend.app.models.models import Grievance
from backend.app.services.hotspots import analyze_recurring_hotspots
from scripts.import_data import run_import


def test_ext06_separates_single_incident_from_recurring_hotspot(tmp_path: Path) -> None:
    """DEMO CHECK: Multiple reports of 1 leak in 2 days != recurring; separate leaks months apart == recurring hotspot."""
    db_file = tmp_path / "test_ext06.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    init_db(engine)
    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionCls() as db:
        run_import(db=db, seed_passwords={"citizen": "c", "officer": "o", "admin": "a"})

        # Pattern A: 3 reports of ONE leak in Bhokar within 2 days -> SINGLE_INCIDENT_DUPLICATES ONLY
        for idx, day in enumerate([1, 2, 3], start=1):
            db.add(
                Grievance(
                    grievance_code=f"GRV-ONE-00{idx}",
                    complaint_text="Water pipe leaking near Bhokar stand.",
                    language="en",
                    category_id="C003",
                    department_id="D002",
                    broad_location_taluka="Bhokar",
                    broad_location_locality="Bus Stand",
                    status="ASSIGNED",
                    created_at=datetime(2026, 12, day, 10, 0, tzinfo=timezone.utc),
                )
            )

        # Pattern B: Separate leak (Resolved) + later leak + road repair in Loha spaced months apart -> RECURRING_HOTSPOT
        db.add(
            Grievance(
                grievance_code="GRV-REC-001",
                complaint_text="Water leak on Loha market road.",
                language="en",
                category_id="C003",
                department_id="D002",
                broad_location_taluka="Loha",
                broad_location_locality="Market Road",
                status="CLOSED",
                created_at=datetime(2026, 4, 10, 10, 0, tzinfo=timezone.utc),
            )
        )
        db.add(
            Grievance(
                grievance_code="GRV-REC-002",
                complaint_text="Road damaged again on Loha market road.",
                language="en",
                category_id="C001",
                department_id="D001",
                broad_location_taluka="Loha",
                broad_location_locality="Market Road",
                status="ASSIGNED",
                created_at=datetime(2026, 9, 15, 10, 0, tzinfo=timezone.utc),
            )
        )
        db.commit()

        result = analyze_recurring_hotspots(db, include_history_csv=False)
        recurring = result["recurring_hotspots"]
        singles = result["single_incident_clusters"]

        # Only Loha (months apart) is a recurring hotspot
        assert len(recurring) == 1
        hs = recurring[0]
        assert hs["taluka"] == "Loha"
        assert hs["pattern_type"] == "RECURRING_HOTSPOT"
        assert hs["returned_after_prior_repair"] is True
        assert hs["span_days"] > 100
        cited_ids = {c["id"] for c in hs["cited_cases"]}
        assert cited_ids == {"GRV-REC-001", "GRV-REC-002"}
        assert "damaged" in hs["possible_root_cause"].lower()
        assert "estimate" in hs["uncertainty_note"].lower() or "hypothesis" in hs["uncertainty_note"].lower()
        assert "preventive" in hs["recommended_action"].lower()

        # Bhokar (3 reports in 2 days) is ONLY a single-incident cluster, NOT recurring
        assert any(s["taluka"] == "Bhokar" and s["report_count"] == 3 for s in singles)
        assert not any(h["taluka"] == "Bhokar" for h in recurring)
    engine.dispose()
