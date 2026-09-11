"""
AVS AI Shield Product Catalog for the License Server.

Mirrors the canonical catalog in avs-suite/packages/shared/src/productCatalog.

This is the single source of truth for product definitions on the server side.
Future products can be enabled by flipping 'availability' from 'coming_soon'
to 'available'.
"""

from __future__ import annotations

from typing import Any

from app.config.platform_config import PRODUCT_CODES, EDITIONS

# ── Types ────────────────────────────────────────────────────────

Availability = str  # 'available' | 'coming_soon'
Platform = str  # 'windows'
EditionName = str  # 'FREE' | 'PROFESSIONAL'

# ── Feature definitions per plan ─────────────────────────────────

FREE_FEATURES = [
    "Dashboard (Health Score, CPU/RAM/Disk)",
    "AI Protection Center (Real-time Monitoring)",
    "Junk Cleaner (up to 500 MB per run)",
    "Startup Manager (up to 3 entries per session)",
    "Registry Cleaner (up to 20 issues per scan)",
    "Duplicate Finder (up to 20 files per session)",
    "Browser Cleaner (1 browser at a time)",
    "Reports (last 30 days, PDF export)",
    "System Information",
]

PROFESSIONAL_FEATURES = [
    "Everything in Free, plus:",
    "AI Antivirus Security (Real-time Protection)",
    "AI Smart Optimize (Evidence-Based Tuning)",
    "Unlimited Junk Cleaning",
    "Unlimited Registry Repairs + Scheduled Repair",
    "Unlimited Startup Management + AI Recommendations",
    "Uninstaller (Batch + Leftover Cleanup)",
    "Software Updater",
    "Disk Analyzer",
    "Browser Cleaner (All Browsers Simultaneously)",
    "AI Auto-Care (Scheduled Maintenance)",
    "Safe Folder (Encrypted File Protection)",
    "File Recovery",
    "File Shredder",
    "Driver Updater",
    "Network Optimizer",
    "Analytics (Advanced Performance Insights)",
    "Large Files Finder (Unlimited)",
    "Unlimited Reports History + All Export Formats",
]

# ── Product Catalog ──────────────────────────────────────────────

PRODUCT_CATALOG: list[dict[str, Any]] = [
    {
        "product_code": PRODUCT_CODES["optimizer"],
        "product_name": "AVS AI Shield : Security & PC Intelligence",
        "tagline": "Professional Windows PC Optimization",
        "description": (
            "Clean junk files, fix registry errors, manage startup programs, "
            "and boost your PC performance. The complete Windows optimization suite."
        ),
        "availability": "available",
        "platforms": ["windows"],
        "plans": [
            {
                "edition": EDITIONS["FREE"],
                "label": "Free",
                "price": "$0",
                "price_value": 0,
                "period": "forever",
                "description": "Essential PC maintenance tools at no cost.",
                "features": FREE_FEATURES,
            },
            {
                "edition": EDITIONS["PROFESSIONAL"],
                "label": "Professional",
                "price": "$39.99",
                "price_value": 39.99,
                "period": "/year",
                "description": "Complete optimization suite with advanced tools.",
                "features": PROFESSIONAL_FEATURES,
            },
        ],
        "system_requirements": [
            {"label": "Operating System", "value": "Windows 10 (64-bit) or Windows 11 (64-bit)"},
            {"label": "Processor", "value": "1 GHz or faster"},
            {"label": "RAM", "value": "1 GB minimum (2 GB recommended)"},
            {"label": "Disk Space", "value": "50 MB for installation"},
            {"label": "Internet", "value": "Required for activation and updates"},
        ],
        "download_url": "https://www.avsshield.com/download",
        "download_size": "45 MB",
        "version": "1.2.0",
        "icon": "Cpu",
    },
    {
        "product_code": PRODUCT_CODES["antivirus"],
        "product_name": "AVS AI Shield Antivirus",
        "tagline": "Real-Time Protection",
        "description": "Real-time protection against viruses, malware, and ransomware for Windows.",
        "availability": "coming_soon",
        "platforms": ["windows"],
        "plans": [],
        "system_requirements": [],
        "download_url": None,
        "download_size": None,
        "version": None,
        "icon": "ShieldCheck",
    },
    {
        "product_code": PRODUCT_CODES["vpn"],
        "product_name": "AVS AI Shield VPN",
        "tagline": "Secure Browsing",
        "description": "Secure, anonymous browsing with military-grade encryption.",
        "availability": "coming_soon",
        "platforms": ["windows"],
        "plans": [],
        "system_requirements": [],
        "download_url": None,
        "download_size": None,
        "version": None,
        "icon": "Lock",
    },
    {
        "product_code": PRODUCT_CODES["driver_updater"],
        "product_name": "Driver Updater",
        "tagline": "Keep Drivers Current",
        "description": "Automatically update outdated drivers for better hardware performance.",
        "availability": "coming_soon",
        "platforms": ["windows"],
        "plans": [],
        "system_requirements": [],
        "download_url": None,
        "download_size": None,
        "version": None,
        "icon": "Cpu",
    },
    {
        "product_code": PRODUCT_CODES["password_manager"],
        "product_name": "Password Manager",
        "tagline": "Secure Passwords",
        "description": "Securely store and manage your passwords with encryption.",
        "availability": "coming_soon",
        "platforms": ["windows"],
        "plans": [],
        "system_requirements": [],
        "download_url": None,
        "download_size": None,
        "version": None,
        "icon": "FileCheck",
    },
    {
        "product_code": PRODUCT_CODES["mobile_security"],
        "product_name": "Mobile Security",
        "tagline": "Mobile Protection",
        "description": "Protect your mobile devices with comprehensive security tools.",
        "availability": "coming_soon",
        "platforms": ["windows"],
        "plans": [],
        "system_requirements": [],
        "download_url": None,
        "download_size": None,
        "version": None,
        "icon": "ShieldCheck",
    },
]


# ── Catalog accessors ────────────────────────────────────────────

def get_available_products() -> list[dict[str, Any]]:
    """Return all products with availability='available'."""
    return [p for p in PRODUCT_CATALOG if p["availability"] == "available"]


def get_coming_soon_products() -> list[dict[str, Any]]:
    """Return all products with availability='coming_soon'."""
    return [p for p in PRODUCT_CATALOG if p["availability"] == "coming_soon"]


def get_product_by_code(product_code: str) -> dict[str, Any] | None:
    """Get a product by its product code."""
    for p in PRODUCT_CATALOG:
        if p["product_code"] == product_code:
            return p
    return None


def is_product_available(product_code: str) -> bool:
    """Check if a product is available (not coming soon)."""
    product = get_product_by_code(product_code)
    return bool(product and product["availability"] == "available")


def get_plans_for_product(product_code: str) -> list[dict[str, Any]]:
    """Get all plans for a product."""
    product = get_product_by_code(product_code)
    return product["plans"] if product else []


def get_features_for_plan(product_code: str, edition: str) -> list[str]:
    """Get feature names for a specific product + edition."""
    product = get_product_by_code(product_code)
    if not product:
        return []
    for plan in product["plans"]:
        if plan["edition"] == edition:
            return plan["features"]
    return []
