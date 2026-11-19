"""Scam report ingestion + Scam Wave Alerts endpoints.

POST /api/scam-reports  — desktop clients upload queued user reports.
GET  /api/scam-waves    — trending scam hosts/categories (last 72h).

Free tier: unauthenticated but validated + batch-capped. Report bodies
carry only the registrable host — never the full URL.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.dependencies import get_db
from app.models.scam_reports import ScamReport

router = APIRouter(prefix="/api", tags=["scam-reports"])

_MAX_BATCH = 50
_WAVE_WINDOW_HOURS = 72
_WAVE_MIN_REPORTS = 3

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?)+$"
)


class ReportIn(BaseModel):
    host: str = Field(min_length=4, max_length=255)
    verdict: str = Field(pattern=r"^(scam|not_scam)$")
    category: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=500)
    reported_at: datetime


class ReportBatch(BaseModel):
    device_fingerprint: str | None = Field(default=None, max_length=128)
    reports: list[ReportIn] = Field(min_length=1, max_length=_MAX_BATCH)


@router.post("/scam-reports")
def submit_reports(batch: ReportBatch, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    accepted = 0
    for r in batch.reports:
        host = r.host.lower().rstrip(".")
        if not _HOST_RE.match(host):
            continue
        db.add(ScamReport(
            host=host,
            verdict=r.verdict,
            category=(r.category or "").lower() or None,
            note=r.note,
            device_fingerprint=batch.device_fingerprint,
            reported_at=r.reported_at if r.reported_at.tzinfo
            else r.reported_at.replace(tzinfo=timezone.utc),
            received_at=now,
        ))
        accepted += 1
    if accepted == 0:
        raise HTTPException(status_code=422, detail="no valid reports")
    db.commit()
    return {"accepted": accepted}


@router.get("/scam-waves")
def scam_waves(db: Session = Depends(get_db),
               hours: int = _WAVE_WINDOW_HOURS,
               min_reports: int = _WAVE_MIN_REPORTS):
    hours = max(1, min(hours, 24 * 30))
    min_reports = max(1, min(min_reports, 100))
    since = datetime.now(timezone.utc) - timedelta(hours=hours)

    host_rows = db.execute(
        select(ScamReport.host, func.count().label("reports"))
        .where(ScamReport.received_at >= since, ScamReport.verdict == "scam")
        .group_by(ScamReport.host)
        .having(func.count() >= min_reports)
        .order_by(func.count().desc())
        .limit(100)
    ).all()

    cat_rows = db.execute(
        select(ScamReport.category, func.count().label("reports"))
        .where(ScamReport.received_at >= since, ScamReport.verdict == "scam",
               ScamReport.category.isnot(None))
        .group_by(ScamReport.category)
        .having(func.count() >= min_reports)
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
