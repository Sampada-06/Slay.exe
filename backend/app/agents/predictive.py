"""Agent 5: Predictive Intelligence Agent — SLA breach risk & bottleneck insights (estimates only)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.config import PROJECT_ROOT
from backend.app.models.models import Grievance


ESCALATION_RISK_THRESHOLD = 0.70


@dataclass(frozen=True)
class PredictiveResult:
    breach_risk_score: float  # 0.0 - 1.0 (estimate)
    should_escalate: bool
    historical_breach_rate: float
    historical_median_days: float | None
    historical_sample_size: int
    current_dept_open_load: int
    explanation: str


@lru_cache(maxsize=2)
def _load_historical_resolution_stats(csv_path: str) -> dict[str, dict[str, Any]]:
    """Compute historical resolution-time distributions per category_id and department_id."""
    by_cat: dict[str, list[tuple[int, int]]] = {}
    by_dept: dict[str, list[tuple[int, int]]] = {}

    path = Path(csv_path)
    if not path.exists():
        return {"by_cat": {}, "by_dept": {}}

    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            sub_s = (row.get("submission_date") or "").strip()
            res_s = (row.get("resolution_date") or "").strip()
            sla_s = (row.get("sla_days") or "").strip()
            if not sub_s or not res_s or not sla_s:
                continue
            try:
                days = max(0, (date.fromisoformat(res_s) - date.fromisoformat(sub_s)).days)
                sla = int(sla_s)
            except ValueError:
                continue
            cid = (row.get("category_id") or "").strip()
            did = (row.get("department_id") or "").strip()
            if cid:
                by_cat.setdefault(cid, []).append((days, sla))
            if did:
                by_dept.setdefault(did, []).append((days, sla))

    def summarize(items: list[tuple[int, int]]) -> dict[str, Any]:
        days_sorted = sorted(d for d, _ in items)
        n = len(days_sorted)
        breaches = sum(1 for d, s in items if d > s)
        median = float(days_sorted[n // 2]) if n % 2 == 1 else (days_sorted[n // 2 - 1] + days_sorted[n // 2]) / 2.0
        p80 = float(days_sorted[min(n - 1, int(0.8 * n))])
        return {
            "count": n,
            "breach_rate": round(breaches / n, 4),
            "median_days": round(median, 2),
            "p80_days": round(p80, 2),
        }

    return {
        "by_cat": {k: summarize(v) for k, v in by_cat.items()},
        "by_dept": {k: summarize(v) for k, v in by_dept.items()},
    }


def predict_sla_breach_risk(
    db: Session,
    *,
    category_id: str | None,
    department_id: str | None,
    sla_days: int | None,
    history_csv: Path | None = None,
    escalation_threshold: float = ESCALATION_RISK_THRESHOLD,
) -> PredictiveResult:
    """Estimate SLA breach risk from historical resolution distribution + current DB queue load."""
    csv_file = str((history_csv or (PROJECT_ROOT / "data" / "raw" / "mock_grievance_history.csv")).resolve())
    stats = _load_historical_resolution_stats(csv_file)

    hist = stats["by_cat"].get(category_id or "") or stats["by_dept"].get(department_id or "")
    hist_breach_rate = float(hist["breach_rate"]) if hist else 0.35
    hist_median = float(hist["median_days"]) if hist else None
    hist_count = int(hist["count"]) if hist else 0

    open_load = 0
    if department_id:
        open_load = int(
            db.execute(
                select(func.count())
                .select_from(Grievance)
                .where(
                    Grievance.department_id == department_id,
                    Grievance.status.notin_(["RESOLVED", "CLOSED"]),
                )
            ).scalar_one()
        )

    # Queue pressure saturates smoothly toward 1.0 around 20 open tickets
    queue_pressure = min(1.0, open_load / 20.0)
    # Tight SLA factor (1-2 day SLAs carry higher operational breach risk)
    tight_sla_factor = 0.20 if (sla_days is not None and sla_days <= 2) else 0.05

    risk = min(1.0, round(0.60 * hist_breach_rate + 0.30 * queue_pressure + tight_sla_factor, 3))
    should_escalate = risk >= escalation_threshold

    median_str = f"{hist_median:.1f}d" if hist_median is not None else "N/A"
    sla_str = f"{sla_days}d" if sla_days is not None else "N/A"
    explanation = (
        f"Estimated SLA breach risk {risk:.2f} (not a guaranteed prediction): "
        f"historical breach rate {hist_breach_rate:.0%} across {hist_count} past cases "
        f"(median {median_str} vs {sla_str} SLA) + {open_load} currently open case(s) in department queue."
    )
    if should_escalate:
        explanation += " Pre-breach escalation alert raised."

    return PredictiveResult(
        breach_risk_score=risk,
        should_escalate=should_escalate,
        historical_breach_rate=hist_breach_rate,
        historical_median_days=hist_median,
        historical_sample_size=hist_count,
        current_dept_open_load=open_load,
        explanation=explanation,
    )
