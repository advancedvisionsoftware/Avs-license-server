"""Feature Capability Registry for the AVS AI Shield platform.

Defines all capabilities available in the system and which capabilities
each subscription plan provides. This is the single source of truth for
feature access — no code should check subscription plan names directly.

Each capability has:
    id:           Unique identifier (e.g. "smart_scheduler")
    display_name: Human-readable name for UI
    description:  What the capability enables
    category:     Grouping for UI organization
    minimum_version: Minimum app version required (semver string)
    status:       "active" (available now) or "upcoming" (planned, not yet)

To add a new plan (Enterprise, Family, Lifetime, Beta):
    1. Add the plan name to PLAN_CAPABILITIES below
    2. List which capability IDs it provides
    No other code changes needed.

To add a new capability:
    1. Add a Capability entry to CAPABILITY_REGISTRY
    2. Add it to the relevant plan(s) in PLAN_CAPABILITIES
    No other code changes needed.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Capability:
    """Definition of a single feature capability."""

    id: str
    display_name: str
    description: str
    category: str
    minimum_version: str = "1.0.0"
    status: str = "active"  # "active" or "upcoming"


# ── Capability Registry ───────────────────────────────────────
# All capabilities in the system. Order matters for display.

CAPABILITY_REGISTRY: list[Capability] = [
    # ── Basic (FREE) ──────────────────────────────────────────
    Capability(
        id="basic_cleaning",
        display_name="Basic Cleaning",
        description="Remove unnecessary files and cache data",
        category="cleaning",
    ),
    Capability(
        id="manual_scan",
        display_name="Manual Scan",
        description="Manually trigger system scans",
        category="scanning",
    ),
    Capability(
        id="system_information",
        display_name="System Information",
        description="View detailed system hardware and software information",
        category="system",
    ),

    # ── Professional ──────────────────────────────────────────
    Capability(
        id="smart_scheduler",
        display_name="Smart Scheduler",
        description="Schedule automated maintenance tasks",
        category="automation",
    ),
    Capability(
        id="automatic_maintenance",
        display_name="Automatic Maintenance",
        description="Run maintenance tasks automatically without user intervention",
        category="automation",
    ),
    Capability(
        id="ai_health_score",
        display_name="AI Health Score",
        description="AI-powered system health assessment and scoring",
        category="ai",
    ),
    Capability(
        id="ai_recommendations",
        display_name="AI Recommendations",
        description="Personalized AI-driven optimization recommendations",
        category="ai",
    ),
    Capability(
        id="duplicate_finder",
        display_name="Duplicate Finder",
        description="Find and remove duplicate files to free up space",
        category="cleaning",
    ),
    Capability(
        id="storage_forecast",
        display_name="Storage Forecast",
        description="Predict future storage usage and recommend cleanup actions",
        category="system",
    ),
    Capability(
        id="browser_health",
        display_name="Browser Health",
        description="Monitor and optimize browser performance and privacy",
        category="browser",
    ),
    Capability(
        id="startup_optimizer",
        display_name="Startup Optimizer",
        description="Manage and optimize Windows startup programs",
        category="system",
    ),
    Capability(
        id="priority_updates",
        display_name="Priority Updates",
        description="Get updates before FREE users with priority delivery",
        category="updates",
    ),

    # ── Upcoming (not yet available in any plan) ──────────────
    Capability(
        id="ai_gaming_mode",
        display_name="AI Gaming Mode",
        description="Optimize system resources for gaming automatically",
        category="ai",
        status="upcoming",
    ),
    Capability(
        id="family_management",
        display_name="Family Management",
        description="Manage multiple devices across family members",
        category="family",
        status="upcoming",
    ),
    Capability(
        id="enterprise_dashboard",
        display_name="Enterprise Dashboard",
        description="Centralized fleet management and reporting",
        category="enterprise",
        status="upcoming",
    ),
]

# ── Plan → Capability mapping ─────────────────────────────────
# Maps subscription plan names to the set of capability IDs they provide.

PLAN_CAPABILITIES: dict[str, set[str]] = {
    "FREE": {
        "basic_cleaning",
        "manual_scan",
        "system_information",
    },
    "PROFESSIONAL": {
        "basic_cleaning",
        "manual_scan",
        "system_information",
        "smart_scheduler",
        "automatic_maintenance",
        "ai_health_score",
        "ai_recommendations",
        "duplicate_finder",
        "storage_forecast",
        "browser_health",
        "startup_optimizer",
        "priority_updates",
    },
    # ── Future plans (placeholders) ───────────────────────────
    "ENTERPRISE": {
        "basic_cleaning",
        "manual_scan",
        "system_information",
        "smart_scheduler",
        "automatic_maintenance",
        "ai_health_score",
        "ai_recommendations",
        "duplicate_finder",
        "storage_forecast",
        "browser_health",
        "startup_optimizer",
        "priority_updates",
        "enterprise_dashboard",
    },
    "FAMILY": {
        "basic_cleaning",
        "manual_scan",
        "system_information",
        "smart_scheduler",
        "automatic_maintenance",
        "family_management",
    },
    "LIFETIME": {
        "basic_cleaning",
        "manual_scan",
        "system_information",
        "smart_scheduler",
        "automatic_maintenance",
        "ai_health_score",
        "ai_recommendations",
        "duplicate_finder",
        "storage_forecast",
        "browser_health",
        "startup_optimizer",
        "priority_updates",
    },
    "BETA": {
        "basic_cleaning",
        "manual_scan",
        "system_information",
        "smart_scheduler",
        "automatic_maintenance",
        "ai_health_score",
        "ai_recommendations",
        "duplicate_finder",
        "storage_forecast",
        "browser_health",
        "startup_optimizer",
        "priority_updates",
        "ai_gaming_mode",
    },
}

# ── Lookup indexes (built once at import time) ────────────────

_CAPABILITY_BY_ID: dict[str, Capability] = {c.id: c for c in CAPABILITY_REGISTRY}
_ACTIVE_CAPABILITIES: list[Capability] = [c for c in CAPABILITY_REGISTRY if c.status == "active"]
_UPCOMING_CAPABILITIES: list[Capability] = [c for c in CAPABILITY_REGISTRY if c.status == "upcoming"]


def get_capability(capability_id: str) -> Capability | None:
    """Return a capability by ID, or None if not found."""
    return _CAPABILITY_BY_ID.get(capability_id)


def get_capabilities_for_plan(plan: str) -> set[str]:
    """Return the set of capability IDs for a plan.

    Falls back to FREE if the plan is not recognized.
    """
    return PLAN_CAPABILITIES.get(plan, PLAN_CAPABILITIES["FREE"])


def all_active_capabilities() -> list[Capability]:
    """Return all capabilities with status 'active'."""
    return list(_ACTIVE_CAPABILITIES)


def all_upcoming_capabilities() -> list[Capability]:
    """Return all capabilities with status 'upcoming'."""
    return list(_UPCOMING_CAPABILITIES)


def all_capabilities() -> list[Capability]:
    """Return all registered capabilities."""
    return list(CAPABILITY_REGISTRY)
