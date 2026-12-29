"""Extension 04: Field Photo Verification & Anti-Spoofing Service.

Compares before/after repair images + metadata (hash, perceptual dHash, crop check, blur/clarity,
EXIF/supplied GPS & timestamp) and returns three honest buckets:
- matched
- suspicious
- uncertain (missing timestamp / blurry image = ask for more evidence, NOT proof of cheating)

An AI assessment alone NEVER proves a repair happened — needs_human_review is always True.
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import io
import math
from pathlib import Path
from typing import Any
import uuid

from PIL import Image, ImageStat
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import PROJECT_ROOT
from backend.app.models.models import FieldVerification, Grievance

UPLOADS_DIR = PROJECT_ROOT / "data" / "uploads"


def _decode_image_b64(data_b64: str) -> bytes:
    raw = (data_b64 or "").strip()
    if "," in raw and raw.startswith("data:"):
        raw = raw.split(",", 1)[1]
    return base64.b64decode(raw)


def _compute_dhash(img: Image.Image, hash_size: int = 8) -> str:
    gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(gray.getdata())
    bits = 0
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:0{hash_size * hash_size // 4}x}"


def _hamming_distance(hex_a: str, hex_b: str) -> int:
    return bin(int(hex_a, 16) ^ int(hex_b, 16)).count("1")


def _center_crop(img: Image.Image, ratio: float = 0.7) -> Image.Image:
    w, h = img.size
    cw, ch = max(1, int(w * ratio)), max(1, int(h * ratio))
    left = (w - cw) // 2
    top = (h - ch) // 2
    return img.crop((left, top, left + cw, top + ch))


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def _extract_exif_timestamp(img: Image.Image) -> str | None:
    try:
        exif = img.getexif()
        if not exif:
            return None
        for tag in (36867, 36868, 306):  # DateTimeOriginal, DateTimeDigitized, DateTime
            val = exif.get(tag)
            if val:
                return str(val).strip()
    except Exception:
        return None
    return None


def _parse_ts(val: str | None) -> datetime | None:
    if not val:
        return None
    raw = str(val).strip()
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _mean_brightness_and_variance(img: Image.Image) -> tuple[float, float]:
    stat = ImageStat.Stat(img.convert("L"))
    return float(stat.mean[0]), float(stat.stddev[0])


def verify_repair_photos(
    db: Session,
    grievance: Grievance,
    *,
    before_bytes: bytes,
    after_bytes: bytes,
    before_filename: str = "before.png",
    after_filename: str = "after.png",
    before_gps: dict[str, float] | None = None,
    after_gps: dict[str, float] | None = None,
    before_taken_at: str | None = None,
    after_taken_at: str | None = None,
    uploaded_by: str,
) -> FieldVerification:
    """Analyze before/after photos for reuse, cropping, location/time mismatch & clarity."""
    before_sha = hashlib.sha256(before_bytes).hexdigest()
    after_sha = hashlib.sha256(after_bytes).hexdigest()

    b_img = Image.open(io.BytesIO(before_bytes))
    a_img = Image.open(io.BytesIO(after_bytes))
    b_img.load()
    a_img.load()

    b_dhash = _compute_dhash(b_img)
    a_dhash = _compute_dhash(a_img)
    b_crop_dhash = _compute_dhash(_center_crop(b_img, 0.7))
    a_crop_dhash = _compute_dhash(_center_crop(a_img, 0.7))

    b_ts_str = before_taken_at or _extract_exif_timestamp(b_img)
    a_ts_str = after_taken_at or _extract_exif_timestamp(a_img)
    b_ts = _parse_ts(b_ts_str)
    a_ts = _parse_ts(a_ts_str)

    # Save files safely under data/uploads/<grievance_code>/
    out_dir = UPLOADS_DIR / grievance.grievance_code
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = uuid.uuid4().hex[:8]
    b_ext = Path(before_filename).suffix.lower() if Path(before_filename).suffix else ".png"
    a_ext = Path(after_filename).suffix.lower() if Path(after_filename).suffix else ".png"
    b_path = out_dir / f"before_{tag}{b_ext}"
    a_path = out_dir / f"after_{tag}{a_ext}"
    b_path.write_bytes(before_bytes)
    a_path.write_bytes(after_bytes)

    matched: list[str] = []
    suspicious: list[str] = []
    uncertain: list[str] = []

    # 1. Exact duplicate / reused photo check
    if before_sha == after_sha:
        suspicious.append("Exact reused photo: the 'after' photo has the identical SHA-256 hash as the 'before' photo.")
    else:
        prior_reuse = (
            db.execute(
                select(FieldVerification, Grievance.grievance_code)
                .join(Grievance, FieldVerification.grievance_id == Grievance.id)
                .where(
                    FieldVerification.grievance_id != grievance.id,
                    (FieldVerification.after_sha256 == after_sha) | (FieldVerification.before_sha256 == after_sha),
                )
            )
            .first()
        )
        if prior_reuse is not None:
            _, other_code = prior_reuse
            suspicious.append(
                f"Cross-case photo reuse detected: the 'after' photo matches a photo already submitted on {other_code}."
            )
        else:
            matched.append("Unique image hash: 'after' photo is distinct from 'before' and prior stored cases.")

    # 2. Perceptual hash & cropped copy detection
    full_dist = _hamming_distance(b_dhash, a_dhash)
    crop_dist_1 = _hamming_distance(b_crop_dhash, a_dhash)
    crop_dist_2 = _hamming_distance(b_dhash, a_crop_dhash)
    min_crop_dist = min(crop_dist_1, crop_dist_2)
    b_mean, b_std = _mean_brightness_and_variance(b_img)
    a_mean, a_std = _mean_brightness_and_variance(a_img)

    if before_sha != after_sha:
        if full_dist <= 4:
            suspicious.append(
                f"Near-identical image detected (perceptual hash distance={full_dist}/64) — possible re-upload or minor edit."
            )
        elif min_crop_dist <= 6:
            suspicious.append(
                f"Possible cropped copy detected (center-crop hash distance={min_crop_dist}/64)."
            )
        else:
            matched.append(
                f"Visual structure changed between before and after images (dHash distance={full_dist}/64, brightness {b_mean:.0f}→{a_mean:.0f})."
            )

    # 3. Clarity / resolution uncertainty (NOT proof of cheating!)
    if min(b_img.size) < 100 or min(a_img.size) < 100 or a_std < 3.0 or b_std < 3.0:
        uncertain.append(
            "Low image resolution or very low visual detail/contrast — ask for a clearer photo (this does NOT prove cheating)."
        )

    # 4. Timestamp check
    if b_ts is None or a_ts is None:
        uncertain.append(
            "Missing photo timestamp (EXIF or capture time) — request timestamped evidence; missing metadata does NOT prove cheating."
        )
    elif a_ts < b_ts:
        suspicious.append(
            f"Timestamp mismatch: 'after' photo ({a_ts.strftime('%Y-%m-%d %H:%M')}) is earlier than 'before' ({b_ts.strftime('%Y-%m-%d %H:%M')})."
        )
    else:
        matched.append(
            f"Valid timestamp sequence: 'before' {b_ts.strftime('%Y-%m-%d %H:%M')} → 'after' {a_ts.strftime('%Y-%m-%d %H:%M')}."
        )

    # 5. GPS location check
    if before_gps and after_gps:
        try:
            dist_km = _haversine_km(
                float(before_gps["lat"]),
                float(before_gps["lon"]),
                float(after_gps["lat"]),
                float(after_gps["lon"]),
            )
            if dist_km > 1.0:
                suspicious.append(
                    f"Location mismatch: 'after' photo GPS is {dist_km:.2f} km away from the 'before' photo location."
                )
            else:
                matched.append(
                    f"Location matched: before & after photos are within {dist_km * 1000:.0f} meters."
                )
        except (KeyError, ValueError, TypeError):
            uncertain.append("GPS metadata format incomplete — ask officer to confirm coordinates.")
    else:
        uncertain.append(
            "GPS coordinates not present on both photos — location match cannot be confirmed automatically."
        )

    if suspicious:
        verdict = "SUSPICIOUS_HUMAN_REVIEW"
    elif uncertain:
        verdict = "NEEDS_MORE_EVIDENCE"
    else:
        verdict = "PLAUSIBLE_FOR_REVIEW"

    change_summary = (
        f"Compared before ({b_img.size[0]}×{b_img.size[1]}) vs after ({a_img.size[0]}×{a_img.size[1]}) "
        f"for {grievance.grievance_code}: {len(matched)} matched, {len(suspicious)} suspicious, "
        f"{len(uncertain)} uncertain. Visual difference dHash={full_dist}/64. "
        "Note: AI assessment alone cannot prove a repair occurred — human reviewer approval required."
    )

    rec = FieldVerification(
        grievance_id=grievance.id,
        before_path=str(b_path.relative_to(PROJECT_ROOT)),
        after_path=str(a_path.relative_to(PROJECT_ROOT)),
        before_sha256=before_sha,
        after_sha256=after_sha,
        before_dhash=b_dhash,
        after_dhash=a_dhash,
        before_gps_json=before_gps,
        after_gps_json=after_gps,
        before_taken_at=b_ts_str,
        after_taken_at=a_ts_str,
        verdict=verdict,
        matched_json=matched,
        suspicious_json=suspicious,
        uncertain_json=uncertain,
        change_summary=change_summary,
        needs_human_review=True,
        uploaded_by=uploaded_by,
    )
    db.add(rec)
    db.flush()
    return rec
