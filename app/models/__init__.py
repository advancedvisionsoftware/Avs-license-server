"""SQLAlchemy ORM models for the AVS License Server.

All models are imported here so that ``Base.metadata`` is fully populated
before Alembic autogenerate or ``create_all()`` runs.
"""

from app.models.activation import Activation
from app.models.audit_log import AuditLog
from app.models.customer_account import CustomerAccount
from app.models.customer_entitlement import CustomerEntitlement
from app.models.customer_plan import CustomerPlan, PlanType, PlanStatus
from app.models.customer_note import CustomerNote
from app.models.device import Device
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.license import License
from app.models.license_plan import LicensePlan
from app.models.product import Product, ProductDownload
from app.models.product_release import Platform, ProductRelease, ReleaseChannel
from app.models.release import Release, ReleaseDownload
from app.models.setting import Setting
from app.models.user import User

__all__ = [
    "Activation",
    "AuditLog",
    "CustomerAccount",
    "CustomerEntitlement",
    "CustomerPlan",
    "PlanType",
    "PlanStatus",
    "CustomerNote",
    "Device",
    "EntitlementLicense",
    "License",
    "LicensePlan",
    "LicenseStatus",
    "Platform",
    "Product",
    "ProductDownload",
    "ProductRelease",
    "Release",
    "ReleaseChannel",
    "ReleaseDownload",
    "Setting",
    "User",
]
