"""Admin service layer — business logic for the Admin Portal."""

from __future__ import annotations

import csv
import io
import secrets
import string
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func as sa_func, or_, select
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.models.activation import Activation
from app.models.audit_log import AuditLog
from app.models.customer_note import CustomerNote
from app.models.device import Device
from app.models.license import License
from app.models.license_plan import LicensePlan
from app.models.product import Product
from app.models.product import ProductDownload
from app.models.release import Release, ReleaseDownload
from app.models.setting import Setting
from app.models.user import User
from app.models.customer_account import CustomerAccount
from app.models.customer_plan import CustomerPlan, PlanStatus, PlanType
from app.models.entitlement_license import EntitlementLicense

GRACE_PERIOD_DAYS = 7


def _ensure_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _create_admin_audit_log(
    session: Session,
    *,
    action: str,
    license_: License | None = None,
    device: Device | None = None,
    description: str = "",
    metadata: dict[str, Any] | None = None,
) -> None:
    log = AuditLog(
        action=action,
        entity_type="license" if license_ else None,
        entity_id=str(license_.id) if license_ else None,
        description=description,
        license_id=license_.id if license_ else None,
        device_id=device.id if device else None,
        metadata_=metadata or {},
    )
    session.add(log)


# ── Dashboard ───────────────────────────────────────────────


def get_dashboard_stats(session: Session) -> dict[str, Any]:
    total_users = session.execute(select(sa_func.count()).select_from(User)).scalar_one()
    total_licenses = session.execute(select(sa_func.count()).select_from(License)).scalar_one()
    active_licenses = session.execute(
        select(sa_func.count()).select_from(License).where(License.status == "active")
    ).scalar_one()
    expired_licenses = session.execute(
        select(sa_func.count()).select_from(License).where(License.status == "expired")
    ).scalar_one()
    revoked_licenses = session.execute(
        select(sa_func.count()).select_from(License).where(License.status == "revoked")
    ).scalar_one()
    inactive_licenses = session.execute(
        select(sa_func.count()).select_from(License).where(License.status == "inactive")
    ).scalar_one()
    devices_activated = session.execute(
        select(sa_func.count()).select_from(Device).where(Device.status == "active")
    ).scalar_one()

    recent_activations = session.execute(
        select(Activation).order_by(Activation.activated_at.desc()).limit(10)
    ).scalars().all()

    recent_activations_data = []
    for act in recent_activations:
        lic = session.get(License, act.license_id)
        dev = session.get(Device, act.device_id)
        recent_activations_data.append({
            "id": str(act.id),
            "license_key": lic.license_key if lic else "—",
            "device_fingerprint": dev.device_fingerprint if dev else "—",
            "status": act.status,
            "activated_at": _ensure_aware(act.activated_at).isoformat() if act.activated_at else None,
        })

    recent_audit = session.execute(
        select(AuditLog).order_by(AuditLog.timestamp.desc()).limit(10)
    ).scalars().all()

    recent_audit_data = []
    for log in recent_audit:
        recent_audit_data.append({
            "id": log.id,
            "timestamp": _ensure_aware(log.timestamp).isoformat() if log.timestamp else None,
            "action": log.action,
            "description": log.description or "",
        })

    return {
        "total_users": total_users,
        "total_licenses": total_licenses,
        "active_licenses": active_licenses,
        "expired_licenses": expired_licenses,
        "revoked_licenses": revoked_licenses,
        "inactive_licenses": inactive_licenses,
        "devices_activated": devices_activated,
        "recent_activations": recent_activations_data,
        "recent_audit_events": recent_audit_data,
    }


# ── Executive Dashboard ─────────────────────────────────────


def _parse_date_range(date_from: str | None, date_to: str | None) -> tuple[datetime, datetime]:
    """Parse date range strings, defaulting to last 30 days."""
    now = datetime.now(timezone.utc)
    if date_from:
        try:
            dt_from = datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc)
        except ValueError:
            dt_from = now - timedelta(days=30)
    else:
        dt_from = now - timedelta(days=30)
    if date_to:
        try:
            dt_to = datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc, hour=23, minute=59, second=59)
        except ValueError:
            dt_to = now
    else:
        dt_to = now
    return dt_from, dt_to


def get_executive_summary(session: Session) -> dict[str, Any]:
    """Row 1 – Business Overview cards."""
    total_customers = session.execute(
        select(sa_func.count()).select_from(User
    )).scalar_one()
    total_licenses = session.execute(
        select(sa_func.count()).select_from(License
    )).scalar_one()
    active_licenses = session.execute(
        select(sa_func.count()).select_from(License).where(License.status == "active")
    ).scalar_one()
    expired_licenses = session.execute(
        select(sa_func.count()).select_from(License).where(License.status == "expired")
    ).scalar_one()
    suspended_licenses = session.execute(
        select(sa_func.count()).select_from(License).where(License.status == "revoked")
    ).scalar_one()
    total_devices = session.execute(
        select(sa_func.count()).select_from(Device)
    ).scalar_one()

    return {
        "total_customers": total_customers,
        "total_licenses": total_licenses,
        "active_licenses": active_licenses,
        "expired_licenses": expired_licenses,
        "suspended_licenses": suspended_licenses,
        "total_devices": total_devices,
    }


def get_activity_feed(session: Session, date_from: datetime, date_to: datetime) -> dict[str, Any]:
    """Row 2 – Activity counts within date range."""
    def _count_action(action: str) -> int:
        return session.execute(
            select(sa_func.count()).select_from(AuditLog)
            .where(AuditLog.action == action, AuditLog.timestamp >= date_from, AuditLog.timestamp <= date_to)
        ).scalar_one()

    return {
        "activations_today": _count_action("license.activate.success"),
        "validations_today": _count_action("license.validate.success"),
        "refresh_requests_today": _count_action("license.refresh.success"),
        "failed_activations": _count_action("license.activate.failed"),
        "failed_validations": _count_action("license.validate.failed"),
        "failed_refresh_requests": _count_action("license.refresh.failed"),
    }


def get_chart_data(session: Session, period: str = "30d") -> dict[str, Any]:
    """Row 3 – Charts data."""
    now = datetime.now(timezone.utc)
    if period == "90d":
        start = now - timedelta(days=90)
    elif period == "1y":
        start = now - timedelta(days=365)
    else:
        start = now - timedelta(days=30)

    # License growth – cumulative licenses created per day
    licenses = session.execute(
        select(License.created_at).order_by(License.created_at.asc())
    ).scalars().all()
    license_growth: list[dict] = []
    cumulative = 0
    days = (now - start).days + 1
    for i in range(days):
        day_start = start + timedelta(days=i)
        day_end = day_start + timedelta(days=1)
        count = sum(1 for lc in licenses if _ensure_aware(lc) and day_start <= _ensure_aware(lc) < day_end)
        cumulative += count
        license_growth.append({"date": day_start.strftime("%Y-%m-%d"), "count": cumulative})

    # Activations by day
    activations = session.execute(
        select(Activation.activated_at).where(Activation.activated_at >= start)
    ).scalars().all()
    activations_by_day: list[dict] = []
    for i in range(days):
        day_start = start + timedelta(days=i)
        day_end = day_start + timedelta(days=1)
        count = sum(1 for a in activations if _ensure_aware(a) and day_start <= _ensure_aware(a) < day_end)
        activations_by_day.append({"date": day_start.strftime("%Y-%m-%d"), "count": count})

    # Plan distribution – licenses grouped by plan edition
    plan_rows = session.execute(
        select(LicensePlan.edition, sa_func.count(License.id))
        .select_from(License).join(LicensePlan, License.plan_id == LicensePlan.id)
        .group_by(LicensePlan.edition)
    ).all()
    plan_distribution = [
        {"label": row[0] or "Unknown", "count": row[1]}
        for row in plan_rows
    ]

    # Device status distribution
    device_rows = session.execute(
        select(Device.status, sa_func.count()).select_from(Device).group_by(Device.status)
    ).all()
    device_distribution = [
        {"label": row[0], "count": row[1]}
        for row in device_rows
    ]

    return {
        "license_growth": license_growth,
        "activations_by_day": activations_by_day,
        "plan_distribution": plan_distribution,
        "device_distribution": device_distribution,
    }


def get_expiring_licenses(session: Session, days: int = 30) -> list[dict]:
    """Row 5 – Licenses expiring within N days."""
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=days)
    rows = session.execute(
        select(License, User, LicensePlan)
        .join(User, License.user_id == User.id)
        .join(LicensePlan, License.plan_id == LicensePlan.id)
        .where(License.expiry_date.isnot(None), License.expiry_date <= cutoff, License.expiry_date > now, License.status == "active")
        .order_by(License.expiry_date.asc())
        .limit(50)
    ).all()
    result = []
    for lic, user, plan in rows:
        expiry = _ensure_aware(lic.expiry_date)
        days_remaining = (expiry - now).days if expiry else 0
        result.append({
            "license_id": str(lic.id),
            "license_key": lic.license_key,
            "customer_name": f"{user.first_name} {user.last_name}",
            "customer_email": user.email,
            "user_id": user.id,
            "plan_name": plan.name,
            "expiry": expiry.isoformat() if expiry else None,
            "days_remaining": days_remaining,
        })
    return result


def get_device_health(session: Session) -> dict[str, Any]:
    """Row 7 – Device health metrics."""
    now = datetime.now(timezone.utc)
    last_24h = now - timedelta(hours=24)
    inactive_threshold = now - timedelta(days=7)

    active_24h = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status == "active", Device.last_seen >= last_24h)
    ).scalar_one()

    inactive_7d = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.last_seen < inactive_threshold)
    ).scalar_one()

    blocked = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status == "blocked")
    ).scalar_one()

    # Duplicate fingerprints – same fingerprint on multiple devices (should be 0 due to unique constraint, but check)
    dupes = session.execute(
        select(sa_func.count()).select_from(Device)
        .where(Device.status == "active", Device.last_seen < last_24h)
    ).scalar_one()

    return {
        "active_24h": active_24h,
        "inactive_7d": inactive_7d,
        "blocked": blocked,
        "duplicate_fingerprints": 0,  # unique constraint prevents duplicates
    }


def get_system_health(session: Session) -> dict[str, Any]:
    """Row 8 – System health."""
    from app import __version__
    from app.database.health import check_database_connected, get_migration_version

    db_connected = check_database_connected()
    migration_ver = get_migration_version() if db_connected else None

    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    total_api_requests_today = session.execute(
        select(sa_func.count()).select_from(AuditLog)
        .where(AuditLog.timestamp >= today_start)
    ).scalar_one()

    failed_requests = session.execute(
        select(sa_func.count()).select_from(AuditLog)
        .where(AuditLog.timestamp >= today_start, AuditLog.action.like("%.failed"))
    ).scalar_one()

    return {
        "database_status": "connected" if db_connected else "disconnected",
        "api_status": "running",
        "version": __version__,
        "migration_version": migration_ver,
        "total_api_requests_today": total_api_requests_today,
        "failed_requests": failed_requests,
    }


def get_recent_activity(session: Session, limit: int = 25) -> list[dict]:
    """Row 4 – Recent 25 events with customer/license/device info."""
    rows = session.execute(
        select(AuditLog, License, Device, User)
        .outerjoin(License, AuditLog.license_id == License.id)
        .outerjoin(Device, AuditLog.device_id == Device.id)
        .outerjoin(User, AuditLog.performed_by == User.id)
        .order_by(AuditLog.timestamp.desc())
        .limit(limit)
    ).all()

    result = []
    for log, lic, dev, user in rows:
        action_map = {
            "license.activate.success": ("Activation", "success"),
            "license.activate.failed": ("Activation", "failed"),
            "license.validate.success": ("Validation", "success"),
            "license.validate.failed": ("Validation", "failed"),
            "license.refresh.success": ("Refresh", "success"),
            "license.refresh.failed": ("Refresh", "failed"),
            "license.deactivate.success": ("Deactivation", "success"),
            "license.deactivate.failed": ("Deactivation", "failed"),
            "admin.license.generate": ("License Generated", "success"),
            "admin.license.extend": ("License Extended", "success"),
            "admin.license.change_plan": ("Plan Changed", "success"),
            "admin.license.reset_devices": ("Device Reset", "success"),
            "admin.device.deactivate": ("Device Deactivated", "success"),
            "admin.customer.create": ("Customer Created", "success"),
            "admin.customer.update": ("Customer Updated", "success"),
            "admin.customer.note_add": ("Note Added", "success"),
        }
        action_label, result_label = action_map.get(log.action, (log.action, "info"))

        customer_name = ""
        customer_id = None
        if lic and lic.user_id:
            cust = session.get(User, lic.user_id)
            if cust:
                customer_name = f"{cust.first_name} {cust.last_name}"
                customer_id = cust.id
        elif user:
            customer_name = f"{user.first_name} {user.last_name}"
            customer_id = user.id

        result.append({
            "id": log.id,
            "timestamp": _ensure_aware(log.timestamp).isoformat() if log.timestamp else None,
            "customer": customer_name or "—",
            "customer_id": customer_id,
            "license_key": lic.license_key if lic else None,
            "license_id": str(lic.id) if lic else None,
            "device_fingerprint": dev.device_fingerprint if dev else None,
            "device_id": str(dev.id) if dev else None,
            "action": action_label,
            "result": result_label,
        })
    return result


def get_recent_customers(session: Session, limit: int = 10) -> list[dict]:
    """Row 6 – Recently created customers."""
    users = session.execute(
        select(User).order_by(User.created_at.desc()).limit(limit)
    ).scalars().all()
    result = []
    for u in users:
        lic_count = session.execute(
            select(sa_func.count()).select_from(License).where(License.user_id == u.id)
        ).scalar_one()
        result.append({
            "id": u.id,
            "name": f"{u.first_name} {u.last_name}",
            "email": u.email,
            "company": u.company or "—",
            "country": u.country or "—",
            "created_at": _ensure_aware(u.created_at).isoformat() if u.created_at else None,
            "license_count": lic_count,
        })
    return result


def export_dashboard_csv(session: Session) -> str:
    """Export all dashboard metrics as CSV."""
    output = io.StringIO()
    writer = csv.writer(output)

    summary = get_executive_summary(session)
    activity = get_activity_feed(session, datetime.min.replace(tzinfo=timezone.utc), datetime.now(timezone.utc))
    device_health = get_device_health(session)
    system_health = get_system_health(session)

    writer.writerow(["Executive Dashboard Report"])
    writer.writerow(["Generated", datetime.now(timezone.utc).isoformat()])
    writer.writerow([])
    writer.writerow(["Business Overview"])
    writer.writerow(["Metric", "Value"])
    for k, v in summary.items():
        writer.writerow([k.replace("_", " ").title(), v])
    writer.writerow([])
    writer.writerow(["Activity (All Time)"])
    for k, v in activity.items():
        writer.writerow([k.replace("_", " ").title(), v])
    writer.writerow([])
    writer.writerow(["Device Health"])
    for k, v in device_health.items():
        writer.writerow([k.replace("_", " ").title(), v])
    writer.writerow([])
    writer.writerow(["System Health"])
    for k, v in system_health.items():
        writer.writerow([k.replace("_", " ").title(), v])
    writer.writerow([])
    writer.writerow(["Expiring Licenses (30 days)"])
    writer.writerow(["Customer", "License Key", "Plan", "Expiry", "Days Remaining"])
    for lic in get_expiring_licenses(session, 30):
        writer.writerow([lic["customer_name"], lic["license_key"], lic["plan_name"], lic["expiry"], lic["days_remaining"]])
    writer.writerow([])
    writer.writerow(["Recent Customers"])
    writer.writerow(["Name", "Email", "Company", "Country", "Created", "Licenses"])
    for c in get_recent_customers(session, 20):
        writer.writerow([c["name"], c["email"], c["company"], c["country"], c["created_at"], c["license_count"]])

    return output.getvalue()


# ── Customer Search ─────────────────────────────────────────


def search_customers(session: Session, query: str) -> list[dict[str, Any]]:
    """Search by email, license key, or license ID (UUID)."""
    import uuid as uuid_mod

    users_q = select(User).where(
        or_(
            User.email.ilike(f"%{query}%"),
            User.first_name.ilike(f"%{query}%"),
            User.last_name.ilike(f"%{query}%"),
        )
    )

    # Also search by license key / license ID
    try:
        uuid_query = uuid_mod.UUID(query)
        lic_q = select(License).where(
            or_(
                License.license_key.ilike(f"%{query}%"),
                License.id == uuid_query,
            )
        )
    except (ValueError, AttributeError):
        lic_q = select(License).where(
            License.license_key.ilike(f"%{query}%"),
        )
    licenses_by_key = session.execute(lic_q).scalars().all()
    user_ids_from_licenses = {l.user_id for l in licenses_by_key}

    users = session.execute(users_q).scalars().all()
    user_ids_from_search = {u.id for u in users}

    all_user_ids = user_ids_from_search | user_ids_from_licenses
    if not all_user_ids:
        return []

    all_users = session.execute(
        select(User).where(User.id.in_(all_user_ids))
    ).scalars().all()

    results = []
    for user in all_users:
        user_licenses = session.execute(
            select(License).where(License.user_id == user.id)
        ).scalars().all()

        lic_summaries = []
        for lic in user_licenses:
            active_devs = session.execute(
                select(sa_func.count())
                .select_from(Device)
                .where(Device.license_id == lic.id, Device.status == "active")
            ).scalar_one()

            devices = session.execute(
                select(Device).where(Device.license_id == lic.id)
            ).scalars().all()

            lic_summaries.append({
                "id": str(lic.id),
                "license_key": lic.license_key,
                "status": lic.status,
                "plan_name": lic.plan.name,
                "edition": lic.plan.name,
                "expiry": _ensure_aware(lic.expiry_date).isoformat() if lic.expiry_date else None,
                "grace_expiry": _ensure_aware(lic.grace_expiry).isoformat() if lic.grace_expiry else None,
                "activation_date": _ensure_aware(lic.activation_date).isoformat() if lic.activation_date else None,
                "max_devices": lic.plan.max_devices,
                "active_devices": active_devs,
                "devices": [
                    {
                        "id": str(d.id),
                        "device_fingerprint": d.device_fingerprint,
                        "device_name": d.device_name,
                        "status": d.status,
                        "activated_at": _ensure_aware(d.activated_at).isoformat() if d.activated_at else None,
                        "last_seen": _ensure_aware(d.last_seen).isoformat() if d.last_seen else None,
                    }
                    for d in devices
                ],
            })

        results.append({
            "user_id": user.id,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "created_at": _ensure_aware(user.created_at).isoformat() if user.created_at else None,
            "licenses": lic_summaries,
        })

    return results


# ── License Management ──────────────────────────────────────


def get_license_detail(session: Session, license_id: str) -> dict[str, Any] | None:
    import uuid as uuid_mod

    try:
        uuid_val = uuid_mod.UUID(license_id)
        lic = session.execute(
            select(License).where(
                or_(License.id == uuid_val, License.license_key == license_id)
            )
        ).scalar_one_or_none()
    except (ValueError, AttributeError):
        lic = session.execute(
            select(License).where(License.license_key == license_id)
        ).scalar_one_or_none()
    if lic is None:
        return None

    active_devs = session.execute(
        select(sa_func.count())
        .select_from(Device)
        .where(Device.license_id == lic.id, Device.status == "active")
    ).scalar_one()

    devices = session.execute(
        select(Device).where(Device.license_id == lic.id)
    ).scalars().all()

    return {
        "id": str(lic.id),
        "license_key": lic.license_key,
        "status": lic.status,
        "plan_name": lic.plan.name,
        "plan_id": lic.plan_id,
        "edition": lic.plan.name,
        "expiry": _ensure_aware(lic.expiry_date).isoformat() if lic.expiry_date else None,
        "grace_expiry": _ensure_aware(lic.grace_expiry).isoformat() if lic.grace_expiry else None,
        "activation_date": _ensure_aware(lic.activation_date).isoformat() if lic.activation_date else None,
        "max_devices": lic.plan.max_devices,
        "active_devices": active_devs,
        "user": {
            "id": lic.user.id,
            "email": lic.user.email,
            "first_name": lic.user.first_name,
            "last_name": lic.user.last_name,
        },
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
    }


def update_license_status(session: Session, license_id: str, status: str) -> dict[str, Any]:
    import uuid as uuid_mod

    try:
        uuid_val = uuid_mod.UUID(license_id)
    except (ValueError, AttributeError):
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="License not found")
    lic = session.get(License, uuid_val)
    if lic is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="License not found")

    old_status = lic.status
    lic.status = status

    action_map = {
        "active": "admin.license.activate",
        "inactive": "admin.license.deactivate",
        "revoked": "admin.license.revoke",
        "expired": "admin.license.expire",
    }
    action = action_map.get(status, f"admin.license.status_change")

    _create_admin_audit_log(
        session,
        action=action,
        license_=lic,
        description=f"Admin changed license status from '{old_status}' to '{status}'",
        metadata={"old_status": old_status, "new_status": status},
    )
    session.commit()

    return {"success": True, "license_id": str(lic.id), "status": lic.status}


def extend_license_expiry(session: Session, license_id: str, expiry_date: datetime, grace_expiry: datetime | None = None) -> dict[str, Any]:
    import uuid as uuid_mod

    try:
        uuid_val = uuid_mod.UUID(license_id)
    except (ValueError, AttributeError):
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="License not found")
    lic = session.get(License, uuid_val)
    if lic is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="License not found")

    old_expiry = lic.expiry_date
    lic.expiry_date = expiry_date

    if grace_expiry is not None:
        lic.grace_expiry = grace_expiry
    else:
        lic.grace_expiry = expiry_date + timedelta(days=GRACE_PERIOD_DAYS)

    _create_admin_audit_log(
        session,
        action="admin.license.extend",
        license_=lic,
        description=f"Admin extended license expiry to {expiry_date.isoformat()}",
        metadata={"old_expiry": str(old_expiry), "new_expiry": str(expiry_date)},
    )
    session.commit()

    return {
        "success": True,
        "license_id": str(lic.id),
        "expiry": _ensure_aware(lic.expiry_date).isoformat() if lic.expiry_date else None,
        "grace_expiry": _ensure_aware(lic.grace_expiry).isoformat() if lic.grace_expiry else None,
    }


def change_license_plan(session: Session, license_id: str, plan_id: int) -> dict[str, Any]:
    import uuid as uuid_mod

    try:
        uuid_val = uuid_mod.UUID(license_id)
    except (ValueError, AttributeError):
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="License not found")
    lic = session.get(License, uuid_val)
    if lic is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="License not found")

    plan = session.get(LicensePlan, plan_id)
    if plan is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Plan not found")

    old_plan = lic.plan.name
    lic.plan_id = plan.id

    _create_admin_audit_log(
        session,
        action="admin.license.change_plan",
        license_=lic,
        description=f"Admin changed license plan from '{old_plan}' to '{plan.name}'",
        metadata={"old_plan": old_plan, "new_plan": plan.name},
    )
    session.commit()

    return {"success": True, "license_id": str(lic.id), "plan_name": plan.name}


def reset_device_count(session: Session, license_id: str) -> dict[str, Any]:
    import uuid as uuid_mod

    try:
        uuid_val = uuid_mod.UUID(license_id)
    except (ValueError, AttributeError):
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="License not found")
    lic = session.get(License, uuid_val)
    if lic is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="License not found")

    devices = session.execute(
        select(Device).where(Device.license_id == lic.id, Device.status == "active")
    ).scalars().all()

    count = 0
    for dev in devices:
        dev.status = "inactive"
        for act in dev.activations:
            if act.status == "active":
                act.status = "inactive"
                act.deactivated_at = datetime.now(timezone.utc)
        count += 1

    lic.status = "inactive"

    _create_admin_audit_log(
        session,
        action="admin.license.reset_devices",
        license_=lic,
        description=f"Admin reset device count — deactivated {count} device(s)",
        metadata={"deactivated_count": count},
    )
    session.commit()

    return {"success": True, "license_id": str(lic.id), "deactivated_devices": count}


def _generate_license_key() -> str:
    chars = string.ascii_uppercase + string.digits
    parts = ["".join(secrets.choice(chars) for _ in range(4)) for _ in range(4)]
    return f"AVS-{parts[0]}-{parts[1]}-{parts[2]}-{parts[3]}"


def generate_license(session: Session, email: str, first_name: str, last_name: str, plan_id: int) -> dict[str, Any]:
    plan = session.get(LicensePlan, plan_id)
    if plan is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Plan not found")

    user = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if user is None:
        user = User(email=email, first_name=first_name, last_name=last_name)
        session.add(user)
        session.flush()
    else:
        user.first_name = first_name
        user.last_name = last_name

    license_key = _generate_license_key()
    while session.execute(
        select(License).where(License.license_key == license_key)
    ).scalar_one_or_none():
        license_key = _generate_license_key()

    lic = License(
        license_key=license_key,
        user_id=user.id,
        plan_id=plan.id,
        status="inactive",
    )
    session.add(lic)
    session.flush()

    _create_admin_audit_log(
        session,
        action="admin.license.generate",
        license_=lic,
        description=f"Admin generated new license {license_key} for {email}",
        metadata={"email": email, "plan": plan.name},
    )
    session.commit()

    return {
        "license_id": str(lic.id),
        "license_key": lic.license_key,
        "user_id": user.id,
        "email": user.email,
        "plan_name": plan.name,
        "status": lic.status,
    }


# ── Device Management ───────────────────────────────────────


def deactivate_device(session: Session, device_id: str) -> dict[str, Any]:
    import uuid as uuid_mod

    try:
        uuid_val = uuid_mod.UUID(device_id)
    except (ValueError, AttributeError):
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Device not found")
    dev = session.get(Device, uuid_val)
    if dev is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Device not found")

    dev.status = "inactive"
    for act in dev.activations:
        if act.status == "active":
            act.status = "inactive"
            act.deactivated_at = datetime.now(timezone.utc)

    session.flush()

    lic = session.get(License, dev.license_id)
    if lic is not None:
        active_count = session.execute(
            select(sa_func.count())
            .select_from(Device)
            .where(Device.license_id == lic.id, Device.status == "active")
        ).scalar_one()
        if active_count == 0:
            lic.status = "inactive"

        _create_admin_audit_log(
            session,
            action="admin.device.deactivate",
            license_=lic,
            device=dev,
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
    customer: str | None = None,
    license_key: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    q = select(AuditLog)

    if date_from is not None:
        q = q.where(AuditLog.timestamp >= date_from)
    if date_to is not None:
        q = q.where(AuditLog.timestamp <= date_to)
    if action:
        q = q.where(AuditLog.action.ilike(f"%{action}%"))
    if license_key:
        lic = session.execute(
            select(License).where(License.license_key == license_key)
        ).scalar_one_or_none()
        if lic:
            q = q.where(AuditLog.license_id == lic.id)
        else:
            q = q.where(AuditLog.license_id == -1)
    if customer:
        users = session.execute(
            select(User).where(
                or_(User.email.ilike(f"%{customer}%"), User.last_name.ilike(f"%{customer}%"))
            )
        ).scalars().all()
        if users:
            user_ids = [u.id for u in users]
            q = q.where(AuditLog.performed_by.in_(user_ids))
        else:
            q = q.where(AuditLog.performed_by == -1)

    total = session.execute(
        select(sa_func.count()).select_from(q.subquery())
    ).scalar_one()

    events = session.execute(
        q.order_by(AuditLog.timestamp.desc()).limit(limit).offset(offset)
    ).scalars().all()

    return {
        "events": [
            {
                "id": e.id,
                "timestamp": _ensure_aware(e.timestamp).isoformat() if e.timestamp else None,
                "action": e.action,
                "entity_type": e.entity_type,
                "entity_id": e.entity_id,
                "description": e.description or "",
                "performed_by": e.performed_by,
                "license_id": str(e.license_id) if e.license_id else None,
                "device_id": str(e.device_id) if e.device_id else None,
            }
            for e in events
        ],
        "total": total,
    }


def export_audit_csv(
    session: Session,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    action: str | None = None,
    customer: str | None = None,
    license_key: str | None = None,
) -> str:
    result = search_audit_logs(
        session,
        date_from=date_from,
        date_to=date_to,
        action=action,
        customer=customer,
        license_key=license_key,
        limit=10000,
        offset=0,
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Timestamp", "Action", "Entity Type", "Entity ID", "Description", "Performed By", "License ID", "Device ID"])
    for e in result["events"]:
        writer.writerow([
            e["id"],
            e["timestamp"],
            e["action"],
            e["entity_type"] or "",
            e["entity_id"] or "",
            e["description"],
            e["performed_by"] or "",
            e["license_id"] or "",
            e["device_id"] or "",
        ])
    return output.getvalue()


# ── List All Licenses ───────────────────────────────────────


def list_all_licenses(
    session: Session,
    *,
    search: str | None = None,
    status: str | None = None,
    plan_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    q = select(License)

    if search:
        try:
            import uuid as uuid_mod
            uuid_val = uuid_mod.UUID(search)
            q = q.where(
                or_(
                    License.license_key.ilike(f"%{search}%"),
                    License.id == uuid_val,
                    User.email.ilike(f"%{search}%"),
                )
            )
        except (ValueError, AttributeError):
            q = q.where(
                or_(
                    License.license_key.ilike(f"%{search}%"),
                    User.email.ilike(f"%{search}%"),
                )
            )
    if status and status != "all":
        q = q.where(License.status == status)
    if plan_id:
        q = q.where(License.plan_id == plan_id)

    q = q.outerjoin(User, License.user_id == User.id)

    total = session.execute(
        select(sa_func.count()).select_from(q.subquery())
    ).scalar_one()

    licenses = session.execute(
        q.order_by(License.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()

    items = []
    for lic in licenses:
        active_devs = session.execute(
            select(sa_func.count())
            .select_from(Device)
            .where(Device.license_id == lic.id, Device.status == "active")
        ).scalar_one()

        items.append({
            "id": str(lic.id),
            "license_key": lic.license_key,
            "status": lic.status,
            "plan_name": lic.plan.name,
            "plan_id": lic.plan_id,
            "user_email": lic.user.email,
            "user_name": f"{lic.user.first_name} {lic.user.last_name}",
            "expiry": _ensure_aware(lic.expiry_date).isoformat() if lic.expiry_date else None,
            "activation_date": _ensure_aware(lic.activation_date).isoformat() if lic.activation_date else None,
            "max_devices": lic.plan.max_devices,
            "active_devices": active_devs,
            "created_at": _ensure_aware(lic.created_at).isoformat() if lic.created_at else None,
        })

    return {"licenses": items, "total": total, "limit": limit, "offset": offset}


# ── List All Devices ────────────────────────────────────────


def list_all_devices(
    session: Session,
    *,
    search: str | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    q = select(Device)

    if search:
        q = q.where(
            or_(
                Device.device_fingerprint.ilike(f"%{search}%"),
                Device.device_name.ilike(f"%{search}%"),
            )
        )
    if status and status != "all":
        q = q.where(Device.status == status)

    total = session.execute(
        select(sa_func.count()).select_from(q.subquery())
    ).scalar_one()

    devices = session.execute(
        q.order_by(Device.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()

    items = []
    for dev in devices:
        lic = session.get(License, dev.license_id)
        items.append({
            "id": str(dev.id),
            "device_fingerprint": dev.device_fingerprint,
            "device_name": dev.device_name,
            "windows_version": dev.windows_version,
            "app_version": dev.app_version,
            "status": dev.status,
            "activated_at": _ensure_aware(dev.activated_at).isoformat() if dev.activated_at else None,
            "last_seen": _ensure_aware(dev.last_seen).isoformat() if dev.last_seen else None,
            "license_key": lic.license_key if lic else "—",
            "license_id": str(lic.id) if lic else None,
            "user_email": lic.user.email if lic and lic.user else "—",
        })

    return {"devices": items, "total": total, "limit": limit, "offset": offset}


# ── Plans ───────────────────────────────────────────────────


def list_plans(session: Session) -> list[dict[str, Any]]:
    plans = session.execute(
        select(LicensePlan).order_by(LicensePlan.id)
    ).scalars().all()
    return [
        {
            "id": p.id,
            "name": p.name,
            "edition": p.edition,
            "duration_days": p.duration_days,
            "max_devices": p.max_devices,
            "is_active": p.is_active,
            "description": p.description,
            "product_id": p.product_id,
            "product_name": p.product.name if p.product else None,
        }
        for p in plans
    ]


def create_plan(
    session: Session,
    *,
    name: str,
    edition: str | None = None,
    duration_days: int | None = None,
    max_devices: int = 1,
    is_active: bool = True,
    description: str | None = None,
    product_id: int | None = None,
) -> dict[str, Any]:
    existing = session.execute(
        select(LicensePlan).where(LicensePlan.name == name)
    ).scalar_one_or_none()
    if existing:
        raise ValueError(f"Plan with name '{name}' already exists")

    if duration_days is not None and duration_days == 0:
        duration_days = None

    plan = LicensePlan(
        name=name,
        edition=edition,
        duration_days=duration_days,
        max_devices=max_devices,
        is_active=is_active,
        description=description,
        product_id=product_id,
    )
    session.add(plan)
    session.commit()
    session.refresh(plan)
    return {
        "id": plan.id,
        "name": plan.name,
        "edition": plan.edition,
        "duration_days": plan.duration_days,
        "max_devices": plan.max_devices,
        "is_active": plan.is_active,
        "description": plan.description,
        "product_id": plan.product_id,
        "product_name": plan.product.name if plan.product else None,
    }


def update_plan(
    session: Session,
    plan_id: int,
    *,
    name: str | None = None,
    edition: str | None = None,
    duration_days: int | None = None,
    max_devices: int | None = None,
    is_active: bool | None = None,
    description: str | None = None,
    product_id: int | None = None,
) -> dict[str, Any]:
    plan = session.get(LicensePlan, plan_id)
    if plan is None:
        raise ValueError("Plan not found")

    if name is not None and name != plan.name:
        existing = session.execute(
            select(LicensePlan).where(LicensePlan.name == name, LicensePlan.id != plan_id)
        ).scalar_one_or_none()
        if existing:
            raise ValueError(f"Plan with name '{name}' already exists")
        plan.name = name

    if edition is not None:
        plan.edition = edition

    if duration_days is not None:
        plan.duration_days = None if duration_days == 0 else duration_days

    if max_devices is not None:
        plan.max_devices = max_devices

    if is_active is not None:
        plan.is_active = is_active

    if description is not None:
        plan.description = description

    if product_id is not None:
        plan.product_id = product_id

    session.commit()
    session.refresh(plan)
    return {
        "id": plan.id,
        "name": plan.name,
        "edition": plan.edition,
        "duration_days": plan.duration_days,
        "max_devices": plan.max_devices,
        "is_active": plan.is_active,
        "description": plan.description,
        "product_id": plan.product_id,
        "product_name": plan.product.name if plan.product else None,
    }


def delete_plan(session: Session, plan_id: int) -> dict[str, Any]:
    plan = session.get(LicensePlan, plan_id)
    if plan is None:
        raise ValueError("Plan not found")

    license_count = session.execute(
        select(sa_func.count())
        .select_from(License)
        .where(License.plan_id == plan_id)
    ).scalar_one()

    if license_count > 0:
        raise ValueError(
            f"Cannot delete plan '{plan.name}' — {license_count} license(s) are assigned to it"
        )

    session.delete(plan)
    session.commit()
    return {"success": True, "message": f"Plan '{plan.name}' deleted"}


# ── Customer Management ─────────────────────────────────────


def _user_to_dict(user: User) -> dict[str, Any]:
    """Serialize a User to a dict with all customer fields."""
    return {
        "id": user.id,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "company": user.company,
        "phone": user.phone,
        "country": user.country,
        "address": user.address,
        "city": user.city,
        "state": user.state,
        "postal_code": user.postal_code,
        "notes": user.notes,
        "status": user.status,
        "created_at": _ensure_aware(user.created_at).isoformat() if user.created_at else None,
        "updated_at": _ensure_aware(user.updated_at).isoformat() if user.updated_at else None,
    }


def _customer_account_to_dict(acct: CustomerAccount, plan: str = "FREE") -> dict[str, Any]:
    """Serialize a CustomerAccount to the same dict format as _user_to_dict."""
    return {
        "id": acct.id,
        "email": acct.email,
        "first_name": acct.first_name,
        "last_name": acct.last_name,
        "company": None,
        "phone": acct.phone_number,
        "country": acct.country,
        "address": None,
        "city": None,
        "state": None,
        "postal_code": None,
        "notes": None,
        "status": acct.account_status.lower() if acct.account_status else "active",
        "plan": plan,
        "created_at": _ensure_aware(acct.created_at).isoformat() if acct.created_at else None,
        "updated_at": _ensure_aware(acct.updated_at).isoformat() if acct.updated_at else None,
    }


def get_customer_dashboard_stats(session: Session) -> dict[str, Any]:
    """Return summary statistics for the customer dashboard."""
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    total_customers = session.execute(
        select(sa_func.count()).select_from(User)
    ).scalar_one()

    active_customers = session.execute(
        select(sa_func.count()).select_from(User).where(User.status == "active")
    ).scalar_one()

    suspended_customers = session.execute(
        select(sa_func.count()).select_from(User).where(User.status == "suspended")
    ).scalar_one()

    inactive_customers = session.execute(
        select(sa_func.count()).select_from(User).where(User.status == "inactive")
    ).scalar_one()

    customers_with_active = session.execute(
        select(sa_func.count(sa_func.distinct(License.user_id)))
        .select_from(License).where(License.status == "active")
    ).scalar_one()

    customers_with_expired = session.execute(
        select(sa_func.count(sa_func.distinct(License.user_id)))
        .select_from(License).where(License.status == "expired")
    ).scalar_one()

    customers_with_suspended = session.execute(
        select(sa_func.count(sa_func.distinct(License.user_id)))
        .select_from(License).where(License.status == "revoked")
    ).scalar_one()

    new_this_month = session.execute(
        select(sa_func.count()).select_from(User)
        .where(User.created_at >= month_start)
    ).scalar_one()

    return {
        "total_customers": total_customers,
        "active_customers": active_customers,
        "inactive_customers": inactive_customers,
        "suspended_customers": suspended_customers,
        "customers_with_active_licenses": customers_with_active,
        "customers_with_expired_licenses": customers_with_expired,
        "customers_with_suspended_licenses": customers_with_suspended,
        "new_this_month": new_this_month,
    }


def list_customers(
    session: Session,
    *,
    search: str | None = None,
    status_filter: str | None = None,
    country: str | None = None,
    plan_id: int | None = None,
    has_active_license: bool | None = None,
    has_expired_license: bool | None = None,
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    limit: int = 25,
    offset: int = 0,
) -> dict[str, Any]:
    """List customers with search, filters, sorting, and pagination.

    Merges legacy User records (admin-portal customers) with CustomerAccount
    records (self-registered customers) into a single unified list.
    """
    # ── Query legacy User records ─────────────────────────────
    base_q = select(User)

    if search:
        search_term = f"%{search}%"
        lic_user_ids = select(License.user_id).where(
            License.license_key.ilike(search_term)
        )
        dev_user_ids = (
            select(License.user_id)
            .join(Device, Device.license_id == License.id)
            .where(Device.device_fingerprint.ilike(search_term))
        )
        base_q = base_q.where(
            or_(
                User.email.ilike(search_term),
                User.first_name.ilike(search_term),
                User.last_name.ilike(search_term),
                User.company.ilike(search_term),
                User.id.in_(lic_user_ids),
                User.id.in_(dev_user_ids),
            )
        )

    if status_filter:
        base_q = base_q.where(User.status == status_filter)

    if country:
        base_q = base_q.where(User.country.ilike(f"%{country}%"))

    if plan_id:
        base_q = base_q.where(
            User.id.in_(select(License.user_id).where(License.plan_id == plan_id))
        )

    if has_active_license is True:
        base_q = base_q.where(
            User.id.in_(select(License.user_id).where(License.status == "active"))
        )
    elif has_active_license is False:
        base_q = base_q.where(
            ~User.id.in_(select(License.user_id).where(License.status == "active"))
        )

    if has_expired_license is True:
        base_q = base_q.where(
            User.id.in_(select(License.user_id).where(License.status == "expired"))
        )
    elif has_expired_license is False:
        base_q = base_q.where(
            ~User.id.in_(select(License.user_id).where(License.status == "expired"))
        )

    users = session.execute(base_q).scalars().all()

    customers = []
    for user in users:
        user_licenses = session.execute(
            select(License).where(License.user_id == user.id)
        ).scalars().all()

        active_count = sum(1 for l in user_licenses if l.status == "active")
        expired_count = sum(1 for l in user_licenses if l.status == "expired")
        suspended_count = sum(1 for l in user_licenses if l.status == "revoked")
        total_count = len(user_licenses)

        device_count = session.execute(
            select(sa_func.count())
            .select_from(Device)
            .join(License, Device.license_id == License.id)
            .where(License.user_id == user.id, Device.status == "active")
        ).scalar_one()

        last_audit = session.execute(
            select(AuditLog.timestamp)
            .where(AuditLog.performed_by == user.id)
            .order_by(AuditLog.timestamp.desc()).limit(1)
        ).first()
        last_activity = last_audit[0] if last_audit else None

        d = _user_to_dict(user)
        d["license_count"] = total_count
        d["active_licenses"] = active_count
        d["expired_licenses"] = expired_count
        d["suspended_licenses"] = suspended_count
        d["active_devices"] = device_count
        d["last_activity"] = _ensure_aware(last_activity).isoformat() if last_activity else None
        d["source"] = "admin"
        customers.append(d)

    # ── Query CustomerAccount records (self-registered) ──────
    acct_q = select(CustomerAccount)

    if search:
        search_term = f"%{search}%"
        acct_q = acct_q.where(
            or_(
                CustomerAccount.email.ilike(search_term),
                CustomerAccount.first_name.ilike(search_term),
                CustomerAccount.last_name.ilike(search_term),
            )
        )

    if status_filter:
        acct_q = acct_q.where(CustomerAccount.account_status == status_filter.upper())

    if country:
        acct_q = acct_q.where(CustomerAccount.country.ilike(f"%{country}%"))

    acct_q = acct_q.order_by(CustomerAccount.created_at.desc())
    accounts = session.execute(acct_q).scalars().all()

    for acct in accounts:
        ent_licenses = session.execute(
            select(EntitlementLicense).where(EntitlementLicense.customer_id == acct.id)
        ).scalars().all()

        active_count = sum(1 for l in ent_licenses if l.status == "ACTIVE")
        total_count = len(ent_licenses)

        # Get plan
        plan_record = session.execute(
            select(CustomerPlan).where(
                CustomerPlan.customer_id == acct.id,
                CustomerPlan.status == PlanStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()
        plan_name = plan_record.plan if plan_record else PlanType.FREE.value

        d = _customer_account_to_dict(acct, plan=plan_name)
        d["license_count"] = total_count
        d["active_licenses"] = active_count
        d["expired_licenses"] = 0
        d["suspended_licenses"] = 0
        d["active_devices"] = 0
        d["last_activity"] = _ensure_aware(acct.last_login).isoformat() if acct.last_login else None
        d["source"] = "self-registered"
        customers.append(d)

    # ── Sort merged list ─────────────────────────────────────
    sort_key_map = {
        "name": lambda c: (c.get("first_name") or "", c.get("last_name") or ""),
        "email": lambda c: (c.get("email") or "",),
        "created_at": lambda c: (c.get("created_at") or "",),
        "updated_at": lambda c: (c.get("updated_at") or "",),
    }
    sort_key_fn = sort_key_map.get(sort_by, sort_key_map["created_at"])
    customers.sort(key=sort_key_fn, reverse=(sort_dir == "desc"))

    total = len(customers)

    # ── Paginate ─────────────────────────────────────────────
    if limit > 0:
        customers = customers[offset:offset + limit]
    else:
        customers = customers[offset:]

    return {"customers": customers, "total": total, "limit": limit, "offset": offset}


def create_customer(
    session: Session,
    *,
    email: str,
    first_name: str,
    last_name: str,
    company: str | None = None,
    phone: str | None = None,
    country: str | None = None,
    address: str | None = None,
    city: str | None = None,
    state: str | None = None,
    postal_code: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Create a new customer. Raises ValueError if email already exists."""
    existing = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if existing is not None:
        raise ValueError(f"Customer with email '{email}' already exists")

    user = User(
        email=email, first_name=first_name, last_name=last_name,
        company=company, phone=phone, country=country, address=address,
        city=city, state=state, postal_code=postal_code, notes=notes,
    )
    session.add(user)
    session.flush()

    _create_admin_audit_log(
        session,
        action="admin.customer.create",
        description=f"Admin created customer {email}",
        metadata={"email": email, "first_name": first_name, "last_name": last_name},
    )
    session.commit()

    return _user_to_dict(user)


def update_customer(
    session: Session,
    *,
    user_id: int,
    email: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
    company: str | None = None,
    phone: str | None = None,
    country: str | None = None,
    address: str | None = None,
    city: str | None = None,
    state: str | None = None,
    postal_code: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Update an existing customer. Raises ValueError if not found or email taken."""
    user = session.get(User, user_id)
    if user is None:
        raise ValueError("Customer not found")

    if email is not None and email != user.email:
        existing = session.execute(
            select(User).where(User.email == email, User.id != user_id)
        ).scalar_one_or_none()
        if existing is not None:
            raise ValueError(f"Email '{email}' is already in use")
        user.email = email

    if first_name is not None:
        user.first_name = first_name
    if last_name is not None:
        user.last_name = last_name
    if company is not None:
        user.company = company
    if phone is not None:
        user.phone = phone
    if country is not None:
        user.country = country
    if address is not None:
        user.address = address
    if city is not None:
        user.city = city
    if state is not None:
        user.state = state
    if postal_code is not None:
        user.postal_code = postal_code
    if notes is not None:
        user.notes = notes

    _create_admin_audit_log(
        session,
        action="admin.customer.update",
        description=f"Admin updated customer {user.email}",
        metadata={"user_id": user_id},
    )
    session.commit()
    session.refresh(user)

    return _user_to_dict(user)


def update_customer_status(session: Session, user_id: int, status: str) -> dict[str, Any]:
    """Update customer status (active, inactive, suspended). Raises ValueError if invalid."""
    valid_statuses = {"active", "inactive", "suspended"}
    if status not in valid_statuses:
        raise ValueError(f"Invalid status '{status}'. Must be one of: {', '.join(valid_statuses)}")

    user = session.get(User, user_id)
    if user is None:
        raise ValueError("Customer not found")

    old_status = user.status
    user.status = status

    _create_admin_audit_log(
        session,
        action=f"admin.customer.status_{status}",
        description=f"Admin changed customer {user.email} status from {old_status} to {status}",
        metadata={"user_id": user_id, "old_status": old_status, "new_status": status},
    )
    session.commit()
    session.refresh(user)

    return _user_to_dict(user)


def delete_customer(session: Session, user_id: int) -> dict[str, Any]:
    """Delete a customer. Raises ValueError if not found or has active licenses/devices."""
    user = session.get(User, user_id)
    if user is None:
        raise ValueError("Customer not found")

    active_licenses = session.execute(
        select(sa_func.count())
        .select_from(License)
        .where(License.user_id == user_id, License.status == "active")
    ).scalar_one()

    active_devices = session.execute(
        select(sa_func.count())
        .select_from(Device)
        .join(License, Device.license_id == License.id)
        .where(License.user_id == user_id, Device.status == "active")
    ).scalar_one()

    if active_licenses > 0 or active_devices > 0:
        parts = []
        if active_licenses > 0:
            parts.append(f"{active_licenses} active license(s)")
        if active_devices > 0:
            parts.append(f"{active_devices} active device(s)")
        raise ValueError(
            f"Cannot delete customer — {' and '.join(parts)} found. "
            "Deactivate or transfer licenses before deleting."
        )

    total_licenses = session.execute(
        select(sa_func.count())
        .select_from(License)
        .where(License.user_id == user_id)
    ).scalar_one()

    email = user.email
    session.delete(user)
    session.commit()

    return {"success": True, "message": f"Customer '{email}' deleted ({total_licenses} license(s) removed)"}


def get_customer_profile(session: Session, user_id: int) -> dict[str, Any] | None:
    """Get full customer profile: info, stats, licenses, devices, notes, activity timeline."""
    user = session.get(User, user_id)
    if user is None:
        return None

    user_licenses = session.execute(
        select(License).where(License.user_id == user.id)
    ).scalars().all()

    licenses_data = []
    total_active_devices = 0
    for lic in user_licenses:
        active_devs = session.execute(
            select(sa_func.count())
            .select_from(Device)
            .where(Device.license_id == lic.id, Device.status == "active")
        ).scalar_one()
        total_active_devices += active_devs

        devices = session.execute(
            select(Device).where(Device.license_id == lic.id)
        ).scalars().all()

        licenses_data.append({
            "id": str(lic.id),
            "license_key": lic.license_key,
            "status": lic.status,
            "plan_name": lic.plan.name,
            "edition": lic.plan.edition or lic.plan.name,
            "expiry": _ensure_aware(lic.expiry_date).isoformat() if lic.expiry_date else None,
            "grace_expiry": _ensure_aware(lic.grace_expiry).isoformat() if lic.grace_expiry else None,
            "activation_date": _ensure_aware(lic.activation_date).isoformat() if lic.activation_date else None,
            "max_devices": lic.plan.max_devices,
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

    # Customer notes
    notes = session.execute(
        select(CustomerNote)
        .where(CustomerNote.customer_id == user.id)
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

    # Activity timeline
    license_ids = [l.id for l in user_licenses]
    audit_q = select(AuditLog)
    if license_ids:
        audit_q = audit_q.where(
            or_(
                AuditLog.performed_by == user.id,
                AuditLog.license_id.in_(license_ids),
            )
        )
    else:
        audit_q = audit_q.where(AuditLog.performed_by == user.id)

    recent_audit = session.execute(
        audit_q.order_by(AuditLog.timestamp.desc()).limit(30)
    ).scalars().all()

    audit_data = [
        {
            "id": log.id,
            "timestamp": _ensure_aware(log.timestamp).isoformat() if log.timestamp else None,
            "action": log.action,
            "description": log.description or "",
            "license_id": str(log.license_id) if log.license_id else None,
            "device_id": str(log.device_id) if log.device_id else None,
        }
        for log in recent_audit
    ]

    # Last validation
    last_val = session.execute(
        select(AuditLog.timestamp)
        .where(AuditLog.action == "license.validate.success")
        .order_by(AuditLog.timestamp.desc()).limit(1)
    ).first()
    last_validation = last_val[0] if last_val else None

    # Lifetime activations
    lifetime_activations = session.execute(
        select(sa_func.count())
        .select_from(Activation)
        .join(License, Activation.license_id == License.id)
        .where(License.user_id == user.id)
    ).scalar_one()

    d = _user_to_dict(user)
    d["total_licenses"] = len(user_licenses)
    d["active_licenses"] = sum(1 for l in user_licenses if l.status == "active")
    d["expired_licenses"] = sum(1 for l in user_licenses if l.status == "expired")
    d["suspended_licenses"] = sum(1 for l in user_licenses if l.status == "revoked")
    d["total_active_devices"] = total_active_devices
    d["lifetime_activations"] = lifetime_activations
    d["last_validation"] = _ensure_aware(last_validation).isoformat() if last_validation else None
    d["licenses"] = licenses_data
    d["notes_list"] = notes_data
    d["activity_timeline"] = audit_data
    return d


def get_customer_licenses(session: Session, user_id: int) -> list[dict[str, Any]] | None:
    """Get all licenses for a customer."""
    user = session.get(User, user_id)
    if user is None:
        return None

    user_licenses = session.execute(
        select(License).where(License.user_id == user_id)
    ).scalars().all()

    result = []
    for lic in user_licenses:
        active_devs = session.execute(
            select(sa_func.count())
            .select_from(Device)
            .where(Device.license_id == lic.id, Device.status == "active")
        ).scalar_one()

        result.append({
            "id": str(lic.id),
            "license_key": lic.license_key,
            "status": lic.status,
            "plan_name": lic.plan.name,
            "edition": lic.plan.edition or lic.plan.name,
            "expiry": _ensure_aware(lic.expiry_date).isoformat() if lic.expiry_date else None,
            "activation_date": _ensure_aware(lic.activation_date).isoformat() if lic.activation_date else None,
            "max_devices": lic.plan.max_devices,
            "active_devices": active_devs,
        })

    return result


def get_customer_devices(session: Session, user_id: int) -> list[dict[str, Any]] | None:
    """Get all devices for a customer across all their licenses."""
    user = session.get(User, user_id)
    if user is None:
        return None

    devices = session.execute(
        select(Device)
        .join(License, Device.license_id == License.id)
        .where(License.user_id == user_id)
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
            "activated_at": _ensure_aware(d.activated_at).isoformat() if d.activated_at else None,
            "last_seen": _ensure_aware(d.last_seen).isoformat() if d.last_seen else None,
            "license_key": d.license.license_key if d.license else None,
        }
        for d in devices
    ]


def export_customers_csv(session: Session) -> str:
    """Export all customers with license/device summary as CSV."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID", "Name", "Email", "Company", "Country", "Status",
        "Total Licenses", "Active Licenses", "Expired Licenses",
        "Active Devices", "Created At",
    ])

    users = session.execute(
        select(User).order_by(User.created_at.desc())
    ).scalars().all()

    for user in users:
        user_licenses = session.execute(
            select(License).where(License.user_id == user.id)
        ).scalars().all()

        active_count = sum(1 for l in user_licenses if l.status == "active")
        expired_count = sum(1 for l in user_licenses if l.status == "expired")
        device_count = session.execute(
            select(sa_func.count())
            .select_from(Device)
            .join(License, Device.license_id == License.id)
            .where(License.user_id == user.id, Device.status == "active")
        ).scalar_one()

        writer.writerow([
            user.id,
            f"{user.first_name} {user.last_name}",
            user.email,
            user.company or "",
            user.country or "",
            user.status,
            len(user_licenses),
            active_count,
            expired_count,
            device_count,
            _ensure_aware(user.created_at).isoformat() if user.created_at else "",
        ])

    return output.getvalue()


# ── Customer Notes CRUD ─────────────────────────────────────


def add_customer_note(
    session: Session, user_id: int, content: str, author: str = "admin"
) -> dict[str, Any] | None:
    """Add a note to a customer. Returns None if customer not found."""
    user = session.get(User, user_id)
    if user is None:
        return None

    note = CustomerNote(customer_id=user_id, author=author, content=content)
    session.add(note)
    session.flush()

    _create_admin_audit_log(
        session,
        action="admin.customer.note_add",
        description=f"Admin added note to customer {user.email}",
        metadata={"user_id": user_id, "note_id": note.id},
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
    """Update a customer note. Returns None if note not found."""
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
    """Delete a customer note. Returns False if note not found."""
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
        d["plan_count"] = session.execute(
            select(sa_func.count()).select_from(LicensePlan).where(LicensePlan.product_id == p.id)
        ).scalar_one()
        d["license_count"] = session.execute(
            select(sa_func.count()).select_from(License).where(License.product_id == p.id)
        ).scalar_one()
        d["device_count"] = session.execute(
            select(sa_func.count())
            .select_from(Device)
            .join(License, Device.license_id == License.id)
            .where(License.product_id == p.id)
        ).scalar_one()
        items.append(d)

    return {"items": items, "total": total, "limit": limit, "offset": offset}


def get_product(session: Session, product_id: int) -> dict[str, Any] | None:
    p = session.get(Product, product_id)
    if p is None:
        return None
    d = _product_to_dict(p)
    d["plan_count"] = session.execute(
        select(sa_func.count()).select_from(LicensePlan).where(LicensePlan.product_id == p.id)
    ).scalar_one()
    d["license_count"] = session.execute(
        select(sa_func.count()).select_from(License).where(License.product_id == p.id)
    ).scalar_one()
    d["device_count"] = session.execute(
        select(sa_func.count())
        .select_from(Device)
        .join(License, Device.license_id == License.id)
        .where(License.product_id == p.id)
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
) -> dict[str, Any]:
    existing = session.execute(
        select(Product).where(Product.internal_code == internal_code)
    ).scalar_one_or_none()
    if existing is not None:
        raise ValueError(f"Product with internal_code '{internal_code}' already exists")

    if status not in ("active", "beta", "deprecated", "retired"):
        raise ValueError(f"Invalid status: {status}")

    p = Product(
        name=name,
        internal_code=internal_code,
        short_name=short_name,
        display_name=display_name,
        description=description,
        category=category,
        product_type=product_type,
        edition=edition,
        current_version=current_version,
        minimum_version=minimum_version,
        latest_version=latest_version,
        force_upgrade_version=force_upgrade_version,
        platform=platform,
        download_url=download_url,
        website=website,
        support_email=support_email,
        icon=icon,
        status=status,
        sort_order=sort_order,
        is_free=is_free,
        supports_trial=supports_trial,
        supports_subscription=supports_subscription,
    )
    session.add(p)
    session.flush()

    _create_admin_audit_log(
        session,
        action="admin.product.create",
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
        session,
        action="admin.product.update",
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
        select(sa_func.count()).select_from(License).where(License.product_id == p.id)
    ).scalar_one()
    if license_count > 0:
        raise ValueError(f"Cannot delete product with {license_count} associated licenses")

    _create_admin_audit_log(
        session,
        action="admin.product.delete",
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
        select(sa_func.count()).select_from(License).where(License.product_id == p.id)
    ).scalar_one()

    total_activations = session.execute(
        select(sa_func.count())
        .select_from(Activation)
        .join(License, Activation.license_id == License.id)
        .where(License.product_id == p.id)
    ).scalar_one()

    failed_activations = session.execute(
        select(sa_func.count())
        .select_from(AuditLog)
        .where(AuditLog.action == "license.activate.failed", AuditLog.license_id.in_(
            select(License.id).where(License.product_id == p.id)
        ))
    ).scalar_one()

    total_devices = session.execute(
        select(sa_func.count())
        .select_from(Device)
        .join(License, Device.license_id == License.id)
        .where(License.product_id == p.id)
    ).scalar_one()

    total_customers = session.execute(
        select(sa_func.count(sa_func.distinct(License.user_id)))
        .select_from(License).where(License.product_id == p.id)
    ).scalar_one()

    validations = session.execute(
        select(sa_func.count())
        .select_from(AuditLog)
        .where(AuditLog.action.like("license.validate%"), AuditLog.license_id.in_(
            select(License.id).where(License.product_id == p.id)
        ))
    ).scalar_one()

    refresh_requests = session.execute(
        select(sa_func.count())
        .select_from(AuditLog)
        .where(AuditLog.action.like("license.refresh%"), AuditLog.license_id.in_(
            select(License.id).where(License.product_id == p.id)
        ))
    ).scalar_one()

    return {
        "product_id": p.id,
        "product_name": p.name,
        "customers": total_customers,
        "licenses": total_licenses,
        "devices": total_devices,
        "activations": total_activations,
        "failed_activations": failed_activations,
        "validations": validations,
        "refresh_requests": refresh_requests,
    }


def get_product_plans(session: Session, product_id: int) -> list[dict[str, Any]] | None:
    p = session.get(Product, product_id)
    if p is None:
        return None
    plans = session.execute(
        select(LicensePlan).where(LicensePlan.product_id == product_id).order_by(LicensePlan.id)
    ).scalars().all()
    return [
        {
            "id": pl.id,
            "name": pl.name,
            "edition": pl.edition,
            "duration_days": pl.duration_days,
            "max_devices": pl.max_devices,
            "is_active": pl.is_active,
            "description": pl.description,
            "product_id": pl.product_id,
        }
        for pl in plans
    ]


def get_product_licenses(
    session: Session, product_id: int, *, limit: int = 20, offset: int = 0
) -> dict[str, Any] | None:
    p = session.get(Product, product_id)
    if p is None:
        return None
    query = select(License).where(License.product_id == product_id)
    total = session.execute(
        select(sa_func.count()).select_from(License).where(License.product_id == product_id)
    ).scalar_one()
    licenses = session.execute(
        query.order_by(License.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()
    items = []
    for lic in licenses:
        items.append({
            "id": str(lic.id),
            "license_key": lic.license_key,
            "status": lic.status,
            "email": lic.user.email if lic.user else "—",
            "plan_name": lic.plan.name if lic.plan else "—",
            "expiry": _ensure_aware(lic.expiry_date).isoformat() if lic.expiry_date else None,
            "created_at": _ensure_aware(lic.created_at).isoformat() if lic.created_at else None,
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def get_product_devices(
    session: Session, product_id: int, *, limit: int = 20, offset: int = 0
) -> dict[str, Any] | None:
    p = session.get(Product, product_id)
    if p is None:
        return None
    query = (
        select(Device)
        .join(License, Device.license_id == License.id)
        .where(License.product_id == product_id)
    )
    total = session.execute(
        select(sa_func.count())
        .select_from(Device)
        .join(License, Device.license_id == License.id)
        .where(License.product_id == product_id)
    ).scalar_one()
    devices = session.execute(
        query.order_by(Device.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()
    items = []
    for dev in devices:
        items.append({
            "id": str(dev.id),
            "device_fingerprint": dev.device_fingerprint,
            "device_name": dev.device_name or "—",
            "status": dev.status,
            "app_version": dev.app_version or "—",
            "windows_version": dev.windows_version or "—",
            "activated_at": _ensure_aware(dev.activated_at).isoformat() if dev.activated_at else None,
            "last_seen": _ensure_aware(dev.last_seen).isoformat() if dev.last_seen else None,
            "license_key": dev.license.license_key if dev.license else "—",
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def get_product_dashboard_stats(session: Session) -> dict[str, Any]:
    total = session.execute(select(sa_func.count()).select_from(Product)).scalar_one()
    active = session.execute(
        select(sa_func.count()).select_from(Product).where(Product.status == "active")
    ).scalar_one()
    beta = session.execute(
        select(sa_func.count()).select_from(Product).where(Product.status == "beta")
    ).scalar_one()
    retired = session.execute(
        select(sa_func.count()).select_from(Product).where(Product.status == "retired")
    ).scalar_one()
    total_licenses = session.execute(
        select(sa_func.count()).select_from(License).where(License.product_id.isnot(None))
    ).scalar_one()
    total_activations = session.execute(
        select(sa_func.count())
        .select_from(Activation)
        .join(License, Activation.license_id == License.id)
        .where(License.product_id.isnot(None))
    ).scalar_one()
    return {
        "total_products": total,
        "active_products": active,
        "beta_products": beta,
        "retired_products": retired,
        "total_licenses": total_licenses,
        "total_activations": total_activations,
    }


def get_product_analytics(session: Session) -> dict[str, Any]:
    products = session.execute(select(Product).order_by(Product.id)).scalars().all()

    licenses_by_product: list[dict] = []
    activations_by_product: list[dict] = []
    customers_by_product: list[dict] = []
    devices_by_product: list[dict] = []

    for p in products:
        lic_count = session.execute(
            select(sa_func.count()).select_from(License).where(License.product_id == p.id)
        ).scalar_one()
        act_count = session.execute(
            select(sa_func.count())
            .select_from(Activation)
            .join(License, Activation.license_id == License.id)
            .where(License.product_id == p.id)
        ).scalar_one()
        cust_count = session.execute(
            select(sa_func.count(sa_func.distinct(License.user_id)))
            .select_from(License).where(License.product_id == p.id)
        ).scalar_one()
        dev_count = session.execute(
            select(sa_func.count())
            .select_from(Device)
            .join(License, Device.license_id == License.id)
            .where(License.product_id == p.id)
        ).scalar_one()

        licenses_by_product.append({"label": p.name, "count": lic_count})
        activations_by_product.append({"label": p.name, "count": act_count})
        customers_by_product.append({"label": p.name, "count": cust_count})
        devices_by_product.append({"label": p.name, "count": dev_count})

    top_product = max(licenses_by_product, key=lambda x: x["count"]) if licenses_by_product else {"label": "—", "count": 0}
    most_active = max(activations_by_product, key=lambda x: x["count"]) if activations_by_product else {"label": "—", "count": 0}

    return {
        "licenses_by_product": licenses_by_product,
        "activations_by_product": activations_by_product,
        "customers_by_product": customers_by_product,
        "devices_by_product": devices_by_product,
        "top_product": top_product,
        "most_active_product": most_active,
    }


def generate_license_for_product(
    session: Session,
    email: str,
    first_name: str,
    last_name: str,
    plan_id: int,
    product_id: int | None = None,
) -> dict[str, Any]:
    plan = session.get(LicensePlan, plan_id)
    if plan is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Plan not found")

    if product_id is not None:
        product = session.get(Product, product_id)
        if product is None:
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Product not found")

    user = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if user is None:
        user = User(email=email, first_name=first_name, last_name=last_name)
        session.add(user)
        session.flush()
    else:
        user.first_name = first_name
        user.last_name = last_name

    license_key = _generate_license_key()
    while session.execute(
        select(License).where(License.license_key == license_key)
    ).scalar_one_or_none():
        license_key = _generate_license_key()

    lic = License(
        license_key=license_key,
        user_id=user.id,
        plan_id=plan.id,
        product_id=product_id,
        status="inactive",
    )
    session.add(lic)
    session.flush()

    _create_admin_audit_log(
        session,
        action="admin.license.generate",
        license_=lic,
        description=f"Admin generated new license {license_key} for {email}",
        metadata={"email": email, "plan": plan.name, "product_id": product_id},
    )
    session.commit()

    return {
        "license_id": str(lic.id),
        "license_key": lic.license_key,
        "user_id": user.id,
        "email": user.email,
        "plan_name": plan.name,
        "product_id": product_id,
        "status": lic.status,
    }


# ── Release Management ──────────────────────────────────────

VALID_RELEASE_STATUSES = {"draft", "published", "deprecated", "archived"}
VALID_RELEASE_CHANNELS = {"stable", "beta", "preview", "internal"}
VALID_ARCHITECTURES = {"x64", "arm64", "both"}


def _parse_version_tuple(version: str) -> tuple[int, ...]:
    """Parse a version string like '1.2.3' into a comparable tuple."""
    parts = []
    for part in version.split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def _release_to_dict(r: Release, product: Product | None = None) -> dict[str, Any]:
    """Serialize a Release to a dict."""
    prod = product or r.product
    return {
        "id": r.id,
        "product_id": r.product_id,
        "product_name": prod.name if prod else None,
        "version": r.version,
        "build_number": r.build_number,
        "channel": r.channel,
        "release_date": _ensure_aware(r.release_date).isoformat() if r.release_date else None,
        "minimum_supported_version": r.minimum_supported_version,
        "force_upgrade": r.force_upgrade,
        "critical_update": r.critical_update,
        "download_url": r.download_url,
        "sha256_checksum": r.sha256_checksum,
        "installer_size": r.installer_size,
        "release_notes": r.release_notes,
        "windows_version_support": r.windows_version_support,
        "architecture": r.architecture,
        "status": r.status,
        "download_count": r.download_count,
        "unique_download_count": r.unique_download_count,
        "bandwidth_used": r.bandwidth_used,
        "rollback_count": r.rollback_count,
        "is_rolled_back": r.is_rolled_back,
        "storage_backend": r.storage_backend,
        "storage_path": r.storage_path,
        "signature_fingerprint": r.signature_fingerprint,
        "created_at": _ensure_aware(r.created_at).isoformat() if r.created_at else None,
        "updated_at": _ensure_aware(r.updated_at).isoformat() if r.updated_at else None,
    }


def list_releases(
    session: Session,
    *,
    product_id: int | None = None,
    channel: str | None = None,
    status: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """List releases with filtering and pagination."""
    query = select(Release)
    count_query = select(sa_func.count()).select_from(Release)

    if product_id is not None:
        query = query.where(Release.product_id == product_id)
        count_query = count_query.where(Release.product_id == product_id)
    if channel:
        query = query.where(Release.channel == channel)
        count_query = count_query.where(Release.channel == channel)
    if status:
        query = query.where(Release.status == status)
        count_query = count_query.where(Release.status == status)
    if search:
        query = query.where(
            or_(
                Release.version.ilike(f"%{search}%"),
                Release.build_number.ilike(f"%{search}%"),
                Release.release_notes.ilike(f"%{search}%"),
            )
        )
        count_query = count_query.where(
            or_(
                Release.version.ilike(f"%{search}%"),
                Release.build_number.ilike(f"%{search}%"),
                Release.release_notes.ilike(f"%{search}%"),
            )
        )

    total = session.execute(count_query).scalar_one()
    offset = (page - 1) * page_size
    releases = session.execute(
        query.order_by(Release.created_at.desc()).offset(offset).limit(page_size)
    ).scalars().all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_release_to_dict(r) for r in releases],
    }


def get_release(session: Session, release_id: int) -> dict[str, Any]:
    """Get a single release by ID."""
    r = session.get(Release, release_id)
    if r is None:
        raise ValueError(f"Release {release_id} not found")
    return _release_to_dict(r)


def create_release(
    session: Session,
    *,
    product_id: int,
    version: str,
    build_number: str | None = None,
    channel: str = "stable",
    release_date: datetime | None = None,
    minimum_supported_version: str | None = None,
    force_upgrade: bool = False,
    critical_update: bool = False,
    download_url: str | None = None,
    sha256_checksum: str | None = None,
    installer_size: int | None = None,
    release_notes: str | None = None,
    windows_version_support: str | None = None,
    architecture: str = "x64",
    status: str = "draft",
    storage_backend: str | None = None,
    storage_path: str | None = None,
    signature_fingerprint: str | None = None,
) -> dict[str, Any]:
    """Create a new release."""
    product = session.get(Product, product_id)
    if product is None:
        raise ValueError(f"Product {product_id} not found")

    if channel not in VALID_RELEASE_CHANNELS:
        raise ValueError(f"Invalid channel: {channel}. Must be one of {VALID_RELEASE_CHANNELS}")
    if status not in VALID_RELEASE_STATUSES:
        raise ValueError(f"Invalid status: {status}. Must be one of {VALID_RELEASE_STATUSES}")
    if architecture not in VALID_ARCHITECTURES:
        raise ValueError(f"Invalid architecture: {architecture}. Must be one of {VALID_ARCHITECTURES}")

    existing = session.execute(
        select(Release).where(
            Release.product_id == product_id,
            Release.version == version,
            Release.channel == channel,
        )
    ).scalar_one_or_none()
    if existing:
        raise ValueError(
            f"Release {version} on channel {channel} already exists for this product"
        )

    r = Release(
        product_id=product_id,
        version=version,
        build_number=build_number,
        channel=channel,
        release_date=release_date,
        minimum_supported_version=minimum_supported_version,
        force_upgrade=force_upgrade,
        critical_update=critical_update,
        download_url=download_url,
        sha256_checksum=sha256_checksum,
        installer_size=installer_size,
        release_notes=release_notes,
        windows_version_support=windows_version_support,
        architecture=architecture,
        status=status,
        storage_backend=storage_backend,
        storage_path=storage_path,
        signature_fingerprint=signature_fingerprint,
    )
    session.add(r)
    session.flush()

    _create_admin_audit_log(
        session,
        action="admin.release.create",
        description=f"Created release {version} ({channel}) for product {product.name}",
        metadata={"release_id": r.id, "product_id": product_id, "version": version, "channel": channel},
    )
    session.commit()
    return _release_to_dict(r, product)


def update_release(
    session: Session,
    release_id: int,
    **kwargs: Any,
) -> dict[str, Any]:
    """Update a release. Only draft or deprecated releases can be edited."""
    r = session.get(Release, release_id)
    if r is None:
        raise ValueError(f"Release {release_id} not found")

    if r.status == "published" and "status" not in kwargs:
        raise ValueError("Published releases cannot be edited. Archive or deprecate first.")

    if "channel" in kwargs and kwargs["channel"] not in VALID_RELEASE_CHANNELS:
        raise ValueError(f"Invalid channel: {kwargs['channel']}")
    if "status" in kwargs and kwargs["status"] not in VALID_RELEASE_STATUSES:
        raise ValueError(f"Invalid status: {kwargs['status']}")
    if "architecture" in kwargs and kwargs["architecture"] not in VALID_ARCHITECTURES:
        raise ValueError(f"Invalid architecture: {kwargs['architecture']}")

    for key, value in kwargs.items():
        if value is not None and hasattr(r, key):
            setattr(r, key, value)

    _create_admin_audit_log(
        session,
        action="admin.release.update",
        description=f"Updated release {r.version} (ID: {release_id})",
        metadata={"release_id": release_id, "fields": list(kwargs.keys())},
    )
    session.commit()
    return _release_to_dict(r)


def delete_release(session: Session, release_id: int) -> dict[str, Any]:
    """Delete a release. Only draft or archived releases can be deleted."""
    r = session.get(Release, release_id)
    if r is None:
        raise ValueError(f"Release {release_id} not found")

    if r.status in ("published", "deprecated"):
        raise ValueError(f"Cannot delete release in '{r.status}' status. Archive first.")

    product_name = r.product.name if r.product else "Unknown"
    version = r.version

    session.delete(r)
    _create_admin_audit_log(
        session,
        action="admin.release.delete",
        description=f"Deleted release {version} for product {product_name}",
        metadata={"release_id": release_id, "version": version},
    )
    session.commit()
    return {"success": True, "release_id": release_id}


def publish_release(session: Session, release_id: int) -> dict[str, Any]:
    """Publish a draft release."""
    r = session.get(Release, release_id)
    if r is None:
        raise ValueError(f"Release {release_id} not found")

    if r.status != "draft":
        raise ValueError(f"Only draft releases can be published. Current status: {r.status}")

    if not r.download_url and not r.storage_path:
        raise ValueError("Release must have a download URL or uploaded file before publishing")

    r.status = "published"
    if r.release_date is None:
        r.release_date = datetime.now(timezone.utc)

    product_name = r.product.name if r.product else "Unknown"

    _create_admin_audit_log(
        session,
        action="admin.release.publish",
        description=f"Published release {r.version} ({r.channel}) for product {product_name}",
        metadata={"release_id": release_id, "version": r.version, "channel": r.channel},
    )
    session.commit()
    return _release_to_dict(r)


def rollback_release(session: Session, release_id: int) -> dict[str, Any]:
    """Rollback a published release.

    Marks the release as rolled back and reverts product version fields
    to the previous published release on the same channel.
    """
    r = session.get(Release, release_id)
    if r is None:
        raise ValueError(f"Release {release_id} not found")

    if r.status != "published":
        raise ValueError(f"Only published releases can be rolled back. Current status: {r.status}")

    r.is_rolled_back = True
    r.status = "deprecated"
    r.rollback_count += 1

    product = r.product
    product_name = product.name if product else "Unknown"

    # Find the previous published release on the same channel
    prev = session.execute(
        select(Release).where(
            Release.product_id == r.product_id,
            Release.channel == r.channel,
            Release.status == "published",
            Release.id != r.id,
        ).order_by(Release.release_date.desc())
    ).scalars().first()

    if prev:
        # Update product version fields to the previous release
        if product:
            if r.channel == "stable":
                product.current_version = prev.version
            elif r.channel == "beta":
                product.latest_version = prev.version

    _create_admin_audit_log(
        session,
        action="admin.release.rollback",
        description=f"Rolled back release {r.version} ({r.channel}) for product {product_name}",
        metadata={
            "release_id": release_id,
            "version": r.version,
            "channel": r.channel,
            "previous_release_id": prev.id if prev else None,
            "previous_version": prev.version if prev else None,
        },
    )
    session.commit()
    return _release_to_dict(r)


def get_release_stats(session: Session, release_id: int) -> dict[str, Any]:
    """Get statistics for a single release."""
    r = session.get(Release, release_id)
    if r is None:
        raise ValueError(f"Release {release_id} not found")

    total_downloads = session.execute(
        select(sa_func.count()).select_from(ReleaseDownload)
        .where(ReleaseDownload.release_id == release_id)
    ).scalar_one()

    unique_downloads = session.execute(
        select(sa_func.count(sa_func.distinct(ReleaseDownload.device_fingerprint)))
        .select_from(ReleaseDownload)
        .where(ReleaseDownload.release_id == release_id)
    ).scalar_one()

    completed = session.execute(
        select(sa_func.count()).select_from(ReleaseDownload)
        .where(ReleaseDownload.release_id == release_id, ReleaseDownload.download_status == "completed")
    ).scalar_one()

    failed = session.execute(
        select(sa_func.count()).select_from(ReleaseDownload)
        .where(ReleaseDownload.release_id == release_id, ReleaseDownload.download_status == "failed")
    ).scalar_one()

    return {
        "release_id": release_id,
        "version": r.version,
        "channel": r.channel,
        "status": r.status,
        "downloads": total_downloads,
        "unique_downloads": unique_downloads,
        "completed_downloads": completed,
        "failed_downloads": failed,
        "bandwidth_used": r.bandwidth_used,
        "rollback_count": r.rollback_count,
        "is_rolled_back": r.is_rolled_back,
    }


def get_product_release_stats(session: Session, product_id: int) -> dict[str, Any]:
    """Get release statistics for a product."""
    product = session.get(Product, product_id)
    if product is None:
        raise ValueError(f"Product {product_id} not found")

    total_releases = session.execute(
        select(sa_func.count()).select_from(Release)
        .where(Release.product_id == product_id)
    ).scalar_one()

    published_releases = session.execute(
        select(sa_func.count()).select_from(Release)
        .where(Release.product_id == product_id, Release.status == "published")
    ).scalar_one()

    draft_releases = session.execute(
        select(sa_func.count()).select_from(Release)
        .where(Release.product_id == product_id, Release.status == "draft")
    ).scalar_one()

    # Current stable
    stable = session.execute(
        select(Release).where(
            Release.product_id == product_id,
            Release.channel == "stable",
            Release.status == "published",
        ).order_by(Release.release_date.desc())
    ).scalars().first()

    # Latest beta
    beta = session.execute(
        select(Release).where(
            Release.product_id == product_id,
            Release.channel == "beta",
            Release.status == "published",
        ).order_by(Release.release_date.desc())
    ).scalars().first()

    # Latest preview
    preview = session.execute(
        select(Release).where(
            Release.product_id == product_id,
            Release.channel == "preview",
            Release.status == "published",
        ).order_by(Release.release_date.desc())
    ).scalars().first()

    total_downloads = session.execute(
        select(sa_func.count()).select_from(ReleaseDownload)
        .join(Release, ReleaseDownload.release_id == Release.id)
        .where(Release.product_id == product_id)
    ).scalar_one()

    rollbacks = session.execute(
        select(sa_func.count()).select_from(Release)
        .where(Release.product_id == product_id, Release.is_rolled_back == True)  # noqa: E712
    ).scalar_one()

    return {
        "product_id": product_id,
        "product_name": product.name,
        "total_releases": total_releases,
        "published_releases": published_releases,
        "draft_releases": draft_releases,
        "current_stable": stable.version if stable else None,
        "latest_beta": beta.version if beta else None,
        "latest_preview": preview.version if preview else None,
        "total_downloads": total_downloads,
        "rollback_count": rollbacks,
    }


def get_release_dashboard_stats(session: Session) -> dict[str, Any]:
    """Get dashboard statistics for releases across all products."""
    now = datetime.now(timezone.utc)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    total_releases = session.execute(
        select(sa_func.count()).select_from(Release)
    ).scalar_one()

    published = session.execute(
        select(sa_func.count()).select_from(Release)
        .where(Release.status == "published")
    ).scalar_one()

    drafts = session.execute(
        select(sa_func.count()).select_from(Release)
        .where(Release.status == "draft")
    ).scalar_one()

    downloads_today = session.execute(
        select(sa_func.count()).select_from(ReleaseDownload)
        .where(ReleaseDownload.downloaded_at >= day_start)
    ).scalar_one()

    critical_pending = session.execute(
        select(sa_func.count()).select_from(Release)
        .where(Release.critical_update == True, Release.status == "published")  # noqa: E712
    ).scalar_one()

    # Most downloaded product
    most_downloaded = session.execute(
        select(
            Product.name,
            sa_func.count(ReleaseDownload.id).label("dl_count"),
        )
        .select_from(ReleaseDownload)
        .join(Release, ReleaseDownload.release_id == Release.id)
        .join(Product, Release.product_id == Product.id)
        .group_by(Product.id, Product.name)
        .order_by(sa_func.count(ReleaseDownload.id).desc())
        .limit(1)
    ).first()

    # Latest releases
    latest_releases = session.execute(
        select(Release).order_by(Release.created_at.desc()).limit(5)
    ).scalars().all()

    return {
        "total_releases": total_releases,
        "published_releases": published,
        "draft_releases": drafts,
        "downloads_today": downloads_today,
        "critical_updates_pending": critical_pending,
        "most_downloaded_product": {
            "name": most_downloaded[0] if most_downloaded else None,
            "downloads": most_downloaded[1] if most_downloaded else 0,
        },
        "latest_releases": [
            {
                "id": r.id,
                "version": r.version,
                "channel": r.channel,
                "product_name": r.product.name if r.product else None,
                "status": r.status,
                "critical_update": r.critical_update,
            }
            for r in latest_releases
        ],
    }


def get_release_analytics(session: Session, product_id: int | None = None) -> dict[str, Any]:
    """Get analytics data for releases."""
    query = select(Release)
    if product_id is not None:
        query = query.where(Release.product_id == product_id)

    releases = session.execute(query).scalars().all()

    # Downloads by channel
    channel_stats: dict[str, dict[str, int]] = {}
    for r in releases:
        if r.channel not in channel_stats:
            channel_stats[r.channel] = {"downloads": 0, "releases": 0}
        channel_stats[r.channel]["downloads"] += r.download_count
        channel_stats[r.channel]["releases"] += 1

    # Version distribution (downloads per version)
    version_dist = []
    for r in releases:
        if r.download_count > 0:
            version_dist.append({
                "label": r.version,
                "count": r.download_count,
                "channel": r.channel,
            })
    version_dist.sort(key=lambda x: x["count"], reverse=True)

    # Channel distribution
    channel_dist = [
        {"label": ch, "count": stats["releases"]}
        for ch, stats in channel_stats.items()
    ]

    return {
        "channel_stats": [
            {"label": ch, "downloads": stats["downloads"], "releases": stats["releases"]}
            for ch, stats in channel_stats.items()
        ],
        "version_distribution": version_dist[:20],
        "channel_distribution": channel_dist,
    }


def check_for_update(
    session: Session,
    *,
    product_code: str,
    current_version: str,
    channel: str = "stable",
    architecture: str = "x64",
    windows_version: str | None = None,
) -> dict[str, Any]:
    """Check if an update is available for a product.

    This is the public API used by the SDK.
    """
    product = session.execute(
        select(Product).where(Product.internal_code == product_code)
    ).scalar_one_or_none()

    if product is None:
        return {
            "product_found": False,
            "update_available": False,
            "force_upgrade": False,
            "critical": False,
            "latest_version": None,
            "download_url": None,
            "sha256": None,
            "release_notes": None,
            "file_size": None,
        }

    # Find the latest published release on the requested channel
    query = select(Release).where(
        Release.product_id == product.id,
        Release.channel == channel,
        Release.status == "published",
        Release.is_rolled_back == False,  # noqa: E712
    )

    # Architecture filter
    releases = session.execute(
        query.order_by(Release.release_date.desc())
    ).scalars().all()

    # Filter by architecture compatibility
    compatible = []
    for r in releases:
        if r.architecture == "both" or r.architecture == architecture:
            compatible.append(r)

    if not compatible:
        return {
            "product_found": True,
            "product_name": product.name,
            "update_available": False,
            "force_upgrade": False,
            "critical": False,
            "latest_version": current_version,
            "download_url": None,
            "sha256": None,
            "release_notes": None,
            "file_size": None,
        }

    latest = compatible[0]
    current_ver = _parse_version_tuple(current_version)
    latest_ver = _parse_version_tuple(latest.version)

    update_available = latest_ver > current_ver

    # Check minimum supported version
    if latest.minimum_supported_version:
        min_ver = _parse_version_tuple(latest.minimum_supported_version)
        if current_ver < min_ver:
            update_available = True
            force_upgrade = True
        else:
            force_upgrade = latest.force_upgrade
    else:
        force_upgrade = latest.force_upgrade

    return {
        "product_found": True,
        "product_name": product.name,
        "update_available": update_available,
        "force_upgrade": force_upgrade if update_available else False,
        "critical": latest.critical_update if update_available else False,
        "latest_version": latest.version,
        "current_version": current_version,
        "download_url": latest.download_url,
        "sha256": latest.sha256_checksum,
        "release_notes": latest.release_notes,
        "file_size": latest.installer_size,
        "channel": latest.channel,
        "architecture": latest.architecture,
        "release_id": latest.id,
    }


def track_download(
    session: Session,
    release_id: int,
    *,
    device_fingerprint: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    app_version: str | None = None,
    windows_version: str | None = None,
    architecture: str | None = None,
    download_status: str = "completed",
) -> dict[str, Any]:
    """Track a download event for analytics."""
    r = session.get(Release, release_id)
    if r is None:
        raise ValueError(f"Release {release_id} not found")

    dl = ReleaseDownload(
        release_id=release_id,
        device_fingerprint=device_fingerprint,
        ip_address=ip_address,
        user_agent=user_agent,
        app_version=app_version,
        windows_version=windows_version,
        architecture=architecture,
        download_status=download_status,
    )
    session.add(dl)

    # Update aggregate counters
    r.download_count += 1
    if device_fingerprint:
        # Check if this device has downloaded this release before
        existing = session.execute(
            select(sa_func.count()).select_from(ReleaseDownload)
            .where(
                ReleaseDownload.release_id == release_id,
                ReleaseDownload.device_fingerprint == device_fingerprint,
                ReleaseDownload.id != dl.id,
            )
        ).scalar_one()
        if existing == 0:
            r.unique_download_count += 1

    if r.installer_size and download_status == "completed":
        r.bandwidth_used += r.installer_size

    session.commit()
    return {
        "download_id": dl.id,
        "release_id": release_id,
        "download_count": r.download_count,
        "unique_download_count": r.unique_download_count,
    }


# ── Settings (database-backed) ──────────────────────────────

SETTING_DEFAULTS: dict[str, dict[str, tuple[str, str, str]]] = {
    "general": {
        "company_name": ("Advanced Vision Software LLC", "string", "Company legal name"),
        "brand_name": ("AVS Shield", "string", "Brand name shown to users"),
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
        "footer_text": ("AVS Shield", "string", "Footer text"),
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
        "smtp_sender_name": ("AVS Shield", "string", "Sender display name"),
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
        "avs_pc_optimizer_enabled": ("true", "bool", "AVS Shield Optimizer"),
        "avs_antivirus_enabled": ("false", "bool", "AVS Shield Antivirus"),
        "avs_vpn_enabled": ("false", "bool", "AVS Shield VPN"),
        "avs_driver_updater_enabled": ("false", "bool", "AVS Driver Updater"),
        "avs_password_manager_enabled": ("false", "bool", "AVS Password Manager"),
        "avs_mobile_security_enabled": ("false", "bool", "AVS Mobile Security"),
    },
}

SETTING_CATEGORIES = list(SETTING_DEFAULTS.keys())


def seed_settings(session: Session) -> int:
    """Insert default settings if they don't exist. Returns count of inserted rows."""
    inserted = 0
    for category, keys in SETTING_DEFAULTS.items():
        for key, (default_value, value_type, description) in keys.items():
            existing = session.execute(
                select(Setting).where(
                    Setting.category == category,
                    Setting.key == key,
                )
            ).scalar_one_or_none()
            if existing is None:
                session.add(Setting(
                    category=category,
                    key=key,
                    value=default_value,
                    value_type=value_type,
                    description=description,
                ))
                inserted += 1
    if inserted:
        session.commit()
    return inserted


def _cast_value(value: str | None, value_type: str) -> Any:
    """Cast a stored string value to its typed Python equivalent."""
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
    """Return all settings grouped by category with typed values."""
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
    """Return settings for a single category with typed values."""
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
    """Update multiple settings in a category. Returns summary."""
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
    """Return branding and general settings for public/desktop app consumption.

    This endpoint is designed for future AVS desktop applications to retrieve
    branding, support links, and company information without admin auth.
    """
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
    """Return license, product, and update defaults for desktop app consumption."""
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
    """Return feature flags as a simple key->bool map."""
    seed_settings(session)
    flags = get_settings_by_category(session, "feature_flags")
    return {k: v["value"] for k, v in flags.items()}


def test_email_config(session: Session) -> dict[str, Any]:
    """Test SMTP email configuration by checking settings are present."""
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
        return {
            "configured": False,
            "issues": issues,
            "message": "Email not fully configured: " + "; ".join(issues),
        }

    return {
        "configured": True,
        "host": host,
        "port": port,
        "username": username,
        "sender": sender,
        "message": f"SMTP configuration looks valid (host={host}, port={port}). Test email sending requires SMTP library integration.",
    }


def test_storage_connection_db(session: Session) -> dict[str, Any]:
    """Test storage connection using database-backed settings."""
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
        return {
            "backend": "local",
            "connected": exists,
            "writable": writable,
            "path": path,
            "message": "Directory accessible and writable" if writable else "Directory not accessible or not writable",
        }

    if backend in ("s3", "r2"):
        access_key = storage.get("s3_access_key", {}).get("value", "")
        secret_key = storage.get("s3_secret_key", {}).get("value", "")
        bucket = storage.get("s3_bucket", {}).get("value", "")
        if not access_key or not secret_key or not bucket:
            return {
                "backend": backend,
                "connected": False,
                "message": "S3/R2 not fully configured (missing access key, secret key, or bucket)",
            }
        return {
            "backend": backend,
            "connected": True,
            "bucket": bucket,
            "region": storage.get("s3_region", {}).get("value", "us-east-1"),
            "message": f"Configuration present for bucket '{bucket}'",
        }

    if backend == "azure":
        conn_str = storage.get("azure_connection_string", {}).get("value", "")
        container = storage.get("azure_container", {}).get("value", "")
        if not conn_str or not container:
            return {
                "backend": "azure",
                "connected": False,
                "message": "Azure Blob not fully configured (missing connection string or container)",
            }
        return {
            "backend": "azure",
            "connected": True,
            "container": container,
            "message": f"Configuration present for container '{container}'",
        }

    if backend == "gcs":
        bucket = storage.get("gcs_bucket", {}).get("value", "")
        project = storage.get("gcs_project_id", {}).get("value", "")
        if not bucket or not project:
            return {
                "backend": "gcs",
                "connected": False,
                "message": "GCS not fully configured (missing bucket or project ID)",
            }
        return {
            "backend": "gcs",
            "connected": True,
            "bucket": bucket,
            "project": project,
            "message": f"Configuration present for bucket '{bucket}'",
        }

    return {
        "backend": backend,
        "connected": False,
        "message": f"Unknown storage backend: {backend}",
    }


# ── Product Downloads ────────────────────────────────────────


def list_product_downloads(session: Session, product_id: int) -> dict[str, Any] | None:
    """List all downloads for a product."""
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
    """Create a download record for a product."""
    product = session.get(Product, product_id)
    if product is None:
        raise ValueError(f"Product {product_id} not found")

    dl = ProductDownload(
        product_id=product_id,
        platform=platform,
        download_url=download_url,
        version=version,
        file_size=file_size,
        checksum=checksum,
        is_active=is_active,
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
    """Upgrade a customer from FREE to PROFESSIONAL.

    1. Mark existing FREE plan as UPGRADED.
    2. Create new PROFESSIONAL plan.
    3. Create PROFESSIONAL entitlement for AVS_PC_OPTIMIZER.
    4. Issue a license from the entitlement.

    Raises:
        ValueError: If customer not found or already PROFESSIONAL.
    """
    from app.customer.plan_service import upgrade_to_professional
    from app.customer.license_service import LicenseService
    from app.config.platform_config import PRODUCT_CODES

    acct = session.get(CustomerAccount, customer_id)
    if acct is None:
        raise ValueError(f"Customer {customer_id} not found")

    # Check current plan
    current_plan = session.execute(
        select(CustomerPlan).where(
            CustomerPlan.customer_id == customer_id,
            CustomerPlan.status == PlanStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if current_plan and current_plan.plan == PlanType.PROFESSIONAL.value:
        raise ValueError("Customer is already on PROFESSIONAL plan")

    # 1. Upgrade plan
    new_plan = upgrade_to_professional(session, customer_id, reason=reason)

    # 2. Create PROFESSIONAL entitlement
    from app.models.customer_entitlement import (
        CustomerEntitlement,
        Edition,
        EntitlementSource,
        EntitlementStatus,
        ActivationType,
    )
    from datetime import datetime, timezone

    product_code = PRODUCT_CODES.get("optimizer", "AVS_PC_OPTIMIZER")
    product = session.execute(
        select(Product).where(Product.internal_code == product_code)
    ).scalar_one_or_none()
    if product is None:
        raise ValueError(f"Product '{product_code}' not found")

    # Check for existing entitlement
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
        # Update existing entitlement to PROFESSIONAL
        existing_ent.edition = Edition.PROFESSIONAL.value
        session.flush()

    session.commit()

    # 3. Issue license
    license_result = LicenseService.issueLicense(session, customer_id, product_code)

    return {
        "customer_id": customer_id,
        "plan": new_plan.plan,
        "plan_status": new_plan.status,
        "license": license_result.get("license"),
        "issued": license_result.get("issued", False),
    }
