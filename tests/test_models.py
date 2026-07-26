"""Tests for ORM model relationships and data integrity.

Tests the new subscription-based architecture:
    CustomerAccount → CustomerSubscription
    CustomerAccount → CustomerEntitlement → EntitlementLicense → Device
    AuditLog → EntitlementLicense, Device
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.database.connection import SessionLocal
from app.models.audit_log import AuditLog
from app.models.customer_account import AccountStatus, CustomerAccount
from app.models.customer_entitlement import (
    ActivationType,
    CustomerEntitlement,
    Edition,
    EntitlementSource,
    EntitlementStatus,
)
from app.models.customer_note import CustomerNote
from app.models.customer_subscription import (
    CustomerSubscription,
    SubscriptionPlan,
    SubscriptionStatus,
)
from app.models.device import Device
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product


def _seed_product(session) -> Product:
    product = Product(
        name="AVS PC Optimizer",
        internal_code="AVS_PC_OPTIMIZER",
        status="active",
    )
    session.add(product)
    session.flush()
    return product


def _seed_customer(session, email: str = "test@example.com") -> CustomerAccount:
    customer = CustomerAccount(
        id=str(uuid.uuid4()),
        email=email,
        phone_number="+1234567890",
        password_hash="$2b$12$dummyhash",
        first_name="Test",
        last_name="User",
        account_status=AccountStatus.ACTIVE.value,
        role="CUSTOMER",
        email_verified=True,
    )
    session.add(customer)
    session.flush()
    return customer


def test_customer_with_subscription() -> None:
    """CustomerAccount → CustomerSubscription relationship works."""
    session = SessionLocal()
    try:
        customer = _seed_customer(session, "sub@example.com")
        sub = CustomerSubscription(
            customer_id=customer.id,
            plan=SubscriptionPlan.FREE.value,
            status=SubscriptionStatus.ACTIVE.value,
        )
        session.add(sub)
        session.commit()

        loaded = session.get(CustomerAccount, customer.id)
        assert loaded is not None
        assert len(loaded.subscriptions) == 1
        assert loaded.subscriptions[0].plan == SubscriptionPlan.FREE.value
    finally:
        session.close()


def test_customer_entitlement_to_license_chain() -> None:
    """CustomerAccount → CustomerEntitlement → EntitlementLicense chain works."""
    session = SessionLocal()
    try:
        product = _seed_product(session)
        customer = _seed_customer(session, "chain@example.com")
        entitlement = CustomerEntitlement(
            customer_id=customer.id,
            product_id=product.id,
            edition=Edition.PROFESSIONAL.value,
            status=EntitlementStatus.ACTIVE.value,
            source=EntitlementSource.ADMIN.value,
            activation_type=ActivationType.LIFETIME.value,
        )
        session.add(entitlement)
        session.flush()

        license_ = EntitlementLicense(
            uuid=str(uuid.uuid4()),
            license_key="AVS-XXXX-YYYY-ZZZZ",
            customer_id=customer.id,
            entitlement_id=entitlement.id,
            product_id=product.id,
            edition=Edition.PROFESSIONAL.value,
            status=LicenseStatus.ACTIVE.value,
            activation_type=ActivationType.LIFETIME.value,
            issued_at=datetime.now(timezone.utc),
            signature="dummy-signature",
        )
        session.add(license_)
        session.commit()

        loaded_lic = session.get(EntitlementLicense, license_.id)
        assert loaded_lic is not None
        assert loaded_lic.customer_id == customer.id
        assert loaded_lic.entitlement_id == entitlement.id
        assert loaded_lic.product_id == product.id
    finally:
        session.close()


def test_license_to_devices_relationship() -> None:
    """EntitlementLicense → Device relationship works."""
    session = SessionLocal()
    try:
        product = _seed_product(session)
        customer = _seed_customer(session, "dev@example.com")
        entitlement = CustomerEntitlement(
            customer_id=customer.id,
            product_id=product.id,
            edition=Edition.PROFESSIONAL.value,
            status=EntitlementStatus.ACTIVE.value,
            source=EntitlementSource.ADMIN.value,
            activation_type=ActivationType.LIFETIME.value,
        )
        session.add(entitlement)
        session.flush()

        license_ = EntitlementLicense(
            uuid=str(uuid.uuid4()),
            license_key="AVS-LIFE-0001",
            customer_id=customer.id,
            entitlement_id=entitlement.id,
            product_id=product.id,
            edition=Edition.PROFESSIONAL.value,
            status=LicenseStatus.ACTIVE.value,
            activation_type=ActivationType.LIFETIME.value,
            issued_at=datetime.now(timezone.utc),
            signature="dummy-signature",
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

        loaded_lic = session.get(EntitlementLicense, license_.id)
        assert len(loaded_lic.devices) == 1
        assert loaded_lic.devices[0].device_fingerprint == "fp-abc123"
    finally:
        session.close()


def test_audit_log_references() -> None:
    """AuditLog can reference EntitlementLicense and Device."""
    session = SessionLocal()
    try:
        product = _seed_product(session)
        customer = _seed_customer(session, "audit@example.com")
        entitlement = CustomerEntitlement(
            customer_id=customer.id,
            product_id=product.id,
            edition=Edition.PROFESSIONAL.value,
            status=EntitlementStatus.ACTIVE.value,
            source=EntitlementSource.ADMIN.value,
            activation_type=ActivationType.LIFETIME.value,
        )
        session.add(entitlement)
        session.flush()

        license_ = EntitlementLicense(
            uuid=str(uuid.uuid4()),
            license_key="AVS-FREE-0001",
            customer_id=customer.id,
            entitlement_id=entitlement.id,
            product_id=product.id,
            edition=Edition.PROFESSIONAL.value,
            status=LicenseStatus.ACTIVE.value,
            activation_type=ActivationType.LIFETIME.value,
            issued_at=datetime.now(timezone.utc),
            signature="dummy-signature",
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
            performed_by="admin",
            license_id=license_.id,
            device_id=device.id,
            metadata_={"ip": "127.0.0.1", "user_agent": "AVS-Desktop/1.0"},
        )
        session.add(log)
        session.commit()

        loaded_log = session.get(AuditLog, log.id)
        assert loaded_log is not None
        assert loaded_log.license is not None
        assert loaded_log.device is not None
        assert loaded_log.metadata_["ip"] == "127.0.0.1"
    finally:
        session.close()


def test_cascade_delete_customer_removes_notes() -> None:
    """Deleting a customer should cascade-delete their notes (ORM-level cascade)."""
    session = SessionLocal()
    try:
        customer = _seed_customer(session, "cascade@example.com")
        note = CustomerNote(
            customer_id=customer.id,
            author="admin",
            content="Test note for cascade delete",
        )
        session.add(note)
        session.commit()

        note_id = note.id
        customer_id = customer.id

        session.delete(customer)
        session.commit()

        assert session.get(CustomerAccount, customer_id) is None
        assert session.get(CustomerNote, note_id) is None
    finally:
        session.close()
