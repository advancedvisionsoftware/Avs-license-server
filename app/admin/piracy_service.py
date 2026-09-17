"""Anti-piracy detection — flags licenses showing abuse signals.

Computed on demand (no stored state) from the ``devices`` table:

- ``seat_overage``    — active devices exceed the purchased seat count.
- ``device_churn``    — many distinct devices bound over the key's life
                        (activate → deactivate → hand key to someone else).
- ``ip_diversity``    — the key is used from far more networks than seats.
- ``cross_account``   — devices bound to the key belong to a different
                        customer account than the license owner.
- ``rapid_activation``— more activations in 24h than the key has seats.

Each flag carries evidence so an admin can judge before acting — the
detector never auto-revokes.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.customer.device_service import _get_device_limit
from app.models.device import Device
from app.models.entitlement_license import EntitlementLicense, LicenseStatus

#: Churn threshold multiplier — total devices ever bound beyond
#: ``max(seats * CHURN_MULT, seats + CHURN_MIN_EXTRA)`` is suspicious.
CHURN_MULT = 3
CHURN_MIN_EXTRA = 4
#: Distinct IPs beyond ``max(seats * IP_MULT, IP_MIN)`` is suspicious.
IP_MULT = 2
IP_MIN = 4
#: Activations inside this window exceeding seat count is suspicious.
RAPID_WINDOW_HOURS = 24


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dt_timezone.utc)
    return dt.isoformat()


def _flag(code: str, severity: str, detail: str, evidence: dict[str, Any]) -> dict[str, Any]:
    return {"code": code, "severity": severity, "detail": detail, "evidence": evidence}


def analyze_license(license: EntitlementLicense, seat_limit: int) -> list[dict[str, Any]]:
    """Return the list of piracy flags for a single license (may be empty)."""
    devices: list[Device] = list(license.devices or [])
    if not devices:
        return []

    flags: list[dict[str, Any]] = []
    active = [d for d in devices if d.status == "active"]
    now = datetime.now(dt_timezone.utc)

    # ── Seat overage ─────────────────────────────────────────
    if len(active) > seat_limit:
        flags.append(_flag(
            "seat_overage", "critical",
            f"{len(active)} active devices on a {seat_limit}-seat key",
            {"active_devices": len(active), "seat_limit": seat_limit},
        ))

    # ── Device churn ─────────────────────────────────────────
    churn_threshold = max(seat_limit * CHURN_MULT, seat_limit + CHURN_MIN_EXTRA)
    if len(devices) > churn_threshold:
        flags.append(_flag(
            "device_churn", "warning",
            f"{len(devices)} distinct devices bound over time (limit {seat_limit})",
            {
                "total_devices": len(devices),
                "seat_limit": seat_limit,
                "deactivated": len([d for d in devices if d.status != "active"]),
            },
        ))

    # ── IP diversity ─────────────────────────────────────────
    ips = {
        ip
        for d in devices
        for ip in (d.activation_ip, d.last_seen_ip)
        if ip
    }
    ip_threshold = max(seat_limit * IP_MULT, IP_MIN)
    if len(ips) > ip_threshold:
        severity = "critical" if len(ips) > seat_limit * IP_MULT * 2 else "warning"
        flags.append(_flag(
            "ip_diversity", severity,
            f"Key used from {len(ips)} distinct IPs across {len(devices)} devices",
            {"distinct_ips": len(ips), "seat_limit": seat_limit, "ips": sorted(ips)},
        ))

    # ── Cross-account usage ──────────────────────────────────
    foreign = [d for d in devices if d.customer_id and d.customer_id != license.customer_id]
    if foreign:
        flags.append(_flag(
            "cross_account", "critical",
            f"{len(foreign)} device(s) bound to this key belong to other accounts",
            {
                "foreign_devices": len(foreign),
                "foreign_customers": sorted({d.customer_id for d in foreign}),
            },
        ))

    # ── Rapid activation burst ───────────────────────────────
    window_start = now - timedelta(hours=RAPID_WINDOW_HOURS)
    recent = [
        d for d in devices
        if d.activated_at is not None
        and (d.activated_at if d.activated_at.tzinfo else d.activated_at.replace(tzinfo=dt_timezone.utc)) > window_start
    ]
    if len(recent) > seat_limit:
        flags.append(_flag(
            "rapid_activation", "warning",
            f"{len(recent)} activations in {RAPID_WINDOW_HOURS}h on a {seat_limit}-seat key",
            {"recent_activations": len(recent), "window_hours": RAPID_WINDOW_HOURS},
        ))

    return flags


def detect_flags(db: Session) -> dict[str, Any]:
    """Scan all non-revoked licenses and return flagged ones.

    Returns ``{"items": [...], "total": N, "scanned": M}`` where each item
    carries the license identity, owner, seat limit, device stats, and the
    list of flags with evidence.
    """
    licenses = db.execute(
        select(EntitlementLicense)
        .where(EntitlementLicense.status != LicenseStatus.REVOKED.value)
        .options(
            selectinload(EntitlementLicense.devices),
            selectinload(EntitlementLicense.customer),
            selectinload(EntitlementLicense.product),
        )
    ).scalars().all()

    items: list[dict[str, Any]] = []
    for lic in licenses:
        seat_limit = _get_device_limit(db, lic)
        flags = analyze_license(lic, seat_limit)
        if not flags:
            continue
        severity = "critical" if any(f["severity"] == "critical" for f in flags) else "warning"
        devices = list(lic.devices or [])
        customer = lic.customer
        product = lic.product
        items.append({
            "license_id": lic.id,
            "license_key": lic.license_key,
            "status": lic.status,
            "edition": lic.edition,
            "severity": severity,
            "customer_id": lic.customer_id,
            "customer_email": customer.email if customer else None,
            "customer_name": (
                f"{customer.first_name} {customer.last_name}".strip()
                if customer else None
            ),
            "product_code": product.internal_code if product else None,
            "seat_limit": seat_limit,
            "device_count": len(devices),
            "active_devices": len([d for d in devices if d.status == "active"]),
            "devices": [
                {
                    "id": str(d.id),
                    "device_name": d.device_name,
                    "status": d.status,
                    "fingerprint": (d.device_fingerprint or "")[:16],
                    "activation_ip": d.activation_ip,
                    "last_seen_ip": d.last_seen_ip,
                    "activated_at": _iso(d.activated_at),
                    "last_seen": _iso(d.last_seen),
                }
                for d in devices
            ],
            "flags": flags,
            "issued_at": _iso(lic.issued_at),
        })

    # Critical first, then by flag count
    items.sort(key=lambda i: (i["severity"] != "critical", -len(i["flags"])))
    return {"items": items, "total": len(items), "scanned": len(licenses)}
