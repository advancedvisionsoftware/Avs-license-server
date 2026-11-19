"""In-memory sliding-window rate limiter for auth-sensitive endpoints.

Single-process, dependency-free protection against brute-force and
credential-stuffing on login / registration / password-reset routes.
Each limiter tracks ``(key)`` → list of timestamps and rejects requests
once ``max_requests`` occur inside ``window_seconds``.

Usage::

    _login_limit = RateLimiter(max_requests=10, window_seconds=300)

    @router.post("/auth/login")
    def login(request: Request, ...):
        _login_limit.check(_client_key(request))   # raises 429
        ...

For multi-instance deployments replace the dict with Redis — the
interface stays the same.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status


class RateLimiter:
    """Sliding-window rate limiter keyed by an arbitrary string."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        """Record a hit for ``key``; raise HTTP 429 when over the limit."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] < cutoff:
                hits.popleft()
            if len(hits) >= self.max_requests:
                retry = int(self.window_seconds - (now - hits[0])) + 1
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Too many attempts. Try again in {retry} seconds.",
                    headers={"Retry-After": str(retry)},
                )
            hits.append(now)


def client_key(request: Request) -> str:
    """Rate-limit key: client IP + route path (per-endpoint buckets).

    Behind a trusted proxy (Render/Cloudflare) request.client.host is the
    proxy IP for every user — one user's attempts would lock out everyone.
    The rightmost X-Forwarded-For hop is appended by the proxy and can't
    be spoofed by the client (spoofed values land left of it).
    """
    xff = request.headers.get("x-forwarded-for")
    if xff:
        ip = xff.split(",")[-1].strip()
    else:
        ip = request.client.host if request.client else "unknown"
    return f"{ip}:{request.url.path}"
