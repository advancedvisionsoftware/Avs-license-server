"""Threat-intel service — refresh orchestration, bundle access, status.

Refresh flow (called synchronously by the admin endpoint or on a
background thread when the bundle goes stale):

  1. Fetch every enabled feed; on success replace its stored snapshot,
     on failure keep the last-good snapshot and record the error.
  2. Merge ALL snapshots (including older-but-valid ones) plus manual
     indicators into the indicator set.
  3. If the merged set is empty and a bundle already exists, refuse to
     publish — a total upstream outage must never wipe client data.
  4. Sign with the configured Ed25519 key, bump the version, persist.

The service is deliberately synchronous (SQLAlchemy sync sessions are
used app-wide) and guarded by a process-local lock so concurrent requests
cannot trigger parallel refreshes.
"""

from __future__ import annotations

import gzip
import json
import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.threat_intel import builder, feeds
from app.threat_intel.feeds import FeedError
from app.models.threat_intel import (
    ThreatIntelBundle,
    ThreatIntelIndicator,
    ThreatIntelSnapshot,
)

log = logging.getLogger("avs.threat_intel.service")

_refresh_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _signing_key(settings):
    pem = getattr(settings, "THREAT_INTEL_PRIVATE_KEY", None)
    if not pem:
        return None
    try:
        return builder.load_signing_key(pem)
    except Exception as exc:
        log.error("Invalid THREAT_INTEL_PRIVATE_KEY: %s", exc)
        return None


def latest_bundle(db: Session) -> ThreatIntelBundle | None:
    """Return the newest published bundle, or None."""
    return db.execute(
        select(ThreatIntelBundle).order_by(ThreatIntelBundle.version.desc()).limit(1)
    ).scalar_one_or_none()


def bundle_is_stale(bundle: ThreatIntelBundle | None) -> bool:
    if bundle is None:
        return True
    settings = get_settings()
    interval = getattr(settings, "THREAT_INTEL_REFRESH_SECONDS", 6 * 3600)
    age = (_now() - _aware(bundle.issued_at)).total_seconds()
    return age >= interval


def _aware(dt: datetime) -> datetime:
    """SQLite returns naive datetimes; treat them as UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# High-reputation apex domains that anonymous community reports can NEVER
# promote into the signed blocklist — otherwise a few forged reports
# could fleet-block google.com, banks, or our own API host. Registrable
# domain matching: a host equal to or under a listed apex is excluded.
_PROMOTION_BLOCKLIST = frozenset({
    "avsshield.com",
    "google.com", "googleapis.com", "gstatic.com", "youtube.com", "googlevideo.com",
    "microsoft.com", "windows.com", "windows.net", "live.com", "office.com",
    "office365.com", "outlook.com", "bing.com", "msn.com", "xbox.com", "azure.com",
    "apple.com", "icloud.com", "apple-dns.net",
    "amazon.com", "amazonaws.com", "aws.amazon.com", "cloudfront.net",
    "facebook.com", "fb.com", "fbcdn.net", "instagram.com", "whatsapp.com",
    "messenger.com", "meta.com",
    "paypal.com", "stripe.com", "visa.com", "mastercard.com", "americanexpress.com",
    "chase.com", "bankofamerica.com", "wellsfargo.com", "citibank.com", "hsbc.com",
    "capitalone.com", "usbank.com", "barclays.com", "navyfederal.org",
    "irs.gov", "gov.uk", "usa.gov", "ssa.gov", "medicare.gov", "fedex.com",
    "ups.com", "usps.com", "dhl.com",
    "github.com", "githubusercontent.com", "gitlab.com", "bitbucket.org",
    "cloudflare.com", "cloudflare-dns.com",
    "twitter.com", "x.com", "linkedin.com", "reddit.com", "tiktok.com",
    "netflix.com", "spotify.com", "ebay.com", "walmart.com", "target.com",
    "adobe.com", "dropbox.com", "zoom.us", "slack.com", "telegram.org",
    "wikipedia.org", "yahoo.com", "aol.com", "protonmail.com", "proton.me",
    "duckduckgo.com", "mozilla.org", "firefox.com", "opera.com", "brave.com",
    "ntfy.sh", "discord.com", "discordapp.com",
})


def _promotable(host: str) -> bool:
    """False for high-reputation apexes community reports may not block."""
    h = host.lower().rstrip(".")
    if h in _PROMOTION_BLOCKLIST:
        return False
    return not any(h.endswith("." + apex) for apex in _PROMOTION_BLOCKLIST)


def refresh(db: Session, *, force: bool = False) -> dict:
    """Fetch feeds, rebuild and publish a new signed bundle.

    Returns a status dict describing what happened. Never raises for
    upstream feed failures — per-source errors are recorded instead.
    """
    settings = get_settings()
    if not getattr(settings, "THREAT_INTEL_ENABLED", True):
        return {"ok": False, "reason": "disabled"}

    key = _signing_key(settings)
    if key is None:
        return {"ok": False, "reason": "signing_key_not_configured"}

    if not _refresh_lock.acquire(blocking=False):
        return {"ok": False, "reason": "refresh_in_progress"}

    try:
        current = latest_bundle(db)
        if current is not None and not force and not bundle_is_stale(current):
            return {
                "ok": True,
                "reason": "fresh",
                "version": current.version,
            }

        # ── 1. Fetch feeds; keep last-good snapshots on failure ──
        results: dict[str, dict] = {}
        for feed in feeds.default_feeds(settings):
            try:
                result = feed.fetch()
            except FeedError as exc:
                log.warning("feed %s failed: %s", feed.name, exc)
                snap = db.execute(
                    select(ThreatIntelSnapshot).where(
                        ThreatIntelSnapshot.source == feed.name
                    )
                ).scalar_one_or_none()
                if snap is not None:
                    snap.last_attempt_at = _now()
                    snap.last_error = str(exc)[:2000]
                results[feed.name] = {"ok": False, "error": str(exc)[:500]}
                continue

            payload = gzip.compress(
                json.dumps({"urls": result.urls, "hosts": result.hosts}).encode("utf-8"),
                compresslevel=6,
            )
            snap = db.execute(
                select(ThreatIntelSnapshot).where(
                    ThreatIntelSnapshot.source == result.source
                )
            ).scalar_one_or_none()
            if snap is None:
                snap = ThreatIntelSnapshot(
                    source=result.source,
                    fetched_at=_now(),
                    url_count=len(result.urls),
                    host_count=len(result.hosts),
                    payload_gz=payload,
                    last_attempt_at=_now(),
                    last_error=None,
                )
                db.add(snap)
            else:
                snap.fetched_at = _now()
                snap.url_count = len(result.urls)
                snap.host_count = len(result.hosts)
                snap.payload_gz = payload
                snap.last_attempt_at = _now()
                snap.last_error = None
            results[result.source] = {
                "ok": True,
                "urls": len(result.urls),
                "hosts": len(result.hosts),
            }
        db.flush()

        # ── 2. Merge all stored snapshots + manual indicators ──
        snapshots: list[tuple[str, datetime, list[str], list[str]]] = []
        for snap in db.execute(select(ThreatIntelSnapshot)).scalars():
            try:
                data = json.loads(gzip.decompress(snap.payload_gz).decode("utf-8"))
            except Exception as exc:
                log.warning("corrupt snapshot for %s: %s", snap.source, exc)
                continue
            snapshots.append(
                (snap.source, _aware(snap.fetched_at), data.get("urls", []), data.get("hosts", []))
            )

        indicators = [
            (row.kind, row.value)
            for row in db.execute(
                select(ThreatIntelIndicator).where(ThreatIntelIndicator.enabled.is_(True))
            ).scalars()
        ]

        # Community scam reports: hosts flagged as scams by >=3 distinct
        # devices (>=5 reports) in the last 30 days become host indicators —
        # one user's "report scam" protects every AVS user.
        # High-reputation apexes are excluded (_PROMOTION_BLOCKLIST) so
        # forged reports can't fleet-block google.com or our own API.
        try:
            from app.models.scam_reports import ScamReport
            comm_since = _now() - timedelta(days=30)
            # Savepoint: a failure inside must not poison the outer
            # transaction on PostgreSQL (any error aborts the whole tx).
            with db.begin_nested():
                comm_rows = db.execute(
                    select(ScamReport.host)
                    .where(
                        ScamReport.received_at >= comm_since,
                        ScamReport.verdict == "scam",
                    )
                    .group_by(ScamReport.host)
                    .having(
                        func.count() >= 5,
                        func.count(func.distinct(ScamReport.device_fingerprint)) >= 3,
                    )
                    .order_by(func.count().desc())
                    .limit(10_000)
                ).scalars().all()
                promoted = [h for h in comm_rows if _promotable(h)]
                skipped = len(comm_rows) - len(promoted)
                for host in promoted:
                    indicators.append(("host", host))
                # Retention: keep the table bounded — reports older than
                # 90 days no longer feed waves or promotion.
                db.execute(
                    delete(ScamReport).where(
                        ScamReport.received_at < _now() - timedelta(days=90))
                )
            if promoted:
                log.info(
                    "community reports contributed %d host indicators (%d blocked by allowlist)",
                    len(promoted), skipped,
                )
        except Exception as exc:
            # scam_reports table may not exist yet pre-migration-0039 —
            # community merge is best-effort, never blocks the bundle.
            log.warning("community report merge skipped: %s", exc)

        total = sum(len(u) + len(h) for _, _, u, h in snapshots) + len(indicators)
        if total == 0 and current is not None:
            db.rollback()
            return {
                "ok": False,
                "reason": "refusing_empty_bundle",
                "version": current.version,
                "feeds": results,
            }

        # ── 3. Merge; skip publishing when the indicator set is
        #        unchanged (keeps the ETag stable so clients get 304s) ──
        url_digests, host_digests, sources = builder.collect_digests(
            snapshots, indicators
        )
        digest_hash = builder.indicator_sha256(url_digests, host_digests)
        if current is not None and current.source_stats:
            try:
                prev_hash = json.loads(current.source_stats).get("indicator_sha256")
            except json.JSONDecodeError:
                prev_hash = None
            if prev_hash == digest_hash:
                db.commit()  # persist updated snapshot rows
                return {
                    "ok": True,
                    "reason": "unchanged",
                    "version": current.version,
                    "feeds": results,
                }

        # ── 4. Build, sign, persist ──
        version = (current.version if current else 0) + 1
        bundle, _canonical, gz, sig_hex = builder.build_bundle(
            version=version,
            url_digests=url_digests,
            host_digests=host_digests,
            sources=sources,
            private_key=key,
        )

        row = ThreatIntelBundle(
            version=version,
            issued_at=_now(),
            expires_at=_now() + builder.BUNDLE_TTL,
            payload_gz=gz,
            payload_sha256=builder.bundle_sha256(gz),
            signature_hex=sig_hex,
            url_count=bundle["url_count"],
            host_count=bundle["host_count"],
            source_stats=json.dumps({
                "feeds": results,
                "indicator_sha256": digest_hash,
            }),
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            # Another instance published the same version concurrently.
            db.rollback()
            current = latest_bundle(db)
            return {
                "ok": True,
                "reason": "concurrent_publish",
                "version": current.version if current else None,
            }

        # Retain only the newest 5 bundles to bound table growth.
        old_ids = db.execute(
            select(ThreatIntelBundle.id)
            .order_by(ThreatIntelBundle.version.desc())
            .offset(5)
        ).scalars().all()
        if old_ids:
            for bid in old_ids:
                obj = db.get(ThreatIntelBundle, bid)
                if obj is not None:
                    db.delete(obj)
            db.commit()

        log.info(
            "threat-intel bundle v%d published (%d urls, %d hosts)",
            version, row.url_count, row.host_count,
        )
        return {
            "ok": True,
            "reason": "published",
            "version": version,
            "url_count": row.url_count,
            "host_count": row.host_count,
            "feeds": results,
        }
    finally:
        _refresh_lock.release()


def get_status(db: Session) -> dict:
    """Public status for monitoring and client health checks."""
    settings = get_settings()
    bundle = latest_bundle(db)
    snaps = db.execute(select(ThreatIntelSnapshot)).scalars().all()
    indicator_count = db.execute(
        select(func.count()).select_from(ThreatIntelIndicator)
        .where(ThreatIntelIndicator.enabled.is_(True))
    ).scalar() or 0

    sources = [
        {
            "source": s.source,
            "fetched_at": _aware(s.fetched_at).isoformat(),
            "url_count": s.url_count,
            "host_count": s.host_count,
            "last_error": s.last_error,
        }
        for s in snaps
    ]

    return {
        "enabled": getattr(settings, "THREAT_INTEL_ENABLED", True),
        "signing_configured": _signing_key(settings) is not None,
        "refresh_interval_seconds": getattr(
            settings, "THREAT_INTEL_REFRESH_SECONDS", 6 * 3600
        ),
        "latest_version": bundle.version if bundle else None,
        "issued_at": _aware(bundle.issued_at).isoformat() if bundle else None,
        "expires_at": _aware(bundle.expires_at).isoformat() if bundle else None,
        "url_count": bundle.url_count if bundle else 0,
        "host_count": bundle.host_count if bundle else 0,
        "indicator_count": indicator_count,
        "sources": sources,
        "stale": bundle_is_stale(bundle),
    }
