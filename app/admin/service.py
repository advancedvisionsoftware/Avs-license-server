"""Admin service layer — business logic for the Admin Portal.

Production architecture: only CustomerAccount, CustomerSubscription, EntitlementLicense,
Device, Product, ProductRelease, ProductDownload, Setting, AuditLog, CustomerNote.
No legacy User/License/LicensePlan/Activation/Release models.
"""

from __future__ import annotations

import csv
import io
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func as sa_func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config.settings import get_settings
from app.models.audit_log import AuditLog
from app.models.customer_account import CustomerAccount
from app.models.customer_entitlement import CustomerEntitlement
from app.models.customer_note import CustomerNote
from app.models.customer_subscription import CustomerSubscription, SubscriptionStatus, SubscriptionPlan
from app.models.device import Device
from app.models.device_tombstone import DeviceTombstone
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product, ProductDownload
from app.models.setting import Setting

from app.customer.email_service import send_refund

GRACE_PERIOD_DAYS = 7


# ── Helpers ─────────────────────────────────────────────────


def _ensure_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_device_display(
    device_name: str | None,
    windows_version: str | None,
    app_version: str | None,
    customer_name: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Extract a short display name and missing OS/app metadata from UA strings.

    The desktop app sends a full user-agent as `device_name` and often does
    not populate `windows_version` or `app_version`. This helper parses the
    UA so the admin panel can show concise, useful rows.
    """
    name = device_name or ""
    if not name:
        return customer_name or device_name, windows_version, app_version

    # Only parse if it looks like a user-agent string
    if "Mozilla/" in name and "Windows NT" in name:
        nt_match = re.search(r"Windows NT (\d+\.\d+)", name)
        if nt_match:
            nt = nt_match.group(1)
            win_map = {
                "5.1": "Windows XP",
                "5.2": "Windows XP",
                "6.0": "Windows Vista",
                "6.1": "Windows 7",
                "6.2": "Windows 8",
                "6.3": "Windows 8.1",
                "10.0": "Windows 10/11",
            }
            win = win_map.get(nt, f"Windows NT {nt}")
            if "Win64" in name or "x64" in name:
                win += " (64-bit)"
            elif "Win32" in name or "x86" in name:
                win += " (32-bit)"
            windows_version = windows_version or win

        app_match = re.search(r"@avs/pc-optimizer/([\d.]+)", name)
        if app_match:
            app_version = app_version or app_match.group(1)

        display = windows_version or "Windows PC"
        return display, windows_version, app_version

    # If the app only sent a generic platform token, derive a friendly OS name
    # and fall back to the customer name as the display name.
    platform = name.strip().lower()
    platform_windows = {
        "win32": "Windows (32-bit)",
        "win64": "Windows (64-bit)",
        "windows": "Windows",
    }
    if platform in platform_windows:
        windows_version = windows_version or platform_windows[platform]
        return customer_name, windows_version, app_version
    if platform in ("macintel", "macppc", "mac68k", "macintosh"):
        windows_version = windows_version or "macOS"
        return customer_name, windows_version, app_version
    if platform == "linux" or platform.startswith("linux"):
        windows_version = windows_version or "Linux"
        return customer_name, windows_version, app_version
    if platform in ("x11", "iphone", "ipad", "android"):
        windows_version = windows_version or name.strip()
        return customer_name, windows_version, app_version

    return device_name, windows_version, app_version


def _get_plan_distribution(session: Session) -> list[dict[str, Any]]:
    """Return subscription distribution for dashboard pie chart."""
    free_count = session.execute(
        select(sa_func.count()).select_from(CustomerSubscription)
        .where(CustomerSubscription.plan == SubscriptionPlan.FREE.value, CustomerSubscription.status == SubscriptionStatus.ACTIVE.value)
    ).scalar_one()
    pro_count = session.execute(
        select(sa_func.count()).select_from(CustomerSubscription)
        .where(CustomerSubscription.plan == SubscriptionPlan.PROFESSIONAL.value, CustomerSubscription.status == SubscriptionStatus.ACTIVE.value)
    ).scalar_one()
    return [
        {"label": "FREE", "count": free_count},
        {"label": "PROFESSIONAL", "count": pro_count},
    ]


def _create_admin_audit_log(
    session: Session,
    *,
    action: str,
    description: str = "",
    entity_type: str | None = None,
    entity_id: str | None = None,
    license_: EntitlementLicense | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    log = AuditLog(
        action=action,
        description=description,
        entity_type=entity_type,
        entity_id=entity_id,
        performed_by="admin",
        license_id=license_.id if license_ else None,
        metadata_=metadata,
    )
    session.add(log)


def _parse_version_tuple(version: str) -> tuple[int, ...]:
    parts = []
    for part in version.split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return tuple(parts)


# ── Dashboard ───────────────────────────────────────────────


def get_dashboard_stats(session: Session) -> dict[str, Any]:
    total_customers = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
    ).scalar_one()
    active_customers = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
        .where(CustomerAccount.account_status == "ACTIVE")
    ).scalar_one()
    total_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
    ).scalar_one()
    active_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.status == LicenseStatus.ACTIVE.value)
    ).scalar_one()
    total_devices = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status == "active")
    ).scalar_one()
    free_subs = session.execute(
        select(sa_func.count()).select_from(CustomerSubscription)
        .where(CustomerSubscription.plan == SubscriptionPlan.FREE.value, CustomerSubscription.status == SubscriptionStatus.ACTIVE.value)
    ).scalar_one()
    pro_subs = session.execute(
        select(sa_func.count()).select_from(CustomerSubscription)
        .where(CustomerSubscription.plan == SubscriptionPlan.PROFESSIONAL.value, CustomerSubscription.status == SubscriptionStatus.ACTIVE.value)
    ).scalar_one()
    return {
        "total_customers": total_customers,
        "active_customers": active_customers,
        "total_licenses": total_licenses,
        "active_licenses": active_licenses,
        "total_devices": total_devices,
        "free_subscriptions": free_subs,
        "professional_subscriptions": pro_subs,
    }


# ── Executive Dashboard ─────────────────────────────────────


def _parse_date_range(date_from: str | None, date_to: str | None) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    if date_from:
        dt_from = datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc)
    else:
        dt_from = now - timedelta(days=30)
    if date_to:
        dt_to = datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc)
    else:
        dt_to = now
    return dt_from, dt_to


def get_executive_summary(session: Session) -> dict[str, Any]:
    total_customers = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
    ).scalar_one()
    active_customers = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
        .where(CustomerAccount.account_status == "ACTIVE")
    ).scalar_one()
    total_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
    ).scalar_one()
    active_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.status == LicenseStatus.ACTIVE.value)
    ).scalar_one()
    free_subs = session.execute(
        select(sa_func.count()).select_from(CustomerSubscription)
        .where(CustomerSubscription.plan == SubscriptionPlan.FREE.value, CustomerSubscription.status == SubscriptionStatus.ACTIVE.value)
    ).scalar_one()
    pro_subs = session.execute(
        select(sa_func.count()).select_from(CustomerSubscription)
        .where(CustomerSubscription.plan == SubscriptionPlan.PROFESSIONAL.value, CustomerSubscription.status == SubscriptionStatus.ACTIVE.value)
    ).scalar_one()
    expired_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.status == LicenseStatus.EXPIRED.value)
    ).scalar_one()
    revoked_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.status == LicenseStatus.REVOKED.value)
    ).scalar_one()
    total_devices = session.execute(
        select(sa_func.count()).select_from(Device)
    ).scalar_one()
    return {
        "total_customers": total_customers,
        "active_customers": active_customers,
        "total_licenses": total_licenses,
        "active_licenses": active_licenses,
        "expired_licenses": expired_licenses,
        "suspended_licenses": revoked_licenses,
        "free_subscriptions": free_subs,
        "professional_subscriptions": pro_subs,
        "total_devices": total_devices,
    }


def get_activity_feed(session: Session, date_from: datetime, date_to: datetime) -> dict[str, Any]:
    def _count_action(action: str) -> int:
        return session.execute(
            select(sa_func.count()).select_from(AuditLog)
            .where(AuditLog.action == action, AuditLog.timestamp >= date_from, AuditLog.timestamp <= date_to)
        ).scalar_one()

    def _count_action_with_meta_failure(action: str) -> int:
        """Count audit log entries where metadata indicates a failure."""
        all_logs = session.execute(
            select(AuditLog).where(
                AuditLog.action == action,
                AuditLog.timestamp >= date_from,
                AuditLog.timestamp <= date_to,
            )
        ).scalars().all()
        return sum(
            1 for log in all_logs
            if log.metadata_ and isinstance(log.metadata_, dict)
            and (log.metadata_.get("error") or log.metadata_.get("failed"))
        )

    activations = _count_action("license.activate") + _count_action("license.issued")
    validations = _count_action("license.validate")
    refresh_requests = _count_action("license.refresh")
    registrations = _count_action("customer.register")
    logins = _count_action("customer.login")
    upgrades = _count_action("admin.customer.upgrade")

    failed_activations = _count_action_with_meta_failure("license.activate") + _count_action_with_meta_failure("license.issued")
    failed_validations = _count_action_with_meta_failure("license.validate")
    failed_refresh_requests = _count_action_with_meta_failure("license.refresh")

    return {
        "registrations": registrations,
        "logins": logins,
        "license_issued": _count_action("license.issued"),
        "upgrades": upgrades,
        "activations_today": activations,
        "validations_today": validations,
        "refresh_requests_today": refresh_requests,
        "failed_activations": failed_activations,
        "failed_validations": failed_validations,
        "failed_refresh_requests": failed_refresh_requests,
    }


def _get_device_distribution(session: Session) -> list[dict[str, Any]]:
    """Return device status distribution for dashboard pie chart."""
    active = session.execute(
        select(sa_func.count()).select_from(Device).where(Device.status == "active")
    ).scalar_one()
    inactive = session.execute(
        select(sa_func.count()).select_from(Device).where(Device.status != "active")
    ).scalar_one()
    return [
        {"label": "Active", "count": active},
        {"label": "Inactive", "count": inactive},
    ]


def get_chart_data(session: Session, period: str = "30d") -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    if period == "90d":
        start = now - timedelta(days=90)
    elif period == "7d":
        start = now - timedelta(days=7)
    elif period == "1y":
        start = now - timedelta(days=365)
    else:
        start = now - timedelta(days=30)

    registrations = session.execute(
        select(AuditLog.timestamp)
        .where(AuditLog.action == "customer.register", AuditLog.timestamp >= start)
    ).scalars().all()

    reg_data: dict[str, int] = {}
    for ts in registrations:
        day = ts.strftime("%Y-%m-%d") if ts else ""
        reg_data[day] = reg_data.get(day, 0) + 1

    # Activations by day from audit logs
    activations = session.execute(
        select(AuditLog.timestamp)
        .where(AuditLog.action.in_(["license.activate", "license.issued"]), AuditLog.timestamp >= start)
    ).scalars().all()

    act_data: dict[str, int] = {}
    for ts in activations:
        day = ts.strftime("%Y-%m-%d") if ts else ""
        act_data[day] = act_data.get(day, 0) + 1

    # License growth: cumulative count of licenses issued over time
    all_licenses = session.execute(
        select(EntitlementLicense.issued_at)
        .where(EntitlementLicense.issued_at >= start)
        .order_by(EntitlementLicense.issued_at)
    ).scalars().all()

    growth_data: dict[str, int] = {}
    cumulative = 0
    for issued_at in all_licenses:
        day = issued_at.strftime("%Y-%m-%d") if issued_at else ""
        cumulative += 1
        growth_data[day] = cumulative

    return {
        "registrations": [{"date": k, "count": v} for k, v in sorted(reg_data.items())],
        "license_growth": [{"date": k, "count": v} for k, v in sorted(growth_data.items())],
        "activations_by_day": [{"date": k, "count": v} for k, v in sorted(act_data.items())],
        "plan_distribution": _get_plan_distribution(session),
        "device_distribution": _get_device_distribution(session),
    }


def get_expiring_licenses(session: Session, days: int = 30) -> list[dict]:
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=days)
    licenses = session.execute(
        select(EntitlementLicense, CustomerAccount)
        .join(CustomerAccount, EntitlementLicense.customer_id == CustomerAccount.id)
        .where(
            EntitlementLicense.status == LicenseStatus.ACTIVE.value,
            EntitlementLicense.expires_at.isnot(None),
            EntitlementLicense.expires_at <= cutoff,
        )
        .order_by(EntitlementLicense.expires_at)
    ).all()

    return [
        {
            "license_id": lic.id,
            "license_key": lic.license_key,
            "customer_id": acct.id,
            "customer_name": f"{acct.first_name} {acct.last_name}",
            "email": acct.email,
            "edition": lic.edition,
            "expires_at": _ensure_aware(lic.expires_at).isoformat() if lic.expires_at else None,
            "days_remaining": (lic.expires_at - now).days if lic.expires_at else 0,
        }
        for lic, acct in licenses
    ]


def get_device_health(session: Session) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    last_24h = now - timedelta(hours=24)
    last_7d = now - timedelta(days=7)

    active_24h = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status == "active", Device.last_seen >= last_24h)
    ).scalar_one()

    inactive_7d = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status != "active", Device.last_seen < last_7d)
    ).scalar_one()

    blocked = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status == "blocked")
    ).scalar_one()

    # Duplicate fingerprints: same fingerprint appearing more than once
    dup_subquery = (
        select(Device.device_fingerprint)
        .group_by(Device.device_fingerprint)
        .having(sa_func.count() > 1)
    ).subquery()
    dup_count = session.execute(
        select(sa_func.count()).select_from(dup_subquery)
    ).scalar_one()

    return {
        "active_24h": active_24h,
        "inactive_7d": inactive_7d,
        "blocked": blocked,
        "duplicate_fingerprints": dup_count,
    }


def get_system_health(session: Session) -> dict[str, Any]:
    from app import __version__
    from app.database.health import check_database_connected, get_migration_version
    db_ok = check_database_connected()
    migration = get_migration_version() if db_ok else None

    # Count API requests today from audit logs
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    total_api_requests = session.execute(
        select(sa_func.count()).select_from(AuditLog)
        .where(AuditLog.timestamp >= today_start)
    ).scalar_one()
    failed_requests = session.execute(
        select(sa_func.count()).select_from(AuditLog)
        .where(AuditLog.timestamp >= today_start)
    ).scalar_one()  # Approximation: count all as potential requests

    return {
        "version": __version__,
        "database_status": "connected" if db_ok else "disconnected",
        "api_status": "online" if db_ok else "degraded",
        "migration_version": migration,
        "total_api_requests_today": total_api_requests,
        "failed_requests": 0,
    }


def get_recent_activity(session: Session, limit: int = 25) -> list[dict]:
    logs = session.execute(
        select(AuditLog)
        .options(
            selectinload(AuditLog.license),
        )
        .order_by(AuditLog.timestamp.desc())
        .limit(limit)
    ).scalars().all()
    results = []
    for log in logs:
        # Resolve customer info
        customer_name = "—"
        customer_id = None
        if log.license and log.license.customer_id:
            customer_id = log.license.customer_id
            acct = session.get(CustomerAccount, customer_id)
            if acct:
                customer_name = f"{acct.first_name} {acct.last_name}".strip() or acct.email
        elif log.entity_type == "customer" and log.entity_id:
            customer_id = log.entity_id
            acct = session.get(CustomerAccount, customer_id)
            if acct:
                customer_name = f"{acct.first_name} {acct.last_name}".strip() or acct.email

        # Resolve license info
        license_key = None
        license_id = None
        if log.license:
            license_key = log.license.license_key
            license_id = log.license.id

        # Resolve device fingerprint
        device_fingerprint = None
        if log.device_id:
            dev = session.get(Device, log.device_id)
            if dev:
                device_fingerprint = dev.device_fingerprint

        # Determine result from metadata
        result = "success"
        if log.metadata_ and isinstance(log.metadata_, dict):
            if log.metadata_.get("error") or log.metadata_.get("failed"):
                result = "failed"

        results.append({
            "id": log.id,
            "timestamp": _ensure_aware(log.timestamp).isoformat() if log.timestamp else None,
            "action": log.action,
            "description": log.description or "",
            "entity_type": log.entity_type,
            "entity_id": log.entity_id,
            "customer": customer_name,
            "customer_id": customer_id,
            "license_key": license_key,
            "license_id": license_id,
            "device_fingerprint": device_fingerprint,
            "result": result,
        })
    return results


def get_recent_customers(session: Session, limit: int = 10) -> list[dict]:
    accounts = session.execute(
        select(CustomerAccount).order_by(CustomerAccount.created_at.desc()).limit(limit)
    ).scalars().all()
    results = []
    for acct in accounts:
        license_count = session.execute(
            select(sa_func.count()).select_from(EntitlementLicense)
            .where(EntitlementLicense.customer_id == acct.id)
        ).scalar_one()
        results.append({
            "id": acct.id,
            "email": acct.email,
            "name": f"{acct.first_name} {acct.last_name}".strip() or acct.email,
            "company": "—",
            "country": acct.country or "—",
            "created_at": _ensure_aware(acct.created_at).isoformat() if acct.created_at else None,
            "license_count": license_count,
        })
    return results


def export_dashboard_csv(session: Session) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Metric", "Value"])
    stats = get_dashboard_stats(session)
    for k, v in stats.items():
        writer.writerow([k, v])
    return output.getvalue()


# ── Customer Search ─────────────────────────────────────────


def search_customers(session: Session, query: str) -> list[dict[str, Any]]:
    search_term = f"%{query}%"
    accounts = session.execute(
        select(CustomerAccount).where(
            or_(
                CustomerAccount.email.ilike(search_term),
                CustomerAccount.first_name.ilike(search_term),
                CustomerAccount.last_name.ilike(search_term),
                CustomerAccount.phone_number.ilike(search_term),
            )
        ).limit(20)
    ).scalars().all()
    return [_customer_account_to_dict(a) for a in accounts]


# ── License Management (EntitlementLicense) ─────────────────


def get_license_detail(session: Session, license_id: str) -> dict[str, Any] | None:
    try:
        lid = int(license_id)
    except (ValueError, TypeError):
        return None
    lic = session.get(EntitlementLicense, lid)
    if lic is None:
        return None
    acct = session.get(CustomerAccount, lic.customer_id)
    devices = session.execute(
        select(Device).where(Device.license_id == lic.id)
    ).scalars().all()
    product = lic.product
    cust_name = (f"{acct.first_name or ''} {acct.last_name or ''}".strip() if acct else None)
    return {
        "id": lic.id,
        "uuid": lic.uuid,
        "license_key": lic.license_key,
        "edition": lic.edition,
        "status": lic.status,
        "activation_type": lic.activation_type,
        "issuance_type": lic.issuance_type,
        "issued_at": _ensure_aware(lic.issued_at).isoformat() if lic.issued_at else None,
        "expires_at": _ensure_aware(lic.expires_at).isoformat() if lic.expires_at else None,
        "last_refreshed_at": _ensure_aware(lic.last_refreshed_at).isoformat() if lic.last_refreshed_at else None,
        "created_at": _ensure_aware(lic.created_at).isoformat() if lic.created_at else None,
        "updated_at": _ensure_aware(lic.updated_at).isoformat() if lic.updated_at else None,
        "product_name": product.name if product else None,
        "product_code": product.internal_code if product else None,
        "public_metadata": lic.public_metadata,
        "private_metadata": lic.private_metadata,
        "customer": {
            "id": acct.id if acct else None,
            "email": acct.email if acct else None,
            "first_name": acct.first_name if acct else None,
            "last_name": acct.last_name if acct else None,
        },
        "devices": [
            {
                "id": str(d.id),
                "device_fingerprint": d.device_fingerprint,
                "device_name": display,
                "raw_device_name": d.device_name,
                "mac_address": d.mac_address,
                "status": d.status,
                "windows_version": win,
                "app_version": app,
                "activated_at": _ensure_aware(d.activated_at).isoformat() if d.activated_at else None,
                "last_seen": _ensure_aware(d.last_seen).isoformat() if d.last_seen else None,
            }
            for d in devices
            for display, win, app in [_parse_device_display(d.device_name, d.windows_version, d.app_version, cust_name)]
        ],
    }


def update_license_status(session: Session, license_id: str, status: str) -> dict[str, Any]:
    try:
        lid = int(license_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid license ID")
    lic = session.get(EntitlementLicense, lid)
    if lic is None:
        raise ValueError("License not found")
    lic.status = status
    _create_admin_audit_log(
        session, action="admin.license.status_change",
        description=f"Admin changed license {lic.license_key} status to {status}",
        license_=lic, metadata={"old_status": lic.status, "new_status": status},
    )
    session.commit()
    return {"success": True, "license_id": lic.id, "status": lic.status}


def extend_license_expiry(session: Session, license_id: str, expiry_date: datetime) -> dict[str, Any]:
    try:
        lid = int(license_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid license ID")
    lic = session.get(EntitlementLicense, lid)
    if lic is None:
        raise ValueError("License not found")
    lic.expires_at = expiry_date
    _create_admin_audit_log(
        session, action="admin.license.extend_expiry",
        description=f"Admin extended license {lic.license_key} expiry to {expiry_date.isoformat()}",
        license_=lic,
    )
    session.commit()
    return {"success": True, "license_id": lic.id, "expires_at": lic.expires_at.isoformat() if lic.expires_at else None}


def reset_device_count(session: Session, license_id: str) -> dict[str, Any]:
    try:
        lid = int(license_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid license ID")
    lic = session.get(EntitlementLicense, lid)
    if lic is None:
        raise ValueError("License not found")
    devices = session.execute(
        select(Device).where(Device.license_id == lic.id)
    ).scalars().all()
    count = 0
    for d in devices:
        d.status = "deactivated"
        count += 1
    _create_admin_audit_log(
        session, action="admin.license.reset_devices",
        description=f"Admin reset {count} devices for license {lic.license_key}",
        license_=lic,
    )
    session.commit()
    return {"success": True, "license_id": lic.id, "deactivated_devices": count}


# ── Device Management ───────────────────────────────────────


def deactivate_device(session: Session, device_id: str) -> dict[str, Any]:
    import uuid as uuid_mod
    try:
        did = uuid_mod.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID")
    dev = session.get(Device, did)
    if dev is None:
        raise ValueError("Device not found")
    dev.status = "deactivated"
    _create_admin_audit_log(
        session, action="admin.device.deactivate",
        description=f"Admin deactivated device {dev.device_fingerprint}",
    )
    session.commit()
    return {"success": True, "device_id": str(dev.id), "status": dev.status}


# ── Audit Viewer ────────────────────────────────────────────


def search_audit_logs(
    session: Session,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    customer_email: str | None = None,
    license_key: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    query = select(AuditLog)
    count_query = select(sa_func.count()).select_from(AuditLog)
    if date_from:
        query = query.where(AuditLog.timestamp >= date_from)
        count_query = count_query.where(AuditLog.timestamp >= date_from)
    if date_to:
        query = query.where(AuditLog.timestamp <= date_to)
        count_query = count_query.where(AuditLog.timestamp <= date_to)
    if action:
        query = query.where(AuditLog.action.ilike(f"%{action}%"))
        count_query = count_query.where(AuditLog.action.ilike(f"%{action}%"))
    if entity_type:
        query = query.where(AuditLog.entity_type == entity_type)
        count_query = count_query.where(AuditLog.entity_type == entity_type)
    if customer_email:
        # Find customer by email, then filter audit logs by entity_id
        acct = session.execute(
            select(CustomerAccount).where(CustomerAccount.email.ilike(f"%{customer_email}%"))
        ).scalars().all()
        customer_ids = [a.id for a in acct]
        if customer_ids:
            query = query.where(AuditLog.entity_id.in_(customer_ids))
            count_query = count_query.where(AuditLog.entity_id.in_(customer_ids))
        else:
            # No matching customer — return empty results
            return {"items": [], "total": 0, "limit": limit, "offset": offset}
    if license_key:
        # Find license by key, then filter audit logs by license_id
        licenses = session.execute(
            select(EntitlementLicense).where(EntitlementLicense.license_key.ilike(f"%{license_key}%"))
        ).scalars().all()
        license_ids = [l.id for l in licenses]
        if license_ids:
            query = query.where(AuditLog.license_id.in_(license_ids))
            count_query = count_query.where(AuditLog.license_id.in_(license_ids))
        else:
            return {"items": [], "total": 0, "limit": limit, "offset": offset}
    total = session.execute(count_query).scalar_one()
    logs = session.execute(
        query.order_by(AuditLog.timestamp.desc()).limit(limit).offset(offset)
    ).scalars().all()
    return {
        "items": [
            {
                "id": log.id,
                "timestamp": _ensure_aware(log.timestamp).isoformat() if log.timestamp else None,
                "action": log.action,
                "entity_type": log.entity_type,
                "entity_id": log.entity_id,
                "description": log.description or "",
                "performed_by": log.performed_by,
            }
            for log in logs
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def export_audit_csv(
    session: Session,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    action: str | None = None,
) -> str:
    result = search_audit_logs(session, date_from=date_from, date_to=date_to, action=action, limit=10000, offset=0)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Timestamp", "Action", "Entity Type", "Entity ID", "Description", "Performed By"])
    for item in result["items"]:
        writer.writerow([
            item["id"], item["timestamp"], item["action"],
            item["entity_type"] or "", item["entity_id"] or "",
            item["description"], item["performed_by"] or "",
        ])
    return output.getvalue()


# ── List All Licenses ───────────────────────────────────────


def list_all_licenses(
    session: Session,
    *,
    search: str | None = None,
    status: str | None = None,
    plan_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    query = select(EntitlementLicense, CustomerAccount).join(
        CustomerAccount, EntitlementLicense.customer_id == CustomerAccount.id
    )
    count_query = select(sa_func.count()).select_from(EntitlementLicense)

    if search:
        pattern = f"%{search}%"
        query = query.where(
            or_(
                EntitlementLicense.license_key.ilike(pattern),
                CustomerAccount.email.ilike(pattern),
                CustomerAccount.first_name.ilike(pattern),
                CustomerAccount.last_name.ilike(pattern),
            )
        )
        count_query = count_query.where(
            EntitlementLicense.id.in_(
                select(EntitlementLicense.id).join(
                    CustomerAccount, EntitlementLicense.customer_id == CustomerAccount.id
                ).where(
                    or_(
                        EntitlementLicense.license_key.ilike(pattern),
                        CustomerAccount.email.ilike(pattern),
                        CustomerAccount.first_name.ilike(pattern),
                        CustomerAccount.last_name.ilike(pattern),
                    )
                )
            )
        )

    if status:
        query = query.where(EntitlementLicense.status == status.upper())
        count_query = count_query.where(EntitlementLicense.status == status.upper())

    total = session.execute(count_query).scalar_one()
    results = session.execute(
        query.order_by(EntitlementLicense.created_at.desc()).limit(limit).offset(offset)
    ).all()

    return {
        "items": [
            {
                "id": lic.id,
                "uuid": lic.uuid,
                "license_key": lic.license_key,
                "edition": lic.edition,
                "status": lic.status,
                "email": acct.email,
                "customer_name": f"{acct.first_name} {acct.last_name}",
                "issued_at": _ensure_aware(lic.issued_at).isoformat() if lic.issued_at else None,
                "expires_at": _ensure_aware(lic.expires_at).isoformat() if lic.expires_at else None,
            }
            for lic, acct in results
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


# ── List All Devices ────────────────────────────────────────


def list_all_devices(
    session: Session,
    *,
    search: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    query = (
        select(Device, EntitlementLicense, CustomerAccount)
        .outerjoin(EntitlementLicense, Device.license_id == EntitlementLicense.id)
        .outerjoin(CustomerAccount, Device.customer_id == CustomerAccount.id)
    )
    count_query = select(sa_func.count()).select_from(Device)

    if search:
        pattern = f"%{search}%"
        query = query.where(
            or_(
                Device.device_fingerprint.ilike(pattern),
                Device.device_name.ilike(pattern),
                EntitlementLicense.license_key.ilike(pattern),
                CustomerAccount.email.ilike(pattern),
            )
        )
    if status:
        query = query.where(Device.status == status)
        count_query = count_query.where(Device.status == status)

    total = session.execute(count_query).scalar_one()
    results = session.execute(
        query.order_by(Device.created_at.desc()).limit(limit).offset(offset)
    ).all()

    customer_ids = [cust.id for _, _, cust in results if cust]
    customer_plans: dict[str, str] = {}
    if customer_ids:
        sub_rows = session.execute(
            select(CustomerSubscription.customer_id, CustomerSubscription.plan)
            .where(
                CustomerSubscription.customer_id.in_(customer_ids),
                CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
            )
        ).all()
        customer_plans = {row[0]: row[1] for row in sub_rows}

    return {
        "items": [
            {
                "id": str(dev.id),
                "device_fingerprint": dev.device_fingerprint,
                "mac_address": dev.mac_address,
                "device_name": display or "—",
                "raw_device_name": dev.device_name,
                "status": dev.status,
                "edition": dev.edition,
                "installed_at": _ensure_aware(dev.installed_at).isoformat() if dev.installed_at else None,
                "uninstalled_at": _ensure_aware(dev.uninstalled_at).isoformat() if dev.uninstalled_at else None,
                "app_version": app or "—",
                "windows_version": win or "—",
                "license_key": lic.license_key if lic else None,
                "license_id": str(lic.id) if lic else None,
                "license_edition": lic.edition if lic else None,
                "customer_id": cust.id if cust else None,
                "customer_name": cust_name,
                "customer_email": cust.email if cust else None,
                "customer_plan": customer_plans.get(cust.id, SubscriptionPlan.FREE.value) if cust else SubscriptionPlan.FREE.value,
                "user_email": cust.email if cust else None,
                "activated_at": _ensure_aware(dev.activated_at).isoformat() if dev.activated_at else None,
                "last_seen": _ensure_aware(dev.last_seen).isoformat() if dev.last_seen else None,
            }
            for dev, lic, cust in results
            for cust_name in [(f"{cust.first_name or ''} {cust.last_name or ''}".strip() if cust else None)]
            for display, win, app in [_parse_device_display(dev.device_name, dev.windows_version, dev.app_version, cust_name)]
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


# ── Customer Management ─────────────────────────────────────


def _customer_account_to_dict(
    acct: CustomerAccount,
    plan: str = "FREE",
    status: str | None = None,
) -> dict[str, Any]:
    return {
        "id": acct.id,
        "email": acct.email,
        "first_name": acct.first_name,
        "last_name": acct.last_name,
        "phone": acct.phone_number,
        "country": acct.country,
        "status": status or (acct.account_status.lower() if acct.account_status else "active"),
        "plan": plan,
        "marketing_email_consent": acct.marketing_email_consent,
        "marketing_sms_consent": acct.marketing_sms_consent,
        "email_verified": bool(acct.email_verified),
        "email_verified_at": _ensure_aware(acct.email_verified_at).isoformat() if acct.email_verified_at else None,
        "account_status": acct.account_status,
        "failed_login_attempts": acct.failed_login_attempts or 0,
        "account_locked_until": _ensure_aware(acct.account_locked_until).isoformat() if acct.account_locked_until else None,
        "last_login": _ensure_aware(acct.last_login).isoformat() if acct.last_login else None,
        "created_at": _ensure_aware(acct.created_at).isoformat() if acct.created_at else None,
        "updated_at": _ensure_aware(acct.updated_at).isoformat() if acct.updated_at else None,
    }


def get_customer_dashboard_stats(session: Session) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
    ).scalar_one()
    suspended = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
        .where(CustomerAccount.account_status == "SUSPENDED")
    ).scalar_one()
    new_this_month = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
        .where(CustomerAccount.created_at >= month_start)
    ).scalar_one()
    free_count = session.execute(
        select(sa_func.count()).select_from(CustomerSubscription)
        .where(CustomerSubscription.plan == SubscriptionPlan.FREE.value, CustomerSubscription.status == SubscriptionStatus.ACTIVE.value)
    ).scalar_one()
    pro_count = session.execute(
        select(sa_func.count()).select_from(CustomerSubscription)
        .where(CustomerSubscription.plan == SubscriptionPlan.PROFESSIONAL.value, CustomerSubscription.status == SubscriptionStatus.ACTIVE.value)
    ).scalar_one()
    active_customers = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
        .where(CustomerAccount.id.in_(
            select(Device.customer_id).where(Device.status == "active").distinct()
        ))
    ).scalar_one()
    customers_with_active_licenses = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
        .where(CustomerAccount.id.in_(
            select(EntitlementLicense.customer_id).where(EntitlementLicense.status == LicenseStatus.ACTIVE.value).distinct()
        ))
    ).scalar_one()
    return {
        "total_customers": total,
        "active_customers": active_customers,
        "suspended_customers": suspended,
        "new_this_month": new_this_month,
        "free_subscriptions": free_count,
        "professional_subscriptions": pro_count,
        "customers_with_active_licenses": customers_with_active_licenses,
    }


def list_customers(
    session: Session,
    *,
    search: str | None = None,
    status_filter: str | None = None,
    country: str | None = None,
    plan_filter: str | None = None,
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    limit: int = 25,
    offset: int = 0,
) -> dict[str, Any]:
    base_q = select(CustomerAccount)

    if search:
        search_term = f"%{search}%"
        base_q = base_q.where(
            or_(
                CustomerAccount.email.ilike(search_term),
                CustomerAccount.first_name.ilike(search_term),
                CustomerAccount.last_name.ilike(search_term),
                CustomerAccount.phone_number.ilike(search_term),
            )
        )

    if country:
        base_q = base_q.where(CustomerAccount.country.ilike(f"%{country}%"))

    sort_col = getattr(CustomerAccount, sort_by, CustomerAccount.created_at)
    if sort_dir == "asc":
        base_q = base_q.order_by(sort_col.asc())
    else:
        base_q = base_q.order_by(sort_col.desc())

    accounts = session.execute(base_q).scalars().all()

    # Latest device heartbeat per customer — used for "last active" so the
    # admin sees app activity even when the user never logs into the portal.
    last_seen_rows = session.execute(
        select(Device.customer_id, sa_func.max(Device.last_seen))
        .where(Device.last_seen.isnot(None))
        .group_by(Device.customer_id)
    ).all()
    last_seen_by_customer = {str(cid): _ensure_aware(ls) for cid, ls in last_seen_rows}

    customers = []
    for acct in accounts:
        ent_licenses = session.execute(
            select(EntitlementLicense).where(EntitlementLicense.customer_id == acct.id)
        ).scalars().all()
        active_count = sum(1 for l in ent_licenses if l.status == LicenseStatus.ACTIVE.value)
        total_count = len(ent_licenses)

        sub_record = session.execute(
            select(CustomerSubscription).where(
                CustomerSubscription.customer_id == acct.id,
                CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()
        plan_name = sub_record.plan if sub_record else SubscriptionPlan.FREE.value

        # Trust the active license edition as the source of truth when it
        # does not match the subscription (e.g. manually issued Pro licenses).
        active_pro_license = any(
            l.status == LicenseStatus.ACTIVE.value
            and l.edition == SubscriptionPlan.PROFESSIONAL.value
            for l in ent_licenses
        )
        if active_pro_license:
            plan_name = SubscriptionPlan.PROFESSIONAL.value

        if plan_filter and plan_filter.upper() != plan_name.upper():
            continue

        total_devices = session.execute(
            select(sa_func.count()).select_from(Device)
            .where(Device.customer_id == acct.id)
        ).scalar_one()
        active_devices = session.execute(
            select(sa_func.count()).select_from(Device)
            .where(Device.customer_id == acct.id, Device.status == "active")
        ).scalar_one()

        if acct.account_status and acct.account_status.upper() == "SUSPENDED":
            app_status = "suspended"
        elif active_devices > 0:
            app_status = "active"
        else:
            app_status = "inactive"

        if status_filter and app_status != status_filter.lower():
            continue

        d = _customer_account_to_dict(acct, plan=plan_name, status=app_status)
        d["license_count"] = total_count
        d["active_licenses"] = active_count
        d["active_devices"] = active_devices
        d["total_devices"] = total_devices
        dev_last_seen = last_seen_by_customer.get(str(acct.id))
        login_dt = _ensure_aware(acct.last_login) if acct.last_login else None
        activity_candidates = [x for x in (login_dt, dev_last_seen) if x is not None]
        last_activity = max(activity_candidates) if activity_candidates else None
        d["last_activity"] = last_activity.isoformat() if last_activity else None
        d["last_seen"] = dev_last_seen.isoformat() if dev_last_seen else None
        d["online"] = bool(
            dev_last_seen and (datetime.now(timezone.utc) - dev_last_seen) < timedelta(hours=1)
        )
        d["source"] = "self-registered"
        customers.append(d)

    total = len(customers)
    if limit > 0:
        customers = customers[offset:offset + limit]
    else:
        customers = customers[offset:]

    return {"customers": customers, "total": total, "limit": limit, "offset": offset}


def get_customer_profile(session: Session, customer_id: str) -> dict[str, Any] | None:
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None

    sub_record = session.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == acct.id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()
    plan_name = sub_record.plan if sub_record else SubscriptionPlan.FREE.value

    ent_licenses = session.execute(
        select(EntitlementLicense).where(EntitlementLicense.customer_id == acct.id)
    ).scalars().all()

    licenses_data = []
    total_active_devices = 0
    for lic in ent_licenses:
        active_devs = session.execute(
            select(sa_func.count()).select_from(Device)
            .where(Device.license_id == lic.id, Device.status == "active")
        ).scalar_one()
        total_active_devices += active_devs
        devices = session.execute(
            select(Device).where(Device.license_id == lic.id)
        ).scalars().all()
        licenses_data.append({
            "id": lic.id,
            "uuid": lic.uuid,
            "license_key": lic.license_key,
            "status": lic.status,
            "edition": lic.edition,
            "issued_at": _ensure_aware(lic.issued_at).isoformat() if lic.issued_at else None,
            "expires_at": _ensure_aware(lic.expires_at).isoformat() if lic.expires_at else None,
            "activation_type": lic.activation_type,
            "active_devices": active_devs,
            "devices": [
                {
                    "id": str(d.id),
                    "device_fingerprint": d.device_fingerprint,
                    "device_name": d.device_name,
                    "windows_version": d.windows_version,
                    "app_version": d.app_version,
                    "status": d.status,
                    "activated_at": _ensure_aware(d.activated_at).isoformat() if d.activated_at else None,
                    "last_seen": _ensure_aware(d.last_seen).isoformat() if d.last_seen else None,
                }
                for d in devices
            ],
        })

    notes = session.execute(
        select(CustomerNote).where(CustomerNote.customer_id == acct.id)
        .order_by(CustomerNote.created_at.desc())
    ).scalars().all()
    notes_data = [
        {
            "id": n.id,
            "author": n.author,
            "content": n.content,
            "created_at": _ensure_aware(n.created_at).isoformat() if n.created_at else None,
            "updated_at": _ensure_aware(n.updated_at).isoformat() if n.updated_at else None,
        }
        for n in notes
    ]

    d = _customer_account_to_dict(acct, plan=plan_name)
    d["total_licenses"] = len(ent_licenses)
    d["active_licenses"] = sum(1 for l in ent_licenses if l.status == LicenseStatus.ACTIVE.value)
    d["total_active_devices"] = total_active_devices
    d["licenses"] = licenses_data
    d["notes_list"] = notes_data

    # Include all devices for the customer (by customer_id or license_id)
    all_devices = session.execute(
        select(Device)
        .where(
            (Device.customer_id == acct.id)
            | (
                Device.license_id.in_(
                    select(EntitlementLicense.id).where(
                        EntitlementLicense.customer_id == acct.id
                    )
                )
            )
        )
        .order_by(Device.last_seen.desc())
    ).scalars().all()
    d["devices"] = [
        {
            "id": str(dev.id),
            "device_fingerprint": dev.device_fingerprint,
            "device_name": dev.device_name,
            "windows_version": dev.windows_version,
            "app_version": dev.app_version,
            "status": dev.status,
            "edition": dev.edition,
            "installed_at": _ensure_aware(dev.installed_at).isoformat() if dev.installed_at else None,
            "uninstalled_at": _ensure_aware(dev.uninstalled_at).isoformat() if dev.uninstalled_at else None,
            "activated_at": _ensure_aware(dev.activated_at).isoformat() if dev.activated_at else None,
            "last_seen": _ensure_aware(dev.last_seen).isoformat() if dev.last_seen else None,
        }
        for dev in all_devices
    ]

    return d


def get_customer_licenses(session: Session, customer_id: str) -> list[dict[str, Any]] | None:
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    licenses = session.execute(
        select(EntitlementLicense).where(EntitlementLicense.customer_id == customer_id)
    ).scalars().all()
    result = []
    for lic in licenses:
        active_devs = session.execute(
            select(sa_func.count()).select_from(Device)
            .where(Device.license_id == lic.id, Device.status == "active")
        ).scalar_one()
        result.append({
            "id": lic.id,
            "uuid": lic.uuid,
            "license_key": lic.license_key,
            "status": lic.status,
            "edition": lic.edition,
            "issued_at": _ensure_aware(lic.issued_at).isoformat() if lic.issued_at else None,
            "expires_at": _ensure_aware(lic.expires_at).isoformat() if lic.expires_at else None,
            "activation_type": lic.activation_type,
            "active_devices": active_devs,
        })
    return result


def get_customer_devices(session: Session, customer_id: str) -> list[dict[str, Any]] | None:
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    devices = session.execute(
        select(Device)
        .where(
            (Device.customer_id == customer_id)
            | (
                Device.license_id.in_(
                    select(EntitlementLicense.id).where(
                        EntitlementLicense.customer_id == customer_id
                    )
                )
            )
        )
        .order_by(Device.last_seen.desc())
    ).scalars().all()
    return [
        {
            "id": str(d.id),
            "device_fingerprint": d.device_fingerprint,
            "device_name": d.device_name,
            "windows_version": d.windows_version,
            "app_version": d.app_version,
            "status": d.status,
            "edition": d.edition,
            "installed_at": _ensure_aware(d.installed_at).isoformat() if d.installed_at else None,
            "uninstalled_at": _ensure_aware(d.uninstalled_at).isoformat() if d.uninstalled_at else None,
            "activated_at": _ensure_aware(d.activated_at).isoformat() if d.activated_at else None,
            "last_seen": _ensure_aware(d.last_seen).isoformat() if d.last_seen else None,
            "license_key": d.license.license_key if d.license else None,
        }
        for d in devices
    ]


def export_customers_csv(session: Session) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID", "Name", "Email", "Phone", "Country", "Plan", "Status",
        "Total Licenses", "Active Licenses", "Active Devices",
        "Marketing Email", "Marketing SMS", "Created At",
    ])
    accounts = session.execute(
        select(CustomerAccount).order_by(CustomerAccount.created_at.desc())
    ).scalars().all()
    for acct in accounts:
        sub_record = session.execute(
            select(CustomerSubscription).where(
                CustomerSubscription.customer_id == acct.id,
                CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()
        plan_name = sub_record.plan if sub_record else SubscriptionPlan.FREE.value
        ent_licenses = session.execute(
            select(EntitlementLicense).where(EntitlementLicense.customer_id == acct.id)
        ).scalars().all()
        active_count = sum(1 for l in ent_licenses if l.status == LicenseStatus.ACTIVE.value)
        device_count = session.execute(
            select(sa_func.count()).select_from(Device)
            .join(EntitlementLicense, Device.license_id == EntitlementLicense.id)
            .where(EntitlementLicense.customer_id == acct.id, Device.status == "active")
        ).scalar_one()
        writer.writerow([
            acct.id, f"{acct.first_name} {acct.last_name}", acct.email,
            acct.phone_number, acct.country or "", plan_name, acct.account_status,
            len(ent_licenses), active_count, device_count,
            acct.marketing_email_consent, acct.marketing_sms_consent,
            _ensure_aware(acct.created_at).isoformat() if acct.created_at else "",
        ])
    return output.getvalue()


# ── Customer Notes CRUD ─────────────────────────────────────


def reset_customer_password(
    session: Session, customer_id: str, new_password: str
) -> dict[str, Any] | None:
    """Reset a customer's password from the admin panel.

    Hashes the new password with bcrypt, clears failed login attempts,
    and unlocks the account if it was locked.
    """
    from app.customer.security import hash_password

    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    acct.password_hash = hash_password(new_password)
    acct.failed_login_attempts = 0
    acct.account_locked_until = None
    acct.last_password_change = datetime.now(timezone.utc)
    if acct.account_status == "LOCKED":
        acct.account_status = "ACTIVE"
    session.flush()
    _create_admin_audit_log(
        session, action="admin.customer.password_reset",
        description=f"Admin reset password for customer {acct.email}",
        metadata={"customer_id": customer_id},
    )
    session.commit()
    return {"success": True, "customer_id": customer_id, "email": acct.email}


def add_customer_note(
    session: Session, customer_id: str, content: str, author: str = "admin"
) -> dict[str, Any] | None:
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    note = CustomerNote(customer_id=customer_id, author=author, content=content)
    session.add(note)
    session.flush()
    _create_admin_audit_log(
        session, action="admin.customer.note_add",
        description=f"Admin added note to customer {acct.email}",
        metadata={"customer_id": customer_id, "note_id": note.id},
    )
    session.commit()
    return {
        "id": note.id,
        "author": note.author,
        "content": note.content,
        "created_at": _ensure_aware(note.created_at).isoformat() if note.created_at else None,
        "updated_at": _ensure_aware(note.updated_at).isoformat() if note.updated_at else None,
    }


def update_customer_note(
    session: Session, note_id: int, content: str
) -> dict[str, Any] | None:
    note = session.get(CustomerNote, note_id)
    if note is None:
        return None
    note.content = content
    session.commit()
    session.refresh(note)
    return {
        "id": note.id,
        "author": note.author,
        "content": note.content,
        "created_at": _ensure_aware(note.created_at).isoformat() if note.created_at else None,
        "updated_at": _ensure_aware(note.updated_at).isoformat() if note.updated_at else None,
    }


def delete_customer_note(session: Session, note_id: int) -> bool:
    note = session.get(CustomerNote, note_id)
    if note is None:
        return False
    session.delete(note)
    session.commit()
    return True


# ── Product Management ──────────────────────────────────────


def _product_to_dict(p: Product) -> dict[str, Any]:
    return {
        "id": p.id,
        "uuid": p.uuid,
        "name": p.name,
        "internal_code": p.internal_code,
        "short_name": p.short_name,
        "display_name": p.display_name,
        "description": p.description,
        "category": p.category,
        "product_type": p.product_type,
        "edition": p.edition,
        "current_version": p.current_version,
        "minimum_version": p.minimum_version,
        "latest_version": p.latest_version,
        "force_upgrade_version": p.force_upgrade_version,
        "platform": p.platform,
        "download_url": p.download_url,
        "website": p.website,
        "support_email": p.support_email,
        "icon": p.icon,
        "status": p.status,
        "sort_order": p.sort_order,
        "is_free": p.is_free,
        "supports_trial": p.supports_trial,
        "supports_subscription": p.supports_subscription,
        "max_devices": p.max_devices,
        "created_at": _ensure_aware(p.created_at).isoformat() if p.created_at else None,
        "updated_at": _ensure_aware(p.updated_at).isoformat() if p.updated_at else None,
    }


def list_products(
    session: Session,
    *,
    search: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    query = select(Product)
    count_query = select(sa_func.count()).select_from(Product)
    if search:
        pattern = f"%{search}%"
        filt = or_(Product.name.ilike(pattern), Product.internal_code.ilike(pattern), Product.display_name.ilike(pattern))
        query = query.where(filt)
        count_query = count_query.where(filt)
    if status:
        query = query.where(Product.status == status)
        count_query = count_query.where(Product.status == status)
    total = session.execute(count_query).scalar_one()
    products = session.execute(
        query.order_by(Product.id.desc()).limit(limit).offset(offset)
    ).scalars().all()
    items = []
    for p in products:
        d = _product_to_dict(p)
        d["license_count"] = session.execute(
            select(sa_func.count()).select_from(EntitlementLicense)
            .where(EntitlementLicense.product_id == p.id)
        ).scalar_one()
        d["device_count"] = session.execute(
            select(sa_func.count()).select_from(Device)
            .join(EntitlementLicense, Device.license_id == EntitlementLicense.id)
            .where(EntitlementLicense.product_id == p.id)
        ).scalar_one()
        items.append(d)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def get_product(session: Session, product_id: int) -> dict[str, Any] | None:
    p = session.get(Product, product_id)
    if p is None:
        return None
    d = _product_to_dict(p)
    d["license_count"] = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.product_id == p.id)
    ).scalar_one()
    d["device_count"] = session.execute(
        select(sa_func.count()).select_from(Device)
        .join(EntitlementLicense, Device.license_id == EntitlementLicense.id)
        .where(EntitlementLicense.product_id == p.id)
    ).scalar_one()
    return d


def get_product_by_code(session: Session, internal_code: str) -> Product | None:
    return session.execute(
        select(Product).where(Product.internal_code == internal_code)
    ).scalar_one_or_none()


def create_product(
    session: Session,
    *,
    name: str,
    internal_code: str,
    display_name: str | None = None,
    description: str | None = None,
    current_version: str | None = None,
    minimum_version: str | None = None,
    latest_version: str | None = None,
    force_upgrade_version: str | None = None,
    website: str | None = None,
    support_email: str | None = None,
    icon: str | None = None,
    status: str = "active",
    short_name: str | None = None,
    category: str | None = None,
    product_type: str | None = None,
    edition: str | None = None,
    platform: str | None = None,
    download_url: str | None = None,
    sort_order: int = 0,
    is_free: bool = False,
    supports_trial: bool = False,
    supports_subscription: bool = False,
    max_devices: int = 1,
) -> dict[str, Any]:
    existing = session.execute(
        select(Product).where(Product.internal_code == internal_code)
    ).scalar_one_or_none()
    if existing is not None:
        raise ValueError(f"Product with internal_code '{internal_code}' already exists")
    if status not in ("active", "beta", "deprecated", "retired"):
        raise ValueError(f"Invalid status: {status}")
    p = Product(
        name=name, internal_code=internal_code, short_name=short_name,
        display_name=display_name, description=description, category=category,
        product_type=product_type, edition=edition, current_version=current_version,
        minimum_version=minimum_version, latest_version=latest_version,
        force_upgrade_version=force_upgrade_version, platform=platform,
        download_url=download_url, website=website, support_email=support_email,
        icon=icon, status=status, sort_order=sort_order, is_free=is_free,
        supports_trial=supports_trial, supports_subscription=supports_subscription,
        max_devices=max_devices,
    )
    session.add(p)
    session.flush()
    _create_admin_audit_log(
        session, action="admin.product.create",
        description=f"Admin created product '{name}' ({internal_code})",
        metadata={"product_id": p.id, "internal_code": internal_code},
    )
    session.commit()
    return _product_to_dict(p)


def update_product(
    session: Session,
    product_id: int,
    **kwargs: Any,
) -> dict[str, Any]:
    p = session.get(Product, product_id)
    if p is None:
        raise ValueError("Product not found")
    if "status" in kwargs and kwargs["status"] is not None:
        if kwargs["status"] not in ("active", "beta", "deprecated", "retired"):
            raise ValueError(f"Invalid status: {kwargs['status']}")
    if "internal_code" in kwargs and kwargs["internal_code"] is not None:
        existing = session.execute(
            select(Product).where(Product.internal_code == kwargs["internal_code"], Product.id != product_id)
        ).scalar_one_or_none()
        if existing is not None:
            raise ValueError(f"Product with internal_code '{kwargs['internal_code']}' already exists")
    for key, value in kwargs.items():
        if value is not None and hasattr(p, key):
            setattr(p, key, value)
    _create_admin_audit_log(
        session, action="admin.product.update",
        description=f"Admin updated product '{p.name}' ({p.internal_code})",
        metadata={"product_id": p.id},
    )
    session.commit()
    return _product_to_dict(p)


def delete_product(session: Session, product_id: int) -> dict[str, Any]:
    p = session.get(Product, product_id)
    if p is None:
        raise ValueError("Product not found")
    license_count = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.product_id == p.id)
    ).scalar_one()
    if license_count > 0:
        raise ValueError(f"Cannot delete product with {license_count} associated licenses")
    _create_admin_audit_log(
        session, action="admin.product.delete",
        description=f"Admin deleted product '{p.name}' ({p.internal_code})",
        metadata={"product_id": p.id, "internal_code": p.internal_code},
    )
    session.delete(p)
    session.commit()
    return {"success": True, "message": "Product deleted"}


def get_product_stats(session: Session, product_id: int) -> dict[str, Any] | None:
    p = session.get(Product, product_id)
    if p is None:
        return None
    total_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.product_id == p.id)
    ).scalar_one()
    total_devices = session.execute(
        select(sa_func.count()).select_from(Device)
        .join(EntitlementLicense, Device.license_id == EntitlementLicense.id)
        .where(EntitlementLicense.product_id == p.id)
    ).scalar_one()
    total_customers = session.execute(
        select(sa_func.count(sa_func.distinct(EntitlementLicense.customer_id)))
        .select_from(EntitlementLicense).where(EntitlementLicense.product_id == p.id)
    ).scalar_one()
    return {
        "product_id": p.id,
        "product_name": p.name,
        "customers": total_customers,
        "licenses": total_licenses,
        "devices": total_devices,
    }


def get_product_licenses(
    session: Session, product_id: int, *, limit: int = 20, offset: int = 0
) -> dict[str, Any] | None:
    p = session.get(Product, product_id)
    if p is None:
        return None
    query = select(EntitlementLicense, CustomerAccount).join(
        CustomerAccount, EntitlementLicense.customer_id == CustomerAccount.id
    ).where(EntitlementLicense.product_id == product_id)
    total = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.product_id == product_id)
    ).scalar_one()
    results = session.execute(
        query.order_by(EntitlementLicense.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return {
        "items": [
            {
                "id": lic.id,
                "license_key": lic.license_key,
                "status": lic.status,
                "email": acct.email,
                "edition": lic.edition,
                "issued_at": _ensure_aware(lic.issued_at).isoformat() if lic.issued_at else None,
                "expires_at": _ensure_aware(lic.expires_at).isoformat() if lic.expires_at else None,
            }
            for lic, acct in results
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def get_product_devices(
    session: Session, product_id: int, *, limit: int = 20, offset: int = 0
) -> dict[str, Any] | None:
    p = session.get(Product, product_id)
    if p is None:
        return None
    query = (
        select(Device)
        .join(EntitlementLicense, Device.license_id == EntitlementLicense.id)
        .where(EntitlementLicense.product_id == product_id)
    )
    total = session.execute(
        select(sa_func.count()).select_from(Device)
        .join(EntitlementLicense, Device.license_id == EntitlementLicense.id)
        .where(EntitlementLicense.product_id == product_id)
    ).scalar_one()
    devices = session.execute(
        query.order_by(Device.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(dev.id),
                "device_fingerprint": dev.device_fingerprint,
                "device_name": dev.device_name or "—",
                "status": dev.status,
                "app_version": dev.app_version or "—",
                "windows_version": dev.windows_version or "—",
                "activated_at": _ensure_aware(dev.activated_at).isoformat() if dev.activated_at else None,
                "last_seen": _ensure_aware(dev.last_seen).isoformat() if dev.last_seen else None,
                "license_key": dev.license.license_key if dev.license else "—",
            }
            for dev in devices
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def get_product_dashboard_stats(session: Session) -> dict[str, Any]:
    total = session.execute(select(sa_func.count()).select_from(Product)).scalar_one()
    active = session.execute(
        select(sa_func.count()).select_from(Product).where(Product.status == "active")
    ).scalar_one()
    total_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
    ).scalar_one()
    return {
        "total_products": total,
        "active_products": active,
        "total_licenses": total_licenses,
    }


def get_product_analytics(session: Session) -> dict[str, Any]:
    products = session.execute(select(Product).order_by(Product.id)).scalars().all()
    licenses_by_product: list[dict] = []
    customers_by_product: list[dict] = []
    devices_by_product: list[dict] = []
    for p in products:
        lic_count = session.execute(
            select(sa_func.count()).select_from(EntitlementLicense)
            .where(EntitlementLicense.product_id == p.id)
        ).scalar_one()
        cust_count = session.execute(
            select(sa_func.count(sa_func.distinct(EntitlementLicense.customer_id)))
            .select_from(EntitlementLicense).where(EntitlementLicense.product_id == p.id)
        ).scalar_one()
        dev_count = session.execute(
            select(sa_func.count()).select_from(Device)
            .join(EntitlementLicense, Device.license_id == EntitlementLicense.id)
            .where(EntitlementLicense.product_id == p.id)
        ).scalar_one()
        licenses_by_product.append({"label": p.name, "count": lic_count})
        customers_by_product.append({"label": p.name, "count": cust_count})
        devices_by_product.append({"label": p.name, "count": dev_count})
    top_product = max(licenses_by_product, key=lambda x: x["count"]) if licenses_by_product else {"label": "—", "count": 0}
    return {
        "licenses_by_product": licenses_by_product,
        "customers_by_product": customers_by_product,
        "devices_by_product": devices_by_product,
        "top_product": top_product,
    }


# ── Product Downloads ───────────────────────────────────────


def list_product_downloads(session: Session, product_id: int) -> dict[str, Any] | None:
    product = session.get(Product, product_id)
    if product is None:
        return None
    downloads = session.execute(
        select(ProductDownload)
        .where(ProductDownload.product_id == product_id)
        .order_by(ProductDownload.created_at.desc())
    ).scalars().all()
    return {
        "product_id": product_id,
        "downloads": [
            {
                "id": dl.id,
                "platform": dl.platform,
                "download_url": dl.download_url,
                "version": dl.version,
                "file_size": dl.file_size,
                "checksum": dl.checksum,
                "is_active": dl.is_active,
            }
            for dl in downloads
        ],
    }


def create_product_download(
    session: Session,
    product_id: int,
    *,
    platform: str,
    download_url: str,
    version: str | None = None,
    file_size: str | None = None,
    checksum: str | None = None,
    is_active: bool = True,
) -> dict[str, Any]:
    product = session.get(Product, product_id)
    if product is None:
        raise ValueError(f"Product {product_id} not found")
    dl = ProductDownload(
        product_id=product_id, platform=platform, download_url=download_url,
        version=version, file_size=file_size, checksum=checksum, is_active=is_active,
    )
    session.add(dl)
    session.commit()
    session.refresh(dl)
    return {
        "id": dl.id,
        "product_id": product_id,
        "platform": dl.platform,
        "download_url": dl.download_url,
        "version": dl.version,
        "file_size": dl.file_size,
        "checksum": dl.checksum,
        "is_active": dl.is_active,
    }


# ── Customer Upgrade ─────────────────────────────────────────


def upgrade_customer_to_professional(
    session: Session,
    customer_id: str,
    *,
    reason: str = "admin_upgrade",
) -> dict[str, Any]:
    """Upgrade a customer from FREE to PROFESSIONAL (atomic transaction).

    1. Mark existing FREE subscription as UPGRADED.
    2. Create new PROFESSIONAL subscription.
    3. Create PROFESSIONAL entitlement for AVS_PC_OPTIMIZER.
    4. Issue a license from the entitlement.
    5. Create audit log entry.
    6. Commit all changes in a single transaction.

    Raises:
        ValueError: If customer not found or already PROFESSIONAL.
    """
    from app.customer.subscription_service import upgrade_to_professional
    from app.customer.license_service import LicenseService
    from app.config.platform_config import PRODUCT_CODES, product_code_variants

    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        raise ValueError(f"Customer {customer_id} not found")

    current_sub = session.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if current_sub and current_sub.plan == SubscriptionPlan.PROFESSIONAL.value:
        raise ValueError("Customer is already on PROFESSIONAL plan")

    new_sub = upgrade_to_professional(session, customer_id, reason=reason)

    from app.models.customer_entitlement import (
        CustomerEntitlement,
        Edition,
        EntitlementSource,
        EntitlementStatus,
        ActivationType,
    )

    product_code = PRODUCT_CODES.get("optimizer", "AVS_PC_OPTIMIZER")
    product = session.execute(
        select(Product)
        .where(Product.internal_code.in_(product_code_variants(product_code)))
        .order_by(Product.internal_code != product_code)
    ).scalars().first()
    if product is None:
        raise ValueError(f"Product '{product_code}' not found")

    existing_ent = session.execute(
        select(CustomerEntitlement).where(
            CustomerEntitlement.customer_id == customer_id,
            CustomerEntitlement.product_id == product.id,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if existing_ent is None:
        entitlement = CustomerEntitlement(
            customer_id=customer_id,
            product_id=product.id,
            edition=Edition.PROFESSIONAL.value,
            status=EntitlementStatus.ACTIVE.value,
            source=EntitlementSource.ADMIN.value,
            activation_type=ActivationType.LIFETIME.value,
            valid_from=datetime.now(timezone.utc),
        )
        session.add(entitlement)
        session.flush()
    else:
        existing_ent.edition = Edition.PROFESSIONAL.value
        session.flush()

    license_result = LicenseService.issueLicense(session, customer_id, product_code)
    LicenseService.refreshLicense(session, customer_id)

    _create_admin_audit_log(
        session, action="admin.customer.upgrade",
        description=f"Admin upgraded customer {acct.email} to PROFESSIONAL",
        metadata={"customer_id": customer_id, "reason": reason},
    )
    session.commit()

    return {
        "customer_id": customer_id,
        "plan": new_sub.plan,
        "plan_status": new_sub.status,
        "license": license_result.get("license"),
        "issued": license_result.get("issued", False),
    }


# ── Settings (database-backed) ──────────────────────────────

SETTING_DEFAULTS: dict[str, dict[str, tuple[str, str, str]]] = {
    "general": {
        "company_name": ("Advanced Vision Software LLC", "string", "Company legal name"),
        "brand_name": ("AVS AI Shield", "string", "Brand name shown to users"),
        "website": ("https://www.avsshield.com", "string", "Company website URL"),
        "support_email": ("help@avsshield.com", "string", "Support email address"),
        "support_url": ("https://www.avsshield.com/contact", "string", "Support portal URL"),
        "contact_phone": ("", "string", "Contact phone number"),
        "time_zone": ("UTC", "string", "Default time zone"),
        "default_language": ("en", "string", "Default language code"),
    },
    "branding": {
        "logo_url": ("", "string", "Logo image URL"),
        "favicon_url": ("", "string", "Favicon URL"),
        "admin_portal_name": ("AVS Admin", "string", "Admin portal display name"),
        "footer_text": ("AVS AI Shield", "string", "Footer text"),
        "copyright": ("© 2024-2026 Advanced Vision Software LLC. All rights reserved.", "string", "Copyright notice"),
        "company_address": ("30 N Gould St, Ste 4000, Sheridan, WY 82801", "string", "Company physical address"),
    },
    "license_defaults": {
        "default_trial_days": ("30", "int", "Default trial duration in days"),
        "default_activation_limit": ("1", "int", "Default max device activations"),
        "default_offline_grace_period": ("7", "int", "Default offline grace period in days"),
        "default_refresh_interval": ("24", "int", "Default license refresh interval in hours"),
        "default_validation_interval": ("1", "int", "Default validation interval in hours"),
    },
    "product_defaults": {
        "default_release_channel": ("stable", "string", "Default release channel for new products"),
        "default_minimum_supported_version": ("1.0.0", "string", "Default minimum supported version"),
        "default_architecture": ("x64", "string", "Default architecture (x64, arm64, both)"),
        "default_update_behavior": ("notify", "string", "Default update behavior (notify, auto, manual)"),
    },
    "update": {
        "stable_channel_enabled": ("true", "bool", "Enable stable channel"),
        "beta_channel_enabled": ("true", "bool", "Enable beta channel"),
        "alpha_channel_enabled": ("false", "bool", "Enable alpha/preview channel"),
        "update_check_interval": ("24", "int", "Update check interval in hours"),
        "automatic_update_check": ("true", "bool", "Enable automatic update checks"),
        "silent_download": ("false", "bool", "Download updates silently"),
        "force_upgrade_policy": ("optional", "string", "Force upgrade policy (optional, mandatory, critical_only)"),
    },
    "email": {
        "smtp_host": ("", "string", "SMTP server host"),
        "smtp_port": ("587", "int", "SMTP server port"),
        "smtp_username": ("", "string", "SMTP username"),
        "smtp_password": ("", "string", "SMTP password (stored encrypted)"),
        "smtp_sender_name": ("AVS AI Shield", "string", "Sender display name"),
        "smtp_sender_address": ("noreply@avsshield.com", "string", "Sender email address"),
        "smtp_use_tls": ("true", "bool", "Use TLS encryption"),
        "smtp_use_ssl": ("false", "bool", "Use SSL encryption"),
    },
    "storage": {
        "backend": ("local", "string", "Storage backend (local, s3, r2, azure, gcs)"),
        "local_path": ("./storage/releases", "string", "Local storage path"),
        "base_url": ("", "string", "Public base URL for downloads"),
        "s3_access_key": ("", "string", "S3/R2 access key"),
        "s3_secret_key": ("", "string", "S3/R2 secret key"),
        "s3_bucket": ("", "string", "S3/R2 bucket name"),
        "s3_region": ("us-east-1", "string", "S3 region"),
        "s3_endpoint_url": ("", "string", "S3/R2 custom endpoint URL"),
        "azure_connection_string": ("", "string", "Azure Blob connection string"),
        "azure_container": ("", "string", "Azure Blob container name"),
        "gcs_project_id": ("", "string", "GCS project ID"),
        "gcs_bucket": ("", "string", "GCS bucket name"),
        "gcs_credentials_path": ("", "string", "GCS credentials JSON file path"),
    },
    "security": {
        "session_timeout": ("60", "int", "Admin session timeout in minutes"),
        "admin_password_policy": ("medium", "string", "Password policy (low, medium, high)"),
        "two_factor_auth_enabled": ("false", "bool", "Enable two-factor authentication"),
        "api_token_lifetime": ("24", "int", "API token lifetime in hours"),
        "rate_limiting_enabled": ("true", "bool", "Enable rate limiting"),
        "rate_limit_requests": ("100", "int", "Max requests per minute"),
        "allowed_origins": ("https://www.avsshield.com,https://avsshield.com", "string", "Comma-separated allowed CORS origins"),
    },
    "logging": {
        "log_level": ("INFO", "string", "Log level (DEBUG, INFO, WARNING, ERROR, CRITICAL)"),
        "log_retention_days": ("30", "int", "Log retention in days"),
        "max_log_size_mb": ("10", "int", "Maximum log file size in MB"),
        "log_rotation_enabled": ("true", "bool", "Enable log rotation"),
    },
    "backup": {
        "database_backup_enabled": ("false", "bool", "Enable database backups"),
        "database_backup_interval": ("24", "int", "Database backup interval in hours"),
        "storage_backup_enabled": ("false", "bool", "Enable storage backups"),
        "storage_backup_interval": ("24", "int", "Storage backup interval in hours"),
        "config_backup_enabled": ("false", "bool", "Enable configuration backups"),
        "config_backup_interval": ("168", "int", "Config backup interval in hours"),
    },
    "feature_flags": {
        "avs_pc_optimizer_enabled": ("true", "bool", "AVS AI Shield : Security & PC Intelligence"),
        "avs_antivirus_enabled": ("false", "bool", "AVS AI Shield Antivirus"),
        "avs_vpn_enabled": ("false", "bool", "AVS AI Shield VPN"),
        "avs_driver_updater_enabled": ("false", "bool", "AVS AI Shield Driver Updater"),
        "avs_password_manager_enabled": ("false", "bool", "AVS AI Shield Password Manager"),
        "avs_mobile_security_enabled": ("false", "bool", "AVS AI Shield Mobile Security"),
    },
}

SETTING_CATEGORIES = list(SETTING_DEFAULTS.keys())


def seed_settings(session: Session) -> int:
    inserted = 0
    for category, keys in SETTING_DEFAULTS.items():
        for key, (default_value, value_type, description) in keys.items():
            existing = session.execute(
                select(Setting).where(Setting.category == category, Setting.key == key)
            ).scalar_one_or_none()
            if existing is None:
                session.add(Setting(
                    category=category, key=key, value=default_value,
                    value_type=value_type, description=description,
                ))
                inserted += 1
    if inserted:
        session.commit()
    return inserted


def _cast_value(value: str | None, value_type: str) -> Any:
    if value is None:
        return None
    if value_type == "int":
        try:
            return int(value)
        except ValueError:
            return 0
    if value_type == "bool":
        return value.lower() in ("true", "1", "yes", "on")
    if value_type == "json":
        import json
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return None
    return value


def get_all_settings(session: Session) -> dict[str, dict[str, Any]]:
    seed_settings(session)
    rows = session.execute(select(Setting).order_by(Setting.category, Setting.key)).scalars().all()
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.category not in result:
            result[row.category] = {}
        result[row.category][row.key] = {
            "value": _cast_value(row.value, row.value_type),
            "value_type": row.value_type,
            "description": row.description,
        }
    return result


def get_settings_by_category(session: Session, category: str) -> dict[str, Any]:
    if category not in SETTING_DEFAULTS:
        raise ValueError(f"Unknown settings category: {category}")
    seed_settings(session)
    rows = session.execute(
        select(Setting).where(Setting.category == category).order_by(Setting.key)
    ).scalars().all()
    result: dict[str, Any] = {}
    for row in rows:
        result[row.key] = {
            "value": _cast_value(row.value, row.value_type),
            "value_type": row.value_type,
            "description": row.description,
        }
    return result


def update_settings_by_category(
    session: Session,
    category: str,
    updates: dict[str, str],
) -> dict[str, Any]:
    if category not in SETTING_DEFAULTS:
        raise ValueError(f"Unknown settings category: {category}")
    seed_settings(session)
    changed: list[str] = []
    for key, new_value in updates.items():
        row = session.execute(
            select(Setting).where(Setting.category == category, Setting.key == key)
        ).scalar_one_or_none()
        if row is None:
            raise ValueError(f"Unknown setting key: {category}.{key}")
        if row.value != new_value:
            row.value = new_value
            changed.append(f"{category}.{key}")
    if changed:
        log = AuditLog(
            action="settings.update",
            entity_type="settings",
            entity_id=category,
            description=f"Updated settings: {', '.join(changed)}",
        )
        session.add(log)
        session.commit()
    return {
        "success": True,
        "category": category,
        "changed": changed,
        "message": f"Updated {len(changed)} setting(s)" if changed else "No changes",
    }


def get_public_branding(session: Session) -> dict[str, Any]:
    seed_settings(session)
    branding = get_settings_by_category(session, "branding")
    general = get_settings_by_category(session, "general")
    return {
        "brand_name": general.get("brand_name", {}).get("value", "AVS"),
        "company_name": general.get("company_name", {}).get("value", ""),
        "logo_url": branding.get("logo_url", {}).get("value", ""),
        "favicon_url": branding.get("favicon_url", {}).get("value", ""),
        "footer_text": branding.get("footer_text", {}).get("value", ""),
        "copyright": branding.get("copyright", {}).get("value", ""),
        "website": general.get("website", {}).get("value", ""),
        "support_email": general.get("support_email", {}).get("value", ""),
        "support_url": general.get("support_url", {}).get("value", ""),
        "contact_phone": general.get("contact_phone", {}).get("value", ""),
        "company_address": branding.get("company_address", {}).get("value", ""),
        "time_zone": general.get("time_zone", {}).get("value", "UTC"),
        "default_language": general.get("default_language", {}).get("value", "en"),
    }


def get_public_defaults(session: Session) -> dict[str, Any]:
    seed_settings(session)
    license_defaults = get_settings_by_category(session, "license_defaults")
    product_defaults = get_settings_by_category(session, "product_defaults")
    update_settings = get_settings_by_category(session, "update")
    return {
        "license_defaults": {k: v["value"] for k, v in license_defaults.items()},
        "product_defaults": {k: v["value"] for k, v in product_defaults.items()},
        "update": {k: v["value"] for k, v in update_settings.items()},
    }


def get_feature_flags(session: Session) -> dict[str, bool]:
    seed_settings(session)
    flags = get_settings_by_category(session, "feature_flags")
    return {k: v["value"] for k, v in flags.items()}


def test_email_config(session: Session) -> dict[str, Any]:
    email_settings = get_settings_by_category(session, "email")
    host = email_settings.get("smtp_host", {}).get("value", "")
    port = email_settings.get("smtp_port", {}).get("value", 587)
    username = email_settings.get("smtp_username", {}).get("value", "")
    sender = email_settings.get("smtp_sender_address", {}).get("value", "")
    issues: list[str] = []
    if not host:
        issues.append("SMTP host is not configured")
    if not username:
        issues.append("SMTP username is not configured")
    if not sender:
        issues.append("Sender address is not configured")
    if issues:
        return {"configured": False, "issues": issues, "message": "Email not fully configured: " + "; ".join(issues)}
    return {
        "configured": True, "host": host, "port": port,
        "username": username, "sender": sender,
        "message": f"SMTP configuration looks valid (host={host}, port={port}).",
    }


def test_storage_connection_db(session: Session) -> dict[str, Any]:
    storage = get_settings_by_category(session, "storage")
    backend = storage.get("backend", {}).get("value", "local")
    if backend == "local":
        import os
        path = storage.get("local_path", {}).get("value", "")
        exists = os.path.isdir(path) if path else False
        writable = False
        if exists:
            try:
                test_file = os.path.join(path, ".avs_test")
                with open(test_file, "w") as f:
                    f.write("test")
                os.remove(test_file)
                writable = True
            except (OSError, PermissionError):
                writable = False
        return {"backend": "local", "connected": exists, "writable": writable, "path": path,
                "message": "Directory accessible and writable" if writable else "Directory not accessible or not writable"}
    if backend in ("s3", "r2"):
        access_key = storage.get("s3_access_key", {}).get("value", "")
        secret_key = storage.get("s3_secret_key", {}).get("value", "")
        bucket = storage.get("s3_bucket", {}).get("value", "")
        if not access_key or not secret_key or not bucket:
            return {"backend": backend, "connected": False,
                    "message": "S3/R2 not fully configured (missing access key, secret key, or bucket)"}
        return {"backend": backend, "connected": True, "bucket": bucket,
                "region": storage.get("s3_region", {}).get("value", "us-east-1"),
                "message": f"Configuration present for bucket '{bucket}'"}
    if backend == "azure":
        conn_str = storage.get("azure_connection_string", {}).get("value", "")
        container = storage.get("azure_container", {}).get("value", "")
        if not conn_str or not container:
            return {"backend": "azure", "connected": False,
                    "message": "Azure Blob not fully configured"}
        return {"backend": "azure", "connected": True, "container": container,
                "message": f"Configuration present for container '{container}'"}
    if backend == "gcs":
        bucket = storage.get("gcs_bucket", {}).get("value", "")
        project = storage.get("gcs_project_id", {}).get("value", "")
        if not bucket or not project:
            return {"backend": "gcs", "connected": False,
                    "message": "GCS not fully configured"}
        return {"backend": "gcs", "connected": True, "bucket": bucket, "project": project,
                "message": f"Configuration present for bucket '{bucket}'"}
    return {"backend": backend, "connected": False, "message": f"Unknown storage backend: {backend}"}


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 1: Customer Management — Extended Admin APIs
# ══════════════════════════════════════════════════════════════════════════════


def update_customer(
    session: Session,
    customer_id: str,
    *,
    first_name: str | None = None,
    last_name: str | None = None,
    email: str | None = None,
    phone_number: str | None = None,
    country: str | None = None,
    account_status: str | None = None,
    marketing_email_consent: bool | None = None,
    marketing_sms_consent: bool | None = None,
) -> dict[str, Any] | None:
    """Update customer profile fields. Only non-None fields are changed."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None

    changes: dict[str, Any] = {}
    if first_name is not None and first_name != acct.first_name:
        changes["first_name"] = {"old": acct.first_name, "new": first_name}
        acct.first_name = first_name
    if last_name is not None and last_name != acct.last_name:
        changes["last_name"] = {"old": acct.last_name, "new": last_name}
        acct.last_name = last_name
    if email is not None and email != acct.email:
        existing = session.execute(
            select(CustomerAccount).where(
                CustomerAccount.email == email, CustomerAccount.id != customer_id
            )
        ).scalar_one_or_none()
        if existing:
            raise ValueError(f"Email '{email}' is already in use by another customer")
        changes["email"] = {"old": acct.email, "new": email}
        acct.email = email
    if phone_number is not None and phone_number != acct.phone_number:
        existing = session.execute(
            select(CustomerAccount).where(
                CustomerAccount.phone_number == phone_number, CustomerAccount.id != customer_id
            )
        ).scalar_one_or_none()
        if existing:
            raise ValueError(f"Phone '{phone_number}' is already in use by another customer")
        changes["phone_number"] = {"old": acct.phone_number, "new": phone_number}
        acct.phone_number = phone_number
    if country is not None and country != acct.country:
        changes["country"] = {"old": acct.country, "new": country}
        acct.country = country
    if account_status is not None and account_status != acct.account_status:
        changes["account_status"] = {"old": acct.account_status, "new": account_status}
        acct.account_status = account_status
    if marketing_email_consent is not None and marketing_email_consent != acct.marketing_email_consent:
        changes["marketing_email_consent"] = {"old": acct.marketing_email_consent, "new": marketing_email_consent}
        acct.marketing_email_consent = marketing_email_consent
    if marketing_sms_consent is not None and marketing_sms_consent != acct.marketing_sms_consent:
        changes["marketing_sms_consent"] = {"old": acct.marketing_sms_consent, "new": marketing_sms_consent}
        acct.marketing_sms_consent = marketing_sms_consent

    if not changes:
        return {"success": True, "customer_id": customer_id, "changes": {}, "message": "No changes"}

    _create_admin_audit_log(
        session, action="admin.customer.update",
        description=f"Admin updated customer {acct.email}: {', '.join(changes.keys())}",
        entity_type="customer", entity_id=customer_id,
        metadata={"changes": changes},
    )
    session.commit()
    return {"success": True, "customer_id": customer_id, "changes": changes, "message": f"Updated {len(changes)} field(s)"}


def suspend_customer(session: Session, customer_id: str, reason: str = "") -> dict[str, Any] | None:
    """Suspend a customer account. Sets status to SUSPENDED."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    if acct.account_status == "DELETED":
        raise ValueError("Cannot suspend a deleted customer")
    old_status = acct.account_status
    acct.account_status = "SUSPENDED"
    session.flush()
    _create_admin_audit_log(
        session, action="admin.customer.suspend",
        description=f"Admin suspended customer {acct.email}" + (f": {reason}" if reason else ""),
        entity_type="customer", entity_id=customer_id,
        metadata={"old_status": old_status, "new_status": "SUSPENDED", "reason": reason},
    )
    session.commit()
    return {"success": True, "customer_id": customer_id, "status": "SUSPENDED"}


def activate_customer(session: Session, customer_id: str) -> dict[str, Any] | None:
    """Activate a customer account. Sets status to ACTIVE."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    old_status = acct.account_status
    acct.account_status = "ACTIVE"
    acct.failed_login_attempts = 0
    acct.account_locked_until = None
    session.flush()
    _create_admin_audit_log(
        session, action="admin.customer.activate",
        description=f"Admin activated customer {acct.email}",
        entity_type="customer", entity_id=customer_id,
        metadata={"old_status": old_status, "new_status": "ACTIVE"},
    )
    session.commit()
    return {"success": True, "customer_id": customer_id, "status": "ACTIVE"}


def delete_customer(session: Session, customer_id: str, reason: str = "") -> dict[str, Any] | None:
    """Soft-delete a customer account. Sets status to DELETED and deleted_at timestamp."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    if acct.account_status == "DELETED":
        raise ValueError("Customer is already deleted")
    old_status = acct.account_status
    acct.account_status = "DELETED"
    acct.deleted_at = datetime.now(timezone.utc)
    session.flush()
    _create_admin_audit_log(
        session, action="admin.customer.delete",
        description=f"Admin soft-deleted customer {acct.email}" + (f": {reason}" if reason else ""),
        entity_type="customer", entity_id=customer_id,
        metadata={"old_status": old_status, "reason": reason},
    )
    session.commit()
    return {"success": True, "customer_id": customer_id, "status": "DELETED"}


def hard_delete_customer(session: Session, customer_id: str, reason: str = "") -> dict[str, Any] | None:
    """Permanently delete a customer and all related records from the system.
    This cannot be undone. Cascades to entitlements, licenses, devices, notes, subscriptions, orders.
    Uses raw SQL DELETE to let the database handle FK cascades directly, avoiding ORM
    relationship nullification issues on non-nullable FKs.
    """
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    email = acct.email
    # Log audit entry BEFORE deleting (so entity_id is recorded)
    _create_admin_audit_log(
        session, action="admin.customer.hard_delete",
        description=f"Admin permanently deleted customer {email}" + (f": {reason}" if reason else ""),
        entity_type="customer", entity_id=customer_id,
        metadata={"reason": reason, "hard_delete": True},
    )
    session.flush()  # ensure audit log is written before the delete
    # Expire the loaded acct so ORM doesn't try to manage its relationships
    session.expunge(acct)
    # Raw SQL DELETE — database-level ON DELETE CASCADE handles all related records
    from sqlalchemy import delete as sa_delete
    session.execute(sa_delete(CustomerAccount).where(CustomerAccount.id == customer_id))
    session.commit()
    return {"success": True, "customer_id": customer_id, "status": "PERMANENTLY_DELETED"}


def restore_customer(session: Session, customer_id: str) -> dict[str, Any] | None:
    """Restore a soft-deleted customer account."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    if acct.account_status != "DELETED":
        raise ValueError("Customer is not deleted")
    acct.account_status = "ACTIVE"
    acct.deleted_at = None
    session.flush()
    _create_admin_audit_log(
        session, action="admin.customer.restore",
        description=f"Admin restored customer {acct.email}",
        entity_type="customer", entity_id=customer_id,
        metadata={"new_status": "ACTIVE"},
    )
    session.commit()
    return {"success": True, "customer_id": customer_id, "status": "ACTIVE"}


def get_customer_audit_history(session: Session, customer_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """Get audit log entries for a specific customer."""
    entries = session.execute(
        select(AuditLog).where(
            AuditLog.entity_id == customer_id,
        ).order_by(AuditLog.timestamp.desc()).limit(limit)
    ).scalars().all()
    return [
        {
            "id": e.id,
            "timestamp": _ensure_aware(e.timestamp).isoformat() if e.timestamp else None,
            "action": e.action,
            "description": e.description,
            "performed_by": e.performed_by,
            "entity_type": e.entity_type,
            "entity_id": e.entity_id,
        }
        for e in entries
    ]


def get_customer_subscriptions(session: Session, customer_id: str) -> list[dict[str, Any]] | None:
    """Get all subscriptions for a customer."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    subs = session.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id
        ).order_by(CustomerSubscription.created_at.desc())
    ).scalars().all()
    return [
        {
            "id": s.id,
            "uuid": s.uuid,
            "plan": s.plan,
            "status": s.status,
            "started_at": _ensure_aware(s.started_at).isoformat() if s.started_at else None,
            "expires_at": _ensure_aware(s.expires_at).isoformat() if s.expires_at else None,
            "ended_at": _ensure_aware(s.ended_at).isoformat() if s.ended_at else None,
            "upgrade_reason": s.upgrade_reason,
            "created_at": _ensure_aware(s.created_at).isoformat() if s.created_at else None,
        }
        for s in subs
    ]


def get_customer_orders(session: Session, customer_id: str) -> list[dict[str, Any]] | None:
    """Get all orders for a customer."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        return None
    from app.models.order import Order
    orders = session.execute(
        select(Order).where(Order.customer_id == customer_id)
        .order_by(Order.created_at.desc())
    ).scalars().all()
    return [_order_to_dict(o) for o in orders]


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 2: License Management — Extended Admin APIs
# ══════════════════════════════════════════════════════════════════════════════


def generate_license(
    session: Session,
    customer_id: str,
    product_id: int,
    *,
    edition: str = "PROFESSIONAL",
    activation_type: str = "LIFETIME",
    issuance_type: str = "MANUAL_ADMIN",
    duration_days: int | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Generate a new license for a customer from admin panel.

    Creates entitlement + license in a single transaction.
    """
    from app.customer.license_service import LicenseService
    from app.models.customer_entitlement import (
        CustomerEntitlement, Edition, EntitlementSource,
        EntitlementStatus, ActivationType,
    )
    from app.models.entitlement_license import LicenseIssuanceType

    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        raise ValueError(f"Customer {customer_id} not found")

    product = session.get(Product, product_id)
    if product is None:
        raise ValueError(f"Product {product_id} not found")

    expires_at = None
    if duration_days is not None and duration_days > 0:
        expires_at = datetime.now(timezone.utc) + timedelta(days=duration_days)

    existing_ent = session.execute(
        select(CustomerEntitlement).where(
            CustomerEntitlement.customer_id == customer_id,
            CustomerEntitlement.product_id == product_id,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if existing_ent is None:
        entitlement = CustomerEntitlement(
            customer_id=customer_id,
            product_id=product_id,
            edition=edition,
            status=EntitlementStatus.ACTIVE.value,
            source=EntitlementSource.ADMIN.value,
            activation_type=activation_type,
            valid_from=datetime.now(timezone.utc),
            valid_until=expires_at,
        )
        session.add(entitlement)
        session.flush()
    else:
        existing_ent.edition = edition
        existing_ent.activation_type = activation_type
        existing_ent.valid_until = expires_at
        session.flush()
        entitlement = existing_ent

    license_result = LicenseService.issueLicense(session, customer_id, product.internal_code)
    license_uuid = license_result.get("license", {}).get("uuid")
    db_license = None
    if license_uuid:
        db_license = session.execute(
            select(EntitlementLicense).where(EntitlementLicense.uuid == license_uuid)
        ).scalar_one_or_none()

    # Override issuance_type if a license was created or exists
    if db_license is not None:
        db_license.issuance_type = issuance_type
        session.flush()

    _create_admin_audit_log(
        session, action="admin.license.generate",
        description=f"Admin generated license for {acct.email}, product={product.name}",
        entity_type="license", entity_id=str(db_license.id) if db_license else "",
        metadata={"customer_id": customer_id, "product_id": product_id, "edition": edition,
                  "activation_type": activation_type, "issuance_type": issuance_type,
                  "duration_days": duration_days, "notes": notes},
    )
    session.commit()
    return {
        "success": True,
        "customer_id": customer_id,
        "license": license_result.get("license"),
        "license_id": db_license.id if db_license else None,
        "issued": license_result.get("issued", False),
    }


def suspend_license(session: Session, license_id: int, reason: str = "") -> dict[str, Any]:
    """Suspend a license. Sets status to SUSPENDED."""
    lic = session.get(EntitlementLicense, license_id)
    if lic is None:
        raise ValueError(f"License {license_id} not found")
    if lic.status == LicenseStatus.REVOKED.value:
        raise ValueError("Cannot suspend a revoked license")
    old_status = lic.status
    lic.status = LicenseStatus.SUSPENDED.value
    session.flush()
    _create_admin_audit_log(
        session, action="admin.license.suspend",
        description=f"Admin suspended license {lic.license_key}" + (f": {reason}" if reason else ""),
        entity_type="license", entity_id=str(license_id),
        license_=lic,
        metadata={"old_status": old_status, "reason": reason},
    )
    session.commit()
    return {"success": True, "license_id": license_id, "status": "SUSPENDED"}


def resume_license(session: Session, license_id: int) -> dict[str, Any]:
    """Resume a suspended license. Sets status back to ACTIVE."""
    lic = session.get(EntitlementLicense, license_id)
    if lic is None:
        raise ValueError(f"License {license_id} not found")
    if lic.status != LicenseStatus.SUSPENDED.value:
        raise ValueError("Can only resume a suspended license")
    lic.status = LicenseStatus.ACTIVE.value
    session.flush()
    _create_admin_audit_log(
        session, action="admin.license.resume",
        description=f"Admin resumed license {lic.license_key}",
        entity_type="license", entity_id=str(license_id),
        license_=lic,
        metadata={"old_status": "SUSPENDED", "new_status": "ACTIVE"},
    )
    session.commit()
    return {"success": True, "license_id": license_id, "status": "ACTIVE"}


def revoke_license(session: Session, license_id: int, reason: str = "") -> dict[str, Any]:
    """Revoke a license. Sets status to REVOKED."""
    lic = session.get(EntitlementLicense, license_id)
    if lic is None:
        raise ValueError(f"License {license_id} not found")
    old_status = lic.status
    lic.status = LicenseStatus.REVOKED.value
    session.flush()
    _create_admin_audit_log(
        session, action="admin.license.revoke",
        description=f"Admin revoked license {lic.license_key}" + (f": {reason}" if reason else ""),
        entity_type="license", entity_id=str(license_id),
        license_=lic,
        metadata={"old_status": old_status, "reason": reason},
    )
    session.commit()
    return {"success": True, "license_id": license_id, "status": "REVOKED"}


def delete_license(session: Session, license_id: int) -> dict[str, Any]:
    """Delete a license (hard delete). Use with caution."""
    lic = session.get(EntitlementLicense, license_id)
    if lic is None:
        raise ValueError(f"License {license_id} not found")
    license_key = lic.license_key
    session.delete(lic)
    session.flush()
    _create_admin_audit_log(
        session, action="admin.license.delete",
        description=f"Admin deleted license {license_key}",
        entity_type="license", entity_id=str(license_id),
        metadata={"license_key": license_key},
    )
    session.commit()
    return {"success": True, "license_id": license_id, "deleted": True}


def refresh_license(session: Session, license_id: int) -> dict[str, Any]:
    """Refresh a license — updates last_refreshed_at and re-signs."""
    from app.customer.license_signer import LicenseSigner
    from app.customer.license_service import _build_license_payload

    lic = session.get(EntitlementLicense, license_id)
    if lic is None:
        raise ValueError(f"License {license_id} not found")
    now = datetime.now(timezone.utc)
    lic.last_refreshed_at = now
    signer = LicenseSigner()
    lic.signature = signer.sign(_build_license_payload(lic))
    session.flush()
    _create_admin_audit_log(
        session, action="admin.license.refresh",
        description=f"Admin refreshed license {lic.license_key}",
        entity_type="license", entity_id=str(license_id),
        license_=lic,
    )
    session.commit()
    return {"success": True, "license_id": license_id, "last_refreshed_at": _ensure_aware(now).isoformat()}


def regenerate_license(session: Session, license_id: int) -> dict[str, Any]:
    """Regenerate a license — revokes old one and issues a new one."""
    from app.customer.license_service import LicenseService

    lic = session.get(EntitlementLicense, license_id)
    if lic is None:
        raise ValueError(f"License {license_id} not found")
    old_key = lic.license_key
    result = LicenseService.reissue(session, license_id)
    _create_admin_audit_log(
        session, action="admin.license.regenerate",
        description=f"Admin regenerated license (old: {old_key} → new: {result.get('license_key', '')})",
        entity_type="license", entity_id=str(result.get("id", "")),
        license_=lic,
        metadata={"old_license_key": old_key, "new_license_id": result.get("id")},
    )
    session.commit()
    return {"success": True, "old_key": old_key, "license": result}


def change_license_expiry(session: Session, license_id: int, expires_at: datetime | None) -> dict[str, Any]:
    """Change the expiration date of a license. Pass None for lifetime."""
    lic = session.get(EntitlementLicense, license_id)
    if lic is None:
        raise ValueError(f"License {license_id} not found")
    old_expires = _ensure_aware(lic.expires_at).isoformat() if lic.expires_at else None
    lic.expires_at = expires_at
    session.flush()
    _create_admin_audit_log(
        session, action="admin.license.change_expiry",
        description=f"Admin changed license {lic.license_key} expiry",
        entity_type="license", entity_id=str(license_id),
        license_=lic,
        metadata={"old_expires_at": old_expires,
                  "new_expires_at": _ensure_aware(expires_at).isoformat() if expires_at else None},
    )
    session.commit()
    return {"success": True, "license_id": license_id,
            "expires_at": _ensure_aware(lic.expires_at).isoformat() if lic.expires_at else None}


def extend_license(session: Session, license_id: int, days: int) -> dict[str, Any]:
    """Extend a license's expiration by N days."""
    lic = session.get(EntitlementLicense, license_id)
    if lic is None:
        raise ValueError(f"License {license_id} not found")
    old_expires = lic.expires_at
    base = old_expires if old_expires and _ensure_aware(old_expires) > datetime.now(timezone.utc) else datetime.now(timezone.utc)
    new_expires = base + timedelta(days=days)
    lic.expires_at = new_expires
    session.flush()
    _create_admin_audit_log(
        session, action="admin.license.extend",
        description=f"Admin extended license {lic.license_key} by {days} days",
        entity_type="license", entity_id=str(license_id),
        license_=lic,
        metadata={"old_expires_at": _ensure_aware(old_expires).isoformat() if old_expires else None,
                  "new_expires_at": _ensure_aware(new_expires).isoformat(),
                  "days_added": days},
    )
    session.commit()
    return {"success": True, "license_id": license_id,
            "expires_at": _ensure_aware(new_expires).isoformat()}


def shorten_license(session: Session, license_id: int, days: int) -> dict[str, Any]:
    """Shorten a license's expiration by N days."""
    lic = session.get(EntitlementLicense, license_id)
    if lic is None:
        raise ValueError(f"License {license_id} not found")
    if lic.expires_at is None:
        raise ValueError("Cannot shorten a lifetime license")
    old_expires = lic.expires_at
    new_expires = _ensure_aware(old_expires) - timedelta(days=days)
    if new_expires < datetime.now(timezone.utc):
        raise ValueError("New expiration date would be in the past")
    lic.expires_at = new_expires
    session.flush()
    _create_admin_audit_log(
        session, action="admin.license.shorten",
        description=f"Admin shortened license {lic.license_key} by {days} days",
        entity_type="license", entity_id=str(license_id),
        license_=lic,
        metadata={"old_expires_at": _ensure_aware(old_expires).isoformat(),
                  "new_expires_at": _ensure_aware(new_expires).isoformat(),
                  "days_removed": days},
    )
    session.commit()
    return {"success": True, "license_id": license_id,
            "expires_at": _ensure_aware(new_expires).isoformat()}


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 3: Subscription Management — Extended Admin APIs
# ══════════════════════════════════════════════════════════════════════════════


def downgrade_to_free(session: Session, customer_id: str, reason: str = "admin_downgrade") -> dict[str, Any]:
    """Downgrade a customer from PROFESSIONAL to FREE."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        raise ValueError(f"Customer {customer_id} not found")

    current_sub = session.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if current_sub is None:
        raise ValueError("No active subscription found")
    if current_sub.plan == SubscriptionPlan.FREE.value:
        raise ValueError("Customer is already on FREE plan")

    current_sub.status = SubscriptionStatus.CANCELLED.value
    current_sub.ended_at = datetime.now(timezone.utc)
    current_sub.upgrade_reason = reason
    session.flush()

    new_sub = CustomerSubscription(
        customer_id=customer_id,
        plan=SubscriptionPlan.FREE.value,
        status=SubscriptionStatus.ACTIVE.value,
    )
    session.add(new_sub)
    session.flush()

    active_lic = session.execute(
        select(EntitlementLicense).where(
            EntitlementLicense.customer_id == customer_id,
            EntitlementLicense.status == LicenseStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()
    if active_lic:
        active_lic.status = LicenseStatus.REVOKED.value

    _create_admin_audit_log(
        session, action="admin.subscription.downgrade",
        description=f"Admin downgraded customer {acct.email} to FREE",
        entity_type="subscription", entity_id=str(new_sub.id),
        metadata={"customer_id": customer_id, "reason": reason,
                  "old_sub_id": current_sub.id, "new_sub_id": new_sub.id},
    )
    session.commit()
    return {"success": True, "customer_id": customer_id, "plan": "FREE", "subscription_id": new_sub.id}


def renew_subscription(session: Session, customer_id: str, duration_days: int = 365) -> dict[str, Any]:
    """Renew a customer's subscription by extending the expiration date."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        raise ValueError(f"Customer {customer_id} not found")

    sub = session.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if sub is None:
        raise ValueError("No active subscription found")
    if sub.plan == SubscriptionPlan.FREE.value:
        raise ValueError("Cannot renew a FREE subscription")

    old_expires = sub.expires_at
    base = old_expires if old_expires and _ensure_aware(old_expires) > datetime.now(timezone.utc) else datetime.now(timezone.utc)
    new_expires = base + timedelta(days=duration_days)
    sub.expires_at = new_expires
    session.flush()

    _create_admin_audit_log(
        session, action="admin.subscription.renew",
        description=f"Admin renewed subscription for {acct.email} by {duration_days} days",
        entity_type="subscription", entity_id=str(sub.id),
        metadata={"customer_id": customer_id, "days": duration_days,
                  "old_expires_at": _ensure_aware(old_expires).isoformat() if old_expires else None,
                  "new_expires_at": _ensure_aware(new_expires).isoformat()},
    )
    session.commit()
    return {"success": True, "customer_id": customer_id, "subscription_id": sub.id,
            "expires_at": _ensure_aware(new_expires).isoformat()}


def extend_subscription(session: Session, customer_id: str, days: int) -> dict[str, Any]:
    """Extend a subscription's expiration by N days."""
    return renew_subscription(session, customer_id, days)


def expire_subscription(session: Session, customer_id: str) -> dict[str, Any]:
    """Force-expire a customer's subscription immediately."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        raise ValueError(f"Customer {customer_id} not found")

    sub = session.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if sub is None:
        raise ValueError("No active subscription found")

    old_status = sub.status
    sub.status = SubscriptionStatus.EXPIRED.value
    sub.ended_at = datetime.now(timezone.utc)
    sub.expires_at = datetime.now(timezone.utc)
    session.flush()

    _create_admin_audit_log(
        session, action="admin.subscription.expire",
        description=f"Admin expired subscription for {acct.email}",
        entity_type="subscription", entity_id=str(sub.id),
        metadata={"customer_id": customer_id, "old_status": old_status},
    )
    session.commit()

    # Notify the customer their subscription has ended
    from app.customer.email_service import send_subscription_expiration
    send_subscription_expiration(
        acct.email, acct.first_name,
        plan=sub.plan,
        expires_at=datetime.now(timezone.utc).strftime("%B %d, %Y"),
    )
    return {"success": True, "customer_id": customer_id, "subscription_id": sub.id, "status": "EXPIRED"}


def cancel_subscription(session: Session, customer_id: str, reason: str = "") -> dict[str, Any]:
    """Cancel a customer's subscription."""
    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        raise ValueError(f"Customer {customer_id} not found")

    sub = session.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if sub is None:
        raise ValueError("No active subscription found")

    old_status = sub.status
    sub.status = SubscriptionStatus.CANCELLED.value
    sub.ended_at = datetime.now(timezone.utc)
    sub.upgrade_reason = reason or "admin_cancel"
    session.flush()

    _create_admin_audit_log(
        session, action="admin.subscription.cancel",
        description=f"Admin cancelled subscription for {acct.email}" + (f": {reason}" if reason else ""),
        entity_type="subscription", entity_id=str(sub.id),
        metadata={"customer_id": customer_id, "old_status": old_status, "reason": reason},
    )
    session.commit()
    return {"success": True, "customer_id": customer_id, "subscription_id": sub.id, "status": "CANCELLED"}


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 4: Orders — Admin APIs
# ══════════════════════════════════════════════════════════════════════════════


def _order_to_dict(o: "Order") -> dict[str, Any]:
    return {
        "id": o.id,
        "uuid": o.uuid,
        "customer_id": o.customer_id,
        "customer_email": o.customer.email if o.customer else None,
        "customer_name": f"{o.customer.first_name} {o.customer.last_name}" if o.customer else None,
        "product_id": o.product_id,
        "product_name": o.product.name if o.product else None,
        "subscription_id": o.subscription_id,
        "license_id": o.license_id,
        "amount": float(o.amount),
        "currency": o.currency,
        "payment_provider": o.payment_provider,
        "transaction_id": o.transaction_id,
        "status": o.status,
        "purchase_date": _ensure_aware(o.purchase_date).isoformat() if o.purchase_date else None,
        "renewal_date": _ensure_aware(o.renewal_date).isoformat() if o.renewal_date else None,
        "invoice_number": o.invoice_number,
        "invoice_url": o.invoice_url,
        "notes": o.notes,
        "license_generated": o.license_generated,
        "subscription_created": o.subscription_created,
        "created_at": _ensure_aware(o.created_at).isoformat() if o.created_at else None,
        "updated_at": _ensure_aware(o.updated_at).isoformat() if o.updated_at else None,
    }


def list_orders(
    session: Session,
    *,
    search: str | None = None,
    status: str | None = None,
    customer_id: str | None = None,
    product_id: int | None = None,
    limit: int = 25,
    offset: int = 0,
) -> dict[str, Any]:
    """List orders with optional filters."""
    from app.models.order import Order

    query = select(Order).join(CustomerAccount, Order.customer_id == CustomerAccount.id)
    count_query = select(sa_func.count()).select_from(Order)

    if search:
        pattern = f"%{search}%"
        query = query.where(
            or_(
                CustomerAccount.email.ilike(pattern),
                CustomerAccount.first_name.ilike(pattern),
                CustomerAccount.last_name.ilike(pattern),
                Order.invoice_number.ilike(pattern),
                Order.transaction_id.ilike(pattern),
                Order.uuid.ilike(pattern),
            )
        )
        count_query = count_query.where(
            Order.id.in_(
                select(Order.id).join(CustomerAccount, Order.customer_id == CustomerAccount.id).where(
                    or_(
                        CustomerAccount.email.ilike(pattern),
                        CustomerAccount.first_name.ilike(pattern),
                        CustomerAccount.last_name.ilike(pattern),
                        Order.invoice_number.ilike(pattern),
                        Order.transaction_id.ilike(pattern),
                        Order.uuid.ilike(pattern),
                    )
                )
            )
        )

    if status:
        query = query.where(Order.status == status.upper())
        count_query = count_query.where(Order.status == status.upper())
    if customer_id:
        query = query.where(Order.customer_id == customer_id)
        count_query = count_query.where(Order.customer_id == customer_id)
    if product_id:
        query = query.where(Order.product_id == product_id)
        count_query = count_query.where(Order.product_id == product_id)

    total = session.execute(count_query).scalar_one()
    orders = session.execute(
        query.order_by(Order.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()

    return {"items": [_order_to_dict(o) for o in orders], "total": total, "limit": limit, "offset": offset}


def get_order(session: Session, order_id: int) -> dict[str, Any] | None:
    """Get a single order by ID."""
    from app.models.order import Order
    o = session.get(Order, order_id)
    if o is None:
        return None
    return _order_to_dict(o)


def create_manual_order(
    session: Session,
    customer_id: str,
    product_id: int,
    *,
    amount: float = 0.0,
    currency: str = "USD",
    notes: str = "",
    generate_license: bool = True,
    duration_days: int | None = None,
) -> dict[str, Any]:
    """Create a manual order from admin panel. Optionally generates license."""
    from app.models.order import Order, OrderStatus, PaymentProvider

    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        raise ValueError(f"Customer {customer_id} not found")
    product = session.get(Product, product_id)
    if product is None:
        raise ValueError(f"Product {product_id} not found")

    invoice_num = f"INV-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(4).upper()}"

    order = Order(
        customer_id=customer_id,
        product_id=product_id,
        amount=amount,
        currency=currency,
        payment_provider=PaymentProvider.MANUAL.value,
        status=OrderStatus.COMPLETED.value,
        invoice_number=invoice_num,
        notes=notes,
        purchase_date=datetime.now(timezone.utc),
    )
    session.add(order)
    session.flush()

    license_data = None
    if generate_license:
        try:
            result = generate_license(
                session, customer_id, product_id,
                duration_days=duration_days,
            )
            license_data = result.get("license")
            order.license_generated = True
            if result.get("license_id"):
                order.license_id = result["license_id"]
            session.flush()
        except Exception:
            pass

    _create_admin_audit_log(
        session, action="admin.order.create_manual",
        description=f"Admin created manual order for {acct.email}, product={product.name}",
        entity_type="order", entity_id=str(order.id),
        metadata={"customer_id": customer_id, "product_id": product_id, "amount": amount,
                  "generate_license": generate_license},
    )
    session.commit()
    return {"success": True, "order": _order_to_dict(order), "license": license_data}


def refund_order(session: Session, order_id: int, reason: str = "") -> dict[str, Any]:
    """Refund an order. Sets status to REFUNDED."""
    from app.models.order import Order, OrderStatus

    o = session.get(Order, order_id)
    if o is None:
        raise ValueError(f"Order {order_id} not found")
    if o.status == OrderStatus.REFUNDED.value:
        raise ValueError("Order is already refunded")
    old_status = o.status
    o.status = OrderStatus.REFUNDED.value
    o.notes = (o.notes or "") + f"\n[REFUND] {reason}" if reason else o.notes
    session.flush()
    _create_admin_audit_log(
        session, action="admin.order.refund",
        description=f"Admin refunded order {o.invoice_number}" + (f": {reason}" if reason else ""),
        entity_type="order", entity_id=str(order_id),
        metadata={"old_status": old_status, "reason": reason},
    )
    # A refunded paid order must remove paid access — otherwise the
    # customer keeps PRO subscription, entitlement, and license for free.
    if o.customer_id and old_status == OrderStatus.COMPLETED.value:
        from app.customer.subscription_service import downgrade_customer_to_free
        downgrade_customer_to_free(
            session,
            o.customer_id,
            reason=f"Order {o.invoice_number} refunded by admin"
                   + (f": {reason}" if reason else ""),
            actor="admin",
            metadata={"order_id": order_id, "reason": reason},
        )
    session.commit()

    # ── Send refund email ─────────────────────────────────────
    customer = session.get(CustomerAccount, o.customer_id) if o.customer_id else None
    if customer is not None:
        send_refund(
            customer.email, customer.first_name,
            float(o.amount), o.currency, str(order_id),
            reason or "Customer request",
        )

    return {"success": True, "order_id": order_id, "status": "REFUNDED"}


def cancel_order(session: Session, order_id: int, reason: str = "") -> dict[str, Any]:
    """Cancel an order. Sets status to CANCELLED."""
    from app.models.order import Order, OrderStatus

    o = session.get(Order, order_id)
    if o is None:
        raise ValueError(f"Order {order_id} not found")
    if o.status in (OrderStatus.CANCELLED.value, OrderStatus.REFUNDED.value):
        raise ValueError(f"Order is already {o.status.lower()}")
    old_status = o.status
    o.status = OrderStatus.CANCELLED.value
    o.notes = (o.notes or "") + f"\n[CANCEL] {reason}" if reason else o.notes
    session.flush()
    _create_admin_audit_log(
        session, action="admin.order.cancel",
        description=f"Admin cancelled order {o.invoice_number}" + (f": {reason}" if reason else ""),
        entity_type="order", entity_id=str(order_id),
        metadata={"old_status": old_status, "reason": reason},
    )
    session.commit()
    return {"success": True, "order_id": order_id, "status": "CANCELLED"}


def export_orders_csv(session: Session) -> str:
    """Export all orders as CSV."""
    from app.models.order import Order

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID", "UUID", "Invoice #", "Customer", "Email", "Product",
        "Amount", "Currency", "Provider", "Status", "Purchase Date",
        "Renewal Date", "Transaction ID", "Created At",
    ])
    orders = session.execute(
        select(Order).order_by(Order.created_at.desc())
    ).scalars().all()
    for o in orders:
        writer.writerow([
            o.id, o.uuid, o.invoice_number or "",
            f"{o.customer.first_name} {o.customer.last_name}" if o.customer else "",
            o.customer.email if o.customer else "",
            o.product.name if o.product else "",
            float(o.amount), o.currency, o.payment_provider, o.status,
            _ensure_aware(o.purchase_date).isoformat() if o.purchase_date else "",
            _ensure_aware(o.renewal_date).isoformat() if o.renewal_date else "",
            o.transaction_id or "",
            _ensure_aware(o.created_at).isoformat() if o.created_at else "",
        ])
    return output.getvalue()


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 5: Device Management — Extended Admin APIs
# ══════════════════════════════════════════════════════════════════════════════


def rename_device(session: Session, device_id: str, new_name: str) -> dict[str, Any]:
    """Rename a device."""
    import uuid as uuid_mod
    try:
        did = uuid_mod.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID")
    dev = session.get(Device, did)
    if dev is None:
        raise ValueError(f"Device {device_id} not found")
    old_name = dev.device_name
    dev.device_name = new_name
    session.flush()
    _create_admin_audit_log(
        session, action="admin.device.rename",
        description=f"Admin renamed device {dev.device_fingerprint}",
        entity_type="device", entity_id=str(did),
        metadata={"old_name": old_name, "new_name": new_name},
    )
    session.commit()
    return {"success": True, "device_id": str(did), "device_name": new_name}


def disable_device(session: Session, device_id: str, reason: str = "") -> dict[str, Any]:
    """Disable a device. Sets status to 'disabled'."""
    import uuid as uuid_mod
    try:
        did = uuid_mod.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID")
    dev = session.get(Device, did)
    if dev is None:
        raise ValueError(f"Device {device_id} not found")
    old_status = dev.status
    dev.status = "disabled"
    session.flush()
    _create_admin_audit_log(
        session, action="admin.device.disable",
        description=f"Admin disabled device {dev.device_fingerprint}" + (f": {reason}" if reason else ""),
        entity_type="device", entity_id=str(did),
        metadata={"old_status": old_status, "reason": reason},
    )
    session.commit()
    return {"success": True, "device_id": str(did), "status": "disabled"}


def enable_device(session: Session, device_id: str) -> dict[str, Any]:
    """Re-enable a disabled device. Sets status to 'active'."""
    import uuid as uuid_mod
    try:
        did = uuid_mod.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID")
    dev = session.get(Device, did)
    if dev is None:
        raise ValueError(f"Device {device_id} not found")
    old_status = dev.status
    dev.status = "active"
    session.flush()
    _create_admin_audit_log(
        session, action="admin.device.enable",
        description=f"Admin enabled device {dev.device_fingerprint}",
        entity_type="device", entity_id=str(did),
        metadata={"old_status": old_status, "new_status": "active"},
    )
    session.commit()
    return {"success": True, "device_id": str(did), "status": "active"}


def force_logout_device(session: Session, device_id: str) -> dict[str, Any]:
    """Force logout a device — deactivates and clears last_seen."""
    import uuid as uuid_mod
    try:
        did = uuid_mod.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID")
    dev = session.get(Device, did)
    if dev is None:
        raise ValueError(f"Device {device_id} not found")
    old_status = dev.status
    dev.status = "force_logged_out"
    dev.last_seen = None
    session.flush()
    _create_admin_audit_log(
        session, action="admin.device.force_logout",
        description=f"Admin force-logged-out device {dev.device_fingerprint}",
        entity_type="device", entity_id=str(did),
        metadata={"old_status": old_status},
    )
    session.commit()
    return {"success": True, "device_id": str(did), "status": "force_logged_out"}


def remove_device(session: Session, device_id: str) -> dict[str, Any]:
    """Remove (hard delete) a device and tombstone its fingerprint.

    The tombstone prevents the fingerprint from silently re-registering
    on the next desktop sync — admin removal is a ban, not a soft delete.
    """
    import uuid as uuid_mod
    try:
        did = uuid_mod.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID")
    dev = session.get(Device, did)
    if dev is None:
        raise ValueError(f"Device {device_id} not found")
    fingerprint = dev.device_fingerprint
    session.delete(dev)
    # Tombstone the fingerprint (idempotent — one row per fingerprint)
    existing_ts = session.execute(
        select(DeviceTombstone).where(DeviceTombstone.device_fingerprint == fingerprint)
    ).scalar_one_or_none()
    if existing_ts is None:
        session.add(DeviceTombstone(
            device_fingerprint=fingerprint,
            customer_id=dev.customer_id,
            reason="admin_remove",
        ))
    session.flush()
    _create_admin_audit_log(
        session, action="admin.device.remove",
        description=f"Admin removed device {fingerprint}",
        entity_type="device", entity_id=str(did),
        metadata={"device_fingerprint": fingerprint},
    )
    session.commit()
    return {"success": True, "device_id": str(did), "removed": True}


def unblock_device_fingerprint(session: Session, device_fingerprint: str) -> dict[str, Any]:
    """Clear a device tombstone, allowing the fingerprint to register again."""
    ts = session.execute(
        select(DeviceTombstone).where(
            DeviceTombstone.device_fingerprint == device_fingerprint
        )
    ).scalar_one_or_none()
    if ts is None:
        raise ValueError("No tombstone found for this fingerprint")
    session.delete(ts)
    session.flush()
    _create_admin_audit_log(
        session, action="admin.device.unblock",
        description=f"Admin unblocked device fingerprint {device_fingerprint}",
        entity_type="device", entity_id=device_fingerprint,
        metadata={"device_fingerprint": device_fingerprint},
    )
    session.commit()
    return {"success": True, "device_fingerprint": device_fingerprint, "unblocked": True}


def list_device_tombstones(session: Session, limit: int = 200) -> list[dict[str, Any]]:
    """List tombstoned (blocked) device fingerprints, newest first."""
    rows = session.execute(
        select(DeviceTombstone).order_by(DeviceTombstone.created_at.desc()).limit(limit)
    ).scalars().all()
    return [
        {
            "id": str(t.id),
            "device_fingerprint": t.device_fingerprint,
            "customer_id": t.customer_id,
            "reason": t.reason,
            "created_at": _ensure_aware(t.created_at).isoformat() if t.created_at else None,
        }
        for t in rows
    ]


def refresh_device_sync(session: Session, device_id: str) -> dict[str, Any]:
    """Refresh a device's sync — updates last_seen."""
    import uuid as uuid_mod
    try:
        did = uuid_mod.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID")
    dev = session.get(Device, did)
    if dev is None:
        raise ValueError(f"Device {device_id} not found")
    now = datetime.now(timezone.utc)
    dev.last_seen = now
    session.flush()
    _create_admin_audit_log(
        session, action="admin.device.refresh_sync",
        description=f"Admin refreshed device sync {dev.device_fingerprint}",
        entity_type="device", entity_id=str(did),
    )
    session.commit()
    return {"success": True, "device_id": str(did), "last_seen": _ensure_aware(now).isoformat()}


def get_device_activity(session: Session, device_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """Get audit log entries for a specific device."""
    import uuid as uuid_mod
    try:
        did = uuid_mod.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID")
    entries = session.execute(
        select(AuditLog).where(AuditLog.device_id == did)
        .order_by(AuditLog.timestamp.desc()).limit(limit)
    ).scalars().all()
    return [
        {
            "id": e.id,
            "timestamp": _ensure_aware(e.timestamp).isoformat() if e.timestamp else None,
            "action": e.action,
            "description": e.description,
            "performed_by": e.performed_by,
        }
        for e in entries
    ]


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 7: Dashboard Analytics — Enhanced Metrics
# ══════════════════════════════════════════════════════════════════════════════


def get_enhanced_dashboard_stats(session: Session) -> dict[str, Any]:
    """Get comprehensive dashboard statistics including revenue and device metrics."""
    base_stats = get_dashboard_stats(session)
    customer_stats = get_customer_dashboard_stats(session)

    deleted_count = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
        .where(CustomerAccount.account_status == "DELETED")
    ).scalar_one()

    total_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
    ).scalar_one()
    active_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.status == LicenseStatus.ACTIVE.value)
    ).scalar_one()
    suspended_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.status == LicenseStatus.SUSPENDED.value)
    ).scalar_one()
    revoked_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(EntitlementLicense.status == LicenseStatus.REVOKED.value)
    ).scalar_one()

    total_devices = session.execute(
        select(sa_func.count()).select_from(Device)
    ).scalar_one()
    active_devices = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status == "active")
    ).scalar_one()
    disabled_devices = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status.in_(["disabled", "force_logged_out"]))
    ).scalar_one()

    online_threshold = datetime.now(timezone.utc) - timedelta(hours=1)
    online_devices = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status == "active", Device.last_seen >= online_threshold)
    ).scalar_one()

    from app.models.order import Order, OrderStatus
    total_revenue = session.execute(
        select(sa_func.coalesce(sa_func.sum(Order.amount), 0))
        .where(Order.status == OrderStatus.COMPLETED.value)
    ).scalar_one()
    completed_orders = session.execute(
        select(sa_func.count()).select_from(Order)
        .where(Order.status == OrderStatus.COMPLETED.value)
    ).scalar_one()
    refunded_orders = session.execute(
        select(sa_func.count()).select_from(Order)
        .where(Order.status == OrderStatus.REFUNDED.value)
    ).scalar_one()

    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    revenue_this_month = session.execute(
        select(sa_func.coalesce(sa_func.sum(Order.amount), 0))
        .where(Order.status == OrderStatus.COMPLETED.value, Order.purchase_date >= month_start)
    ).scalar_one()

    expiring_licenses = session.execute(
        select(sa_func.count()).select_from(EntitlementLicense)
        .where(
            EntitlementLicense.status == LicenseStatus.ACTIVE.value,
            EntitlementLicense.expires_at.isnot(None),
            EntitlementLicense.expires_at <= now + timedelta(days=GRACE_PERIOD_DAYS),
        )
    ).scalar_one()

    return {
        **base_stats,
        **customer_stats,
        "deleted_customers": deleted_count,
        "total_licenses": total_licenses,
        "active_licenses": active_licenses,
        "suspended_licenses": suspended_licenses,
        "revoked_licenses": revoked_licenses,
        "total_devices": total_devices,
        "active_devices": active_devices,
        "disabled_devices": disabled_devices,
        "online_devices": online_devices,
        "offline_devices": active_devices - online_devices,
        "total_revenue": float(total_revenue),
        "revenue_this_month": float(revenue_this_month),
        "completed_orders": completed_orders,
        "refunded_orders": refunded_orders,
        "expiring_licenses": expiring_licenses,
    }


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 9: Bulk Operations
# ══════════════════════════════════════════════════════════════════════════════


def bulk_suspend_customers(session: Session, customer_ids: list[str]) -> dict[str, Any]:
    results = {"success": [], "failed": []}
    for cid in customer_ids:
        try:
            r = suspend_customer(session, cid, reason="bulk_suspend")
            if r:
                results["success"].append(cid)
            else:
                results["failed"].append({"id": cid, "error": "Not found"})
        except Exception as exc:
            results["failed"].append({"id": cid, "error": str(exc)})
    return results


def bulk_activate_customers(session: Session, customer_ids: list[str]) -> dict[str, Any]:
    results = {"success": [], "failed": []}
    for cid in customer_ids:
        try:
            r = activate_customer(session, cid)
            if r:
                results["success"].append(cid)
            else:
                results["failed"].append({"id": cid, "error": "Not found"})
        except Exception as exc:
            results["failed"].append({"id": cid, "error": str(exc)})
    return results


def bulk_delete_customers(session: Session, customer_ids: list[str], reason: str = "bulk_delete") -> dict[str, Any]:
    results = {"success": [], "failed": []}
    for cid in customer_ids:
        try:
            r = delete_customer(session, cid, reason=reason)
            if r:
                results["success"].append(cid)
            else:
                results["failed"].append({"id": cid, "error": "Not found"})
        except Exception as exc:
            results["failed"].append({"id": cid, "error": str(exc)})
    return results


def bulk_hard_delete_customers(session: Session, customer_ids: list[str], reason: str = "bulk_hard_delete") -> dict[str, Any]:
    results = {"success": [], "failed": []}
    for cid in customer_ids:
        try:
            r = hard_delete_customer(session, cid, reason=reason)
            if r:
                results["success"].append(cid)
            else:
                results["failed"].append({"id": cid, "error": "Not found"})
        except Exception as exc:
            results["failed"].append({"id": cid, "error": str(exc)})
    return results


def bulk_extend_licenses(session: Session, license_ids: list[int], days: int) -> dict[str, Any]:
    results = {"success": [], "failed": []}
    for lid in license_ids:
        try:
            extend_license(session, lid, days)
            results["success"].append(lid)
        except Exception as exc:
            results["failed"].append({"id": lid, "error": str(exc)})
    return results


def bulk_revoke_licenses(session: Session, license_ids: list[int], reason: str = "bulk_revoke") -> dict[str, Any]:
    results = {"success": [], "failed": []}
    for lid in license_ids:
        try:
            revoke_license(session, lid, reason=reason)
            results["success"].append(lid)
        except Exception as exc:
            results["failed"].append({"id": lid, "error": str(exc)})
    return results


def bulk_remove_devices(session: Session, device_ids: list[str]) -> dict[str, Any]:
    results = {"success": [], "failed": []}
    for did in device_ids:
        try:
            remove_device(session, did)
            results["success"].append(did)
        except Exception as exc:
            results["failed"].append({"id": did, "error": str(exc)})
    return results
    return results
