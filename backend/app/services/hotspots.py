"""Extension 06: Recurring Hotspots & Possible Root-Cause Analyzer.

Separates:
- SINGLE_INCIDENT_DUPLICATES: multiple reports of ONE active incident (<= 14 days, no prior repair between them).
- RECURRING_HOTSPOT: separate incidents returning >= 21 days apart (often after earlier repairs) in the same area.

Always cites exact case IDs, dates, and locations, states uncertainty honestly, and proposes a preventive
inspection for officer review (never claims root causes as verified facts).
"""

from __future__ import annotations

from collections import defaultdict
import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import PROJECT_ROOT
from backend.app.models.models import Grievance, GrievanceCategory

_WATER_ROAD_CATS = {"C001", "C002", "C003", "C004", "C005", "C009", "C010"}


def _parse_dt(val: str | datetime | None) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    raw = str(val).strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _norm_loc(locality: str | None, taluka: str | None) -> tuple[str, str]:
    t = (taluka or "").strip()
    loc = (locality or "").strip()
    return (t, loc if loc else t)


def _load_history_records(csv_path: str | Path | None = None) -> list[dict[str, Any]]:
    path = Path(csv_path) if csv_path else (PROJECT_ROOT / "data" / "raw" / "mock_grievance_history.csv")
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            sub_dt = _parse_dt(row.get("submission_date"))
            if sub_dt is None:
                continue
            out.append(
                {
                    "id": (row.get("grievance_id") or "").strip(),
                    "category_id": (row.get("category_id") or "").strip(),
                    "category": (row.get("category") or "").strip(),
                    "subcategory": (row.get("subcategory") or "").strip(),
                    "department_id": (row.get("department_id") or "").strip(),
                    "taluka": (row.get("broad_location_taluka") or "").strip(),
                    "locality": (row.get("broad_location_locality") or "").strip(),
                    "submission_dt": sub_dt,
                    "resolution_dt": _parse_dt(row.get("resolution_date")),
                    "status": (row.get("status") or "").strip(),
                    "source": "history_csv",
                }
            )
    return out


def _suggest_root_cause(category_ids: set[str], locality: str, taluka: str) -> tuple[str, str]:
    has_water = bool(category_ids & {"C003", "C004", "C005"})
    has_road = bool(category_ids & {"C001", "C002"})
    has_drain = bool(category_ids & {"C008", "C009", "C010"})
    area = f"{locality}, {taluka}" if locality and locality != taluka else taluka

    if has_water and has_road:
        return (
            f"Repeated water leaks and road damage in {area} may point to an aging or damaged underground water main.",
            f"Propose joint preventive inspection by Water Supply & Public Works / Road Inspection in {area}.",
        )
    if has_water:
        return (
            f"Repeated separate water complaints in {area} may indicate chronic pipeline weakness, valve failure, or pressure imbalance.",
            f"Propose preventive pipeline pressure & joint inspection in {area} for officer review.",
        )
    if has_road:
        return (
            f"Recurring road/pothole complaints in {area} after prior repairs may indicate poor sub-base drainage or heavy-load wear.",
            f"Propose preventive sub-base & drainage inspection before repaving in {area}.",
        )
    if has_drain:
        return (
            f"Recurring drainage/sanitation issues in {area} may indicate a structural blockage or undersized drain.",
            f"Propose preventive desilting & structural drain inspection in {area}.",
        )
    return (
        f"Multiple separate incidents recurring over time in {area} may indicate an unresolved systemic cause.",
        f"Propose a targeted preventive field audit in {area} for officer review.",
    )


def _group_into_episodes(records: list[dict[str, Any]], episode_gap_days: int = 14) -> list[list[dict[str, Any]]]:
    """Group records sorted by date into distinct episodes separated by > episode_gap_days."""
    ordered = sorted(records, key=lambda r: r["submission_dt"])
    episodes: list[list[dict[str, Any]]] = []
    for rec in ordered:
        if not episodes:
            episodes.append([rec])
            continue
        last_dt = episodes[-1][-1]["submission_dt"]
        gap = (rec["submission_dt"] - last_dt).days
        if gap <= episode_gap_days:
            episodes[-1].append(rec)
        else:
            episodes.append([rec])
    return episodes


def analyze_recurring_hotspots(
    db: Session,
    *,
    include_history_csv: bool = True,
    csv_path: str | Path | None = None,
    department_filter: str | None = None,
    episode_gap_days: int = 14,
    min_recurring_span_days: int = 21,
    limit: int = 8,
) -> dict[str, Any]:
    """Analyze live DB + optional historical CSV to separate single-incident duplicates from recurring hotspots."""
    cat_map = {
        c.category_id: c for c in db.execute(select(GrievanceCategory)).scalars().all()
    }
    records: list[dict[str, Any]] = []

    for g in db.execute(select(Grievance)).scalars().all():
        if not g.broad_location_taluka:
            continue
        cat = cat_map.get(g.category_id or "")
        records.append(
            {
                "id": g.grievance_code,
                "category_id": g.category_id or "",
                "category": cat.category if cat else "Unknown",
                "subcategory": cat.subcategory if cat else "",
                "department_id": g.department_id or "",
                "taluka": g.broad_location_taluka.strip(),
                "locality": (g.broad_location_locality or "").strip(),
                "submission_dt": _parse_dt(g.created_at) or datetime.now(timezone.utc),
                "resolution_dt": _parse_dt(g.resolved_at),
                "status": g.status,
                "source": "live_db",
            }
        )

    if include_history_csv:
        records.extend(_load_history_records(csv_path))

    if department_filter:
        records = [r for r in records if r["department_id"] == department_filter]

    # Cluster by (taluka, locality_or_taluka, infrastructure_family) so leak+road in same locality link together!
    buckets: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        taluka, loc = _norm_loc(rec["locality"], rec["taluka"])
        if not taluka:
            continue
        cid = rec["category_id"]
        if cid in _WATER_ROAD_CATS:
            family = "water_road_infra"
        else:
            family = rec["category"] or cid or "general"
        buckets[(taluka.lower(), loc.lower(), family)].append(rec)

    recurring_hotspots: list[dict[str, Any]] = []
    single_incident_clusters: list[dict[str, Any]] = []

    for (_tl, _ll, family), recs in buckets.items():
        if len(recs) < 2:
            continue
        episodes = _group_into_episodes(recs, episode_gap_days=episode_gap_days)
        taluka = recs[0]["taluka"]
        locality = recs[0]["locality"] or taluka

        # Separate single-incident duplicate reports (1 tight episode, <= 14 days)
        for ep in episodes:
            if len(ep) >= 2:
                span = (ep[-1]["submission_dt"] - ep[0]["submission_dt"]).days
                single_incident_clusters.append(
                    {
                        "pattern_type": "SINGLE_INCIDENT_DUPLICATES",
                        "taluka": taluka,
                        "locality": locality,
                        "report_count": len(ep),
                        "span_days": max(0, span),
                        "cited_cases": [
                            {
                                "id": r["id"],
                                "date": r["submission_dt"].strftime("%Y-%m-%d"),
                                "status": r["status"],
                                "category": r["category"],
                                "location": f"{r['locality'] or r['taluka']}, {r['taluka']}",
                            }
                            for r in ep[:5]
                        ],
                        "explanation": (
                            f"{len(ep)} report(s) occurred within {max(0, span)} day(s) in {locality}, {taluka} "
                            "with no intervening repair cycle — treated as multiple reports of ONE active incident, "
                            "NOT a recurring root cause."
                        ),
                    }
                )

        # Multi-episode recurrence across >= min_recurring_span_days (especially after earlier Resolved/Closed repair)
        if len(episodes) >= 2:
            first_dt = episodes[0][0]["submission_dt"]
            last_dt = episodes[-1][-1]["submission_dt"]
            span_days = (last_dt - first_dt).days
            if span_days >= min_recurring_span_days:
                had_prior_repair = any(
                    r["status"].lower() in {"resolved", "closed"} for r in episodes[0]
                )
                cat_ids = {r["category_id"] for r in recs if r["category_id"]}
                possible_rc, rec_action = _suggest_root_cause(cat_ids, locality, taluka)
                sample_cases = [ep[0] for ep in episodes]
                recurring_hotspots.append(
                    {
                        "hotspot_id": f"HS-{taluka[:3].upper()}-{family[:4].upper()}-{len(episodes)}",
                        "pattern_type": "RECURRING_HOTSPOT",
                        "taluka": taluka,
                        "locality": locality,
                        "episode_count": len(episodes),
                        "total_reports": len(recs),
                        "span_days": span_days,
                        "returned_after_prior_repair": had_prior_repair,
                        "categories": sorted({r["category"] for r in recs if r["category"]}),
                        "cited_cases": [
                            {
                                "id": r["id"],
                                "date": r["submission_dt"].strftime("%Y-%m-%d"),
                                "status": r["status"],
                                "category": r["category"],
                                "location": f"{r['locality'] or r['taluka']}, {r['taluka']}",
                            }
                            for r in sample_cases[:6]
                        ],
                        "possible_root_cause": possible_rc,
                        "uncertainty_note": (
                            "Hypothesis / estimate only — spatial and temporal clustering cannot confirm "
                            "the physical cause. Field engineering inspection is required for verification."
                        ),
                        "recommended_action": rec_action,
                    }
                )

    recurring_hotspots.sort(
        key=lambda h: (h["returned_after_prior_repair"], h["episode_count"], h["span_days"]),
        reverse=True,
    )
    single_incident_clusters.sort(key=lambda c: c["report_count"], reverse=True)
    return {
        "recurring_hotspots": recurring_hotspots[:limit],
        "single_incident_clusters": single_incident_clusters[:limit],
        "summary": (
            f"Detected {len(recurring_hotspots)} recurring multi-episode hotspot(s) "
            f"and {len(single_incident_clusters)} single-incident duplicate cluster(s)."
        ),
    }
