"""Email service for automated customer communications.

Sends transactional emails for:
  - Account creation
  - Email verification
  - Password reset
  - Purchase confirmation
  - Invoice
  - License issued
  - Subscription renewal
  - Subscription expiration
  - Refund processed
  - Support ticket

Uses SMTP via aiosmtplib for async sending.
All templates are inline HTML for maximum email client compatibility.
"""

from __future__ import annotations

import html
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any

import httpx

from app.config.settings import get_settings

logger = logging.getLogger(__name__)
_settings = get_settings()


# ── Base template ──────────────────────────────────────────────

def _base_template(title: str, content: str) -> str:
    """Return a full HTML email with the given title and content body."""
    return f"""\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title}</title>
  <style>
    body {{ margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background-color: #f8fafc; color: #1e293b; }}
    .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
    .header {{ text-align: center; padding: 30px 0; border-bottom: 1px solid #e2e8f0; }}
    .header h1 {{ font-size: 24px; color: #6366f1; margin: 0; }}
    .content {{ padding: 30px 0; }}
    .content h2 {{ font-size: 20px; color: #1e293b; margin-bottom: 16px; }}
    .content p {{ font-size: 14px; line-height: 1.6; color: #475569; margin-bottom: 12px; }}
    .btn {{ display: inline-block; padding: 12px 28px; background-color: #6366f1; color: #ffffff; text-decoration: none; border-radius: 8px; font-size: 14px; font-weight: 600; margin: 16px 0; }}
    .info-box {{ background-color: #f1f5f9; border-radius: 8px; padding: 16px; margin: 16px 0; }}
    .info-box p {{ margin: 4px 0; font-size: 13px; }}
    .footer {{ text-align: center; padding: 20px 0; border-top: 1px solid #e2e8f0; font-size: 12px; color: #94a3b8; }}
    .footer a {{ color: #6366f1; text-decoration: none; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>AVS AI Shield</h1>
    </div>
    <div class="content">
      {content}
    </div>
    <div class="footer">
      <p>&copy; 2024-2026 Advanced Vision Software LLC. All rights reserved.</p>
      <p>30 N Gould St, Ste 4000, Sheridan, WY 82801, USA</p>
      <p><a href="https://www.avsshield.com">avsshield.com</a> · <a href="mailto:help@avsshield.com">help@avsshield.com</a></p>
    </div>
  </div>
</body>
</html>"""


# ── Template builders ─────────────────────────────────────────

def account_created_template(first_name: str) -> str:
    return _base_template("Welcome to AVS AI Shield", f"""
    <h2>Welcome to AVS AI Shield, {html.escape(str(first_name or ''))}!</h2>
    <p>Your account has been successfully created. You can now download AVS AI Shield : Security & PC Intelligence and start optimizing your PC.</p>
    <p>Your account includes the Free plan with Junk Cleaner, Registry Cleaner, and Startup Manager.</p>
    <a href="{_settings.WEBSITE_URL}/download" class="btn">Download AVS AI Shield : Security & PC Intelligence</a>
    <p>If you did not create this account, please contact us immediately at <a href="mailto:help@avsshield.com">help@avsshield.com</a>.</p>
    """)


def email_verification_template(first_name: str, token: str) -> str:
    verify_url = f"{_settings.WEBSITE_URL}/verify-email?token={token}"
    return _base_template("Verify Your Email", f"""
    <h2>Verify Your Email Address</h2>
    <p>Hi {html.escape(str(first_name or ''))}, please verify your email address to activate your AVS AI Shield account.</p>
    <a href="{verify_url}" class="btn">Verify Email</a>
    <p>If the button does not work, copy and paste this link into your browser:</p>
    <p style="word-break: break-all; font-size: 12px; color: #6366f1;">{verify_url}</p>
    <p>This link will expire in 24 hours. If you did not create an account, you can safely ignore this email.</p>
    """)


def password_reset_template(first_name: str, token: str) -> str:
    reset_url = f"{_settings.WEBSITE_URL}/reset-password?token={token}"
    return _base_template("Reset Your Password", f"""
    <h2>Password Reset Request</h2>
    <p>Hi {html.escape(str(first_name or ''))}, we received a request to reset your password.</p>
    <a href="{reset_url}" class="btn">Reset Password</a>
    <p>If the button does not work, copy and paste this link into your browser:</p>
    <p style="word-break: break-all; font-size: 12px; color: #6366f1;">{reset_url}</p>
    <p>This link will expire in 24 hours. If you did not request a password reset, you can safely ignore this email.</p>
    """)


def purchase_confirmation_template(
    first_name: str,
    product_name: str,
    amount: float,
    currency: str,
    order_id: str,
    plan: str,
) -> str:
    return _base_template("Purchase Confirmation", f"""
    <h2>Thank You for Your Purchase!</h2>
    <p>Hi {html.escape(str(first_name or ''))}, your purchase has been completed successfully.</p>
    <div class="info-box">
      <p><strong>Product:</strong> {product_name}</p>
      <p><strong>Plan:</strong> {plan}</p>
      <p><strong>Amount:</strong> {currency} {amount:.2f}</p>
      <p><strong>Order ID:</strong> {order_id}</p>
    </div>
    <p>Your Professional features are now active. Download the software and log in to get started.</p>
    <a href="{_settings.WEBSITE_URL}/download" class="btn">Download Software</a>
    <p>A detailed invoice has been sent separately. You can also view your order history in the <a href="{_settings.WEBSITE_URL}/dashboard">customer portal</a>.</p>
    """)


def invoice_template(
    first_name: str,
    product_name: str,
    amount: float,
    currency: str,
    order_id: str,
    order_date: str,
    billing_cycle: str,
    next_billing_date: str | None = None,
) -> str:
    next_billing = f"<p><strong>Next Billing Date:</strong> {next_billing_date}</p>" if next_billing_date else ""
    return _base_template("Your Invoice", f"""
    <h2>Invoice from AVS AI Shield</h2>
    <p>Hi {html.escape(str(first_name or ''))}, here is your invoice for your recent purchase.</p>
    <div class="info-box">
      <p><strong>Invoice Number:</strong> {order_id}</p>
      <p><strong>Date:</strong> {order_date}</p>
      <p><strong>Product:</strong> {product_name}</p>
      <p><strong>Billing Cycle:</strong> {billing_cycle}</p>
      <p><strong>Amount:</strong> {currency} {amount:.2f}</p>
      {next_billing}
    </div>
    <p>Payment has been processed successfully. You can download a PDF copy of this invoice from the <a href="{_settings.WEBSITE_URL}/dashboard">customer portal</a>.</p>
    <p>For billing questions, contact <a href="mailto:billing@avsshield.com">billing@avsshield.com</a>.</p>
    """)


def license_issued_template(
    first_name: str,
    license_key: str,
    edition: str,
    expires_at: str | None,
) -> str:
    expiry = expires_at if expires_at else "Never"
    return _base_template("License Issued", f"""
    <h2>Your License Has Been Issued</h2>
    <p>Hi {html.escape(str(first_name or ''))}, your AVS AI Shield license has been issued successfully.</p>
    <div class="info-box">
      <p><strong>License Key:</strong> <code>{license_key}</code></p>
      <p><strong>Edition:</strong> {edition}</p>
      <p><strong>Expires:</strong> {expiry}</p>
    </div>
    <p>Your license is linked to your account. Simply log in to the desktop application to activate your Professional features — no license key entry required.</p>
    <a href="{_settings.WEBSITE_URL}/download" class="btn">Download Software</a>
    """)


def subscription_renewal_template(
    first_name: str,
    plan: str,
    amount: float,
    currency: str,
    new_expires_at: str,
) -> str:
    return _base_template("Subscription Renewed", f"""
    <h2>Subscription Successfully Renewed</h2>
    <p>Hi {html.escape(str(first_name or ''))}, your AVS AI Shield subscription has been renewed.</p>
    <div class="info-box">
      <p><strong>Plan:</strong> {plan}</p>
      <p><strong>Amount:</strong> {currency} {amount:.2f}</p>
      <p><strong>New Expiry Date:</strong> {new_expires_at}</p>
    </div>
    <p>Your Professional features remain active. You can manage your subscription anytime from the <a href="{_settings.WEBSITE_URL}/dashboard">customer portal</a>.</p>
    <p>To cancel auto-renewal, go to Settings &gt; Subscription in the customer portal.</p>
    """)


def subscription_expiration_template(
    first_name: str,
    plan: str,
    expires_at: str,
) -> str:
    return _base_template("Subscription Ended", f"""
    <h2>Your Subscription Has Ended</h2>
    <p>Hi {html.escape(str(first_name or ''))}, your AVS AI Shield subscription has ended.</p>
    <div class="info-box">
      <p><strong>Plan:</strong> {plan}</p>
      <p><strong>Ended On:</strong> {expires_at}</p>
    </div>
    <p>Your account has reverted to the Free plan — you still have access to Junk Cleaner, Registry Cleaner, and Startup Manager.</p>
    <p>To restore Professional features, renew your subscription any time.</p>
    <a href="{_settings.WEBSITE_URL}/pricing" class="btn">Renew Now</a>
    """)


def payment_failed_template(
    first_name: str,
    plan: str,
    amount: float,
    currency: str,
) -> str:
    return _base_template("Payment Failed", f"""
    <h2>We Couldn't Process Your Payment</h2>
    <p>Hi {html.escape(str(first_name or ''))}, the renewal payment for your AVS AI Shield subscription didn't go through.</p>
    <div class="info-box">
      <p><strong>Plan:</strong> {plan}</p>
      <p><strong>Amount Due:</strong> {currency} {amount:.2f}</p>
    </div>
    <p>Don't worry — your Professional features are still active. We'll automatically retry the payment over the next few days.</p>
    <p>To avoid interruption, please update your payment method from the customer portal.</p>
    <a href="{_settings.WEBSITE_URL}/settings" class="btn">Update Payment Method</a>
    <p>If you have any questions, contact <a href="mailto:billing@avsshield.com">billing@avsshield.com</a>.</p>
    """)


def refund_template(
    first_name: str,
    amount: float,
    currency: str,
    order_id: str,
    reason: str,
) -> str:
    return _base_template("Refund Processed", f"""
    <h2>Your Refund Has Been Processed</h2>
    <p>Hi {html.escape(str(first_name or ''))}, your refund request has been approved and processed.</p>
    <div class="info-box">
      <p><strong>Refund Amount:</strong> {currency} {amount:.2f}</p>
      <p><strong>Order ID:</strong> {order_id}</p>
      <p><strong>Reason:</strong> {html.escape(str(reason or ''))}</p>
    </div>
    <p>The refund will appear on your original payment method within 5-10 business days for credit cards, or 1-3 business days for PayPal.</p>
    <p>Your subscription has been downgraded to the Free plan. You still have access to Junk Cleaner, Registry Cleaner, and Startup Manager.</p>
    <p>If you have any questions, contact <a href="mailto:billing@avsshield.com">billing@avsshield.com</a>.</p>
    """)


def support_ticket_template(
    first_name: str,
    ticket_id: str,
    subject: str,
    message: str,
) -> str:
    return _base_template("Support Ticket Received", f"""
    <h2>We Have Received Your Support Request</h2>
    <p>Hi {html.escape(str(first_name or ''))}, thank you for contacting AVS AI Shield support.</p>
    <div class="info-box">
      <p><strong>Ticket ID:</strong> {ticket_id}</p>
      <p><strong>Subject:</strong> {html.escape(str(subject or ''))}</p>
    </div>
    <p><strong>Your message:</strong></p>
    <p style="background-color: #f1f5f9; padding: 12px; border-radius: 8px; font-size: 13px;">{html.escape(str(message or ''))}</p>
    <p>Our support team will respond within 24 hours (Mon–Fri). For urgent issues, Professional plan users receive priority support.</p>
    <a href="{_settings.WEBSITE_URL}/faq" class="btn">Visit Help Center</a>
    """)


def ticket_reply_template(
    first_name: str,
    ticket_id: str,
    subject: str,
    reply: str,
) -> str:
    return _base_template("Support Ticket Update", f"""
    <h2>New Reply on Your Support Ticket</h2>
    <p>Hi {html.escape(str(first_name or ''))}, our support team has replied to your ticket.</p>
    <div class="info-box">
      <p><strong>Ticket ID:</strong> {ticket_id}</p>
      <p><strong>Subject:</strong> {html.escape(str(subject or ''))}</p>
    </div>
    <p><strong>Support reply:</strong></p>
    <p style="background-color: #f1f5f9; padding: 12px; border-radius: 8px; font-size: 13px;">{html.escape(str(reply or ''))}</p>
    <p>You can view the full conversation and reply from your customer portal.</p>
    <a href="{_settings.WEBSITE_URL}/support" class="btn">View Ticket</a>
    """)


# ── Email sender ──────────────────────────────────────────────

def _send_via_resend_api(to_email: str, subject: str, html_body: str) -> bool:
    """Send via Resend's HTTPS API instead of raw SMTP.

    Many hosting platforms (Render included) block outbound SMTP ports
    (25/465/587) on standard web services, so smtplib connections to
    smtp.resend.com silently time out before ever reaching Resend — no
    error, but nothing shows up in the Resend dashboard either. The
    HTTP API runs over normal HTTPS (443), which is never blocked.
    Returns True on success.
    """
    api_key = _settings.SMTP_PASSWORD
    if not api_key:
        return False
    try:
        resp = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "from": f"{_settings.SMTP_FROM_NAME} <{_settings.SMTP_FROM_EMAIL}>",
                "to": [to_email],
                "subject": subject,
                "html": html_body,
            },
            timeout=10,
        )
        resp.raise_for_status()
        return True
    except Exception:
        logger.exception("Resend API send failed for %s", to_email)
        return False


def _send_email(to_email: str, subject: str, html_body: str) -> None:
    """Send an HTML email via SMTP (or Resend's HTTP API when applicable).

    Logs a warning if SMTP is not configured (credentials missing).
    Does not raise — email failures should not break the user flow.
    """
    if not _settings.SMTP_USERNAME or not _settings.SMTP_PASSWORD:
        logger.warning("SMTP not configured — skipping email to %s (subject: %s)", to_email, subject)
        return

    if "resend.com" in _settings.SMTP_HOST.lower():
        if _send_via_resend_api(to_email, subject, html_body):
            logger.info("Email sent via Resend API to %s (subject: %s)", to_email, subject)
            return
        logger.warning("Resend API send failed — falling back to SMTP for %s", to_email)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((_settings.SMTP_FROM_NAME, _settings.SMTP_FROM_EMAIL))
    msg["To"] = to_email
    msg.set_content("This email requires an HTML-compatible client.")
    msg.add_alternative(html_body, subtype="html")

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP(_settings.SMTP_HOST, _settings.SMTP_PORT, timeout=10) as server:
            if _settings.SMTP_USE_TLS:
                server.starttls(context=context)
            server.login(_settings.SMTP_USERNAME, _settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info("Email sent to %s (subject: %s)", to_email, subject)
    except Exception as exc:
        logger.error("Failed to send email to %s: %s", to_email, exc)


# ── Public API ────────────────────────────────────────────────

def send_account_created(to_email: str, first_name: str) -> None:
    _send_email(to_email, "Welcome to AVS AI Shield", account_created_template(first_name))


def send_email_verification(to_email: str, first_name: str, token: str) -> None:
    _send_email(to_email, "Verify Your Email — AVS AI Shield", email_verification_template(first_name, token))


def send_password_reset(to_email: str, first_name: str, token: str) -> None:
    _send_email(to_email, "Reset Your Password — AVS AI Shield", password_reset_template(first_name, token))


def send_purchase_confirmation(
    to_email: str,
    first_name: str,
    product_name: str,
    amount: float,
    currency: str,
    order_id: str,
    plan: str,
) -> None:
    _send_email(
        to_email,
        f"Purchase Confirmation — {product_name}",
        purchase_confirmation_template(first_name, product_name, amount, currency, order_id, plan),
    )


def send_invoice(
    to_email: str,
    first_name: str,
    product_name: str,
    amount: float,
    currency: str,
    order_id: str,
    order_date: str,
    billing_cycle: str,
    next_billing_date: str | None = None,
) -> None:
    _send_email(
        to_email,
        f"Invoice {order_id} — AVS AI Shield",
        invoice_template(first_name, product_name, amount, currency, order_id, order_date, billing_cycle, next_billing_date),
    )


def send_license_issued(
    to_email: str,
    first_name: str,
    license_key: str,
    edition: str,
    expires_at: str | None,
) -> None:
    _send_email(
        to_email,
        "Your AVS AI Shield License",
        license_issued_template(first_name, license_key, edition, expires_at),
    )


def send_subscription_renewal(
    to_email: str,
    first_name: str,
    plan: str,
    amount: float,
    currency: str,
    new_expires_at: str,
) -> None:
    _send_email(
        to_email,
        "Subscription Renewed — AVS AI Shield",
        subscription_renewal_template(first_name, plan, amount, currency, new_expires_at),
    )


def send_subscription_expiration(
    to_email: str,
    first_name: str,
    plan: str,
    expires_at: str,
) -> None:
    _send_email(
        to_email,
        "Subscription Expiring Soon — AVS AI Shield",
        subscription_expiration_template(first_name, plan, expires_at),
    )


def send_payment_failed(
    to_email: str,
    first_name: str,
    plan: str,
    amount: float,
    currency: str,
) -> None:
    _send_email(
        to_email,
        "Payment Failed — Action Needed — AVS AI Shield",
        payment_failed_template(first_name, plan, amount, currency),
    )


def send_refund(
    to_email: str,
    first_name: str,
    amount: float,
    currency: str,
    order_id: str,
    reason: str,
) -> None:
    _send_email(
        to_email,
        "Refund Processed — AVS AI Shield",
        refund_template(first_name, amount, currency, order_id, reason),
    )


def send_support_ticket(
    to_email: str,
    first_name: str,
    ticket_id: str,
    subject: str,
    message: str,
) -> None:
    _send_email(
        to_email,
        f"Support Ticket #{ticket_id} — AVS AI Shield",
        support_ticket_template(first_name, ticket_id, subject, message),
    )


def send_ticket_reply(
    to_email: str,
    first_name: str,
    ticket_id: str,
    subject: str,
    reply: str,
) -> None:
    _send_email(
        to_email,
        f"Re: Ticket #{ticket_id} — {html.escape(str(subject or ''))}",
        ticket_reply_template(first_name, ticket_id, subject, reply),
    )
