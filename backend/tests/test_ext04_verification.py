"""Tests for Extension 04: Field Photo Verification & Anti-Spoofing."""

from __future__ import annotations

import base64
import io

from PIL import Image, ImageDraw
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import Base
from backend.app.models.models import Grievance
from backend.app.services.field_verification import verify_repair_photos


def _make_png_bytes(kind: str, size: tuple[int, int] = (240, 240)) -> bytes:
    img = Image.new("RGB", size, (120, 120, 120))
    draw = ImageDraw.Draw(img)
    if kind == "before_pothole":
        draw.rectangle([0, 0, size[0], size[1] // 2], fill=(160, 190, 220))
        draw.ellipse([60, 130, 180, 210], fill=(35, 30, 25))
        draw.line([0, 120, size[0], 120], fill=(70, 70, 70), width=6)
    elif kind == "after_repaired":
        draw.rectangle([0, 0, size[0], size[1] // 2], fill=(220, 210, 190))
        draw.rectangle([0, size[1] // 2, size[0], size[1]], fill=(90, 95, 100))
        for x in range(10, size[0], 30):
            draw.rectangle([x, 150, x + 15, 220], fill=(235, 235, 235))
        draw.polygon([(20, 40), (110, 20), (110, 100), (20, 90)], fill=(50, 140, 90))
    elif kind == "flat_blurry":
        img = Image.new("RGB", (64, 64), (128, 128, 128))
    elif kind == "cropped_before":
        base = Image.open(io.BytesIO(_make_png_bytes("before_pothole", (240, 240))))
        w, h = base.size
        img = base.crop((int(w * 0.15), int(h * 0.15), int(w * 0.85), int(h * 0.85))).resize((240, 240))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _add_grievance(db, code: str) -> Grievance:
    g = Grievance(
        grievance_code=code,
        complaint_text="Road pothole repair test",
        language="en",
        status="IN_PROGRESS",
    )
    db.add(g)
    db.commit()
    db.refresh(g)
    return g


def test_plausible_repair_with_matching_gps_and_timestamps(db_session):
    g = _add_grievance(db_session, "GRV-EXT04-001")
    rec = verify_repair_photos(
        db_session,
        g,
        before_bytes=_make_png_bytes("before_pothole"),
        after_bytes=_make_png_bytes("after_repaired"),
        before_gps={"lat": 19.1383, "lon": 77.3210},
        after_gps={"lat": 19.1385, "lon": 77.3211},
        before_taken_at="2026-12-20T10:00:00Z",
        after_taken_at="2026-12-22T14:00:00Z",
        uploaded_by="user:2",
    )
    db_session.commit()
    assert rec.verdict == "PLAUSIBLE_FOR_REVIEW"
    assert rec.needs_human_review is True
    assert len(rec.suspicious_json) == 0
    assert len(rec.uncertain_json) == 0
    assert len(rec.matched_json) >= 3


def test_exact_reused_photo_is_suspicious(db_session):
    g = _add_grievance(db_session, "GRV-EXT04-002")
    same = _make_png_bytes("before_pothole")
    rec = verify_repair_photos(
        db_session,
        g,
        before_bytes=same,
        after_bytes=same,
        before_gps={"lat": 19.1383, "lon": 77.3210},
        after_gps={"lat": 19.1383, "lon": 77.3210},
        before_taken_at="2026-12-20T10:00:00Z",
        after_taken_at="2026-12-21T10:00:00Z",
        uploaded_by="user:2",
    )
    assert rec.verdict == "SUSPICIOUS_HUMAN_REVIEW"
    assert rec.needs_human_review is True
    assert any("Exact reused photo" in s for s in rec.suspicious_json)


def test_cross_case_photo_reuse_detected(db_session):
    g1 = _add_grievance(db_session, "GRV-EXT04-003A")
    g2 = _add_grievance(db_session, "GRV-EXT04-003B")
    after_shared = _make_png_bytes("after_repaired")
    verify_repair_photos(
        db_session,
        g1,
        before_bytes=_make_png_bytes("before_pothole"),
        after_bytes=after_shared,
        before_gps={"lat": 19.1383, "lon": 77.3210},
        after_gps={"lat": 19.1384, "lon": 77.3210},
        before_taken_at="2026-12-20T10:00:00Z",
        after_taken_at="2026-12-21T10:00:00Z",
        uploaded_by="user:2",
    )
    db_session.commit()

    rec2 = verify_repair_photos(
        db_session,
        g2,
        before_bytes=_make_png_bytes("before_pothole"),
        after_bytes=after_shared,
        before_gps={"lat": 19.1383, "lon": 77.3210},
        after_gps={"lat": 19.1384, "lon": 77.3210},
        before_taken_at="2026-12-21T10:00:00Z",
        after_taken_at="2026-12-22T10:00:00Z",
        uploaded_by="user:2",
    )
    assert rec2.verdict == "SUSPICIOUS_HUMAN_REVIEW"
    assert any("Cross-case photo reuse" in s for s in rec2.suspicious_json)


def test_cropped_copy_detected(db_session):
    g = _add_grievance(db_session, "GRV-EXT04-004")
    rec = verify_repair_photos(
        db_session,
        g,
        before_bytes=_make_png_bytes("before_pothole"),
        after_bytes=_make_png_bytes("cropped_before"),
        before_gps={"lat": 19.1383, "lon": 77.3210},
        after_gps={"lat": 19.1383, "lon": 77.3210},
        before_taken_at="2026-12-20T10:00:00Z",
        after_taken_at="2026-12-21T10:00:00Z",
        uploaded_by="user:2",
    )
    assert rec.verdict == "SUSPICIOUS_HUMAN_REVIEW"
    assert any("cropped" in s.lower() or "near-identical" in s.lower() for s in rec.suspicious_json)


def test_gps_mismatch_detected(db_session):
    g = _add_grievance(db_session, "GRV-EXT04-005")
    rec = verify_repair_photos(
        db_session,
        g,
        before_bytes=_make_png_bytes("before_pothole"),
        after_bytes=_make_png_bytes("after_repaired"),
        before_gps={"lat": 19.1383, "lon": 77.3210},
        after_gps={"lat": 19.2000, "lon": 77.4000},
        before_taken_at="2026-12-20T10:00:00Z",
        after_taken_at="2026-12-21T10:00:00Z",
        uploaded_by="user:2",
    )
    assert rec.verdict == "SUSPICIOUS_HUMAN_REVIEW"
    assert any("Location mismatch" in s for s in rec.suspicious_json)


def test_missing_metadata_and_blurry_is_uncertain_not_cheating(db_session):
    g = _add_grievance(db_session, "GRV-EXT04-006")
    rec = verify_repair_photos(
        db_session,
        g,
        before_bytes=_make_png_bytes("before_pothole"),
        after_bytes=_make_png_bytes("flat_blurry"),
        before_gps=None,
        after_gps=None,
        before_taken_at=None,
        after_taken_at=None,
        uploaded_by="user:2",
    )
    assert rec.verdict == "NEEDS_MORE_EVIDENCE"
    assert rec.needs_human_review is True
    assert len(rec.uncertain_json) >= 2
