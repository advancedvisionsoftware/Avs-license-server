"""Tests for ORM model relationships and data integrity."""

from __future__ import annotations

import uuid

from app.database.connection import SessionLocal
from app.models.activation import Activation
from app.models.audit_log import AuditLog
from app.models.device import Device
from app.models.license import License
from app.models.license_plan import LicensePlan
from app.models.user import User


def test_create_user_with_license_and_plan() -> None:
    """User → LicensePlan → License relationship chain works."""
    session = SessionLocal()
    try:
        plan = LicensePlan(
            name="Monthly",
            duration_days=30,
            max_devices=2,
            description="Monthly subscription",
            is_active=True,
        )
        session.add(plan)
        session.flush()

        user = User(email="test@example.com", first_name="Test", last_name="User")
        session.add(user)
        session.flush()

        license_ = License(
            license_key="AVS-XXXX-YYYY-ZZZZ",
            user_id=user.id,
            plan_id=plan.id,
            status="active",
        )
        session.add(license_)
        session.commit()

        # Verify relationships
        loaded_user = session.get(User, user.id)
        assert loaded_user is not None
        assert len(loaded_user.licenses) == 1
        assert loaded_user.licenses[0].license_key == "AVS-XXXX-YYYY-ZZZZ"

        loaded_license = session.get(License, license_.id)
        assert loaded_license.user.id == user.id
        assert loaded_license.plan.name == "Monthly"
    finally:
        session.close()


def test_license_to_devices_relationship() -> None:
    """License → Device relationship works."""
    session = SessionLocal()
    try:
        plan = LicensePlan(name="Lifetime", max_devices=3, is_active=True)
        session.add(plan)
        session.flush()

        user = User(email="dev@example.com", first_name="Dev", last_name="User")
        session.add(user)
        session.flush()

        license_ = License(
            license_key="AVS-LIFE-0001",
            user_id=user.id,
            plan_id=plan.id,
            status="active",
        )
        session.add(license_)
        session.flush()

        device = Device(
            license_id=license_.id,
            device_fingerprint="fp-abc123",
            device_name="Office PC",
            windows_version="Windows 11",
            app_version="1.0.0",
            status="active",
        )
        session.add(device)
        session.commit()

        loaded_license = session.get(License, license_.id)
        assert len(loaded_license.devices) == 1
        assert loaded_license.devices[0].device_fingerprint == "fp-abc123"
    finally:
        session.close()


def test_device_to_activations_relationship() -> None:
    """Device → Activation and License → Activation relationships work."""
    session = SessionLocal()
    try:
        plan = LicensePlan(name="Annual", duration_days=365, max_devices=2, is_active=True)
        session.add(plan)
        session.flush()

        user = User(email="act@example.com", first_name="Act", last_name="User")
        session.add(user)
        session.flush()

        license_ = License(
            license_key="AVS-ANNU-0001",
            user_id=user.id,
            plan_id=plan.id,
            status="active",
        )
        session.add(license_)
        session.flush()

        device = Device(
            license_id=license_.id,
            device_fingerprint="fp-xyz789",
            device_name="Laptop",
            status="active",
        )
        session.add(device)
        session.flush()

        activation = Activation(
            license_id=license_.id,
            device_id=device.id,
            status="active",
        )
        session.add(activation)
        session.commit()

        loaded_device = session.get(Device, device.id)
        assert len(loaded_device.activations) == 1

        loaded_license = session.get(License, license_.id)
        assert len(loaded_license.activations) == 1
        assert loaded_license.activations[0].device.device_fingerprint == "fp-xyz789"
    finally:
        session.close()


def test_audit_log_references() -> None:
    """AuditLog can reference User, License, and Device."""
    session = SessionLocal()
    try:
        plan = LicensePlan(name="Free", max_devices=1, is_active=True)
        session.add(plan)
        session.flush()

        user = User(email="audit@example.com", first_name="Audit", last_name="User")
        session.add(user)
        session.flush()

        license_ = License(
            license_key="AVS-FREE-0001",
            user_id=user.id,
            plan_id=plan.id,
            status="active",
        )
        session.add(license_)
        session.flush()

        device = Device(
            license_id=license_.id,
            device_fingerprint="fp-audit001",
            status="active",
        )
        session.add(device)
        session.flush()

        log = AuditLog(
            action="license.activated",
            entity_type="license",
            entity_id=str(license_.id),
            description="License activated for device",
            performed_by=user.id,
            license_id=license_.id,
            device_id=device.id,
            metadata_={"ip": "127.0.0.1", "user_agent": "AVS-Desktop/1.0"},
        )
        session.add(log)
        session.commit()

        loaded_log = session.get(AuditLog, log.id)
        assert loaded_log is not None
        assert loaded_log.user is not None
        assert loaded_log.user.email == "audit@example.com"
        assert loaded_log.license is not None
        assert loaded_log.device is not None
        assert loaded_log.metadata_["ip"] == "127.0.0.1"
    finally:
        session.close()


def test_cascade_delete_user_removes_licenses() -> None:
    """Deleting a user should cascade-delete their licenses."""
    session = SessionLocal()
    try:
        plan = LicensePlan(name="Trial", duration_days=14, max_devices=1, is_active=True)
        session.add(plan)
        session.flush()

        user = User(email="cascade@example.com", first_name="Cas", last_name="Cade")
        session.add(user)
        session.flush()

        license_ = License(
            license_key="AVS-CASC-0001",
            user_id=user.id,
            plan_id=plan.id,
            status="active",
        )
        session.add(license_)
        session.commit()

        license_id = license_.id
        user_id = user.id

        session.delete(user)
        session.commit()

        assert session.get(User, user_id) is None
        assert session.get(License, license_id) is None
    finally:
        session.close()
