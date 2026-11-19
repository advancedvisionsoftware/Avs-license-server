"""
AVS AI Shield Platform Configuration — single source of truth for the License Server.

Mirrors the canonical configuration in avs-suite/packages/shared/src/platformConfig.

Changing production URLs requires editing this file only.
"""

from __future__ import annotations

# ── Company ──────────────────────────────────────────────────────

COMPANY = {
    "legal_company_name": "Advanced Vision Software LLC",
    "company_name": "AVS AI Shield",
    "brand_name": "AVS AI Shield",
    "vendor": "AVS AI Shield",
    "publisher_name": "AVS AI Shield",
    "copyright": "© 2024-2026 Advanced Vision Software LLC. All rights reserved.",
    "description": "Windows performance, cleanup, and privacy utility.",
    "address": {
        "street": "30 N Gould St, Ste 4000",
        "city": "Sheridan",
        "state": "WY",
        "zip": "82801",
        "country": "USA",
    },
}

# ── URLs ─────────────────────────────────────────────────────────

URLS = {
    "website": "https://www.avsshield.com",
    "canonical": "https://www.avsshield.com",
    "support": "https://www.avsshield.com/contact",
    "login": "https://www.avsshield.com/login",
    "register": "https://www.avsshield.com/register",
    "forgot_password": "https://www.avsshield.com/forgot-password",
    "dashboard": "https://www.avsshield.com/dashboard",
    "downloads": "https://www.avsshield.com/downloads",
    "download": "https://www.avsshield.com/download",
    "pricing": "https://www.avsshield.com/pricing",
    "product": "https://www.avsshield.com/pc-optimizer",
    "features": "https://www.avsshield.com/features",
    "about": "https://www.avsshield.com/about",
    "contact": "https://www.avsshield.com/contact",
    "blog": "https://www.avsshield.com/blog",
    "careers": "https://www.avsshield.com/careers",
    "privacy_policy": "https://www.avsshield.com/privacy-policy",
    "terms": "https://www.avsshield.com/terms",
    "refund_policy": "https://www.avsshield.com/refund-policy",
}

# ── API & Service URLs ───────────────────────────────────────────

API_URLS = {
    "license_server": "https://api.avsshield.com",
    "desktop_update": "https://api.avsshield.com/updates",
    "customer_portal": "https://www.avsshield.com",
}

# ── Contact ──────────────────────────────────────────────────────

CONTACT = {
    "support_email": "help@avsshield.com",
    "noreply_email": "noreply@avsshield.com",
}

# ── Social Links ─────────────────────────────────────────────────

SOCIAL = {
    "facebook": "https://www.facebook.com/avsshield",
    "twitter": "https://www.twitter.com/avsshield",
    "youtube": "https://www.youtube.com/@avsshield",
    "linkedin": "https://www.linkedin.com/company/avsshield",
}

# ── Product Codes ────────────────────────────────────────────────

PRODUCT_CODES = {
    "optimizer": "AVS_PC_OPTIMIZER",
    "antivirus": "AVS_ANTIVIRUS",
    "vpn": "AVS_VPN",
    "driver_updater": "AVS_DRIVER_UPDATER",
    "password_manager": "AVS_PASSWORD_MANAGER",
    "mobile_security": "AVS_MOBILE_SECURITY",
}

# Databases have been seeded both ways (internal_code = "AVS_PC_OPTIMIZER"
# or the short form "optimizer"), so lookups must accept either form.
_INTERNAL_TO_CATALOG = {v: k for k, v in PRODUCT_CODES.items()}


def product_code_variants(code: str) -> list[str]:
    """Return every ``internal_code`` spelling a product may be stored as."""
    variants = [code]
    for alt in (PRODUCT_CODES.get(code), _INTERNAL_TO_CATALOG.get(code)):
        if alt and alt not in variants:
            variants.append(alt)
    return variants


def db_product_code(code: str) -> str:
    """Normalize any accepted product code to the canonical catalog code."""
    return PRODUCT_CODES.get(code, code)

# ── Edition Names ────────────────────────────────────────────────

EDITIONS = {
    "FREE": "FREE",
    "PROFESSIONAL": "PROFESSIONAL",
}

EDITION_LABELS = {
    "FREE": "Free",
    "PROFESSIONAL": "Professional",
}

# ── Legal URLs ───────────────────────────────────────────────────

LEGAL = {
    "privacy_policy": URLS["privacy_policy"],
    "terms": URLS["terms"],
    "refund_policy": URLS["refund_policy"],
}


def get_url(key: str) -> str:
    """Get a URL by key from the URLS dict."""
    return URLS.get(key, "")
