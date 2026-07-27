"""Lightweight IP-based country detection for customer registration.

Uses a free IP geolocation API (ipapi.co) as a fallback when the
frontend does not provide a country code. Results are cached
in-memory to avoid repeated lookups for the same IP.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger("avs_license_server.geoip")

_CACHE: dict[str, str] = {}
_CACHE_MAX = 500


def detect_country_from_ip(ip: str | None) -> str | None:
    """Detect a 2-letter ISO country code from an IP address.

    Returns None if the IP is invalid, private, or the lookup fails.
    Results are cached in-memory for the process lifetime.
    """
    if not ip:
        return None

    # Skip private/loopback IPs
    if ip in ("127.0.0.1", "localhost", "::1") or ip.startswith("10.") or ip.startswith("192.168.") or ip.startswith("172."):
        return None

    # Check cache
    if ip in _CACHE:
        return _CACHE[ip]

    country = _lookup_ipapi(ip)
    if country is not None:
        _cache_put(ip, country)

    return country


def _cache_put(ip: str, country: str) -> None:
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[ip] = country


def _lookup_ipapi(ip: str) -> str | None:
    """Query ipapi.co for the country code."""
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(f"https://ipapi.co/{ip}/country/")
            if resp.status_code == 200:
                code = resp.text.strip().upper()
                if len(code) == 2 and code.isalpha():
                    return code
    except Exception as exc:
        logger.debug("ipapi.co lookup failed for %s: %s", ip, exc)
    return None
