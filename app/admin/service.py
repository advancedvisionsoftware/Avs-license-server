"""Admin service layer — business logic for the Admin Portal.

Production architecture: only CustomerAccount, CustomerSubscription, EntitlementLicense,
Device, Product, ProductRelease, ProductDownload, Setting, AuditLog, CustomerNote.
No legacy User/License/LicensePlan/Activation/Release models.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func as sa_func, or_, select
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.models.audit_log import AuditLog
from app.models.customer_account import CustomerAccount
from app.models.customer_entitlement import CustomerEntitlement
from app.models.customer_note import CustomerNote
from app.models.customer_subscription import CustomerSubscription, SubscriptionStatus, SubscriptionPlan
from app.models.device import Device
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product, ProductDownload
from app.models.setting import Setting

GRACE_PERIOD_DAYS = 7


# ── Helpers ─────────────────────────────────────────────────


def _ensure_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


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
    return {
        "registrations": _count_action("customer.register"),
        "logins": _count_action("customer.login"),
        "license_issued": _count_action("license.issued"),
        "upgrades": _count_action("admin.customer.upgrade"),
    }


def get_chart_data(session: Session, period: str = "30d") -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    if period == "90d":
        start = now - timedelta(days=90)
    elif period == "7d":
        start = now - timedelta(days=7)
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

    return {
        "registrations": [{"date": k, "count": v} for k, v in sorted(reg_data.items())],
        "license_growth": [{"date": k, "count": v} for k, v in sorted(reg_data.items())],
        "activations_by_day": [{"date": k, "count": v} for k, v in sorted(reg_data.items())],
        "plan_distribution": _get_plan_distribution(session),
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
    total = session.execute(select(sa_func.count()).select_from(Device)).scalar_one()
    active = session.execute(
        select(sa_func.count()).select_from(Device).where(Device.status == "active")
    ).scalar_one()
    recently_seen = session.execute(
        select(sa_func.count()).select_from(Device).where(Device.last_seen >= last_24h)
    ).scalar_one()
    return {"total": total, "active": active, "recently_seen": recently_seen}


def get_system_health(session: Session) -> dict[str, Any]:
    from app import __version__
    from app.database.health import check_database_connected, get_migration_version
    db_ok = check_database_connected()
    migration = get_migration_version() if db_ok else None
    return {
        "version": __version__,
        "database_connected": db_ok,
        "migration_version": migration,
    }


def get_recent_activity(session: Session, limit: int = 25) -> list[dict]:
    logs = session.execute(
        select(AuditLog).order_by(AuditLog.timestamp.desc()).limit(limit)
    ).scalars().all()
    return [
        {
            "id": log.id,
            "timestamp": _ensure_aware(log.timestamp).isoformat() if log.timestamp else None,
            "action": log.action,
            "description": log.description or "",
            "entity_type": log.entity_type,
            "entity_id": log.entity_id,
        }
        for log in logs
    ]


def get_recent_customers(session: Session, limit: int = 10) -> list[dict]:
    accounts = session.execute(
        select(CustomerAccount).order_by(CustomerAccount.created_at.desc()).limit(limit)
    ).scalars().all()
    return [
        {
            "id": acct.id,
            "email": acct.email,
            "first_name": acct.first_name,
            "last_name": acct.last_name,
            "created_at": _ensure_aware(acct.created_at).isoformat() if acct.created_at else None,
        }
        for acct in accounts
    ]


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
    return {
        "id": lic.id,
        "uuid": lic.uuid,
        "license_key": lic.license_key,
        "edition": lic.edition,
        "status": lic.status,
        "activation_type": lic.activation_type,
        "issued_at": _ensure_aware(lic.issued_at).isoformat() if lic.issued_at else None,
        "expires_at": _ensure_aware(lic.expires_at).isoformat() if lic.expires_at else None,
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
                "device_name": d.device_name,
                "status": d.status,
                "activated_at": _ensure_aware(d.activated_at).isoformat() if d.activated_at else None,
                "last_seen": _ensure_aware(d.last_seen).isoformat() if d.last_seen else None,
            }
            for d in devices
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
    query = select(Device, EntitlementLicense).join(
        EntitlementLicense, Device.license_id == EntitlementLicense.id
    )
    count_query = select(sa_func.count()).select_from(Device)

    if search:
        pattern = f"%{search}%"
        query = query.where(
            or_(
                Device.device_fingerprint.ilike(pattern),
                Device.device_name.ilike(pattern),
                EntitlementLicense.license_key.ilike(pattern),
            )
        )
    if status:
        query = query.where(Device.status == status)
        count_query = count_query.where(Device.status == status)

    total = session.execute(count_query).scalar_one()
    results = session.execute(
        query.order_by(Device.created_at.desc()).limit(limit).offset(offset)
    ).all()

    return {
        "items": [
            {
                "id": str(dev.id),
                "device_fingerprint": dev.device_fingerprint,
                "device_name": dev.device_name or "—",
                "status": dev.status,
                "app_version": dev.app_version or "—",
                "windows_version": dev.windows_version or "—",
                "license_key": lic.license_key,
                "activated_at": _ensure_aware(dev.activated_at).isoformat() if dev.activated_at else None,
                "last_seen": _ensure_aware(dev.last_seen).isoformat() if dev.last_seen else None,
            }
            for dev, lic in results
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


# ── Customer Management ─────────────────────────────────────


def _customer_account_to_dict(acct: CustomerAccount, plan: str = "FREE") -> dict[str, Any]:
    return {
        "id": acct.id,
        "email": acct.email,
        "first_name": acct.first_name,
        "last_name": acct.last_name,
        "phone": acct.phone_number,
        "country": acct.country,
        "status": acct.account_status.lower() if acct.account_status else "active",
        "plan": plan,
        "marketing_email_consent": acct.marketing_email_consent,
        "marketing_sms_consent": acct.marketing_sms_consent,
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
    active = session.execute(
        select(sa_func.count()).select_from(CustomerAccount)
        .where(CustomerAccount.account_status == "ACTIVE")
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
    return {
        "total_customers": total,
        "active_customers": active,
        "suspended_customers": suspended,
        "new_this_month": new_this_month,
        "free_subscriptions": free_count,
        "professional_subscriptions": pro_count,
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

    if status_filter:
        base_q = base_q.where(CustomerAccount.account_status == status_filter.upper())

    if country:
        base_q = base_q.where(CustomerAccount.country.ilike(f"%{country}%"))

    sort_col = getattr(CustomerAccount, sort_by, CustomerAccount.created_at)
    if sort_dir == "asc":
        base_q = base_q.order_by(sort_col.asc())
    else:
        base_q = base_q.order_by(sort_col.desc())

    accounts = session.execute(base_q).scalars().all()

    customers = []
    for acct in accounts:
        sub_record = session.execute(
            select(CustomerSubscription).where(
                CustomerSubscription.customer_id == acct.id,
                CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()
        plan_name = sub_record.plan if sub_record else SubscriptionPlan.FREE.value

        if plan_filter and plan_filter.upper() != plan_name.upper():
            continue

        ent_licenses = session.execute(
            select(EntitlementLicense).where(EntitlementLicense.customer_id == acct.id)
        ).scalars().all()
        active_count = sum(1 for l in ent_licenses if l.status == LicenseStatus.ACTIVE.value)
        total_count = len(ent_licenses)

        device_count = session.execute(
            select(sa_func.count()).select_from(Device)
            .join(EntitlementLicense, Device.license_id == EntitlementLicense.id)
            .where(EntitlementLicense.customer_id == acct.id, Device.status == "active")
        ).scalar_one()

        d = _customer_account_to_dict(acct, plan=plan_name)
        d["license_count"] = total_count
        d["active_licenses"] = active_count
        d["active_devices"] = device_count
        d["last_activity"] = _ensure_aware(acct.last_login).isoformat() if acct.last_login else None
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
        .join(EntitlementLicense, Device.license_id == EntitlementLicense.id)
        .where(EntitlementLicense.customer_id == customer_id)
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
    from app.config.platform_config import PRODUCT_CODES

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
        select(Product).where(Product.internal_code == product_code)
    ).scalar_one_or_none()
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
