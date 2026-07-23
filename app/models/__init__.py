"""SQLAlchemy ORM models for the AVS License Server.

All models are imported here so that ``Base.metadata`` is fully populated
before Alembic autogenerate or ``create_all()`` runs.
"""

from app.models.activation import Activation
from app.models.audit_log import AuditLog
from app.models.device import Device
from app.models.license import License
from app.models.license_plan import LicensePlan
from app.models.user import User

__all__ = [
    "Activation",
    "AuditLog",
    "Device",
    "License",
    "LicensePlan",
    "User",
]
