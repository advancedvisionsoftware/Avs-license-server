"""Admin authentication — session-based, backed by the ``admin_users`` table.

Roles:
- ``admin``   — full access including user management.
- ``support`` — read-only plus a limited set of support mutations
                (customer notes, password resets, device rename/disable,
                license device resets).
- ``viewer``  — read-only access to all admin pages and APIs.

Bootstrap: on login, if the ``admin_users`` table is empty and the
supplied credentials match ``ADMIN_USERNAME`` / ``ADMIN_PASSWORD``,
the first ``admin``-role user is created automatically.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.customer.security import hash_password, verify_password
from app.models.admin_user import AdminRole, AdminUser

# ── Role → write access ───────────────────────────────────────

#: Path patterns a ``support`` user may write to. Everything else
#: mutating requires the ``admin`` role. ``viewer`` may not write at all.
SUPPORT_WRITE_PATTERNS: tuple[str, ...] = (
    r"^/admin/api/customers/[^/]+/notes",          # add/edit/delete notes
    r"^/admin/api/customers/notes/",              # note edit/delete
    r"^/admin/api/customers/[^/]+/reset-password$",
    r"^/admin/api/devices/[^/]+/(rename|disable|enable)$",
    r"^/admin/api/licenses/[^/]+/reset-devices$",
    r"^/admin/api/tickets/[^/]+/(reply|status)$",   # ticket replies + status
)

#: Mutating paths every authenticated admin may call regardless of role.
WRITE_EXEMPT_PATHS: tuple[str, ...] = (
    "/admin/login",
    "/admin/login/2fa",
    "/admin/logout",
    "/admin/api/change-password",
    "/admin/api/2fa/setup",
    "/admin/api/2fa/enable",
    "/admin/api/2fa/disable",
)


def _db_session() -> Session:
    """Open a short-lived DB session for auth lookups."""
    from app.database.connection import SessionLocal

    return SessionLocal()


def _bootstrap_env_admin(db: Session, username: str, password: str) -> AdminUser | None:
    """Seed the first admin user from env credentials when the table is empty."""
    settings = get_settings()
    import secrets as _secrets
    if not (_secrets.compare_digest(username, settings.ADMIN_USERNAME)
            and _secrets.compare_digest(password, settings.ADMIN_PASSWORD)):
        return None
    count = db.execute(select(func.count()).select_from(AdminUser)).scalar() or 0
    if count > 0:
        return None
    user = AdminUser(
        username=settings.ADMIN_USERNAME,
        password_hash=hash_password(password),
        display_name="Administrator",
        role=AdminRole.ADMIN.value,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate(username: str, password: str) -> AdminUser | None:
    """Verify credentials against the admin_users table.

    Falls back to env credentials only to bootstrap the first admin
    account when the table is empty.
    """
    db = _db_session()
    try:
        user = db.execute(
            select(AdminUser).where(AdminUser.username == username)
        ).scalar_one_or_none()
        if user is None:
            user = _bootstrap_env_admin(db, username, password)
            if user is None:
                return None
        elif not verify_password(password, user.password_hash):
            return None
        if not user.is_active:
            return None
        user.last_login = datetime.now(timezone.utc)
        db.commit()
        db.refresh(user)
        # Detach-safe snapshot for session storage
        return user
    finally:
        db.close()


def verify_credentials(username: str, password: str) -> bool:
    """Backward-compatible boolean credential check."""
    return authenticate(username, password) is not None


def start_session(request: Request, user: AdminUser) -> None:
    """Populate the session after a successful login."""
    request.session["admin_authed"] = True
    request.session["admin_user_id"] = user.id
    request.session["admin_username"] = user.username
    request.session["admin_role"] = user.role


def is_authenticated(request: Request) -> bool:
    """Return True if the current session is authenticated."""
    return request.session.get("admin_authed") is True


def current_role(request: Request) -> str:
    """Role of the logged-in admin (defaults to admin for legacy sessions)."""
    return request.session.get("admin_role") or AdminRole.ADMIN.value


def can_write(request: Request) -> bool:
    """Whether the current admin may perform the requested mutation."""
    role = current_role(request)
    if role == AdminRole.ADMIN.value:
        return True
    if role == AdminRole.VIEWER.value:
        return False
    # support — limited write set
    path = request.url.path
    return any(re.match(p, path) for p in SUPPORT_WRITE_PATTERNS)


async def admin_write_guard(request: Request) -> None:
    """Router-level dependency — blocks mutating calls the role can't make.

    Applies to every /admin route. GET/HEAD/OPTIONS always pass through
    (each endpoint still does its own authentication check). Mutating
    methods are allowed for admins, denied for viewers, and filtered
    against ``SUPPORT_WRITE_PATTERNS`` for support users.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if request.url.path in WRITE_EXEMPT_PATHS:
        return
    if not is_authenticated(request):
        return  # endpoint's own auth check returns the 401
    if not can_write(request):
        raise HTTPException(
            status_code=403,
            detail="Your role does not have permission to modify data.",
        )


def require_role(request: Request, *roles: str) -> None:
    """Raise 403 unless the logged-in admin has one of the given roles."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    if current_role(request) not in roles:
        raise HTTPException(status_code=403, detail="Insufficient permissions.")


async def require_admin_api(request: Request) -> None:
    """Dependency for admin API endpoints — raises 401 if not authed."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")


async def require_admin_page(request: Request) -> RedirectResponse | None:
    """Dependency for admin HTML pages — redirects to login if not authed."""
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return None
