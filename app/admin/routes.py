"""Admin Portal routes — API endpoints and HTML pages.

Production architecture: only CustomerAccount-based endpoints.
No legacy User/License/LicensePlan/Release routes.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.admin import piracy_service
from app.admin import service as admin_service
from app.admin.auth import (
    _db_session,
    admin_write_guard,
    authenticate,
    current_role,
    is_authenticated,
    require_role,
    start_session,
)
from app.database.dependencies import get_db
from app.models.admin_user import AdminUser
from app.utils.rate_limit import RateLimiter, client_key
from app.utils.totp import generate_secret, provisioning_uri, verify_totp

#: Brute-force protection on the admin login form (10 tries / 5 min / IP).
_admin_login_limit = RateLimiter(max_requests=10, window_seconds=300)

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

router = APIRouter(
    prefix="/admin",
    tags=["Admin Portal"],
    dependencies=[Depends(admin_write_guard)],
)

# ── Auth pages ──────────────────────────────────────────────


@router.get("/login", response_class=HTMLResponse)
async def admin_login_page(request: Request) -> HTMLResponse:
    if is_authenticated(request):
        return RedirectResponse(url="/admin/", status_code=302)
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None})


@router.post("/login")
async def admin_login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    _admin_login_limit.check(client_key(request))
    user = authenticate(username.strip(), password)
    if user is not None:
        if user.totp_enabled:
            # Password OK — require the authenticator code next.
            request.session["admin_2fa_pending"] = user.id
            return templates.TemplateResponse(
                request=request, name="totp.html", context={"error": None}
            )
        start_session(request, user)
        return RedirectResponse(url="/admin/", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": "Invalid credentials"},
        status_code=401,
    )


@router.post("/login/2fa")
async def admin_login_2fa(request: Request, code: str = Form(...)):
    """Second login step — verify the TOTP code for a pending session."""
    _admin_login_limit.check(client_key(request))
    user_id = request.session.get("admin_2fa_pending")
    if not user_id:
        return RedirectResponse(url="/admin/login", status_code=302)
    db = _db_session()
    try:
        user = db.get(AdminUser, user_id)
        if user is None or not verify_totp(user.totp_secret, code):
            return templates.TemplateResponse(
                request=request,
                name="totp.html",
                context={"error": "Invalid authentication code"},
                status_code=401,
            )
        request.session.pop("admin_2fa_pending", None)
        start_session(request, user)
        return RedirectResponse(url="/admin/", status_code=302)
    finally:
        db.close()


@router.post("/logout")
async def admin_logout(request: Request) -> RedirectResponse:
    request.session.clear()
    return RedirectResponse(url="/admin/login", status_code=302)


# ── HTML pages ──────────────────────────────────────────────


@router.get("/", response_class=HTMLResponse)
async def admin_dashboard_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="dashboard.html")


@router.get("/search", response_class=HTMLResponse)
async def admin_search_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="search.html")


@router.get("/licenses/{license_id}", response_class=HTMLResponse)
async def admin_license_detail_page(request: Request, license_id: str):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="license_detail.html", context={"license_id": license_id})


@router.get("/audit", response_class=HTMLResponse)
async def admin_audit_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="audit.html")


@router.get("/piracy", response_class=HTMLResponse)
async def admin_piracy_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="piracy.html")


@router.get("/security", response_class=HTMLResponse)
async def admin_security_page(request: Request):
    """Per-user security settings — TOTP 2FA enrolment."""
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    db = _db_session()
    try:
        user = db.get(AdminUser, request.session.get("admin_user_id"))
        totp_enabled = bool(user and user.totp_enabled)
    finally:
        db.close()
    return templates.TemplateResponse(
        request=request,
        name="security.html",
        context={"totp_enabled": totp_enabled},
    )


@router.get("/api/piracy/flags")
async def api_piracy_flags(request: Request, db: Session = Depends(get_db)):
    """Licenses showing anti-piracy abuse signals (computed on demand)."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return piracy_service.detect_flags(db)


@router.post("/api/2fa/setup")
async def api_2fa_setup(request: Request):
    """Generate a fresh TOTP secret + provisioning URI for enrolment."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    secret = generate_secret()
    db = _db_session()
    try:
        user = db.get(AdminUser, request.session.get("admin_user_id"))
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
        user.totp_secret = secret
        user.totp_enabled = False  # not active until a code verifies
        db.commit()
        uri = provisioning_uri(secret, user.username)
    finally:
        db.close()
    return {"secret": secret, "uri": uri}


@router.post("/api/2fa/enable")
async def api_2fa_enable(request: Request, code: str = Form(...)):
    """Confirm enrolment — enable 2FA once a valid code is presented."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    db = _db_session()
    try:
        user = db.get(AdminUser, request.session.get("admin_user_id"))
        if user is None or not user.totp_secret:
            raise HTTPException(status_code=400, detail="Run 2FA setup first")
        if not verify_totp(user.totp_secret, code):
            raise HTTPException(status_code=400, detail="Invalid authentication code")
        user.totp_enabled = True
        db.commit()
    finally:
        db.close()
    return {"enabled": True}


@router.post("/api/2fa/disable")
async def api_2fa_disable(request: Request, code: str = Form(...)):
    """Disable 2FA — requires a current valid code as proof of possession."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    db = _db_session()
    try:
        user = db.get(AdminUser, request.session.get("admin_user_id"))
        if user is None or not user.totp_enabled:
            raise HTTPException(status_code=400, detail="2FA is not enabled")
        if not verify_totp(user.totp_secret, code):
            raise HTTPException(status_code=400, detail="Invalid authentication code")
        user.totp_enabled = False
        user.totp_secret = None
        db.commit()
    finally:
        db.close()
    return {"enabled": False}


@router.get("/users", response_class=HTMLResponse)
async def admin_users_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    if current_role(request) != "admin":
        return RedirectResponse(url="/admin/", status_code=302)
    return templates.TemplateResponse(request=request, name="users.html")


@router.get("/change-password", response_class=HTMLResponse)
async def admin_change_password_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="change_password.html")


@router.get("/tickets", response_class=HTMLResponse)
async def admin_tickets_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="tickets.html")


# ── API: Support Tickets ────────────────────────────────────


@router.get("/api/tickets")
async def api_list_tickets(
    request: Request,
    status_filter: str | None = None,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.models.support_ticket import SupportTicket
    from sqlalchemy import select

    stmt = select(SupportTicket).order_by(SupportTicket.updated_at.desc())
    if status_filter:
        stmt = stmt.where(SupportTicket.status == status_filter.upper())
    tickets = db.execute(stmt).scalars().all()
    return JSONResponse({
        "tickets": [
            {
                "id": t.id,
                "ticket_number": t.ticket_number,
                "subject": t.subject,
                "category": t.category,
                "status": t.status,
                "priority": t.priority,
                "customer_email": t.customer.email if t.customer else None,
                "customer_name": (
                    t.customer.display_name or t.customer.first_name or t.customer.email
                    if t.customer else None
                ),
                "message_count": len(t.messages),
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "updated_at": t.updated_at.isoformat() if t.updated_at else None,
            }
            for t in tickets
        ]
    })


@router.get("/api/tickets/{ticket_id}")
async def api_get_ticket(
    request: Request,
    ticket_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.models.support_ticket import SupportTicket

    t = db.get(SupportTicket, ticket_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return JSONResponse({
        "id": t.id,
        "ticket_number": t.ticket_number,
        "subject": t.subject,
        "category": t.category,
        "status": t.status,
        "priority": t.priority,
        "customer_id": t.customer_id,
        "customer_email": t.customer.email if t.customer else None,
        "customer_name": (
            t.customer.display_name or t.customer.first_name or t.customer.email
            if t.customer else None
        ),
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        "messages": [
            {
                "id": m.id,
                "sender_type": m.sender_type,
                "sender_name": m.sender_name,
                "body": m.body,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in t.messages
        ],
    })


@router.post("/api/tickets/{ticket_id}/reply")
async def api_reply_ticket(
    request: Request,
    ticket_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.models.support_ticket import SupportTicket, TicketMessage, TicketStatus

    form = await request.form()
    body = (form.get("message") or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="Reply message is required.")

    t = db.get(SupportTicket, ticket_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Ticket not found")

    sender = request.session.get("admin_username", "support")
    db.add(TicketMessage(
        ticket_id=t.id,
        sender_type="admin",
        sender_name=sender,
        body=body,
    ))
    if t.status == TicketStatus.OPEN.value:
        t.status = TicketStatus.IN_PROGRESS.value
    db.commit()

    # Notify the customer of the reply
    if t.customer is not None:
        from app.customer.email_service import send_ticket_reply
        send_ticket_reply(
            t.customer.email,
            t.customer.first_name or "there",
            t.ticket_number,
            t.subject,
            body,
        )
    return JSONResponse({"success": True, "status": t.status})


@router.put("/api/tickets/{ticket_id}/status")
async def api_update_ticket_status(
    request: Request,
    ticket_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.models.support_ticket import SupportTicket, TicketStatus

    form = await request.form()
    new_status = (form.get("status") or "").strip().upper()
    if new_status not in {s.value for s in TicketStatus}:
        raise HTTPException(status_code=400, detail="Invalid status.")

    t = db.get(SupportTicket, ticket_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    t.status = new_status
    db.commit()
    return JSONResponse({"success": True, "status": new_status})


# ── API: Admin Users & Password ─────────────────────────────


@router.get("/api/users")
async def api_list_admin_users(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    require_role(request, "admin")
    from app.models.admin_user import AdminUser
    from sqlalchemy import select
    users = db.execute(
        select(AdminUser).order_by(AdminUser.created_at.asc())
    ).scalars().all()
    return JSONResponse({
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "display_name": u.display_name,
                "role": u.role,
                "is_active": u.is_active,
                "last_login": u.last_login.isoformat() if u.last_login else None,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in users
        ]
    })


@router.post("/api/users")
async def api_create_admin_user(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    require_role(request, "admin")
    from app.customer.security import hash_password
    from app.models.admin_user import AdminRole, AdminUser
    from sqlalchemy import select

    form = await request.form()
    username = (form.get("username") or "").strip()
    password = form.get("password") or ""
    role = (form.get("role") or "viewer").strip()
    email = (form.get("email") or "").strip() or None
    display_name = (form.get("display_name") or "").strip() or None

    if not username or len(username) < 3:
        raise HTTPException(status_code=400, detail="Username must be at least 3 characters.")
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    if role not in {r.value for r in AdminRole}:
        raise HTTPException(status_code=400, detail="Invalid role.")

    existing = db.execute(
        select(AdminUser).where(AdminUser.username == username)
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="Username already exists.")

    user = AdminUser(
        username=username,
        email=email,
        display_name=display_name,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    return JSONResponse({"success": True, "id": user.id}, status_code=201)


@router.put("/api/users/{user_id}/role")
async def api_update_admin_role(
    request: Request,
    user_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    require_role(request, "admin")
    from app.models.admin_user import AdminRole, AdminUser

    form = await request.form()
    role = (form.get("role") or "").strip()
    if role not in {r.value for r in AdminRole}:
        raise HTTPException(status_code=400, detail="Invalid role.")
    if user_id == request.session.get("admin_user_id"):
        raise HTTPException(status_code=400, detail="You cannot change your own role.")

    user = db.get(AdminUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    user.role = role
    db.commit()
    return JSONResponse({"success": True, "role": role})


@router.post("/api/users/{user_id}/reset-password")
async def api_admin_reset_password(
    request: Request,
    user_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    require_role(request, "admin")
    from app.customer.security import hash_password
    from app.models.admin_user import AdminUser

    form = await request.form()
    new_password = form.get("new_password") or ""
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")

    user = db.get(AdminUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    user.password_hash = hash_password(new_password)
    db.commit()
    return JSONResponse({"success": True})


@router.post("/api/users/{user_id}/toggle-active")
async def api_toggle_admin_user(
    request: Request,
    user_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    require_role(request, "admin")
    from app.models.admin_user import AdminUser

    if user_id == request.session.get("admin_user_id"):
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account.")
    user = db.get(AdminUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    user.is_active = not user.is_active
    db.commit()
    return JSONResponse({"success": True, "is_active": user.is_active})


@router.post("/api/change-password")
async def api_admin_change_password(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.customer.security import hash_password, verify_password
    from app.models.admin_user import AdminUser
    from sqlalchemy import select

    form = await request.form()
    current = form.get("current_password") or ""
    new = form.get("new_password") or ""
    if len(new) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters.")

    user_id = request.session.get("admin_user_id")
    user = db.get(AdminUser, user_id) if user_id else None
    if user is None:
        # Legacy session without a user id — look up by username
        username = request.session.get("admin_username")
        user = db.execute(
            select(AdminUser).where(AdminUser.username == username)
        ).scalar_one_or_none() if username else None
    if user is None:
        raise HTTPException(status_code=404, detail="Admin user not found.")
    if not verify_password(current, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    user.password_hash = hash_password(new)
    db.commit()
    return JSONResponse({"success": True})


# ── API: Dashboard ──────────────────────────────────────────


@router.get("/api/dashboard")
async def api_dashboard(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    stats = admin_service.get_dashboard_stats(db)
    return JSONResponse(stats)


# ── API: Executive Dashboard ────────────────────────────────


@router.get("/api/dashboard/summary")
async def api_dashboard_summary(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_executive_summary(db))


@router.get("/api/dashboard/activity")
async def api_dashboard_activity(
    request: Request,
    date_from: str | None = None,
    date_to: str | None = None,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    dt_from, dt_to = admin_service._parse_date_range(date_from, date_to)
    return JSONResponse(admin_service.get_activity_feed(db, dt_from, dt_to))


@router.get("/api/dashboard/charts")
async def api_dashboard_charts(
    request: Request,
    period: str = "30d",
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_chart_data(db, period))


@router.get("/api/dashboard/expiring")
async def api_dashboard_expiring(
    request: Request,
    days: int = 30,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_expiring_licenses(db, days))


@router.get("/api/dashboard/device-health")
async def api_dashboard_device_health(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_device_health(db))


@router.get("/api/dashboard/system-health")
async def api_dashboard_system_health(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_system_health(db))


@router.get("/api/dashboard/recent-activity")
async def api_dashboard_recent_activity(
    request: Request,
    limit: int = 25,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_recent_activity(db, limit))


@router.get("/api/dashboard/recent-customers")
async def api_dashboard_recent_customers(
    request: Request,
    limit: int = 10,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_recent_customers(db, limit))


@router.get("/api/dashboard/export")
async def api_dashboard_export(
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    csv_data = admin_service.export_dashboard_csv(db)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=dashboard.csv"},
    )


# ── API: Customer Search ────────────────────────────────────


@router.get("/api/search")
async def api_search(
    request: Request,
    q: str = "",
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    if not q.strip():
        return JSONResponse([])
    results = admin_service.search_customers(db, q.strip())
    return JSONResponse(results)


# ── API: License Management (EntitlementLicense) ────────────


@router.get("/api/licenses/{license_id}")
async def api_get_license(
    request: Request,
    license_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    detail = admin_service.get_license_detail(db, license_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="License not found")
    return JSONResponse(detail)


@router.put("/api/licenses/{license_id}/status")
async def api_update_status(
    request: Request,
    license_id: str,
    status: str = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.update_license_status(db, license_id, status)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse(result)


@router.put("/api/licenses/{license_id}/expiry")
async def api_extend_expiry(
    request: Request,
    license_id: str,
    expiry_date: str = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    dt = datetime.fromisoformat(expiry_date)
    try:
        result = admin_service.extend_license_expiry(db, license_id, dt)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/licenses/{license_id}/reset-devices")
async def api_reset_devices(
    request: Request,
    license_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.reset_device_count(db, license_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse(result)


# ── API: Device Management ──────────────────────────────────


@router.delete("/api/devices/{device_id}")
async def api_deactivate_device(
    request: Request,
    device_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.deactivate_device(db, device_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse(result)


# ── API: Audit Viewer ───────────────────────────────────────


@router.get("/api/audit")
async def api_audit_search(
    request: Request,
    date_from: str | None = None,
    date_to: str | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    customer: str | None = None,
    license_key: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    df = datetime.fromisoformat(date_from) if date_from else None
    dt = datetime.fromisoformat(date_to) if date_to else None
    result = admin_service.search_audit_logs(
        db,
        date_from=df,
        date_to=dt,
        action=action,
        entity_type=entity_type,
        customer_email=customer,
        license_key=license_key,
        limit=limit,
        offset=offset,
    )
    return JSONResponse(result)


@router.get("/api/audit/export")
async def api_audit_export(
    request: Request,
    date_from: str | None = None,
    date_to: str | None = None,
    action: str | None = None,
    db: Session = Depends(get_db),
) -> Response:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    df = datetime.fromisoformat(date_from) if date_from else None
    dt = datetime.fromisoformat(date_to) if date_to else None
    csv_data = admin_service.export_audit_csv(
        db,
        date_from=df,
        date_to=dt,
        action=action,
    )
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit_logs.csv"},
    )


# ── API: List All Licenses ─────────────────────────────────


@router.get("/api/licenses")
async def api_list_licenses(
    request: Request,
    search: str | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.list_all_licenses(
        db, search=search, status=status, limit=limit, offset=offset
    )
    return JSONResponse(result)


# ── API: List All Devices ──────────────────────────────────


@router.get("/api/devices")
async def api_list_devices(
    request: Request,
    search: str | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.list_all_devices(
        db, search=search, status=status, limit=limit, offset=offset
    )
    return JSONResponse(result)


# ── HTML: Licenses / Devices pages ─────────────────────────


@router.get("/licenses", response_class=HTMLResponse)
async def admin_licenses_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="licenses.html")


@router.get("/devices", response_class=HTMLResponse)
async def admin_devices_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="devices.html")


@router.get("/customers", response_class=HTMLResponse)
async def admin_customers_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="customers.html")


@router.get("/customers/{customer_id}", response_class=HTMLResponse)
async def admin_customer_profile_page(request: Request, customer_id: str):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(
        request=request, name="customer_profile.html", context={"customer_id": customer_id}
    )


# ── API: Customer Management ────────────────────────────────


@router.get("/api/customers/dashboard")
async def api_customer_dashboard(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_customer_dashboard_stats(db))


@router.get("/api/customers")
async def api_list_customers(
    request: Request,
    search: str | None = None,
    status: str | None = None,
    country: str | None = None,
    plan: str | None = None,
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    limit: int = 25,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.list_customers(
        db,
        search=search,
        status_filter=status if status else None,
        country=country if country else None,
        plan_filter=plan if plan else None,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    return JSONResponse(result)


@router.get("/api/customers/export")
async def api_export_customers(
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    csv_data = admin_service.export_customers_csv(db)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=customers.csv"},
    )


@router.get("/api/customers/{customer_id}")
async def api_get_customer_profile(
    request: Request,
    customer_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    profile = admin_service.get_customer_profile(db, customer_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(profile)


@router.get("/api/customers/{customer_id}/licenses")
async def api_get_customer_licenses(
    request: Request,
    customer_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    licenses = admin_service.get_customer_licenses(db, customer_id)
    if licenses is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(licenses)


@router.get("/api/customers/{customer_id}/devices")
async def api_get_customer_devices(
    request: Request,
    customer_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    devices = admin_service.get_customer_devices(db, customer_id)
    if devices is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(devices)


# ── API: Customer Upgrade ───────────────────────────────────


@router.post("/api/customers/{customer_id}/upgrade")
async def api_upgrade_customer(
    request: Request,
    customer_id: str,
    reason: str = Form("admin_upgrade"),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.upgrade_customer_to_professional(
            db, customer_id, reason=reason,
        )
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result, status_code=200)


# ── API: Customer Notes ─────────────────────────────────────


@router.post("/api/customers/{customer_id}/reset-password")
async def api_reset_customer_password(
    request: Request,
    customer_id: str,
    new_password: str = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    result = admin_service.reset_customer_password(db, customer_id, new_password)
    if result is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(result)


@router.post("/api/customers/{customer_id}/notes")
async def api_add_customer_note(
    request: Request,
    customer_id: str,
    content: str = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    note = admin_service.add_customer_note(db, customer_id, content)
    if note is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(note, status_code=201)


@router.put("/api/customers/notes/{note_id}")
async def api_update_customer_note(
    request: Request,
    note_id: int,
    content: str = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    note = admin_service.update_customer_note(db, note_id, content)
    if note is None:
        raise HTTPException(status_code=404, detail="Note not found")
    return JSONResponse(note)


@router.delete("/api/customers/notes/{note_id}")
async def api_delete_customer_note(
    request: Request,
    note_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    success = admin_service.delete_customer_note(db, note_id)
    if not success:
        raise HTTPException(status_code=404, detail="Note not found")
    return JSONResponse({"success": True, "message": "Note deleted"})


# ── HTML: Products page ─────────────────────────────────────


@router.get("/products", response_class=HTMLResponse)
async def admin_products_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="products.html")


@router.get("/products/{product_id}", response_class=HTMLResponse)
async def admin_product_detail_page(request: Request, product_id: int):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(
        request=request, name="product_detail.html", context={"product_id": product_id}
    )


# ── API: Products ───────────────────────────────────────────


@router.get("/api/products")
async def api_list_products(
    request: Request,
    search: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.list_products(db, search=search, status=status, limit=limit, offset=offset)
    return JSONResponse(result)


@router.get("/api/products/dashboard")
async def api_product_dashboard(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_product_dashboard_stats(db))


@router.get("/api/products/analytics")
async def api_product_analytics(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_product_analytics(db))


@router.get("/api/products/{product_id}")
async def api_get_product(
    request: Request,
    product_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.get_product(db, product_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return JSONResponse(result)


@router.post("/api/products")
async def api_create_product(
    request: Request,
    name: str = Form(...),
    internal_code: str = Form(...),
    display_name: str = Form(None),
    description: str = Form(None),
    current_version: str = Form(None),
    minimum_version: str = Form(None),
    latest_version: str = Form(None),
    force_upgrade_version: str = Form(None),
    website: str = Form(None),
    support_email: str = Form(None),
    icon: str = Form(None),
    status: str = Form("active"),
    short_name: str = Form(None),
    category: str = Form(None),
    product_type: str = Form(None),
    edition: str = Form(None),
    platform: str = Form(None),
    download_url: str = Form(None),
    sort_order: int = Form(0),
    is_free: bool = Form(False),
    supports_trial: bool = Form(False),
    supports_subscription: bool = Form(False),
    max_devices: int = Form(1),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.create_product(
            db,
            name=name,
            internal_code=internal_code,
            display_name=display_name if display_name else None,
            description=description if description else None,
            current_version=current_version if current_version else None,
            minimum_version=minimum_version if minimum_version else None,
            latest_version=latest_version if latest_version else None,
            force_upgrade_version=force_upgrade_version if force_upgrade_version else None,
            website=website if website else None,
            support_email=support_email if support_email else None,
            icon=icon if icon else None,
            status=status,
            short_name=short_name if short_name else None,
            category=category if category else None,
            product_type=product_type if product_type else None,
            edition=edition if edition else None,
            platform=platform if platform else None,
            download_url=download_url if download_url else None,
            sort_order=sort_order,
            is_free=is_free,
            supports_trial=supports_trial,
            supports_subscription=supports_subscription,
            max_devices=max_devices,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result, status_code=201)


@router.put("/api/products/{product_id}")
async def api_update_product(
    request: Request,
    product_id: int,
    name: str = Form(None),
    internal_code: str = Form(None),
    display_name: str = Form(None),
    description: str = Form(None),
    current_version: str = Form(None),
    minimum_version: str = Form(None),
    latest_version: str = Form(None),
    force_upgrade_version: str = Form(None),
    website: str = Form(None),
    support_email: str = Form(None),
    icon: str = Form(None),
    status: str = Form(None),
    short_name: str = Form(None),
    category: str = Form(None),
    product_type: str = Form(None),
    edition: str = Form(None),
    platform: str = Form(None),
    download_url: str = Form(None),
    sort_order: int = Form(None),
    is_free: bool = Form(None),
    supports_trial: bool = Form(None),
    supports_subscription: bool = Form(None),
    max_devices: int = Form(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.update_product(
            db,
            product_id,
            name=name if name else None,
            internal_code=internal_code if internal_code else None,
            display_name=display_name if display_name else None,
            description=description if description else None,
            current_version=current_version if current_version else None,
            minimum_version=minimum_version if minimum_version else None,
            latest_version=latest_version if latest_version else None,
            force_upgrade_version=force_upgrade_version if force_upgrade_version else None,
            website=website if website else None,
            support_email=support_email if support_email else None,
            icon=icon if icon else None,
            status=status if status else None,
            short_name=short_name if short_name else None,
            category=category if category else None,
            product_type=product_type if product_type else None,
            edition=edition if edition else None,
            platform=platform if platform else None,
            download_url=download_url if download_url else None,
            sort_order=sort_order,
            is_free=is_free,
            supports_trial=supports_trial,
            supports_subscription=supports_subscription,
            max_devices=max_devices,
        )
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.delete("/api/products/{product_id}")
async def api_delete_product(
    request: Request,
    product_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.delete_product(db, product_id)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=409, detail=msg)
    return JSONResponse(result)


@router.get("/api/products/{product_id}/stats")
async def api_product_stats(
    request: Request,
    product_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.get_product_stats(db, product_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return JSONResponse(result)


@router.get("/api/products/{product_id}/licenses")
async def api_product_licenses(
    request: Request,
    product_id: int,
    limit: int = 20,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.get_product_licenses(db, product_id, limit=limit, offset=offset)
    if result is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return JSONResponse(result)


@router.get("/api/products/{product_id}/devices")
async def api_product_devices(
    request: Request,
    product_id: int,
    limit: int = 20,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.get_product_devices(db, product_id, limit=limit, offset=offset)
    if result is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return JSONResponse(result)


# ── API: Product Downloads ──────────────────────────────────


@router.get("/api/products/{product_id}/downloads")
async def api_list_product_downloads(
    request: Request,
    product_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.list_product_downloads(db, product_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return JSONResponse(result)


@router.post("/api/products/{product_id}/downloads")
async def api_create_product_download(
    request: Request,
    product_id: int,
    platform: str = Form(...),
    download_url: str = Form(...),
    version: str = Form(None),
    file_size: str = Form(None),
    checksum: str = Form(None),
    is_active: bool = Form(True),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.create_product_download(
            db, product_id,
            platform=platform,
            download_url=download_url,
            version=version,
            file_size=file_size,
            checksum=checksum,
            is_active=is_active,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result, status_code=201)


# ── Release HTML Pages ──────────────────────────────────────


@router.get("/releases", response_class=HTMLResponse)
async def releases_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="releases.html")


@router.get("/releases/{release_id}", response_class=HTMLResponse)
async def release_detail_page(request: Request, release_id: int):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(
        request=request, name="release_detail.html", context={"release_id": release_id}
    )


# ── Settings HTML Page & API ────────────────────────────────


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="settings.html")


@router.get("/api/settings")
async def api_get_settings(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_all_settings(db))


@router.get("/api/settings/{category}")
async def api_get_settings_category(
    request: Request,
    category: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        return JSONResponse(admin_service.get_settings_by_category(db, category))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.put("/api/settings/{category}")
async def api_update_settings_category(
    request: Request,
    category: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        form = await request.form()
        updates = {k: v for k, v in form.items()}
        return JSONResponse(admin_service.update_settings_by_category(db, category, updates))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/settings/storage/test")
async def api_test_storage(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.test_storage_connection_db(db))


@router.post("/api/settings/email/test")
async def api_test_email(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.test_email_config(db))


# ── Customer Entitlement Management ───────────────────────────


@router.get("/api/entitlements")
async def api_list_entitlements(
    request: Request,
    customer_id: str | None = None,
    product_id: int | None = None,
    status: str | None = None,
    edition: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.customer.entitlement_service import list_entitlements

    return JSONResponse(list_entitlements(
        db,
        customer_id=customer_id,
        product_id=product_id,
        status=status,
        edition=edition,
        limit=limit,
        offset=offset,
    ))


@router.get("/api/entitlements/{entitlement_id}")
async def api_get_entitlement(
    request: Request,
    entitlement_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.customer.entitlement_service import get_entitlement

    result = get_entitlement(db, entitlement_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Entitlement not found")
    return JSONResponse(result)


@router.post("/api/entitlements")
async def api_create_entitlement(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.customer.entitlement_service import create_entitlement

    form = await request.form()
    try:
        result = create_entitlement(
            db,
            customer_id=form.get("customer_id", ""),
            product_id=int(form.get("product_id", 0)),
            edition=form.get("edition", ""),
            status=form.get("status", "ACTIVE"),
            source=form.get("source", "ADMIN"),
            activation_type=form.get("activation_type", "LIFETIME"),
            auto_renew=form.get("auto_renew", "false").lower() in ("true", "1", "yes"),
            subscription_id=form.get("subscription_id") or None,
            order_id=form.get("order_id") or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result, status_code=201)


@router.put("/api/entitlements/{entitlement_id}")
async def api_update_entitlement(
    request: Request,
    entitlement_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.customer.entitlement_service import update_entitlement

    form = await request.form()
    kwargs: dict = {}
    for field in ("edition", "status", "source", "activation_type", "subscription_id", "order_id"):
        val = form.get(field)
        if val:
            kwargs[field] = val
    if "auto_renew" in form:
        kwargs["auto_renew"] = form["auto_renew"].lower() in ("true", "1", "yes")

    try:
        result = update_entitlement(db, entitlement_id, **kwargs)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.delete("/api/entitlements/{entitlement_id}")
async def api_delete_entitlement(
    request: Request,
    entitlement_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.customer.entitlement_service import delete_entitlement

    try:
        result = delete_entitlement(db, entitlement_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse(result)


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 1: Customer Management — Extended APIs
# ══════════════════════════════════════════════════════════════════════════════


@router.put("/api/customers/{customer_id}")
async def api_update_customer(
    request: Request,
    customer_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    kwargs: dict = {}
    for field in ("first_name", "last_name", "email", "phone_number", "country", "account_status"):
        val = form.get(field)
        if val:
            kwargs[field] = val
    for bool_field in ("marketing_email_consent", "marketing_sms_consent"):
        if bool_field in form:
            kwargs[bool_field] = form[bool_field].lower() in ("true", "1", "yes")
    try:
        result = admin_service.update_customer(db, customer_id, **kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(result)


@router.post("/api/customers/{customer_id}/suspend")
async def api_suspend_customer(
    request: Request,
    customer_id: str,
    reason: str = Form(""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.suspend_customer(db, customer_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(result)


@router.post("/api/customers/{customer_id}/activate")
async def api_activate_customer(
    request: Request,
    customer_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.activate_customer(db, customer_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(result)


@router.delete("/api/customers/{customer_id}")
async def api_delete_customer(
    request: Request,
    customer_id: str,
    reason: str = Form(""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.delete_customer(db, customer_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(result)


@router.post("/api/customers/{customer_id}/hard-delete")
async def api_hard_delete_customer(
    request: Request,
    customer_id: str,
    reason: str = Form(""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.hard_delete_customer(db, customer_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(result)


@router.post("/api/customers/{customer_id}/restore")
async def api_restore_customer(
    request: Request,
    customer_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.restore_customer(db, customer_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(result)


@router.get("/api/customers/{customer_id}/audit-history")
async def api_customer_audit_history(
    request: Request,
    customer_id: str,
    limit: int = 50,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_customer_audit_history(db, customer_id, limit))


@router.get("/api/customers/{customer_id}/subscriptions")
async def api_customer_subscriptions(
    request: Request,
    customer_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.get_customer_subscriptions(db, customer_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(result)


@router.get("/api/customers/{customer_id}/orders")
async def api_customer_orders(
    request: Request,
    customer_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.get_customer_orders(db, customer_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(result)


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 2: License Management — Extended APIs
# ══════════════════════════════════════════════════════════════════════════════


@router.post("/api/licenses/generate")
async def api_generate_license(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    customer_id = form.get("customer_id", "")
    product_id = int(form.get("product_id", 0))
    edition = form.get("edition", "PROFESSIONAL")
    activation_type = form.get("activation_type", "LIFETIME")
    issuance_type = form.get("issuance_type", "MANUAL_ADMIN")
    duration_days_str = form.get("duration_days")
    duration_days = int(duration_days_str) if duration_days_str else None
    notes = form.get("notes", "")
    try:
        result = admin_service.generate_license(
            db, customer_id, product_id,
            edition=edition, activation_type=activation_type,
            issuance_type=issuance_type,
            duration_days=duration_days, notes=notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result, status_code=201)


@router.post("/api/licenses/{license_id}/suspend")
async def api_suspend_license(
    request: Request,
    license_id: int,
    reason: str = Form(""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.suspend_license(db, license_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/licenses/{license_id}/resume")
async def api_resume_license(
    request: Request,
    license_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.resume_license(db, license_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/licenses/{license_id}/revoke")
async def api_revoke_license(
    request: Request,
    license_id: int,
    reason: str = Form(""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.revoke_license(db, license_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.delete("/api/licenses/{license_id}")
async def api_delete_license(
    request: Request,
    license_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.delete_license(db, license_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/licenses/{license_id}/refresh")
async def api_refresh_license(
    request: Request,
    license_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.refresh_license(db, license_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/licenses/{license_id}/regenerate")
async def api_regenerate_license(
    request: Request,
    license_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.regenerate_license(db, license_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.put("/api/licenses/{license_id}/change-expiry")
async def api_change_license_expiry(
    request: Request,
    license_id: int,
    expires_at: str = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        dt = datetime.fromisoformat(expires_at) if expires_at.lower() != "none" else None
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid datetime format")
    try:
        result = admin_service.change_license_expiry(db, license_id, dt)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/licenses/{license_id}/extend")
async def api_extend_license(
    request: Request,
    license_id: int,
    days: int = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.extend_license(db, license_id, days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/licenses/{license_id}/shorten")
async def api_shorten_license(
    request: Request,
    license_id: int,
    days: int = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.shorten_license(db, license_id, days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 3: Subscription Management — Extended APIs
# ══════════════════════════════════════════════════════════════════════════════


@router.post("/api/subscriptions/{customer_id}/downgrade")
async def api_downgrade_subscription(
    request: Request,
    customer_id: str,
    reason: str = Form("admin_downgrade"),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.downgrade_to_free(db, customer_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/subscriptions/{customer_id}/renew")
async def api_renew_subscription(
    request: Request,
    customer_id: str,
    duration_days: int = Form(365),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.renew_subscription(db, customer_id, duration_days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/subscriptions/{customer_id}/extend")
async def api_extend_subscription(
    request: Request,
    customer_id: str,
    days: int = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.extend_subscription(db, customer_id, days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/subscriptions/{customer_id}/expire")
async def api_expire_subscription(
    request: Request,
    customer_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.expire_subscription(db, customer_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/subscriptions/{customer_id}/cancel")
async def api_cancel_subscription(
    request: Request,
    customer_id: str,
    reason: str = Form(""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.cancel_subscription(db, customer_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 4: Orders — APIs
# ══════════════════════════════════════════════════════════════════════════════


@router.get("/api/orders")
async def api_list_orders(
    request: Request,
    search: str | None = None,
    status: str | None = None,
    customer_id: str | None = None,
    product_id: int | None = None,
    limit: int = 25,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.list_orders(
        db, search=search, status=status,
        customer_id=customer_id, product_id=product_id,
        limit=limit, offset=offset,
    ))


@router.get("/api/orders/export")
async def api_export_orders(
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    csv_data = admin_service.export_orders_csv(db)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=orders.csv"},
    )


@router.get("/api/orders/{order_id}")
async def api_get_order(
    request: Request,
    order_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.get_order(db, order_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return JSONResponse(result)


@router.post("/api/orders/manual")
async def api_create_manual_order(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    customer_id = form.get("customer_id", "")
    product_id = int(form.get("product_id", 0))
    amount = float(form.get("amount", 0))
    currency = form.get("currency", "USD")
    notes = form.get("notes", "")
    gen_license = form.get("generate_license", "true").lower() in ("true", "1", "yes")
    duration_days_str = form.get("duration_days")
    duration_days = int(duration_days_str) if duration_days_str else None
    try:
        result = admin_service.create_manual_order(
            db, customer_id, product_id,
            amount=amount, currency=currency, notes=notes,
            generate_license=gen_license, duration_days=duration_days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result, status_code=201)


@router.post("/api/orders/{order_id}/refund")
async def api_refund_order(
    request: Request,
    order_id: int,
    reason: str = Form(""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.refund_order(db, order_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/orders/{order_id}/cancel")
async def api_cancel_order(
    request: Request,
    order_id: int,
    reason: str = Form(""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.cancel_order(db, order_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.get("/orders", response_class=HTMLResponse)
async def admin_orders_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="orders.html")


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 5: Device Management — Extended APIs
# ══════════════════════════════════════════════════════════════════════════════


@router.put("/api/devices/{device_id}/rename")
async def api_rename_device(
    request: Request,
    device_id: str,
    new_name: str = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.rename_device(db, device_id, new_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/devices/{device_id}/disable")
async def api_disable_device(
    request: Request,
    device_id: str,
    reason: str = Form(""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.disable_device(db, device_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/devices/{device_id}/enable")
async def api_enable_device(
    request: Request,
    device_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.enable_device(db, device_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/devices/{device_id}/force-logout")
async def api_force_logout_device(
    request: Request,
    device_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.force_logout_device(db, device_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/devices/{device_id}/remove")
async def api_remove_device(
    request: Request,
    device_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Permanently remove a device and tombstone its fingerprint.

    Unlike DELETE /api/devices/{id} (soft deactivate), this hard-deletes
    the row and blocks the fingerprint from re-registering.
    """
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.remove_device(db, device_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse(result)


@router.get("/api/devices/tombstones")
async def api_list_device_tombstones(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse({"items": admin_service.list_device_tombstones(db)})


@router.delete("/api/devices/tombstones/{fingerprint}")
async def api_unblock_device_fingerprint(
    request: Request,
    fingerprint: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.unblock_device_fingerprint(db, fingerprint)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.post("/api/devices/{device_id}/refresh-sync")
async def api_refresh_device_sync(
    request: Request,
    device_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.refresh_device_sync(db, device_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result)


@router.get("/api/devices/{device_id}/activity")
async def api_device_activity(
    request: Request,
    device_id: str,
    limit: int = 50,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_device_activity(db, device_id, limit))


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 7: Dashboard Analytics — Enhanced API
# ══════════════════════════════════════════════════════════════════════════════


@router.get("/api/dashboard/enhanced")
async def api_enhanced_dashboard(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_enhanced_dashboard_stats(db))


# ══════════════════════════════════════════════════════════════════════════════
# MODULE 9: Bulk Operations APIs
# ══════════════════════════════════════════════════════════════════════════════


@router.post("/api/bulk/customers/suspend")
async def api_bulk_suspend_customers(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    ids = form.getlist("customer_ids")
    return JSONResponse(admin_service.bulk_suspend_customers(db, ids))


@router.post("/api/bulk/customers/activate")
async def api_bulk_activate_customers(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    ids = form.getlist("customer_ids")
    return JSONResponse(admin_service.bulk_activate_customers(db, ids))


@router.post("/api/bulk/customers/delete")
async def api_bulk_delete_customers(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    ids = form.getlist("customer_ids")
    reason = form.get("reason", "bulk_delete")
    return JSONResponse(admin_service.bulk_delete_customers(db, ids, reason=reason))


@router.post("/api/bulk/customers/hard-delete")
async def api_bulk_hard_delete_customers(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    ids = form.getlist("customer_ids")
    reason = form.get("reason", "bulk_hard_delete")
    return JSONResponse(admin_service.bulk_hard_delete_customers(db, ids, reason=reason))


@router.post("/api/bulk/licenses/extend")
async def api_bulk_extend_licenses(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    ids = [int(x) for x in form.getlist("license_ids")]
    days = int(form.get("days", 30))
    return JSONResponse(admin_service.bulk_extend_licenses(db, ids, days))


@router.post("/api/bulk/licenses/revoke")
async def api_bulk_revoke_licenses(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    ids = [int(x) for x in form.getlist("license_ids")]
    reason = form.get("reason", "bulk_revoke")
    return JSONResponse(admin_service.bulk_revoke_licenses(db, ids, reason=reason))


@router.post("/api/bulk/devices/remove")
async def api_bulk_remove_devices(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    form = await request.form()
    ids = form.getlist("device_ids")
    return JSONResponse(admin_service.bulk_remove_devices(db, ids))


# ── Device Notifications (centralized push) ─────────────────


@router.get("/notifications", response_class=HTMLResponse)
async def admin_notifications_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="notifications.html")


@router.get("/api/notifications")
async def api_list_notifications(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """List all notification campaigns with delivery stats."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from sqlalchemy import func, select

    from app.models.notification import DeviceNotificationDelivery, Notification

    notifs = db.execute(
        select(Notification).order_by(Notification.created_at.desc())
    ).scalars().all()

    # Delivery counts per notification in one query
    counts = dict(
        db.execute(
            select(
                DeviceNotificationDelivery.notification_id,
                func.count(),
            ).group_by(DeviceNotificationDelivery.notification_id)
        ).all()
    )
    acked = dict(
        db.execute(
            select(
                DeviceNotificationDelivery.notification_id,
                func.count(),
            )
            .where(DeviceNotificationDelivery.acked_at.is_not(None))
            .group_by(DeviceNotificationDelivery.notification_id)
        ).all()
    )

    return JSONResponse({
        "notifications": [
            {
                "id": n.id,
                "title": n.title,
                "body": n.body,
                "kind": n.kind,
                "target_plan": n.target_plan,
                "recurrence_days": n.recurrence_days,
                "action_url": n.action_url,
                "active": n.active,
                "expires_at": n.expires_at.isoformat() if n.expires_at else None,
                "created_by": n.created_by,
                "created_at": n.created_at.isoformat() if n.created_at else None,
                "delivered": counts.get(n.id, 0),
                "acked": acked.get(n.id, 0),
            }
            for n in notifs
        ]
    })


@router.get("/api/notifications/audience")
async def api_notification_audience(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Active device counts per segment — shown next to the target picker."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from sqlalchemy import func, select

    from app.models.customer_subscription import (
        CustomerSubscription,
        SubscriptionStatus,
    )
    from app.models.device import Device

    # Active devices joined to their customer's active subscription plan
    rows = db.execute(
        select(
            CustomerSubscription.plan,
            func.count(func.distinct(Device.id)),
        )
        .join(
            CustomerSubscription,
            CustomerSubscription.customer_id == Device.customer_id,
        )
        .where(
            Device.status == "active",
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
        .group_by(CustomerSubscription.plan)
    ).all()

    by_plan = {plan: count for plan, count in rows}
    free = by_plan.get("FREE", 0)
    pro = by_plan.get("PROFESSIONAL", 0)
    return JSONResponse({"FREE": free, "PROFESSIONAL": pro, "ALL": free + pro})


@router.post("/api/notifications")
async def api_create_notification(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Create a notification campaign — devices pick it up on next sync."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.models.notification import Notification

    form = await request.form()
    title = (form.get("title") or "").strip()
    body = (form.get("body") or "").strip()
    target_plan = (form.get("target_plan") or "ALL").upper()
    kind = (form.get("kind") or "broadcast").strip() or "broadcast"
    action_url = (form.get("action_url") or "").strip() or None
    recurrence_raw = (form.get("recurrence_days") or "").strip()

    if not title or not body:
        raise HTTPException(status_code=400, detail="Title and body are required")
    if target_plan not in ("FREE", "PROFESSIONAL", "ALL"):
        raise HTTPException(status_code=400, detail="Invalid target_plan")

    recurrence_days: int | None = None
    if recurrence_raw:
        try:
            recurrence_days = int(recurrence_raw)
            if recurrence_days < 1:
                raise ValueError
        except ValueError:
            raise HTTPException(status_code=400, detail="recurrence_days must be a positive integer")

    n = Notification(
        title=title,
        body=body,
        kind=kind,
        target_plan=target_plan,
        recurrence_days=recurrence_days,
        action_url=action_url,
        active=True,
        created_by=str(request.session.get("admin_user", "admin")),
    )
    db.add(n)
    db.commit()
    return JSONResponse({"id": n.id, "created": True})


@router.post("/api/notifications/{notification_id}/toggle")
async def api_toggle_notification(
    request: Request,
    notification_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.models.notification import Notification

    n = db.get(Notification, notification_id)
    if n is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    n.active = not n.active
    db.commit()
    return JSONResponse({"id": n.id, "active": n.active})


@router.delete("/api/notifications/{notification_id}")
async def api_delete_notification(
    request: Request,
    notification_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from app.models.notification import Notification

    n = db.get(Notification, notification_id)
    if n is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    db.delete(n)
    db.commit()
    return JSONResponse({"deleted": True})
