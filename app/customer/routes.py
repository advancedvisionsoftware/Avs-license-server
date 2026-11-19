"""Customer Authentication REST API routes.

All endpoints are prefixed with /api/customer and are completely
separate from the existing Admin Portal routes (/admin/*).

Endpoints:
  POST   /api/customer/auth/register
  POST   /api/customer/auth/login
  POST   /api/customer/auth/logout
  POST   /api/customer/auth/refresh
  POST   /api/customer/auth/forgot-password
  POST   /api/customer/auth/reset-password
  POST   /api/customer/auth/verify-email
  POST   /api/customer/auth/resend-verification
  GET    /api/customer/me
  GET    /api/customer/dashboard
  GET    /api/customer/entitlements
  GET    /api/customer/subscription
  POST   /api/customer/products/{code}/license
  POST   /api/customer/licenses/redeem
  POST   /api/customer/purchase
  POST   /api/customer/subscription/renew
  PUT    /api/customer/profile
  POST   /api/customer/change-password
  DELETE /api/customer/account
  POST   /api/customer/desktop/auth

Desktop Sync Endpoints:
  GET    /api/customer/sync
  GET    /api/customer/profile
  GET    /api/customer/subscription/current
  GET    /api/customer/license/current
  POST   /api/customer/license/refresh
  GET    /api/customer/features
  GET    /api/customer/devices
  POST   /api/customer/device/register
  POST   /api/customer/device/heartbeat
  PUT    /api/customer/device/{device_id}
  DELETE /api/customer/device/{device_id}
"""

from __future__ import annotations

import logging

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config.platform_config import product_code_variants

from app.customer.dependencies import get_current_customer, get_current_customer_allow_pending
from app.customer.dashboard_schemas import DashboardResponse
from app.customer.dashboard_service import get_dashboard
from app.customer.entitlement_schemas import CustomerEntitlementListResponse
from app.customer.entitlement_service import list_customer_entitlements
from app.customer.license_schemas import (
    LicenseIssueResponse,
    LicenseRedeemRequest,
    LicenseRedeemResponse,
    LicenseResponse,
    PurchaseRequest,
    PurchaseResponse,
    RenewRequest,
    RenewResponse,
)
from app.customer.license_service import LicenseService
from app.customer.subscription_service import get_subscription_summary
from app.customer.schemas import (
    ChangePasswordRequest,
    CustomerRefreshRequest,
    CustomerResponse,
    DeleteAccountRequest,
    ErrorResponse,
    ForgotPasswordRequest,
    Login2FARequest,
    LoginRequest,
    LoginResponse,
    LoginTokenResponse,
    MessageResponse,
    RegisterRequest,
    ResetPasswordRequest,
    TicketCreateRequest,
    TicketReplyRequest,
    TicketResponse,
    TokenResponse,
    TwoFactorConfirmRequest,
    TwoFactorDisableRequest,
    TwoFactorSetupResponse,
    UpdateProfileRequest,
    VerifyEmailRequest,
)
from app.utils.rate_limit import RateLimiter, client_key

#: Brute-force / credential-stuffing protection on public auth endpoints.
_auth_limit = RateLimiter(max_requests=10, window_seconds=300)      # 10 / 5 min
_register_limit = RateLimiter(max_requests=5, window_seconds=3600)  # 5 / hour
from app.customer.service import CustomerAuthService
from app.customer.sync_schemas import (
    DesktopAuthRequest,
    DeviceHeartbeatRequest,
    DeviceHeartbeatResponse,
    DeviceListResponse,
    DeviceLogoutRequest,
    DeviceRegisterRequest,
    DeviceRegisterResponse,
    DeviceUninstallRequest,
    DeviceUninstallPublicRequest,
    FeaturesResponse,
    LicenseRefreshResponse,
    NotificationAckRequest,
    SyncCustomerInfo,
    SyncDeviceInfo,
    SyncLicenseInfo,
    SyncNotification,
    SyncResponse,
    SyncSubscriptionInfo,
)
from app.customer.device_service import (
    get_customer_devices,
    get_device_count,
    heartbeat as device_heartbeat,
    mark_device_inactive,
    is_device_blocked,
    register_device,
    remove_device,
    rename_device,
)
from app.database.dependencies import get_db
from app.models.customer_account import CustomerAccount
from app.models.device import Device

router = APIRouter(prefix="/api/customer", tags=["Customer Auth"])

portal_templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
portal_router = APIRouter(prefix="/portal", tags=["Customer Portal"])

log = logging.getLogger("avs_license_server.customer")


# ── HTML Pages (Customer Portal) ─────────────────────────────


@portal_router.get("/login", response_class=HTMLResponse)
async def portal_login_page(request: Request) -> HTMLResponse:
    return portal_templates.TemplateResponse(request=request, name="login.html")


@portal_router.get("/register", response_class=HTMLResponse)
async def portal_register_page(request: Request) -> HTMLResponse:
    return portal_templates.TemplateResponse(request=request, name="register.html")


@portal_router.get("/forgot-password", response_class=HTMLResponse)
async def portal_forgot_password_page(request: Request) -> HTMLResponse:
    return portal_templates.TemplateResponse(request=request, name="forgot_password.html")


@portal_router.get("/dashboard", response_class=HTMLResponse)
async def portal_dashboard_page(request: Request) -> HTMLResponse:
    return portal_templates.TemplateResponse(request=request, name="dashboard.html")


# ── Auth Endpoints ────────────────────────────────────────────


@router.post(
    "/auth/register",
    response_model=LoginTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new customer account",
    responses={409: {"model": ErrorResponse, "description": "Email or phone already registered"}},
)
def register(
    body: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> LoginTokenResponse:
    """Register a new customer and return JWT tokens with customer info."""
    _register_limit.check(client_key(request))
    client_ip = request.client.host if request.client else None
    log.info("Registration request: email=%s, phone=%s, ip=%s", body.email, body.phone_number, client_ip or "unknown")

    # Auto-detect country from IP if not provided by frontend
    country = body.country
    if not country and client_ip:
        from app.customer.geoip import detect_country_from_ip
        country = detect_country_from_ip(client_ip)
        if country:
            log.info("Auto-detected country=%s from IP=%s", country, client_ip)

    try:
        customer, tokens = CustomerAuthService.register(
            db,
            first_name=body.first_name,
            last_name=body.last_name,
            email=body.email,
            phone_number=body.phone_number,
            password=body.password,
            display_name=body.display_name,
            country=country,
            timezone=body.timezone,
            preferred_language=body.preferred_language,
            marketing_email_consent=body.marketing_email_consent,
            marketing_sms_consent=body.marketing_sms_consent,
            registration_ip=client_ip,
            registration_user_agent=request.headers.get("user-agent"),
        )
    except ValueError as exc:
        log.warning("Registration failed: email=%s, reason=%s", body.email, str(exc))
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))

    log.info("Registration successful: email=%s", body.email)
    return LoginTokenResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        token_type=tokens.token_type,
        expires_in=tokens.expires_in,
        customer=customer,
    )


@router.post(
    "/auth/login",
    response_model=LoginResponse,
    summary="Login with email or phone number and password",
    responses={401: {"model": ErrorResponse, "description": "Invalid credentials"}},
)
def login(
    body: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> LoginResponse:
    """Authenticate and receive JWT tokens with customer info.

    The ``identifier`` field accepts either an email address or a phone number.
    When the account has TOTP 2FA enabled the response carries
    ``requires_2fa=true`` plus a ``pre_2fa_token`` — exchange it via
    ``POST /auth/login/2fa`` to finish signing in.
    """
    _auth_limit.check(client_key(request))
    client_ip = request.client.host if request.client else None
    try:
        customer, tokens, pre_2fa = CustomerAuthService.login(
            db,
            body.identifier,
            body.password,
            ip=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    if pre_2fa is not None:
        return LoginResponse(requires_2fa=True, pre_2fa_token=pre_2fa)
    assert tokens is not None

    # ── Device activation on login ────────────────────────────
    # A fingerprinted device is registered/activated for this account —
    # whoever signs in on a PC becomes the active device owner (the
    # device moves from any previous account). Registration failures
    # never block login; the post-login sync retries registration.
    if body.device_fingerprint:
        try:
            register_device(
                db,
                customer.id,
                device_fingerprint=body.device_fingerprint,
                mac_address=body.mac_address,
                device_name=body.device_name,
                windows_version=body.windows_version,
                app_version=body.app_version,
                ip=client_ip,
                allow_reactivate=True,
            )
            db.commit()
        except Exception:
            db.rollback()
            log.warning(
                "Device registration on login failed: customer=%s",
                customer.id, exc_info=True,
            )

    return LoginResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        token_type=tokens.token_type,
        expires_in=tokens.expires_in,
        customer=customer,
    )


@router.post(
    "/auth/login/2fa",
    response_model=LoginTokenResponse,
    summary="Complete login with a TOTP code",
    responses={401: {"model": ErrorResponse, "description": "Invalid code or session"}},
)
def login_2fa(
    body: Login2FARequest,
    request: Request,
    db: Session = Depends(get_db),
) -> LoginTokenResponse:
    """Exchange a ``pre_2fa_token`` + authenticator code for JWT tokens."""
    _auth_limit.check(client_key(request))
    client_ip = request.client.host if request.client else None
    try:
        customer, tokens = CustomerAuthService.complete_2fa_login(
            db,
            body.pre_2fa_token,
            body.code,
            ip=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    # ── Device activation on login (2FA path) ─────────────────
    if body.device_fingerprint:
        try:
            register_device(
                db,
                customer.id,
                device_fingerprint=body.device_fingerprint,
                mac_address=body.mac_address,
                device_name=body.device_name,
                windows_version=body.windows_version,
                app_version=body.app_version,
                ip=client_ip,
                allow_reactivate=True,
            )
            db.commit()
        except Exception:
            db.rollback()
            log.warning(
                "Device registration on 2FA login failed: customer=%s",
                customer.id, exc_info=True,
            )

    return LoginTokenResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        token_type=tokens.token_type,
        expires_in=tokens.expires_in,
        customer=customer,
    )


@router.post(
    "/2fa/setup",
    response_model=TwoFactorSetupResponse,
    summary="Start TOTP 2FA enrolment",
)
def twofa_setup(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> TwoFactorSetupResponse:
    """Generate a fresh TOTP secret + otpauth URI for the authenticator app."""
    secret, uri = CustomerAuthService.setup_2fa(db, current)
    return TwoFactorSetupResponse(secret=secret, uri=uri)


@router.post(
    "/2fa/enable",
    response_model=MessageResponse,
    summary="Enable 2FA after verifying a code",
)
def twofa_enable(
    body: TwoFactorConfirmRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Confirm enrolment — enables 2FA once a valid code is presented."""
    try:
        CustomerAuthService.enable_2fa(db, current, body.code)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return MessageResponse(message="Two-factor authentication enabled.")


@router.post(
    "/2fa/disable",
    response_model=MessageResponse,
    summary="Disable 2FA (requires password)",
)
def twofa_disable(
    body: TwoFactorDisableRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Disable 2FA — requires the account password as confirmation."""
    try:
        CustomerAuthService.disable_2fa(db, current, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return MessageResponse(message="Two-factor authentication disabled.")


@router.post(
    "/auth/logout",
    response_model=MessageResponse,
    summary="Logout (stateless — client discards tokens)",
)
def logout(
    current: CustomerAccount = Depends(get_current_customer),
) -> MessageResponse:
    """Logout is handled client-side by discarding tokens.

    The server returns a success message. Token blacklisting can be
    added in a future milestone if needed.
    """
    return MessageResponse(message="Logged out successfully.")


@router.post(
    "/auth/refresh",
    response_model=TokenResponse,
    summary="Refresh access token",
    responses={401: {"model": ErrorResponse, "description": "Invalid refresh token"}},
)
def refresh(
    body: CustomerRefreshRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Exchange a valid refresh token for new access + refresh tokens."""
    try:
        return CustomerAuthService.refresh_token(db, body.refresh_token)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))


@router.post(
    "/auth/forgot-password",
    response_model=MessageResponse,
    summary="Request a password reset link",
)
def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Generate a password reset token.

    Accepts either an email or phone number as the identifier.
    Always returns success to avoid leaking whether the account exists.
    In production, the token would be sent via email or SMS.
    """
    _auth_limit.check(client_key(request))
    CustomerAuthService.forgot_password(db, body.identifier)
    return MessageResponse(
        message="If an account with that email or phone exists, a password reset link has been sent."
    )


@router.post(
    "/auth/reset-password",
    response_model=MessageResponse,
    summary="Reset password using a reset token",
    responses={400: {"model": ErrorResponse, "description": "Invalid or expired token"}},
)
def reset_password(
    body: ResetPasswordRequest,
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Reset the customer's password using a valid reset token."""
    try:
        CustomerAuthService.reset_password(db, body.token, body.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return MessageResponse(message="Password has been reset successfully.")


@router.post(
    "/auth/verify-email",
    response_model=MessageResponse,
    summary="Verify email address using a verification token",
    responses={400: {"model": ErrorResponse, "description": "Invalid or expired token"}},
)
def verify_email(
    body: VerifyEmailRequest,
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Verify the customer's email address."""
    try:
        CustomerAuthService.verify_email(db, body.token)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return MessageResponse(message="Email verified successfully.")


@router.post(
    "/auth/resend-verification",
    response_model=MessageResponse,
    summary="Resend email verification token",
)
def resend_verification(
    current: CustomerAccount = Depends(get_current_customer_allow_pending),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Resend the email verification token to the current customer."""
    token = CustomerAuthService.resend_verification(db, current.id)
    if token is None:
        return MessageResponse(message="Email is already verified.")
    return MessageResponse(message="Verification email has been resent.")


# ── Profile Endpoints ─────────────────────────────────────────


@router.get(
    "/me",
    response_model=CustomerResponse,
    summary="Get current customer profile",
)
def get_me(
    current: CustomerAccount = Depends(get_current_customer),
) -> CustomerResponse:
    """Return the authenticated customer's profile."""
    from app.customer.service import _to_response
    return _to_response(current)


@router.get(
    "/profile",
    response_model=CustomerResponse,
    summary="Get current customer profile (alias)",
)
def get_profile(
    current: CustomerAccount = Depends(get_current_customer),
) -> CustomerResponse:
    """Return the authenticated customer's profile (alias for /me)."""
    from app.customer.service import _to_response
    return _to_response(current)


@router.get(
    "/dashboard",
    response_model=DashboardResponse,
    summary="Get customer dashboard",
)
def get_customer_dashboard(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> DashboardResponse:
    """Return the authenticated customer's dashboard data.

    Includes customer summary, product catalog, licenses, devices,
    downloads, and account preferences.
    """
    data = get_dashboard(db, current)
    return DashboardResponse(**data)


@router.get(
    "/entitlements",
    response_model=CustomerEntitlementListResponse,
    summary="Get customer entitlements",
)
def get_customer_entitlements(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> CustomerEntitlementListResponse:
    """Return the authenticated customer's entitlements."""
    items = list_customer_entitlements(db, current.id)
    return CustomerEntitlementListResponse(items=items, total=len(items))


@router.put(
    "/profile",
    response_model=CustomerResponse,
    summary="Update customer profile",
)
def update_profile(
    body: UpdateProfileRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> CustomerResponse:
    """Update the customer's profile (name, display name, country, timezone, language, marketing consents)."""
    try:
        return CustomerAuthService.update_profile(
            db,
            current.id,
            first_name=body.first_name,
            last_name=body.last_name,
            display_name=body.display_name,
            country=body.country,
            timezone=body.timezone,
            preferred_language=body.preferred_language,
            marketing_email_consent=body.marketing_email_consent,
            marketing_sms_consent=body.marketing_sms_consent,
            theme_preference=body.theme_preference,
            notification_preferences=body.notification_preferences,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post(
    "/change-password",
    response_model=MessageResponse,
    summary="Change password",
    responses={400: {"model": ErrorResponse, "description": "Current password incorrect"}},
)
def change_password(
    body: ChangePasswordRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Change the customer's password (requires current password)."""
    try:
        CustomerAuthService.change_password(
            db, current.id, body.current_password, body.new_password
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return MessageResponse(message="Password changed successfully.")


@router.delete(
    "/account",
    response_model=MessageResponse,
    summary="Delete customer account (soft delete)",
    responses={400: {"model": ErrorResponse, "description": "Password incorrect"}},
)
def delete_account(
    body: DeleteAccountRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Soft-delete the customer's account. Data is retained for audit."""
    try:
        CustomerAuthService.delete_account(db, current.id, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return MessageResponse(message="Account has been deleted.")


# ── Entitlement Provisioning ─────────────────────────────────


@router.post(
    "/products/{code}/provision",
    summary="Provision (or fetch) customer entitlement for a product",
)
def provision_entitlement(
    code: str,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    """Idempotently provision an entitlement for the authenticated customer.

    If an ACTIVE entitlement already exists for this product, it is returned.
    Otherwise, a new FREE entitlement is created automatically.

    Returns 404 if the product is not found.
    """
    from app.models.product import Product
    from app.models.customer_entitlement import (
        CustomerEntitlement,
        Edition,
        EntitlementStatus,
        EntitlementSource,
        ActivationType,
    )

    product = db.execute(
        select(Product)
        .where(Product.internal_code.in_(product_code_variants(code)))
        .order_by(Product.internal_code != code)
    ).scalars().first()
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    # Only products that actually offer a free tier may be self-provisioned —
    # otherwise any authenticated user could mint FREE entitlements/licenses
    # for paid-only products.
    if not (getattr(product, "is_free", False) or getattr(product, "supports_trial", False)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This product does not offer a free tier",
        )

    existing = db.execute(
        select(CustomerEntitlement).where(
            CustomerEntitlement.customer_id == current.id,
            CustomerEntitlement.product_id == product.id,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()

    if existing:
        from app.customer.entitlement_service import _to_customer_response
        return {"entitlement": _to_customer_response(existing, product), "created": False}

    entitlement = CustomerEntitlement(
        customer_id=current.id,
        product_id=product.id,
        edition=Edition.FREE.value,
        status=EntitlementStatus.ACTIVE.value,
        source=EntitlementSource.AUTO_FREE.value,
        activation_type=ActivationType.LIFETIME.value,
    )
    db.add(entitlement)
    db.commit()
    db.refresh(entitlement)

    from app.customer.entitlement_service import _to_customer_response
    return {"entitlement": _to_customer_response(entitlement, product), "created": True}


# ── License Issuance ─────────────────────────────────────────


@router.post(
    "/products/{code}/license",
    response_model=LicenseIssueResponse,
    summary="Issue or retrieve software license",
)
def issue_license(
    code: str,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> LicenseIssueResponse:
    """Issue a software license for a product from an ACTIVE entitlement.

    If an ACTIVE license already exists for the customer's entitlement,
    it is returned. Otherwise, a new cryptographically signed license is issued.

    Returns 404 if the product is not found.
    Returns 400 if no ACTIVE entitlement exists for the product.
    """
    log.info("License issue request: customer=%s, product=%s", current.id, code)
    try:
        result = LicenseService.issueLicense(db, current.id, code)
        db.commit()
    except ValueError as exc:
        msg = str(exc)
        log.warning("License issue failed: customer=%s, product=%s, reason=%s", current.id, code, msg)
        if "not found" in msg.lower():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    log.info("License issued: customer=%s, product=%s, issued=%s", current.id, code, result.get("issued", False))
    return LicenseIssueResponse(
        license=LicenseResponse(**result["license"]),
        issued=result["issued"],
    )


@router.post(
    "/licenses/redeem",
    response_model=LicenseRedeemResponse,
    summary="Redeem a license key",
)
def redeem_license(
    body: LicenseRedeemRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> LicenseRedeemResponse:
    """Redeem a license key to link it to the authenticated customer's account.

    This allows a customer to enter a license key (e.g. one shared by an admin
    or purchased separately) and activate it on their account.

    Returns 400 if the license key is not found or not ACTIVE.
    """
    log.info("License redeem request: customer=%s, key=%s", current.id, body.license_key[:8] + "...")
    try:
        result = LicenseService.redeemLicense(db, current.id, body.license_key)
        db.commit()
    except ValueError as exc:
        msg = str(exc)
        log.warning("License redeem failed: customer=%s, reason=%s", current.id, msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    log.info("License redeemed: customer=%s, redeemed=%s", current.id, result.get("redeemed", False))
    return LicenseRedeemResponse(
        license=LicenseResponse(**result["license"]),
        redeemed=result["redeemed"],
    )


# ── Subscription ──────────────────────────────────────────────


@router.get(
    "/subscription",
    summary="Get current subscription",
)
def get_customer_subscription(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    """Return the authenticated customer's current subscription with feature flags."""
    summary = get_subscription_summary(db, current.id)
    from app.config.feature_catalog import get_features_for_plan
    summary["features"] = get_features_for_plan(summary["plan"])
    return summary


# ── Desktop Authentication ────────────────────────────────────


@router.post(
    "/desktop/auth",
    summary="Desktop application authentication",
)
def desktop_auth(
    body: DesktopAuthRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    """Authenticate from the desktop application.

    Accepts email (or phone) + password and returns:
    - Customer information
    - Current plan
    - Enabled features
    - All license keys (if PROFESSIONAL) with the device bound to each

    When ``device_fingerprint`` is supplied the device must be registered
    to the account — or it is registered on the spot against the
    customer's license key (``license_key`` may be sent for validation).
    The same key covers up to seat_count PCs; once every purchased seat
    is in use the login is rejected with 403 — the app cannot run on
    unidentified systems.

    This endpoint does NOT return JWT tokens. The desktop app
    should use the customer's account credentials to authenticate
    and determine which features to unlock.

    When the account has TOTP 2FA enabled the response carries
    ``requires_2fa: true`` — the app should prompt for the code and
    retry with ``totp_code`` set.
    """
    _auth_limit.check(client_key(request))
    client_ip = request.client.host if request.client else None
    try:
        customer, _tokens, pre_2fa = CustomerAuthService.login(
            db,
            body.identifier,
            body.password,
            ip=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    # ── 2FA challenge ─────────────────────────────────────────
    if pre_2fa is not None:
        if not body.totp_code:
            return {"requires_2fa": True}
        try:
            customer, _tokens = CustomerAuthService.complete_2fa_login(
                db, pre_2fa, body.totp_code,
                ip=client_ip,
                user_agent=request.headers.get("user-agent"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    # ── Device identity check ─────────────────────────────────
    # A fingerprinted device must be registered to this account (or
    # register now against a license key with a free slot).
    bound_license_key: str | None = None
    if body.device_fingerprint:
        try:
            reg = register_device(
                db,
                customer.id,
                device_fingerprint=body.device_fingerprint,
                license_key=body.license_key,
                mac_address=body.mac_address,
                device_name=body.device_name,
                windows_version=body.windows_version,
                app_version=body.app_version,
                ip=client_ip,
                allow_reactivate=True,
            )
            db.commit()
            bound_license_key = reg.get("license_key")
        except ValueError as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))

    plan_info = get_subscription_summary(db, customer.id)
    is_pro = plan_info["plan"] == "PROFESSIONAL"

    # Get all active license keys if PRO (multi-seat → N keys)
    license_info = None
    licenses_info: list[dict] = []
    if is_pro:
        from app.models.entitlement_license import EntitlementLicense, LicenseStatus
        from sqlalchemy import select as sa_select
        lics = db.execute(
            sa_select(EntitlementLicense).where(
                EntitlementLicense.customer_id == customer.id,
                EntitlementLicense.status == LicenseStatus.ACTIVE.value,
            ).order_by(EntitlementLicense.created_at.asc())
        ).scalars().all()
        for lic in lics:
            licenses_info.append({
                "license_key": lic.license_key,
                "edition": lic.edition,
                "status": lic.status,
                "expires_at": lic.expires_at.isoformat() if lic.expires_at else None,
                "signature": lic.signature,
            })
        if licenses_info:
            license_info = licenses_info[0]

    # Features determined by subscription plan via feature catalog
    from app.config.feature_catalog import get_features_for_plan
    features = get_features_for_plan(plan_info["plan"])

    return {
        "customer": {
            "id": customer.id,
            "email": customer.email,
            "first_name": customer.first_name,
            "last_name": customer.last_name,
            "display_name": customer.display_name,
            "account_status": customer.account_status,
        },
        "plan": plan_info["plan"],
        "plan_status": plan_info["status"],
        "features": features,
        "license": license_info,
        "licenses": licenses_info,
        "device_license_key": bound_license_key,
    }


# ── Desktop Sync API ─────────────────────────────────────────


@router.get(
    "/sync",
    response_model=SyncResponse,
    summary="Full desktop sync — customer, subscription, license, features, devices",
)
def desktop_sync(
    request: Request,
    device_fingerprint: str | None = None,
    license_key: str | None = None,
    mac_address: str | None = None,
    device_name: str | None = None,
    app_version: str | None = None,
    windows_version: str | None = None,
    allow_reactivate: bool = False,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> SyncResponse:
    """Full synchronization endpoint for the desktop application.

    Returns everything the desktop needs in a single request:
    - Customer profile
    - Current subscription plan and status
    - Active license (if PROFESSIONAL) with signature
    - Feature flags for the current plan
    - Registered devices

    If ``device_fingerprint`` is provided, the device is auto-registered
    or updated (heartbeat) so it appears in the admin panel. This works
    for both FREE and PROFESSIONAL customers.

    The desktop should call this on startup, on login, and periodically
    (e.g. every 30 minutes) to stay in sync.
    """
    from datetime import datetime, timezone as dt_timezone
    from app.config.feature_catalog import get_features_for_plan
    from app.customer.license_service import LicenseService

    # Auto-register or heartbeat the device if fingerprint is provided
    blocked_fingerprint: str | None = None
    sync_device: Device | None = None
    if device_fingerprint:
        try:
            register_device(
                db,
                current.id,
                device_fingerprint=device_fingerprint,
                license_key=license_key,
                mac_address=mac_address,
                device_name=device_name,
                windows_version=windows_version,
                app_version=app_version,
                allow_reactivate=allow_reactivate,
                ip=request.client.host if request.client else None,
            )
            db.commit()
            sync_device = db.execute(
                select(Device).where(Device.device_fingerprint == device_fingerprint)
            ).scalar_one_or_none()
        except ValueError:
            # Device limit reached or device blocked — continue with sync
            db.rollback()
            if is_device_blocked(db, device_fingerprint):
                blocked_fingerprint = device_fingerprint
        except Exception:
            db.rollback()

    sub_info = get_subscription_summary(db, current.id)

    # Pending admin notifications for this device (tray popups).
    # Recording the delivery here is what enforces one-shot /
    # weekly-recurrence cadence — failures must never break sync.
    pending_notifications: list[dict] = []
    if sync_device is not None and sync_device.status == "active":
        try:
            from app.customer.notification_service import (
                get_pending_notifications,
                notification_to_dict,
                record_deliveries,
            )
            notifs = get_pending_notifications(db, sync_device, sub_info["plan"])
            if notifs:
                record_deliveries(db, sync_device, notifs)
                db.commit()
                pending_notifications = [notification_to_dict(n) for n in notifs]
        except Exception:
            log.exception("Notification fetch failed for device %s", sync_device.id)
            db.rollback()
    license_info = LicenseService.getCustomerLicense(db, current.id)
    licenses_info = LicenseService.getCustomerLicenses(db, current.id)
    features = get_features_for_plan(sub_info["plan"])
    devices = get_customer_devices(db, current.id)

    # Surface a tombstoned device in the list so the desktop sees the
    # revoked status and signs itself out — otherwise a hard-removed
    # device would silently keep its session.
    if blocked_fingerprint is not None:
        devices.append({
            "id": "tombstoned",
            "device_fingerprint": blocked_fingerprint,
            "status": "removed",
        })

    return SyncResponse(
        customer=SyncCustomerInfo(
            id=current.id,
            email=current.email,
            first_name=current.first_name,
            last_name=current.last_name,
            display_name=current.display_name,
            account_status=current.account_status,
        ),
        subscription=SyncSubscriptionInfo(
            plan=sub_info["plan"],
            status=sub_info["status"],
            started_at=sub_info["started_at"],
            expires_at=sub_info["expires_at"],
        ),
        license=SyncLicenseInfo(**license_info) if license_info else None,
        licenses=[SyncLicenseInfo(**l) for l in licenses_info],
        features=features,
        devices=[SyncDeviceInfo(**d) for d in devices],
        notifications=[SyncNotification(**n) for n in pending_notifications],
        server_time=datetime.now(dt_timezone.utc).isoformat(),
        server_version=_get_server_version(),
    )


# NOTE: /profile route is already defined above (line ~357) with CustomerResponse.
# The duplicate SyncCustomerInfo version was removed to avoid confusion.
# The /api/customer/sync endpoint already returns SyncCustomerInfo.


@router.get(
    "/subscription/current",
    summary="Get current subscription (sync)",
)
def get_sync_subscription(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    """Return the customer's current subscription with feature flags."""
    summary = get_subscription_summary(db, current.id)
    from app.config.feature_catalog import get_features_for_plan
    summary["features"] = get_features_for_plan(summary["plan"])
    return summary


@router.get(
    "/license/current",
    summary="Get current license (sync)",
)
def get_sync_license(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    """Return the customer's active license (or null if FREE)."""
    from app.customer.license_service import LicenseService
    license = LicenseService.getCustomerLicense(db, current.id)
    if license is None:
        return {"license": None}
    return {"license": license}


@router.post(
    "/license/refresh",
    response_model=LicenseRefreshResponse,
    summary="Refresh license (sync)",
)
def refresh_license(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> LicenseRefreshResponse:
    """Refresh the customer's active license.

    Updates last_refreshed_at and re-signs the license.
    Returns 400 if no active license exists.
    """
    from app.customer.license_service import LicenseService
    try:
        result = LicenseService.refreshLicense(db, current.id)
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return LicenseRefreshResponse(
        license=SyncLicenseInfo(**result["license"]),
        refreshed=result["refreshed"],
    )


@router.get(
    "/features",
    response_model=FeaturesResponse,
    summary="Get feature flags for current plan (sync)",
)
def get_sync_features(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> FeaturesResponse:
    """Return the feature flags enabled for the customer's current plan."""
    from app.config.feature_catalog import get_features_for_plan
    summary = get_subscription_summary(db, current.id)
    return FeaturesResponse(
        plan=summary["plan"],
        features=get_features_for_plan(summary["plan"]),
    )


# ── Device Management API ────────────────────────────────────


@router.get(
    "/devices",
    response_model=DeviceListResponse,
    summary="List registered devices (sync)",
)
def list_devices(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> DeviceListResponse:
    """List all devices registered to the customer's licenses."""
    devices = get_customer_devices(db, current.id)

    # Max devices = total seats across all active license keys
    max_devices = 1
    from app.customer.device_service import _get_active_licenses, _get_device_limit
    licenses = _get_active_licenses(db, current.id)
    if licenses:
        max_devices = sum(_get_device_limit(db, lic) for lic in licenses)

    active_count = sum(1 for d in devices if d["status"] == "active")

    from app.customer.device_service import get_software_status
    software_status = get_software_status(db, current.id)

    return DeviceListResponse(
        devices=[SyncDeviceInfo(**d) for d in devices],
        max_devices=max_devices,
        active_count=active_count,
        software_status=software_status,
    )


@router.post(
    "/device/register",
    response_model=DeviceRegisterResponse,
    summary="Register a device (sync)",
    status_code=status.HTTP_201_CREATED,
)
def register_device_endpoint(
    body: DeviceRegisterRequest,
    request: Request,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> DeviceRegisterResponse:
    """Register a device for the customer.

    Works for both FREE and PROFESSIONAL customers:
    - PROFESSIONAL: device is linked to the active license, device limit enforced.
    - FREE: device is linked to the customer_id, limit is 1.
    - If the fingerprint already exists, the device is reactivated (no duplicate).

    Returns 409 if device limit is reached.
    """
    try:
        result = register_device(
            db,
            current.id,
            device_fingerprint=body.device_fingerprint,
            license_key=body.license_key,
            mac_address=body.mac_address,
            device_name=body.device_name,
            windows_version=body.windows_version,
            app_version=body.app_version,
            ip=request.client.host if request.client else None,
        )
        db.commit()
    except ValueError as exc:
        msg = str(exc)
        if "limit" in msg.lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    return DeviceRegisterResponse(
        device=SyncDeviceInfo(**result["device"]),
        license_key=result.get("license_key"),
    )


@router.post(
    "/device/heartbeat",
    response_model=DeviceHeartbeatResponse,
    summary="Device heartbeat (sync)",
)
def device_heartbeat_endpoint(
    body: DeviceHeartbeatRequest,
    request: Request,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> DeviceHeartbeatResponse:
    """Update device last_seen and metadata.

    The desktop should call this periodically (e.g. every 5 minutes) to
    indicate the device is online and active.
    """
    try:
        result = device_heartbeat(
            db,
            current.id,
            device_fingerprint=body.device_fingerprint,
            app_version=body.app_version,
            windows_version=body.windows_version,
            ip=request.client.host if request.client else None,
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return DeviceHeartbeatResponse(**result)


@router.post(
    "/device/logout",
    summary="Mark device inactive on app logout (sync)",
)
def device_logout_endpoint(
    body: DeviceLogoutRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    """Mark a device as inactive when the user signs out of the app.

    Sets device status to 'inactive' — the device reactivates freely on
    the next login or sync. Returns 404 if the device is not found or
    doesn't belong to the customer.
    """
    try:
        result = mark_device_inactive(
            db,
            current.id,
            device_fingerprint=body.device_fingerprint,
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return result


@router.post(
    "/device/notifications/ack",
    summary="Acknowledge a delivered notification (sync)",
)
def notification_ack_endpoint(
    body: NotificationAckRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    """Record that the app showed/clicked/dismissed a notification.

    Delivery is already recorded when the notification is included in a
    sync response — this endpoint only fills in the user-interaction
    fields (``acked_at``, ``action``) for analytics.
    """
    from app.customer.notification_service import ack_notification

    device = db.execute(
        select(Device).where(Device.device_fingerprint == body.device_fingerprint)
    ).scalar_one_or_none()
    if device is None or device.customer_id != current.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found.")

    if body.action not in ("shown", "clicked", "dismissed"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid action.")

    found = ack_notification(db, device, body.notification_id, body.action)
    db.commit()
    if not found:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery not found.")
    return {"acked": True}


@router.post(
    "/device/uninstall",
    summary="Mark device as uninstalled (sync)",
)
def uninstall_device_endpoint(
    body: DeviceUninstallRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    """Mark a device as uninstalled.

    Called by the desktop app during the uninstall process.
    Sets device status to 'uninstalled'. The record is retained for audit.
    Returns 404 if the device is not found or doesn't belong to the customer.
    """
    from app.customer.device_service import uninstall_device
    try:
        result = uninstall_device(
            db,
            current.id,
            device_fingerprint=body.device_fingerprint,
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return result


@router.post(
    "/device/uninstall-public",
    summary="Mark device as uninstalled (public, uninstaller)",
)
def uninstall_device_public_endpoint(
    body: DeviceUninstallPublicRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Mark a device as uninstalled using its per-device uninstall token.

    Called by the NSIS uninstaller, which does not have the customer's
    auth session. The ``uninstall_token`` is generated at registration
    and stored on the device by the app.
    Returns 404 if the device is not found or the token is invalid.
    """
    from app.customer.device_service import uninstall_device_public
    try:
        result = uninstall_device_public(
            db,
            device_fingerprint=body.device_fingerprint,
            uninstall_token=body.uninstall_token,
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return result


@router.delete(
    "/device/{device_id}",
    summary="Remove a device (sync)",
)
def remove_device_endpoint(
    device_id: str,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    """Deactivate a registered device.

    Sets device status to 'deactivated'. The record is retained for audit.
    Returns 404 if the device is not found or doesn't belong to the customer.
    """
    try:
        result = remove_device(db, current.id, device_id)
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return result


@router.put(
    "/device/{device_id}",
    summary="Rename a device (sync)",
)
def rename_device_endpoint(
    device_id: str,
    body: dict,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    """Rename a registered device.

    Updates the device_name field. Returns 404 if the device is not found
    or doesn't belong to the customer.
    """
    new_name = body.get("device_name")
    if not new_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="device_name is required")
    try:
        result = rename_device(db, current.id, device_id, new_name)
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return result


# ── Purchase & Renewal ───────────────────────────────────────


def _verify_paid_transaction(transaction_id: str, current: CustomerAccount) -> None:
    """Verify transaction_id is a PAID Stripe object belonging to this customer.

    Without this check, /purchase and /subscription/renew issue PRO licenses
    purely on the client's word.
    """
    import stripe as _stripe
    from app.config.settings import get_settings

    settings = get_settings()
    if settings.ALLOW_UNVERIFIED_PURCHASES:
        log.warning("Skipping Stripe verification (ALLOW_UNVERIFIED_PURCHASES) for %s",
                    transaction_id)
        return
    if not settings.STRIPE_SECRET_KEY:
        log.error("Purchase attempted but STRIPE_SECRET_KEY is not configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment verification is not configured",
        )
    _stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        email: str | None = None
        if transaction_id.startswith("cs_"):
            obj = _stripe.checkout.Session.retrieve(transaction_id)
            paid = obj.get("payment_status") == "paid"
            details = obj.get("customer_details") or {}
            email = details.get("email") or obj.get("customer_email")
        elif transaction_id.startswith("pi_"):
            obj = _stripe.PaymentIntent.retrieve(transaction_id)
            paid = obj.get("status") == "succeeded"
            cust_id = obj.get("customer")
            if cust_id:
                email = _stripe.Customer.retrieve(cust_id).get("email")
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unrecognized transaction_id format",
            )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("Stripe verification failed for %s: %s", transaction_id, exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not verify the payment transaction",
        )
    if not paid:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Payment for this transaction is not complete",
        )
    if email and email.lower() != (current.email or "").lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Transaction does not belong to this account",
        )


@router.post(
    "/purchase",
    response_model=PurchaseResponse,
    summary="Purchase PROFESSIONAL subscription (automatic flow)",
)
def purchase_professional(
    body: PurchaseRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> PurchaseResponse:
    """Process an automatic purchase for the authenticated customer.

    This is the single endpoint for the checkout → payment → license flow.
    It atomically creates an order, upgrades the subscription, creates an
    entitlement, and issues a PROFESSIONAL license. No manual redemption needed.

    Returns 400 if the customer is already on PROFESSIONAL.
    """
    # SECURITY: the client supplies transaction_id/amount/duration_days —
    # without verification anyone could self-issue a PRO license for free
    # with arbitrary duration. Require a transaction_id that verifies as a
    # paid Stripe Checkout Session/PaymentIntent for THIS customer.
    if not body.transaction_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="transaction_id is required — purchases must complete Stripe checkout first",
        )
    _verify_paid_transaction(body.transaction_id, current)
    if body.duration_days not in (31, 30, 365, 366):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="duration_days must be a supported billing period",
        )
    from app.customer.purchase_service import process_purchase
    log.info("Purchase request: customer=%s, product=%s, amount=%s", current.id, body.product_code, body.amount)
    try:
        result = process_purchase(
            db, current.id,
            product_code=body.product_code,
            amount=body.amount,
            currency=body.currency,
            payment_provider=body.payment_provider,
            transaction_id=body.transaction_id,
            duration_days=body.duration_days,
        )
    except ValueError as exc:
        msg = str(exc)
        log.warning("Purchase failed: customer=%s, reason=%s", current.id, msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    log.info("Purchase completed: customer=%s, issued=%s", current.id, result.get("issued"))
    return PurchaseResponse(**result)


@router.post(
    "/subscription/renew",
    response_model=RenewResponse,
    summary="Renew PROFESSIONAL subscription",
)
def renew_subscription(
    body: RenewRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> RenewResponse:
    """Renew the customer's PROFESSIONAL subscription.

    Extends the expiration date, updates the entitlement and license,
    creates a renewal order, and writes an audit log.

    Returns 400 if the customer is not on PROFESSIONAL.
    """
    if not body.transaction_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="transaction_id is required — renewals must complete Stripe checkout first",
        )
    _verify_paid_transaction(body.transaction_id, current)
    if body.duration_days not in (31, 30, 365, 366):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="duration_days must be a supported billing period",
        )
    from app.customer.purchase_service import renew_subscription as _renew
    log.info("Renewal request: customer=%s, duration=%s days", current.id, body.duration_days)
    try:
        result = _renew(
            db, current.id,
            duration_days=body.duration_days,
            amount=body.amount,
            currency=body.currency,
            payment_provider=body.payment_provider,
            transaction_id=body.transaction_id,
        )
    except ValueError as exc:
        msg = str(exc)
        log.warning("Renewal failed: customer=%s, reason=%s", current.id, msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    log.info("Renewal completed: customer=%s", current.id)
    return RenewResponse(**result)


# ── Support Tickets ─────────────────────────────────────────


def _ticket_to_response(ticket) -> dict:
    """Serialize a SupportTicket (with messages) to a response dict."""
    return {
        "id": ticket.id,
        "ticket_number": ticket.ticket_number,
        "subject": ticket.subject,
        "category": ticket.category,
        "status": ticket.status,
        "priority": ticket.priority,
        "created_at": ticket.created_at,
        "updated_at": ticket.updated_at,
        "messages": [
            {
                "id": m.id,
                "sender_type": m.sender_type,
                "sender_name": m.sender_name,
                "body": m.body,
                "created_at": m.created_at,
            }
            for m in ticket.messages
        ],
    }


@router.post(
    "/tickets",
    response_model=TicketResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a support ticket",
)
def create_ticket(
    body: TicketCreateRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> TicketResponse:
    """Open a new support ticket and email a confirmation to the customer."""
    from app.models.support_ticket import SupportTicket, TicketMessage

    ticket = SupportTicket(
        ticket_number="PENDING",  # replaced after flush with the real id
        customer_id=current.id,
        subject=body.subject.strip(),
        category=(body.category or "general").strip().lower(),
    )
    db.add(ticket)
    db.flush()
    ticket.ticket_number = f"AVS-{ticket.id:05d}"
    db.add(TicketMessage(
        ticket_id=ticket.id,
        sender_type="customer",
        sender_name=current.display_name or current.first_name or current.email,
        body=body.message.strip(),
    ))
    db.commit()
    db.refresh(ticket)

    from app.customer.email_service import send_support_ticket
    send_support_ticket(
        current.email,
        current.first_name or "there",
        ticket.ticket_number,
        ticket.subject,
        body.message.strip(),
    )
    log.info("Ticket %s created by customer %s", ticket.ticket_number, current.id)
    return TicketResponse(**_ticket_to_response(ticket))


@router.get(
    "/tickets",
    response_model=list[TicketResponse],
    summary="List my support tickets",
)
def list_tickets(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> list[TicketResponse]:
    """Return the customer's tickets, newest first (without messages)."""
    from app.models.support_ticket import SupportTicket

    tickets = db.execute(
        select(SupportTicket)
        .where(SupportTicket.customer_id == current.id)
        .order_by(SupportTicket.created_at.desc())
    ).scalars().all()
    return [
        TicketResponse(
            id=t.id,
            ticket_number=t.ticket_number,
            subject=t.subject,
            category=t.category,
            status=t.status,
            priority=t.priority,
            created_at=t.created_at,
            updated_at=t.updated_at,
            messages=[],
        )
        for t in tickets
    ]


@router.get(
    "/tickets/{ticket_id}",
    response_model=TicketResponse,
    summary="Get a support ticket thread",
)
def get_ticket(
    ticket_id: int,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> TicketResponse:
    """Return a ticket with its full message thread (owner only)."""
    from app.models.support_ticket import SupportTicket

    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None or ticket.customer_id != current.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return TicketResponse(**_ticket_to_response(ticket))


@router.post(
    "/tickets/{ticket_id}/reply",
    response_model=TicketResponse,
    summary="Reply to a support ticket",
)
def reply_ticket(
    ticket_id: int,
    body: TicketReplyRequest,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> TicketResponse:
    """Add a customer reply; reopens the ticket if it was resolved/closed."""
    from app.models.support_ticket import SupportTicket, TicketMessage, TicketStatus

    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None or ticket.customer_id != current.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    db.add(TicketMessage(
        ticket_id=ticket.id,
        sender_type="customer",
        sender_name=current.display_name or current.first_name or current.email,
        body=body.message.strip(),
    ))
    if ticket.status in (TicketStatus.RESOLVED.value, TicketStatus.CLOSED.value):
        ticket.status = TicketStatus.OPEN.value
    db.commit()
    db.refresh(ticket)
    return TicketResponse(**_ticket_to_response(ticket))


# ── Helpers ──────────────────────────────────────────────────


def _get_server_version() -> str:
    """Return the server version string."""
    try:
        from app.config.settings import get_settings
        return get_settings().APP_VERSION or "1.0.0"
    except Exception:
        return "1.0.0"
