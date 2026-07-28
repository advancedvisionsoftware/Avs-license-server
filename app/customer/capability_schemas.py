"""Pydantic schemas for the Feature Capability system."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CapabilityInfo(BaseModel):
    """Information about a single capability."""

    id: str
    display_name: str
    description: str
    category: str
    minimum_version: str = "1.0.0"
    status: str = "active"


class CapabilitiesSection(BaseModel):
    """Capabilities section of the customer configuration.

    The desktop app uses this to enable/disable features without
    checking subscription plan names directly.
    """

    available: list[CapabilityInfo] = Field(
        default_factory=list,
        description="Capabilities the customer currently has access to",
    )
    locked: list[CapabilityInfo] = Field(
        default_factory=list,
        description="Capabilities available in higher tiers (shown as locked/upgrade prompts)",
    )
    upcoming: list[CapabilityInfo] = Field(
        default_factory=list,
        description="Capabilities planned for future releases (not yet available)",
    )
