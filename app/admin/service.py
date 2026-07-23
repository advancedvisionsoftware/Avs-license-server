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

from app.models.activation import Activation
from app.models.audit_log import AuditLog
from app.models.device import Device
from app.models.license import License
from app.models.license_plan import LicensePlan
from app.models.user import User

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


def list_customers(
    session: Session,
    *,
    search: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """List all customers with optional search, pagination, and summary stats."""
    base_q = select(User)

    if search:
        search_term = f"%{search}%"
        base_q = base_q.where(
            or_(
                User.email.ilike(search_term),
                User.first_name.ilike(search_term),
                User.last_name.ilike(search_term),
            )
        )

    total = session.execute(
        select(sa_func.count()).select_from(base_q.subquery())
    ).scalar_one()

    users = session.execute(
        base_q.order_by(User.created_at.desc())
        .offset(offset)
        .limit(limit)
    ).scalars().all()

    customers = []
    for user in users:
        user_licenses = session.execute(
            select(License).where(License.user_id == user.id)
        ).scalars().all()

        active_count = sum(1 for l in user_licenses if l.status == "active")
        total_count = len(user_licenses)

        device_count = session.execute(
            select(sa_func.count())
            .select_from(Device)
            .join(License, Device.license_id == License.id)
            .where(License.user_id == user.id, Device.status == "active")
        ).scalar_one()

        customers.append({
            "id": user.id,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "notes": user.notes,
            "created_at": _ensure_aware(user.created_at).isoformat() if user.created_at else None,
            "license_count": total_count,
            "active_licenses": active_count,
            "active_devices": device_count,
        })

    return {"customers": customers, "total": total, "limit": limit, "offset": offset}


def create_customer(
    session: Session,
    *,
    email: str,
    first_name: str,
    last_name: str,
    notes: str | None = None,
) -> dict[str, Any]:
    """Create a new customer. Raises ValueError if email already exists."""
    existing = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if existing is not None:
        raise ValueError(f"Customer with email '{email}' already exists")

    user = User(email=email, first_name=first_name, last_name=last_name, notes=notes)
    session.add(user)
    session.flush()

    _create_admin_audit_log(
        session,
        action="admin.customer.create",
        description=f"Admin created customer {email}",
        metadata={"email": email, "first_name": first_name, "last_name": last_name},
    )
    session.commit()

    return {
        "id": user.id,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "notes": user.notes,
        "created_at": _ensure_aware(user.created_at).isoformat() if user.created_at else None,
    }


def update_customer(
    session: Session,
    *,
    user_id: int,
    email: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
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

    return {
        "id": user.id,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "notes": user.notes,
        "created_at": _ensure_aware(user.created_at).isoformat() if user.created_at else None,
    }


def delete_customer(session: Session, user_id: int) -> dict[str, Any]:
    """Delete a customer. Raises ValueError if not found or has active licenses."""
    user = session.get(User, user_id)
    if user is None:
        raise ValueError("Customer not found")

    active_licenses = session.execute(
        select(sa_func.count())
        .select_from(License)
        .where(License.user_id == user_id, License.status == "active")
    ).scalar_one()

    if active_licenses > 0:
        raise ValueError(
            f"Cannot delete customer — {active_licenses} active license(s) found. "
            "Revoke or deactivate all licenses first."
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
    """Get full customer profile: info, licenses with devices, and recent audit logs."""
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
                    "status": d.status,
                    "activated_at": _ensure_aware(d.activated_at).isoformat() if d.activated_at else None,
                    "last_seen": _ensure_aware(d.last_seen).isoformat() if d.last_seen else None,
                }
                for d in devices
            ],
        })

    recent_audit = session.execute(
        select(AuditLog)
        .where(AuditLog.performed_by == user.id)
        .order_by(AuditLog.timestamp.desc())
        .limit(20)
    ).scalars().all()

    audit_data = [
        {
            "id": log.id,
            "timestamp": _ensure_aware(log.timestamp).isoformat() if log.timestamp else None,
            "action": log.action,
            "description": log.description or "",
        }
        for log in recent_audit
    ]

    return {
        "id": user.id,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "notes": user.notes,
        "created_at": _ensure_aware(user.created_at).isoformat() if user.created_at else None,
        "updated_at": _ensure_aware(user.updated_at).isoformat() if user.updated_at else None,
        "total_licenses": len(user_licenses),
        "active_licenses": sum(1 for l in user_licenses if l.status == "active"),
        "total_active_devices": total_active_devices,
        "licenses": licenses_data,
        "audit_history": audit_data,
    }
