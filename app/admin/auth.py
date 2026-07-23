"""Admin authentication — session-based with env credentials."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import RedirectResponse

from app.config.settings import get_settings


def verify_credentials(username: str, password: str) -> bool:
    """Check username/password against env-configured credentials."""
    settings = get_settings()
    return username == settings.ADMIN_USERNAME and password == settings.ADMIN_PASSWORD


def is_authenticated(request: Request) -> bool:
    """Return True if the current session is authenticated."""
    return request.session.get("admin_authed") is True


async def require_admin_api(request: Request) -> None:
    """Dependency for admin API endpoints — raises 401 if not authed."""
    from fastapi import HTTPException

    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")


async def require_admin_page(request: Request) -> RedirectResponse | None:
    """Dependency for admin HTML pages — redirects to login if not authed."""
    if not is_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=302)
    return None
