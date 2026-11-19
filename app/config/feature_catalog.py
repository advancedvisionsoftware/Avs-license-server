"""Feature catalog — config-driven feature flags per subscription tier.

Instead of hard-coding plan behavior in the application, each subscription
plan maps to a set of enabled features. The desktop application requests
the enabled feature set after login and enables/disables functionality
accordingly.

To add a new plan (Business, Family, Lifetime, Beta), simply add
an entry to FEATURE_CATALOG below — no application logic changes needed.
"""

from __future__ import annotations

from app.models.customer_subscription import SubscriptionPlan


FEATURE_CATALOG: dict[str, list[str]] = {
    SubscriptionPlan.FREE.value: [
        "pc_scan",
        "junk_cleaner",
        "startup_manager",
        "basic_optimization",
        "registry_cleaner",
        "duplicate_finder",
        "privacy_cleaner",
        "file_shredder",
        "disk_analyzer",
        "security_scan",
        "reports",
        "system_info",
    ],
    # Professional = all FREE features plus the paid tier. Keys here must
    # match what the site advertises and what the desktop unlocks.
    SubscriptionPlan.PROFESSIONAL.value: [
        "pc_scan",
        "junk_cleaner",
        "startup_manager",
        "basic_optimization",
        "registry_cleaner",
        "duplicate_finder",
        "privacy_cleaner",
        "file_shredder",
        "disk_analyzer",
        "security_scan",
        "reports",
        "system_info",
        "deep_clean",
        "real_time_protection",
        "auto_update",
        "driver_updater",
        "scheduled_cleaning",
        "priority_support",
        "safe_folder",
        "file_recovery",
        "network_optimizer",
        "analytics",
        "uninstaller",
        "software_updater",
    ],
}


def get_features_for_plan(plan: str) -> list[str]:
    """Return the list of enabled feature keys for a subscription plan.

    Falls back to FREE features if the plan is not recognized.
    """
    return FEATURE_CATALOG.get(plan, FEATURE_CATALOG[SubscriptionPlan.FREE.value])
