"""Admin Portal routes — API endpoints and HTML pages."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.admin import service as admin_service
from app.admin.auth import is_authenticated, verify_credentials
from app.database.dependencies import get_db

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

router = APIRouter(prefix="/admin", tags=["Admin Portal"])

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
    if verify_credentials(username, password):
        request.session["admin_authed"] = True
        return RedirectResponse(url="/admin/", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": "Invalid credentials"},
        status_code=401,
    )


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
        headers={"Content-Disposition": "attachment; filename=dashboard_report.csv"},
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


# ── API: License Management ─────────────────────────────────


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
    result = admin_service.update_license_status(db, license_id, status)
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
    result = admin_service.extend_license_expiry(db, license_id, dt)
    return JSONResponse(result)


@router.put("/api/licenses/{license_id}/plan")
async def api_change_plan(
    request: Request,
    license_id: str,
    plan_id: int = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.change_license_plan(db, license_id, plan_id)
    return JSONResponse(result)


@router.post("/api/licenses/{license_id}/reset-devices")
async def api_reset_devices(
    request: Request,
    license_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.reset_device_count(db, license_id)
    return JSONResponse(result)


@router.post("/api/licenses")
async def api_generate_license(
    request: Request,
    email: str = Form(...),
    first_name: str = Form(...),
    last_name: str = Form(...),
    plan_id: int = Form(...),
    product_id: int = Form(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.generate_license_for_product(
        db, email, first_name, last_name, plan_id, product_id=product_id
    )
    return JSONResponse(result, status_code=201)


# ── API: Device Management ──────────────────────────────────


@router.delete("/api/devices/{device_id}")
async def api_deactivate_device(
    request: Request,
    device_id: str,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.deactivate_device(db, device_id)
    return JSONResponse(result)


# ── API: Audit Viewer ───────────────────────────────────────


@router.get("/api/audit")
async def api_audit_search(
    request: Request,
    date_from: str | None = None,
    date_to: str | None = None,
    action: str | None = None,
    customer: str | None = None,
    license_key: str | None = None,
    limit: int = 100,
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
        customer=customer,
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
    customer: str | None = None,
    license_key: str | None = None,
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
        customer=customer,
        license_key=license_key,
    )
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit_logs.csv"},
    )


# ── API: Plans ──────────────────────────────────────────────


@router.get("/api/plans")
async def api_list_plans(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    plans = admin_service.list_plans(db)
    return JSONResponse(plans)


@router.post("/api/plans")
async def api_create_plan(
    request: Request,
    name: str = Form(...),
    edition: str = Form(None),
    duration_days: int = Form(0),
    max_devices: int = Form(1),
    is_active: bool = Form(True),
    description: str = Form(None),
    product_id: int = Form(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.create_plan(
            db,
            name=name,
            edition=edition if edition else None,
            duration_days=duration_days if duration_days else None,
            max_devices=max_devices,
            is_active=is_active,
            description=description if description else None,
            product_id=product_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result, status_code=201)


@router.put("/api/plans/{plan_id}")
async def api_update_plan(
    request: Request,
    plan_id: int,
    name: str = Form(None),
    edition: str = Form(None),
    duration_days: int = Form(None),
    max_devices: int = Form(None),
    is_active: bool = Form(None),
    description: str = Form(None),
    product_id: int = Form(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.update_plan(
            db,
            plan_id,
            name=name,
            edition=edition if edition else None,
            duration_days=duration_days,
            max_devices=max_devices,
            is_active=is_active,
            description=description if description else None,
            product_id=product_id,
        )
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.delete("/api/plans/{plan_id}")
async def api_delete_plan(
    request: Request,
    plan_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.delete_plan(db, plan_id)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=409, detail=msg)
    return JSONResponse(result)


# ── API: List All Licenses ─────────────────────────────────


@router.get("/api/licenses")
async def api_list_licenses(
    request: Request,
    search: str | None = None,
    status: str | None = None,
    plan_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.list_all_licenses(
        db, search=search, status=status, plan_id=plan_id, limit=limit, offset=offset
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


# ── HTML: Licenses / Plans / Devices pages ─────────────────


@router.get("/licenses", response_class=HTMLResponse)
async def admin_licenses_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="licenses.html")


@router.get("/plans", response_class=HTMLResponse)
async def admin_plans_page(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(request=request, name="plans.html")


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


@router.get("/customers/{user_id}", response_class=HTMLResponse)
async def admin_customer_profile_page(request: Request, user_id: int):
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return templates.TemplateResponse(
        request=request, name="customer_profile.html", context={"user_id": user_id}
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
    plan_id: int | None = None,
    has_active_license: str | None = None,
    has_expired_license: str | None = None,
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    limit: int = 25,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")

    def _str_to_bool(val: str | None) -> bool | None:
        if val is None:
            return None
        return val.lower() in ("true", "1", "yes")

    result = admin_service.list_customers(
        db,
        search=search,
        status_filter=status if status else None,
        country=country if country else None,
        plan_id=plan_id,
        has_active_license=_str_to_bool(has_active_license),
        has_expired_license=_str_to_bool(has_expired_license),
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    return JSONResponse(result)


@router.post("/api/customers")
async def api_create_customer(
    request: Request,
    email: str = Form(...),
    first_name: str = Form(...),
    last_name: str = Form(...),
    company: str = Form(None),
    phone: str = Form(None),
    country: str = Form(None),
    address: str = Form(None),
    city: str = Form(None),
    state: str = Form(None),
    postal_code: str = Form(None),
    notes: str = Form(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.create_customer(
            db,
            email=email,
            first_name=first_name,
            last_name=last_name,
            company=company if company else None,
            phone=phone if phone else None,
            country=country if country else None,
            address=address if address else None,
            city=city if city else None,
            state=state if state else None,
            postal_code=postal_code if postal_code else None,
            notes=notes if notes else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result, status_code=201)


@router.put("/api/customers/{user_id}")
async def api_update_customer(
    request: Request,
    user_id: int,
    email: str = Form(None),
    first_name: str = Form(None),
    last_name: str = Form(None),
    company: str = Form(None),
    phone: str = Form(None),
    country: str = Form(None),
    address: str = Form(None),
    city: str = Form(None),
    state: str = Form(None),
    postal_code: str = Form(None),
    notes: str = Form(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.update_customer(
            db,
            user_id=user_id,
            email=email if email else None,
            first_name=first_name if first_name else None,
            last_name=last_name if last_name else None,
            company=company if company else None,
            phone=phone if phone else None,
            country=country if country else None,
            address=address if address else None,
            city=city if city else None,
            state=state if state else None,
            postal_code=postal_code if postal_code else None,
            notes=notes if notes else None,
        )
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.put("/api/customers/{user_id}/status")
async def api_update_customer_status(
    request: Request,
    user_id: int,
    status: str = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.update_customer_status(db, user_id, status)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.delete("/api/customers/{user_id}")
async def api_delete_customer(
    request: Request,
    user_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.delete_customer(db, user_id)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=409, detail=msg)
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


@router.get("/api/customers/{user_id}")
async def api_get_customer_profile(
    request: Request,
    user_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    profile = admin_service.get_customer_profile(db, user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(profile)


@router.get("/api/customers/{user_id}/licenses")
async def api_get_customer_licenses(
    request: Request,
    user_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    licenses = admin_service.get_customer_licenses(db, user_id)
    if licenses is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(licenses)


@router.get("/api/customers/{user_id}/devices")
async def api_get_customer_devices(
    request: Request,
    user_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    devices = admin_service.get_customer_devices(db, user_id)
    if devices is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return JSONResponse(devices)


# ── API: Customer Notes ─────────────────────────────────────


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


@router.get("/api/products/{product_id}/plans")
async def api_product_plans(
    request: Request,
    product_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = admin_service.get_product_plans(db, product_id)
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


@router.post("/api/customers/{user_id}/notes")
async def api_add_customer_note(
    request: Request,
    user_id: int,
    content: str = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    note = admin_service.add_customer_note(db, user_id, content)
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


# ── Release Management API ──────────────────────────────────


@router.get("/api/releases")
async def api_list_releases(
    request: Request,
    product_id: int | None = None,
    channel: str | None = None,
    status_filter: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.list_releases(
        db,
        product_id=product_id,
        channel=channel,
        status=status_filter,
        search=search,
        page=page,
        page_size=page_size,
    ))


@router.get("/api/releases/stats/overview")
async def api_release_stats_overview(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_release_dashboard_stats(db))


@router.get("/api/releases/analytics")
async def api_release_analytics(
    request: Request,
    product_id: int | None = None,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse(admin_service.get_release_analytics(db, product_id=product_id))


@router.get("/api/releases/{release_id}")
async def api_get_release(
    request: Request,
    release_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        return JSONResponse(admin_service.get_release(db, release_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/api/releases")
async def api_create_release(
    request: Request,
    product_id: int = Form(...),
    version: str = Form(...),
    build_number: str = Form(None),
    channel: str = Form("stable"),
    release_date: str = Form(None),
    minimum_supported_version: str = Form(None),
    force_upgrade: bool = Form(False),
    critical_update: bool = Form(False),
    download_url: str = Form(None),
    sha256_checksum: str = Form(None),
    installer_size: int = Form(None),
    release_notes: str = Form(None),
    windows_version_support: str = Form(None),
    architecture: str = Form("x64"),
    status: str = Form("draft"),
    storage_backend: str = Form(None),
    storage_path: str = Form(None),
    signature_fingerprint: str = Form(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    parsed_date = None
    if release_date:
        try:
            parsed_date = datetime.fromisoformat(release_date)
        except ValueError:
            pass
    try:
        result = admin_service.create_release(
            db,
            product_id=product_id,
            version=version,
            build_number=build_number,
            channel=channel,
            release_date=parsed_date,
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
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result, status_code=201)


@router.put("/api/releases/{release_id}")
async def api_update_release(
    request: Request,
    release_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    from fastapi import Form as _Form
    form = await request.form()
    kwargs: dict = {}
    for key in [
        "version", "build_number", "channel", "minimum_supported_version",
        "download_url", "sha256_checksum", "installer_size", "release_notes",
        "windows_version_support", "architecture", "status",
        "storage_backend", "storage_path", "signature_fingerprint",
    ]:
        val = form.get(key)
        if val is not None and val != "":
            kwargs[key] = val
    for key in ["force_upgrade", "critical_update"]:
        val = form.get(key)
        if val is not None:
            kwargs[key] = val.lower() in ("true", "on", "1", "yes")
    release_date = form.get("release_date")
    if release_date:
        try:
            kwargs["release_date"] = datetime.fromisoformat(str(release_date))
        except ValueError:
            pass
    try:
        result = admin_service.update_release(db, release_id, **kwargs)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.delete("/api/releases/{release_id}")
async def api_delete_release(
    request: Request,
    release_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.delete_release(db, release_id)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=409, detail=msg)
    return JSONResponse(result)


@router.post("/api/releases/{release_id}/publish")
async def api_publish_release(
    request: Request,
    release_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.publish_release(db, release_id)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.post("/api/releases/{release_id}/rollback")
async def api_rollback_release(
    request: Request,
    release_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = admin_service.rollback_release(db, release_id)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.get("/api/releases/{release_id}/stats")
async def api_release_stats(
    request: Request,
    release_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        return JSONResponse(admin_service.get_release_stats(db, release_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/api/products/{product_id}/release-stats")
async def api_product_release_stats(
    request: Request,
    product_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        return JSONResponse(admin_service.get_product_release_stats(db, product_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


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
