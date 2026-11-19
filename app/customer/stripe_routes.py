"""Stripe webhook endpoint — automatic license provisioning after payment.

Flow:
    Customer pays via Stripe Payment Link
        → Stripe sends checkout.session.completed to this endpoint
        → We verify the signature, find the customer (client_reference_id
          or email), and call process_purchase() which creates the order,
          upgrades the subscription, creates the entitlement, issues the
          signed PROFESSIONAL license, and sends confirmation emails.

Also handles:
    invoice.payment_succeeded (subscription_cycle) → renew subscription
    invoice.payment_failed                       → flag PAST_DUE + notify
    customer.subscription.deleted                  → downgrade to FREE

Endpoint:
    POST /api/webhooks/stripe
"""

from __future__ import annotations

import json
import logging

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.database.dependencies import get_db
from app.models.customer_account import CustomerAccount
from app.models.customer_entitlement import CustomerEntitlement, EntitlementStatus
from app.models.customer_subscription import (
    CustomerSubscription,
    SubscriptionPlan,
    SubscriptionStatus,
)
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.order import Order
from app.models.audit_log import AuditLog
from app.customer.subscription_service import downgrade_customer_to_free

log = logging.getLogger("avs_license_server.stripe")

router = APIRouter(prefix="/api/webhooks", tags=["Stripe Webhooks"])

PRODUCT_CODE = "optimizer"


def _utcnow():
    from datetime import datetime, timezone as dt_timezone
    return datetime.now(dt_timezone.utc)


def _find_customer(db: Session, session_obj: dict) -> CustomerAccount | None:
    """Locate the customer for a Stripe checkout session.

    Priority: client_reference_id (our customer UUID) → email.
    """
    ref = session_obj.get("client_reference_id")
    if ref:
        customer = db.get(CustomerAccount, ref)
        if customer is not None:
            return customer
        log.warning("client_reference_id %s did not match a customer", ref)

    email = (
        (session_obj.get("customer_details") or {}).get("email")
        or session_obj.get("customer_email")
    )
    if email:
        return db.execute(
            select(CustomerAccount).where(CustomerAccount.email == email.lower())
        ).scalar_one_or_none()
    return None


def _find_customer_by_stripe_id(db: Session, stripe_customer_id: str | None) -> CustomerAccount | None:
    """Find a customer from a Stripe customer ID by resolving its email."""
    if not stripe_customer_id:
        return None
    try:
        stripe_customer = stripe.Customer.retrieve(stripe_customer_id)
    except Exception as exc:  # noqa: BLE001 — never fail the webhook on lookup
        log.warning("Could not retrieve Stripe customer %s: %s", stripe_customer_id, exc)
        return None
    email = getattr(stripe_customer, "email", None) or (
        stripe_customer.get("email") if isinstance(stripe_customer, dict) else None
    )
    if not email:
        return None
    return db.execute(
        select(CustomerAccount).where(CustomerAccount.email == email.lower())
    ).scalar_one_or_none()


def _interval_from_session(session_obj: dict) -> tuple[int, str, int]:
    """Return (duration_days, plan_label, seats) for a checkout session.

    Uses the purchased price ID when configured; falls back to amount.
    ``seats`` is the line-item quantity — 1 unless the customer bought
    multiple licenses via Stripe adjustable quantity.
    """
    settings = get_settings()
    price_id = None
    seats = 1
    try:
        line_items = stripe.checkout.Session.list_line_items(session_obj["id"], limit=1)
        if line_items.data:
            price_id = line_items.data[0].price.id
            seats = int(line_items.data[0].quantity or 1)
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not list line items for session %s: %s", session_obj.get("id"), exc)

    if seats < 1:
        seats = 1

    if price_id and settings.STRIPE_PRICE_MONTHLY and price_id == settings.STRIPE_PRICE_MONTHLY:
        return 31, "Professional (Monthly)", seats
    if price_id and settings.STRIPE_PRICE_YEARLY and price_id == settings.STRIPE_PRICE_YEARLY:
        return 365, "Professional (Annual)", seats

    # Fallback: infer from charged amount (cents)
    amount_cents = session_obj.get("amount_total") or 0
    if amount_cents < 1000:  # under $10 → monthly
        return 31, "Professional (Monthly)", seats
    return 365, "Professional (Annual)", seats


def _handle_checkout_completed(db: Session, session_obj: dict) -> None:
    """Provision a PROFESSIONAL license after a successful checkout."""
    from app.customer.purchase_service import process_purchase, renew_subscription

    session_id = session_obj["id"]

    # Idempotency — Stripe may retry events
    existing = db.execute(
        select(Order).where(Order.transaction_id == session_id)
    ).scalar_one_or_none()
    if existing is not None:
        log.info("Duplicate checkout.session.completed %s — already processed", session_id)
        return

    customer = _find_customer(db, session_obj)
    if customer is None:
        # Paid money with no matching account — dead-letter it so an admin
        # can provision manually instead of silently losing the sale.
        # Stripe still gets 200 (a retry would never find the customer).
        email = (session_obj.get("customer_details") or {}).get("email") or session_obj.get("customer_email")
        db.add(AuditLog(
            action="stripe.checkout.unmatched_customer",
            entity_type="stripe_session",
            entity_id=session_id,
            description=(
                f"Paid Stripe checkout had no matching customer account. "
                f"email={email} amount_total={session_obj.get('amount_total')} "
                f"client_reference_id={session_obj.get('client_reference_id')}"
            ),
            performed_by="stripe_webhook",
            metadata_={
                "session_id": session_id,
                "email": email,
                "amount_total": session_obj.get("amount_total"),
                "client_reference_id": session_obj.get("client_reference_id"),
            },
        ))
        db.commit()
        log.error("No customer found for Stripe session %s — recorded for manual provisioning", session_id)
        return

    duration_days, plan_label, seats = _interval_from_session(session_obj)
    amount = (session_obj.get("amount_total") or 0) / 100.0
    currency = (session_obj.get("currency") or "usd").upper()

    try:
        result = process_purchase(
            db,
            customer.id,
            product_code=PRODUCT_CODE,
            amount=amount,
            currency=currency,
            payment_provider="STRIPE",
            transaction_id=session_id,
            duration_days=duration_days,
            seats=seats,
        )
    except ValueError as exc:
        if "already on PROFESSIONAL" in str(exc):
            # Repeat purchase → renew + raise seat count to the new quantity
            result = renew_subscription(
                db,
                customer.id,
                duration_days=duration_days,
                amount=amount,
                currency=currency,
                transaction_id=session_id,
                seats=seats,
            )
        else:
            raise

    # Record Stripe IDs on the order for future subscription events
    order = db.execute(
        select(Order).where(Order.transaction_id == session_id)
    ).scalar_one_or_none()
    if order is not None:
        order.notes = (
            f"stripe_customer={session_obj.get('customer')};"
            f"stripe_subscription={session_obj.get('subscription')};"
            f"plan={plan_label};seats={seats}"
        )
        db.commit()

    log.info(
        "Stripe purchase provisioned: customer=%s, session=%s, plan=%s, seats=%s",
        customer.id, session_id, plan_label, seats,
    )
    return result


def _handle_invoice_paid(db: Session, invoice: dict) -> None:
    """Renew the subscription when Stripe bills a recurring cycle."""
    if invoice.get("billing_reason") != "subscription_cycle":
        return  # first payment is handled by checkout.session.completed

    from app.customer.purchase_service import renew_subscription

    customer = _find_customer_by_stripe_id(db, invoice.get("customer"))
    if customer is None:
        log.error("No customer for Stripe invoice %s", invoice.get("id"))
        return

    amount = (invoice.get("amount_paid") or 0) / 100.0
    currency = (invoice.get("currency") or "usd").upper()
    lines = (invoice.get("lines") or {}).get("data") or []
    interval = ((lines[0].get("price") or {}).get("recurring") or {}).get("interval") if lines else None
    duration_days = 31 if interval == "month" else 365

    try:
        renew_subscription(
            db,
            customer.id,
            duration_days=duration_days,
            amount=amount,
            currency=currency,
            transaction_id=invoice.get("id"),
        )
        log.info("Subscription renewed via invoice %s for customer %s", invoice.get("id"), customer.id)
    except ValueError as exc:
        log.warning("Renewal skipped for customer %s: %s", customer.id, exc)


def _handle_invoice_failed(db: Session, invoice: dict) -> None:
    """Flag the subscription PAST_DUE and notify the customer.

    Stripe fires this each time a renewal charge fails and retries on its
    own schedule. We keep the subscription ACTIVE (access continues during
    the retry window) but mark ``payment_status='PAST_DUE'`` so the portal
    can warn the user. If Stripe exhausts retries it sends
    ``customer.subscription.deleted``, which performs the actual downgrade.

    The dunning email is sent once per invoice — Stripe may deliver the
    same failure event multiple times.
    """
    if not invoice.get("subscription"):
        return  # one-off invoice failure — nothing to flag

    customer = _find_customer_by_stripe_id(db, invoice.get("customer"))
    if customer is None:
        log.error("No customer for failed Stripe invoice %s", invoice.get("id"))
        return

    sub = db.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer.id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()
    if sub is None or sub.plan != SubscriptionPlan.PROFESSIONAL.value:
        return

    invoice_id = invoice.get("id")
    already_notified = db.execute(
        select(AuditLog).where(
            AuditLog.action == "customer.subscription.payment_failed",
            AuditLog.entity_id == customer.id,
            AuditLog.metadata_["stripe_invoice_id"].as_string() == invoice_id,
        )
    ).first() is not None

    sub.payment_status = "PAST_DUE"
    db.add(AuditLog(
        action="customer.subscription.payment_failed",
        entity_type="customer",
        entity_id=customer.id,
        description=(
            f"Renewal payment failed for customer {customer.email} "
            f"(Stripe invoice {invoice_id}) — subscription marked PAST_DUE"
        ),
        performed_by="stripe_webhook",
        metadata_={
            "stripe_invoice_id": invoice_id,
            "stripe_subscription_id": invoice.get("subscription"),
            "attempt_count": invoice.get("attempt_count"),
            "next_payment_attempt": invoice.get("next_payment_attempt"),
        },
    ))
    db.commit()
    log.warning(
        "Payment failed for customer %s (invoice %s, attempt %s) — marked PAST_DUE",
        customer.id, invoice_id, invoice.get("attempt_count"),
    )

    if already_notified:
        log.info("Dunning email already sent for invoice %s — skipping", invoice_id)
        return

    from app.customer.email_service import send_payment_failed
    amount = (invoice.get("amount_due") or 0) / 100.0
    currency = (invoice.get("currency") or "usd").upper()
    send_payment_failed(
        customer.email, customer.first_name,
        plan=SubscriptionPlan.PROFESSIONAL.value,
        amount=amount,
        currency=currency,
    )


def _handle_subscription_updated(db: Session, subscription: dict) -> None:
    """Sync seat_count when the Stripe subscription quantity changes.

    Fires when a customer adjusts the seat quantity mid-cycle (e.g. via
    the Stripe customer portal). The license key stays the same — only
    the number of PCs it can activate changes.
    """
    items = (subscription.get("items") or {}).get("data") or []
    if not items:
        return
    quantity = int(items[0].get("quantity") or 1)
    if quantity < 1:
        quantity = 1

    customer = _find_customer_by_stripe_id(db, subscription.get("customer"))
    if customer is None:
        log.warning("No customer for updated Stripe subscription %s", subscription.get("id"))
        return

    ent = db.execute(
        select(CustomerEntitlement).where(
            CustomerEntitlement.customer_id == customer.id,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()
    if ent is None:
        return

    from app.customer.purchase_service import MAX_SEATS
    new_seats = min(quantity, MAX_SEATS)
    if ent.seat_count != new_seats:
        old = ent.seat_count
        ent.seat_count = new_seats
        db.add(AuditLog(
            action="customer.entitlement.seats_updated",
            entity_type="customer",
            entity_id=customer.id,
            description=f"Seat count changed {old} → {new_seats} (Stripe subscription {subscription.get('id')})",
            performed_by="stripe_webhook",
            metadata_={"stripe_subscription_id": subscription.get("id"), "old_seats": old, "new_seats": new_seats},
        ))
        db.commit()
        log.info("Customer %s seat_count updated %s → %s", customer.id, old, new_seats)


def _handle_subscription_deleted(db: Session, subscription: dict) -> None:
    """Downgrade the customer to FREE when their Stripe subscription ends."""
    customer = _find_customer_by_stripe_id(db, subscription.get("customer"))
    if customer is None:
        log.error("No customer for deleted Stripe subscription %s", subscription.get("id"))
        return

    downgrade_customer_to_free(
        db,
        customer.id,
        reason=(
            f"Stripe subscription {subscription.get('id')} ended — "
            f"customer {customer.email} downgraded to FREE"
        ),
        actor="stripe_webhook",
        metadata={"stripe_subscription_id": subscription.get("id")},
    )


def _handle_charge_refunded(db: Session, charge: dict) -> None:
    """Revoke paid access when Stripe refunds/charges back a payment.

    Without this, a refund issued in the Stripe dashboard leaves the order
    COMPLETED and the subscription, entitlement, and license fully active.
    """
    from app.models.order import OrderStatus

    customer = _find_customer_by_stripe_id(db, charge.get("customer"))
    if customer is None:
        log.error("No customer for refunded Stripe charge %s", charge.get("id"))
        return

    # Mark the most recent completed order refunded (the charge's
    # payment_intent rarely matches the stored checkout-session id).
    order = db.execute(
        select(Order).where(
            Order.customer_id == customer.id,
            Order.status == OrderStatus.COMPLETED.value,
        ).order_by(Order.id.desc())
    ).scalars().first()
    if order is not None:
        order.status = OrderStatus.REFUNDED.value
        db.flush()

    downgrade_customer_to_free(
        db,
        customer.id,
        reason=(
            f"Stripe charge {charge.get('id')} refunded/disputed — "
            f"customer {customer.email} downgraded to FREE"
        ),
        actor="stripe_webhook",
        metadata={"stripe_charge_id": charge.get("id")},
    )
    db.commit()
    log.info("Customer %s downgraded to FREE (charge %s refunded)",
             customer.id, charge.get("id"))

    # Notify the customer their paid access has ended
    from app.customer.email_service import send_subscription_expiration
    send_subscription_expiration(
        customer.email, customer.first_name,
        plan=SubscriptionPlan.PROFESSIONAL.value,
        expires_at=_utcnow().strftime("%B %d, %Y"),
    )


@router.post(
    "/stripe",
    summary="Stripe webhook receiver",
    status_code=status.HTTP_200_OK,
)
async def stripe_webhook(request: Request, db: Session = Depends(get_db)) -> dict:
    """Receive and process Stripe webhook events.

    Verifies the Stripe-Signature header against STRIPE_WEBHOOK_SECRET,
    then dispatches to the appropriate handler. Always returns 200 for
    handled/ignored events so Stripe does not retry unnecessarily.
    """
    settings = get_settings()
    if not settings.STRIPE_SECRET_KEY or not settings.STRIPE_WEBHOOK_SECRET:
        log.error("Stripe webhook received but STRIPE_SECRET_KEY/STRIPE_WEBHOOK_SECRET not configured")
        raise HTTPException(status_code=503, detail="Stripe is not configured")

    stripe.api_key = settings.STRIPE_SECRET_KEY

    payload = await request.body()
    sig_header = request.headers.get("stripe-signature", "")

    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
        )
    except stripe.SignatureVerificationError:
        log.warning("Stripe webhook signature verification failed")
        raise HTTPException(status_code=400, detail="Invalid signature")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid payload")

    event_type = event["type"]
    event_id = event["id"]
    # StripeObject serializes to JSON via str() — parse back to a plain dict
    obj = json.loads(str(event["data"]["object"]))
    log.info("Stripe event received: %s (%s)", event_type, event_id)

    try:
        if event_type == "checkout.session.completed":
            _handle_checkout_completed(db, obj)
        elif event_type == "invoice.payment_succeeded":
            _handle_invoice_paid(db, obj)
        elif event_type == "invoice.payment_failed":
            _handle_invoice_failed(db, obj)
        elif event_type == "customer.subscription.updated":
            _handle_subscription_updated(db, obj)
        elif event_type == "customer.subscription.deleted":
            _handle_subscription_deleted(db, obj)
        elif event_type in ("charge.refunded", "charge.dispute.funds_withdrawn"):
            _handle_charge_refunded(db, obj)
        else:
            log.debug("Ignoring unhandled Stripe event %s", event_type)
    except Exception:
        log.exception("Error processing Stripe event %s", event_id)
        db.rollback()
        # Return 500 so Stripe retries the event
        raise HTTPException(status_code=500, detail="Event processing failed")

    return {"received": True}
