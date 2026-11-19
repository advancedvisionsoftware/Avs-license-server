"""Scam report ingestion + Scam Wave Alerts endpoints.

POST /api/scam-reports  — desktop clients upload queued user reports.
GET  /api/scam-waves    — trending scam hosts/categories (last 72h).

Free tier: unauthenticated but validated, batch-capped, per-IP rate
limited, and deduplicated. Report bodies carry only the registrable
host — never the full URL. Promotion into the signed bundle happens in
threat_intel.service.refresh() behind a distinct-device threshold plus
an apex-domain blocklist, so anonymous ingest cannot alone poison the
fleet blocklist.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.dependencies import get_db
from app.models.scam_reports import ScamReport
from app.utils.rate_limit import RateLimiter, client_key

router = APIRouter(prefix="/api", tags=["scam-reports"])

_MAX_BATCH = 50
_WAVE_WINDOW_HOURS = 72
_WAVE_MIN_REPORTS = 3
_WAVE_MIN_DEVICES = 2

# One report per (host, device) inside this window — prevents a single
# client inflating the report count that feeds promotion/waves.
_DEDUP_WINDOW = timedelta(hours=24)

# Client fingerprints may be absent (legacy builds) but when present must
# look like a real machine hash — not "a"/"b"/"c" forged counters.
_FINGERPRINT_RE = re.compile(r"^[A-Za-z0-9_\-]{12,128}$")

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?)+$"
)

# Strip URLs/emails out of free-text notes — the privacy contract is
# host-only and notes can otherwise smuggle full URLs or PII.
_URLISH_RE = re.compile(r"(https?://\S+|www\.\S+|\S+@\S+\.\S+)", re.IGNORECASE)

# 20 batches/hour per IP on ingest; 60 reads/hour on waves.
_report_limit = RateLimiter(max_requests=20, window_seconds=3600)
_waves_limit = RateLimiter(max_requests=60, window_seconds=3600)


class ReportIn(BaseModel):
    host: str = Field(min_length=4, max_length=255)
    verdict: str = Field(pattern=r"^(scam|not_scam)$")
    category: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=500)
    reported_at: datetime


class ReportBatch(BaseModel):
    device_fingerprint: str | None = Field(default=None, max_length=128)
    reports: list[ReportIn] = Field(min_length=1, max_length=_MAX_BATCH)


def _sanitize_note(note: str | None) -> str | None:
    if not note:
        return None
    cleaned = _URLISH_RE.sub("[redacted]", note).strip()
    return cleaned[:500] or None


@router.post("/scam-reports")
def submit_reports(batch: ReportBatch, request: Request, db: Session = Depends(get_db)):
    _report_limit.check(client_key(request))

    if batch.device_fingerprint and not _FINGERPRINT_RE.match(batch.device_fingerprint):
        raise HTTPException(status_code=422, detail="invalid device_fingerprint format")

    now = datetime.now(timezone.utc)
    oldest_ok = now - timedelta(days=30)
    dedup_since = now - _DEDUP_WINDOW

    # Preload recent (host, fingerprint) pairs so one device can't
    # re-report the same host inside the dedup window.
    fp = batch.device_fingerprint
    recent: set[tuple[str, str]] = set()
    if fp:
        rows = db.execute(
            select(ScamReport.host)
            .where(
                ScamReport.device_fingerprint == fp,
                ScamReport.received_at >= dedup_since,
                ScamReport.host.in_([r.host.lower().rstrip(".") for r in batch.reports]),
            )
        ).scalars().all()
        recent = {(h, fp) for h in rows}

    accepted = 0
    for r in batch.reports:
        host = r.host.lower().rstrip(".")
        if not _HOST_RE.match(host):
            continue
        if fp and (host, fp) in recent:
            continue  # duplicate within the dedup window
        # Clamp client-supplied timestamps — far-future/ancient values
        # are dirty data (queries use received_at regardless).
        reported_at = r.reported_at if r.reported_at.tzinfo else r.reported_at.replace(
            tzinfo=timezone.utc)
        reported_at = min(max(reported_at, oldest_ok), now + timedelta(minutes=5))
        db.add(ScamReport(
            host=host,
            verdict=r.verdict,
            category=(r.category or "").lower() or None,
            note=_sanitize_note(r.note),
            device_fingerprint=fp,
            reported_at=reported_at,
            received_at=now,
        ))
        if fp:
            recent.add((host, fp))
        accepted += 1
    if accepted == 0:
        raise HTTPException(status_code=422, detail="no valid reports")
    db.commit()
    return {"accepted": accepted}


@router.get("/scam-waves")
def scam_waves(request: Request, db: Session = Depends(get_db),
               hours: int = _WAVE_WINDOW_HOURS,
               min_reports: int = _WAVE_MIN_REPORTS):
    _waves_limit.check(client_key(request))
    hours = max(1, min(hours, 24 * 30))
    min_reports = max(1, min(min_reports, 100))
    since = datetime.now(timezone.utc) - timedelta(hours=hours)

    # Distinct-device requirement — a single client can't manufacture a
    # "wave" by re-reporting its own observation.
    host_rows = db.execute(
        select(ScamReport.host, func.count().label("reports"))
        .where(ScamReport.received_at >= since, ScamReport.verdict == "scam")
        .group_by(ScamReport.host)
        .having(
            func.count() >= min_reports,
            func.count(func.distinct(ScamReport.device_fingerprint)) >= _WAVE_MIN_DEVICES,
        )
        .order_by(func.count().desc())
        .limit(100)
    ).all()

    cat_rows = db.execute(
        select(ScamReport.category, func.count().label("reports"))
        .where(ScamReport.received_at >= since, ScamReport.verdict == "scam",
               ScamReport.category.isnot(None))
        .group_by(ScamReport.category)
        .having(
            func.count() >= min_reports,
            func.count(func.distinct(ScamReport.device_fingerprint)) >= _WAVE_MIN_DEVICES,
        )
        .order_by(func.count().desc())
        .limit(20)
    ).all()

    return {
        "window_hours": hours,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "waves": (
            [{"type": "host", "value": host, "reports": n} for host, n in host_rows]
            + [{"type": "category", "value": cat, "reports": n} for cat, n in cat_rows]
        ),
    }
