"""SQLAlchemy ORM models for the AVS License Server.

All models are imported here so that ``Base.metadata`` is fully populated
before Alembic autogenerate or ``create_all()`` runs.
"""

from app.models.audit_log import AuditLog
from app.models.customer_account import CustomerAccount
from app.models.customer_configuration import CustomerConfiguration
from app.models.customer_entitlement import CustomerEntitlement
from app.models.customer_subscription import CustomerSubscription, SubscriptionPlan, SubscriptionStatus
from app.models.customer_note import CustomerNote
from app.models.device import Device
from app.models.device_tombstone import DeviceTombstone
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.maintenance_schedule import MaintenanceSchedule
from app.models.notification import DeviceNotificationDelivery, Notification, NotificationTarget
from app.models.order import Order, OrderStatus, PaymentProvider
from app.models.product import Product, ProductDownload
from app.models.product_release import Platform, ProductRelease, ReleaseChannel
from app.models.setting import Setting
from app.models.threat_intel import ThreatIntelBundle, ThreatIntelIndicator, ThreatIntelSnapshot
from app.models.scam_reports import ScamReport

__all__ = [
    "AuditLog",
    "CustomerAccount",
    "CustomerConfiguration",
    "CustomerEntitlement",
    "CustomerSubscription",
    "SubscriptionPlan",
    "SubscriptionStatus",
    "CustomerNote",
    "Device",
    "DeviceTombstone",
    "EntitlementLicense",
    "LicenseStatus",
    "MaintenanceSchedule",
    "Order",
    "OrderStatus",
    "PaymentProvider",
    "Platform",
    "Product",
    "ProductDownload",
    "ProductRelease",
    "ReleaseChannel",
    "Setting",
    "ThreatIntelBundle",
    "ThreatIntelIndicator",
    "ThreatIntelSnapshot",
    "ScamReport",
]
