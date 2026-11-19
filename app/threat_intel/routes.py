"""Public + admin endpoints for the AVS threat-intel bundle pipeline.

  GET  /api/threat-intel/bundle   — gzip payload + signature headers
                                   (ETag / If-None-Match supported)
  GET  /api/threat-intel/status   — bundle + per-source health
  POST /api/threat-intel/refresh  — rebuild now (X-Admin-Token required)

When the bundle is stale, ``GET /bundle`` still serves the current payload
immediately and kicks a background refresh so the next client gets fresh
data — feed fetches can take tens of seconds and must not block requests.
"""

from __future__ import annotations

import logging
import secrets
import threading

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.database.connection import SessionLocal
from app.database.dependencies import get_db
from app.threat_intel import service

log = logging.getLogger("avs.threat_intel.routes")

router = APIRouter(prefix="/api/threat-intel", tags=["Threat Intel"])


def _kick_background_refresh() -> None:
    """Run a refresh on a daemon thread with its own DB session."""

    def _run() -> None:
        try:
            with SessionLocal() as session:
                service.refresh(session)
        except Exception as exc:  # pragma: no cover - safety net
            log.warning("background threat-intel refresh failed: %s", exc)

    threading.Thread(target=_run, name="threat-intel-refresh", daemon=True).start()


@router.get("/bundle")
def get_bundle(request: Request, db: Session = Depends(get_db)) -> Response:
    """Serve the newest signed bundle (gzip), or 503 if none exists."""
    bundle = service.latest_bundle(db)
    if bundle is None:
        # First boot — try to build in the background, tell the client to
        # retry shortly.
        _kick_background_refresh()
        raise HTTPException(status_code=503, detail="bundle_not_ready")

    etag = f'"v{bundle.version}-{bundle.payload_sha256[:16]}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})

    if service.bundle_is_stale(bundle):
        _kick_background_refresh()

    return Response(
        content=bytes(bundle.payload_gz),
        media_type="application/gzip",
        headers={
            "ETag": etag,
            "X-AVS-Signature": bundle.signature_hex,
            "X-AVS-Bundle-Version": str(bundle.version),
            "Cache-Control": "public, max-age=300",
        },
    )


@router.get("/status")
def get_status(db: Session = Depends(get_db)) -> dict:
    """Bundle and per-source feed health (public, no secrets)."""
    return service.get_status(db)


@router.post("/refresh")
def post_refresh(
    x_admin_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Force a synchronous refresh — for cron jobs and admin use."""
    settings = get_settings()
    token = getattr(settings, "THREAT_INTEL_ADMIN_TOKEN", None)
    if not token:
        raise HTTPException(status_code=503, detail="refresh_endpoint_disabled")
    if not x_admin_token or not secrets.compare_digest(x_admin_token, token):
        raise HTTPException(status_code=401, detail="invalid_admin_token")
    return service.refresh(db, force=True)
