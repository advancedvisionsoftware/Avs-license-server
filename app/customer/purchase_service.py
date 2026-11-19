"""Purchase service layer — automatic purchase flow for PROFESSIONAL upgrade.

Implements the full checkout-to-license pipeline:
    Customer → Checkout → Payment Success → Create Order → Upgrade Subscription
    → Generate Professional License → Assign License → Update Entitlements
    → Audit Log

No manual redemption. No copy/paste license key. No duplicate customer.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config.platform_config import product_code_variants

from app.models.customer_account import CustomerAccount
from app.models.customer_entitlement import (
    ActivationType,
    CustomerEntitlement,
    Edition,
    EntitlementSource,
    EntitlementStatus,
)
from app.models.customer_subscription import (
    CustomerSubscription,
    SubscriptionPlan,
    SubscriptionStatus,
)
from app.models.entitlement_license import EntitlementLicense, LicenseIssuanceType, LicenseStatus
from app.models.order import Order, OrderStatus, PaymentProvider
from app.models.product import Product
from app.models.audit_log import AuditLog

from app.customer.email_service import (
    send_invoice,
    send_license_issued,
    send_purchase_confirmation,
    send_subscription_renewal,
)

log = logging.getLogger("avs_license_server.purchase")

# Maximum license keys (seats) a single purchase can cover — matches the
# Stripe payment link's max adjustable quantity.
MAX_SEATS = 5


def _utcnow() -> datetime:
    return datetime.now(dt_timezone.utc)


def process_purchase(
    db: Session,
    customer_id: str,
    *,
    product_code: str = "optimizer",
    amount: float = 39.99,
    currency: str = "USD",
    payment_provider: str = PaymentProvider.STRIPE.value,
    transaction_id: str | None = None,
    duration_days: int = 365,
    seats: int = 1,
) -> dict[str, Any]:
    """Process a PROFESSIONAL purchase for an authenticated customer.

    This is the single entry point for the automatic purchase flow.
    It atomically:
      1. Creates a COMPLETED order
      2. Upgrades subscription FREE → PROFESSIONAL
      3. Creates/updates a PROFESSIONAL entitlement (seat_count = seats)
      4. Issues ONE PROFESSIONAL license key that activates up to
         ``seats`` devices (issuance_type=AUTOMATIC_PURCHASE)
      5. Writes an audit log

    Returns:
        Dict with order, subscription, license, and entitlement info.

    Raises:
        ValueError: If customer not found, product not found, or already PRO.
    """
    from app.customer.subscription_service import upgrade_to_professional
    from app.customer.license_service import LicenseService, _build_license_payload, _generate_license_key
    from app.customer.license_signer import LicenseSigner
    from app.config.settings import get_settings
    import uuid as _uuid

    # ── 1. Validate customer ──────────────────────────────────
    customer = db.get(CustomerAccount, customer_id)
    if customer is None:
        raise ValueError(f"Customer {customer_id} not found")

    # Clamp purchased seats to the supported range (1–5 PCs)
    seats = max(1, min(int(seats or 1), MAX_SEATS))

    # Check if already PRO
    existing_sub = db.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if existing_sub and existing_sub.plan == SubscriptionPlan.PROFESSIONAL.value:
        raise ValueError("Customer is already on PROFESSIONAL plan")

    # ── 2. Validate product ───────────────────────────────────
    product = db.execute(
        select(Product)
        .where(Product.internal_code.in_(product_code_variants(product_code)))
        .order_by(Product.internal_code != product_code)
    ).scalars().first()
    if product is None:
        raise ValueError(f"Product '{product_code}' not found")

    now = _utcnow()
    # timedelta avoids the Feb-29 crash from replace(year=+1)
    expires_at = now + timedelta(days=duration_days)

    # ── 3. Create COMPLETED order ─────────────────────────────
    order = Order(
        customer_id=customer_id,
        product_id=product.id,
        amount=amount,
        currency=currency,
        payment_provider=payment_provider,
        transaction_id=transaction_id,
        status=OrderStatus.COMPLETED.value,
        purchase_date=now,
        renewal_date=expires_at,
        license_generated=True,
        subscription_created=True,
    )
    db.add(order)
    db.flush()

    # ── 4. Upgrade subscription ───────────────────────────────
    new_sub = upgrade_to_professional(
        db, customer_id,
        reason="automatic_purchase",
        expires_at=expires_at,
    )

    # ── 5. Create/update entitlement ──────────────────────────
    existing_ent = db.execute(
        select(CustomerEntitlement).where(
            CustomerEntitlement.customer_id == customer_id,
            CustomerEntitlement.product_id == product.id,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if existing_ent is not None:
        existing_ent.edition = Edition.PROFESSIONAL.value
        existing_ent.source = EntitlementSource.PURCHASE.value
        existing_ent.activation_type = ActivationType.SUBSCRIPTION.value
        existing_ent.valid_until = expires_at
        existing_ent.seat_count = seats
        existing_ent.order_id = str(order.id)
        existing_ent.subscription_id = str(new_sub.id)
        db.flush()
        entitlement = existing_ent
    else:
        entitlement = CustomerEntitlement(
            customer_id=customer_id,
            product_id=product.id,
            edition=Edition.PROFESSIONAL.value,
            status=EntitlementStatus.ACTIVE.value,
            source=EntitlementSource.PURCHASE.value,
            activation_type=ActivationType.SUBSCRIPTION.value,
            valid_from=now,
            valid_until=expires_at,
            seat_count=seats,
            order_id=str(order.id),
            subscription_id=str(new_sub.id),
        )
        db.add(entitlement)
        db.flush()

    # ── 6. Issue license (AUTOMATIC_PURCHASE) ─────────────────
    # ONE key per purchase — it activates up to `seats` devices.
    existing_licenses = list(db.execute(
        select(EntitlementLicense).where(
            EntitlementLicense.customer_id == customer_id,
            EntitlementLicense.product_id == product.id,
            EntitlementLicense.status == LicenseStatus.ACTIVE.value,
        ).order_by(EntitlementLicense.created_at.asc())
    ).scalars().all())

    signer = LicenseSigner()

    if existing_licenses:
        # Keep the first key, refresh it; revoke any extra keys so the
        # single-key model stays consistent (1 key = N seats).
        license = existing_licenses[0]
        license.edition = Edition.PROFESSIONAL.value
        license.entitlement_id = entitlement.id
        license.expires_at = expires_at
        license.activation_type = ActivationType.SUBSCRIPTION.value
        license.private_metadata = {
            **(license.private_metadata or {}),
            "issuance_type": LicenseIssuanceType.AUTOMATIC_PURCHASE.value,
            "order_id": str(order.id),
        }
        license.signature = signer.sign(_build_license_payload(license))
        license.last_refreshed_at = now
        for extra in existing_licenses[1:]:
            extra.status = LicenseStatus.REVOKED.value
        db.flush()
        issued = False
    else:
        # Generate unique license key
        settings = get_settings()
        for _ in range(10):
            license_key = _generate_license_key(settings.LICENSE_KEY_PREFIX)
            dup = db.execute(
                select(EntitlementLicense).where(
                    EntitlementLicense.license_key == license_key
                )
            ).scalar_one_or_none()
            if dup is None:
                break
        else:
            raise RuntimeError("Failed to generate unique license key after 10 attempts")

        license = EntitlementLicense(
            uuid=str(_uuid.uuid4()),
            license_key=license_key,
            customer_id=customer_id,
            entitlement_id=entitlement.id,
            product_id=product.id,
            edition=Edition.PROFESSIONAL.value,
            status=LicenseStatus.ACTIVE.value,
            activation_type=ActivationType.SUBSCRIPTION.value,
            issuance_type=LicenseIssuanceType.AUTOMATIC_PURCHASE.value,
            issued_at=now,
            expires_at=expires_at,
            last_refreshed_at=now,
            signature="",
            public_metadata={
                "product_code": product.internal_code,
                "product_name": product.name,
                "edition": Edition.PROFESSIONAL.value,
            },
            private_metadata={
                "source": EntitlementSource.PURCHASE.value,
                "order_id": str(order.id),
                "entitlement_uuid": entitlement.uuid,
            },
        )
        license.signature = signer.sign(_build_license_payload(license))
        db.add(license)
        db.flush()
        issued = True

    # Link order to subscription and license
    order.subscription_id = new_sub.id
    order.license_id = license.id
    db.flush()

    # ── 7. Audit log ──────────────────────────────────────────
    audit = AuditLog(
        action="customer.purchase.professional",
        entity_type="customer",
        entity_id=customer_id,
        description=f"Customer {customer.email} purchased PROFESSIONAL (${amount} {currency})",
        performed_by="system",
        license_id=license.id,
        metadata_={
            "customer_id": customer_id,
            "order_id": str(order.id),
            "product_code": product_code,
            "amount": amount,
            "currency": currency,
            "payment_provider": payment_provider,
            "transaction_id": transaction_id,
            "seats": seats,
        },
    )
    db.add(audit)

    from sqlalchemy.exc import IntegrityError
    try:
        db.commit()
    except IntegrityError:
        # Concurrent redelivery of the same Stripe event hit the unique
        # transaction_id index — the first commit won; report as duplicate.
        db.rollback()
        log.info("Duplicate purchase event %s for customer %s — skipping",
                 transaction_id, customer_id)
        existing = db.execute(
            select(Order).where(Order.transaction_id == transaction_id)
        ).scalars().first() if transaction_id else None
        return {
            "order": {"id": existing.id if existing else None},
            "duplicate": True,
        }

    log.info(
        "Purchase completed: customer=%s, order=%s, seats=%s, license=%s, issued=%s",
        customer_id, order.id, seats, license.license_key, issued,
    )

    # ── Send emails ────────────────────────────────────────────
    product_name = product.name if product else "AVS AI Shield : Security & PC Intelligence"
    order_date_str = order.purchase_date.strftime("%Y-%m-%d") if order.purchase_date else datetime.now(dt_timezone.utc).strftime("%Y-%m-%d")
    license_expires_str = license.expires_at.isoformat() if license.expires_at else None

    send_purchase_confirmation(
        customer.email, customer.first_name,
        product_name, amount, currency, str(order.id), "Professional (Annual)",
    )
    send_invoice(
        customer.email, customer.first_name,
        product_name, amount, currency, str(order.id),
        order_date_str, "Annual subscription",
        next_billing_date=license_expires_str,
    )
    if issued:
        send_license_issued(
            customer.email, customer.first_name,
            license.license_key, license.edition, license_expires_str,
        )

    return {
        "order": {
            "id": order.id,
            "uuid": order.uuid,
            "status": order.status,
            "amount": float(order.amount),
            "currency": order.currency,
        },
        "subscription": {
            "plan": new_sub.plan,
            "status": new_sub.status,
            "expires_at": new_sub.expires_at.isoformat() if new_sub.expires_at else None,
        },
        "license": {
            "uuid": license.uuid,
            "license_key": license.license_key,
            "edition": license.edition,
            "status": license.status,
            "activation_type": license.activation_type,
            "issuance_type": license.issuance_type,
            "expires_at": license.expires_at.isoformat() if license.expires_at else None,
        },
        "seats": seats,
        "issued": issued,
    }


def renew_subscription(
    db: Session,
    customer_id: str,
    *,
    duration_days: int = 365,
    amount: float = 39.99,
    currency: str = "USD",
    payment_provider: str = PaymentProvider.STRIPE.value,
    transaction_id: str | None = None,
    seats: int | None = None,
) -> dict[str, Any]:
    """Renew a PROFESSIONAL subscription.

    Extends the expiration date, updates the entitlement, updates the license,
    creates a renewal order, and writes an audit log.

    ``seats`` is only set for a *new* purchase by an existing PRO customer
    (repeat checkout) — the entitlement keeps the larger of the two seat
    counts so a renewal never shrinks the device limit. Pure renewals
    (invoice.payment_succeeded) leave seat_count untouched.

    Raises:
        ValueError: If customer not found or not on PROFESSIONAL plan.
    """
    from app.customer.license_signer import LicenseSigner
    from app.customer.license_service import _build_license_payload

    customer = db.get(CustomerAccount, customer_id)
    if customer is None:
        raise ValueError(f"Customer {customer_id} not found")

    # Idempotency — Stripe delivers webhooks at-least-once, so the same
    # invoice.payment_succeeded (or repeat-checkout) event may arrive more
    # than once. Without this guard, a duplicate delivery would extend
    # expires_at by another full billing period and re-send the renewal
    # email each time it retries.
    if transaction_id is not None:
        existing_order = db.execute(
            select(Order).where(Order.transaction_id == transaction_id)
        ).scalar_one_or_none()
        if existing_order is not None:
            log.info(
                "Duplicate renewal event %s for customer %s — already processed, skipping",
                transaction_id, customer_id,
            )
            sub = db.execute(
                select(CustomerSubscription).where(
                    CustomerSubscription.customer_id == customer_id,
                    CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
                )
            ).scalar_one_or_none()
            license = db.execute(
                select(EntitlementLicense).where(
                    EntitlementLicense.customer_id == customer_id,
                    EntitlementLicense.status == LicenseStatus.ACTIVE.value,
                )
            ).scalar_one_or_none()
            return {
                "subscription": {
                    "plan": sub.plan if sub else None,
                    "status": sub.status if sub else None,
                    "expires_at": sub.expires_at.isoformat() if sub and sub.expires_at else None,
                },
                "license": {
                    "license_key": license.license_key if license else None,
                    "expires_at": license.expires_at.isoformat() if license and license.expires_at else None,
                    "status": license.status if license else None,
                } if license else None,
                "order": {
                    "id": existing_order.id,
                    "uuid": existing_order.uuid,
                    "status": existing_order.status,
                },
                "duplicate": True,
            }

    sub = db.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if sub is None or sub.plan != SubscriptionPlan.PROFESSIONAL.value:
        raise ValueError("Customer does not have an active PROFESSIONAL subscription")

    now = _utcnow()

    # Extend expiration from current expiry or now, whichever is later
    base = sub.expires_at or now
    if base.tzinfo is None:
        base = base.replace(tzinfo=dt_timezone.utc)
    if base < now:
        base = now

    import calendar
    from datetime import timedelta

    new_expires = base + timedelta(days=duration_days)
    sub.expires_at = new_expires
    # Payment succeeded — clear any PAST_DUE flag left by a failed attempt
    sub.payment_status = None
    db.flush()

    # Update entitlement
    entitlement = db.execute(
        select(CustomerEntitlement).where(
            CustomerEntitlement.customer_id == customer_id,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if entitlement is not None:
        entitlement.valid_until = new_expires
        if seats is not None:
            # Repeat purchase — keep the larger seat count, capped at MAX_SEATS
            entitlement.seat_count = min(
                max(entitlement.seat_count or 1, seats), MAX_SEATS
            )
        db.flush()

    # Update license expiry and re-sign
    license = db.execute(
        select(EntitlementLicense).where(
            EntitlementLicense.customer_id == customer_id,
            EntitlementLicense.status == LicenseStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if license is not None:
        license.expires_at = new_expires
        signer = LicenseSigner()
        license.signature = signer.sign(_build_license_payload(license))
        license.last_refreshed_at = now
        db.flush()

    # Create renewal order
    product = db.get(Product, license.product_id) if license else None
    order = Order(
        customer_id=customer_id,
        product_id=product.id if product else 0,
        subscription_id=sub.id,
        license_id=license.id if license else None,
        amount=amount,
        currency=currency,
        payment_provider=payment_provider,
        transaction_id=transaction_id,
        status=OrderStatus.COMPLETED.value,
        purchase_date=now,
        renewal_date=new_expires,
        license_generated=False,
        subscription_created=False,
    )
    db.add(order)

    # Audit log
    audit = AuditLog(
        action="customer.subscription.renew",
        entity_type="customer",
        entity_id=customer_id,
        description=f"Customer {customer.email} renewed PROFESSIONAL subscription ({duration_days} days)",
        performed_by="system",
        license_id=license.id if license else None,
        metadata_={
            "customer_id": customer_id,
            "order_id": str(order.id),
            "duration_days": duration_days,
            "new_expires_at": new_expires.isoformat(),
            "seats": seats,
        },
    )
    db.add(audit)

    from sqlalchemy.exc import IntegrityError
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        log.info("Duplicate renewal event %s for customer %s — skipping",
                 transaction_id, customer_id)
        return {"duplicate": True}

    log.info("Subscription renewed: customer=%s, new_expires=%s", customer_id, new_expires)

    # ── Send renewal email ─────────────────────────────────────
    product_name = product.name if product else "AVS AI Shield : Security & PC Intelligence"
    send_subscription_renewal(
        customer.email, customer.first_name,
        "Professional (Annual)", amount, currency,
        new_expires.isoformat(),
    )

    return {
        "subscription": {
            "plan": sub.plan,
            "status": sub.status,
            "expires_at": sub.expires_at.isoformat() if sub.expires_at else None,
        },
        "license": {
            "license_key": license.license_key if license else None,
            "expires_at": license.expires_at.isoformat() if license and license.expires_at else None,
            "status": license.status if license else None,
        } if license else None,
        "order": {
            "id": order.id,
            "uuid": order.uuid,
            "status": order.status,
        },
    }
