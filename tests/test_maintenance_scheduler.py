"""Tests for the Maintenance Scheduler backend infrastructure.

Covers:
- API CRUD operations (create, read, update, delete, enable, disable)
- Validation (name required, tasks required, valid frequencies, time format, max schedules)
- Ownership enforcement (no cross-account access)
- Audit log creation on create/update/delete/toggle
- Repository layer (direct DB operations)
- Service layer (business rules)
- Regression (existing customer auth still works, schema validation passes)
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.customer.maintenance_repository import MaintenanceScheduleRepository
from app.customer.maintenance_schemas import ScheduleCreate, ScheduleUpdate
from app.customer.maintenance_service import MaintenanceScheduleService
from app.models.audit_log import AuditLog
from app.models.customer_account import AccountStatus, CustomerAccount
from app.models.maintenance_schedule import MaintenanceSchedule


# ── Helpers ───────────────────────────────────────────────────

VALID_PASSWORD = "SecurePass123"
VALID_EMAIL = "maint-test@example.com"
VALID_PHONE = "+12025550001"

VALID_TASKS = ["junk_cleaning", "browser_cleaning", "registry_cleaning", "recycle_bin", "temp_files"]


def _register(client: TestClient, email: str = VALID_EMAIL, phone: str = VALID_PHONE):
    return client.post(
        "/api/customer/auth/register",
        json={
            "first_name": "Maint",
            "last_name": "Tester",
            "email": email,
            "phone_number": phone,
            "password": VALID_PASSWORD,
            "confirm_password": VALID_PASSWORD,
        },
    )


def _login(client: TestClient, identifier: str = VALID_EMAIL):
    return client.post(
        "/api/customer/auth/login",
        json={"identifier": identifier, "password": VALID_PASSWORD},
    )


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_customer(session: Session, email: str = "cust@example.com", phone: str = "+12025550002") -> CustomerAccount:
    customer = CustomerAccount(
        id=str(uuid.uuid4()),
        email=email,
        phone_number=phone,
        password_hash="$2b$12$dummyhash",
        first_name="Test",
        last_name="Customer",
        account_status=AccountStatus.ACTIVE.value,
        role="CUSTOMER",
        email_verified=True,
    )
    session.add(customer)
    session.flush()
    return customer


def _make_schedule_payload(**overrides) -> dict:
    payload = {
        "name": "Weekly Deep Clean",
        "frequency": "weekly",
        "timezone": "America/New_York",
        "schedule_time": "03:00",
        "day_of_week": 1,
        "tasks": ["junk_cleaning", "temp_files"],
    }
    payload.update(overrides)
    return payload


# ── API Tests ─────────────────────────────────────────────────


class TestMaintenanceScheduleAPI:
    """Tests for the REST API endpoints."""

    def test_create_schedule_success(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token),
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Weekly Deep Clean"
        assert data["frequency"] == "weekly"
        assert data["enabled"] is True
        assert data["day_of_week"] == 1
        assert "junk_cleaning" in data["tasks"]
        assert data["last_run_at"] is None
        assert data["next_run_at"] is None

    def test_list_schedules(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(name="Schedule 1"),
            headers=_auth_header(token),
        )
        api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(name="Schedule 2", frequency="daily", day_of_week=None),
            headers=_auth_header(token),
        )

        resp = api_client.get(
            "/api/customer/maintenance/schedules",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert len(data["schedules"]) == 2

    def test_get_schedule_by_id(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        create_resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token),
        )
        schedule_id = create_resp.json()["id"]

        resp = api_client.get(
            f"/api/customer/maintenance/schedules/{schedule_id}",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        assert resp.json()["id"] == schedule_id

    def test_get_schedule_not_found(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            f"/api/customer/maintenance/schedules/{uuid.uuid4()}",
            headers=_auth_header(token),
        )
        assert resp.status_code == 404

    def test_update_schedule(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        create_resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token),
        )
        schedule_id = create_resp.json()["id"]

        resp = api_client.put(
            f"/api/customer/maintenance/schedules/{schedule_id}",
            json={"name": "Updated Name", "enabled": False},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Updated Name"
        assert data["enabled"] is False

    def test_delete_schedule(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        create_resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token),
        )
        schedule_id = create_resp.json()["id"]

        resp = api_client.delete(
            f"/api/customer/maintenance/schedules/{schedule_id}",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200

        # Verify it's gone
        resp = api_client.get(
            f"/api/customer/maintenance/schedules/{schedule_id}",
            headers=_auth_header(token),
        )
        assert resp.status_code == 404

    def test_enable_schedule(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        create_resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(enabled=False),
            headers=_auth_header(token),
        )
        schedule_id = create_resp.json()["id"]

        resp = api_client.patch(
            f"/api/customer/maintenance/schedules/{schedule_id}/enable",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        assert resp.json()["enabled"] is True

    def test_disable_schedule(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        create_resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(enabled=True),
            headers=_auth_header(token),
        )
        schedule_id = create_resp.json()["id"]

        resp = api_client.patch(
            f"/api/customer/maintenance/schedules/{schedule_id}/disable",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        assert resp.json()["enabled"] is False

    def test_unauthenticated_access_denied(self, api_client: TestClient):
        resp = api_client.get("/api/customer/maintenance/schedules")
        assert resp.status_code == 401


# ── Validation Tests ──────────────────────────────────────────


class TestScheduleValidation:
    """Tests for input validation."""

    def test_name_required(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(name=""),
            headers=_auth_header(token),
        )
        assert resp.status_code == 422

    def test_tasks_required(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(tasks=[]),
            headers=_auth_header(token),
        )
        assert resp.status_code == 422

    def test_invalid_task_type(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(tasks=["invalid_task"]),
            headers=_auth_header(token),
        )
        assert resp.status_code == 422

    def test_invalid_time_format(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(schedule_time="25:00"),
            headers=_auth_header(token),
        )
        assert resp.status_code == 422

    def test_weekly_requires_day_of_week(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(frequency="weekly", day_of_week=None),
            headers=_auth_header(token),
        )
        assert resp.status_code == 400

    def test_monthly_requires_day_of_month(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(frequency="monthly", day_of_week=None, day_of_month=None),
            headers=_auth_header(token),
        )
        assert resp.status_code == 400

    def test_custom_requires_interval(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(frequency="custom", day_of_week=None, custom_interval_hours=None),
            headers=_auth_header(token),
        )
        assert resp.status_code == 400

    def test_daily_does_not_require_extra_fields(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(frequency="daily", day_of_week=None),
            headers=_auth_header(token),
        )
        assert resp.status_code == 201


# ── Ownership / Security Tests ────────────────────────────────


class TestScheduleOwnership:
    """Tests for ownership enforcement and cross-account prevention."""

    def test_cross_account_access_denied(self, api_client: TestClient):
        # Register two customers
        _register(api_client, email="user1@example.com", phone="+12025550010")
        _register(api_client, email="user2@example.com", phone="+12025550011")

        token1 = _login(api_client, identifier="user1@example.com").json()["access_token"]
        token2 = _login(api_client, identifier="user2@example.com").json()["access_token"]

        # User 1 creates a schedule
        create_resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token1),
        )
        assert create_resp.status_code == 201
        schedule_id = create_resp.json()["id"]

        # User 2 cannot access it
        resp = api_client.get(
            f"/api/customer/maintenance/schedules/{schedule_id}",
            headers=_auth_header(token2),
        )
        assert resp.status_code == 404

        # User 2 cannot update it
        resp = api_client.put(
            f"/api/customer/maintenance/schedules/{schedule_id}",
            json={"name": "Hacked"},
            headers=_auth_header(token2),
        )
        assert resp.status_code == 404

        # User 2 cannot delete it
        resp = api_client.delete(
            f"/api/customer/maintenance/schedules/{schedule_id}",
            headers=_auth_header(token2),
        )
        assert resp.status_code == 404

        # User 2 cannot disable it
        resp = api_client.patch(
            f"/api/customer/maintenance/schedules/{schedule_id}/disable",
            headers=_auth_header(token2),
        )
        assert resp.status_code == 404

    def test_list_only_returns_own_schedules(self, api_client: TestClient):
        _register(api_client, email="user1@example.com", phone="+12025550020")
        _register(api_client, email="user2@example.com", phone="+12025550021")

        token1 = _login(api_client, identifier="user1@example.com").json()["access_token"]
        token2 = _login(api_client, identifier="user2@example.com").json()["access_token"]

        # User 1 creates 2 schedules
        for i in range(2):
            api_client.post(
                "/api/customer/maintenance/schedules",
                json=_make_schedule_payload(name=f"User1-{i}"),
                headers=_auth_header(token1),
            )

        # User 2 creates 1 schedule
        api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(name="User2-0"),
            headers=_auth_header(token2),
        )

        # User 1 sees only their 2 schedules
        resp = api_client.get(
            "/api/customer/maintenance/schedules",
            headers=_auth_header(token1),
        )
        assert resp.json()["total"] == 2

        # User 2 sees only their 1 schedule
        resp = api_client.get(
            "/api/customer/maintenance/schedules",
            headers=_auth_header(token2),
        )
        assert resp.json()["total"] == 1


# ── Audit Log Tests ───────────────────────────────────────────


class TestScheduleAuditLog:
    """Tests for audit log creation on CRUD operations."""

    def test_create_logs_audit(self, api_client: TestClient, db_session: Session):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token),
        )
        schedule_id = resp.json()["id"]

        logs = db_session.query(AuditLog).filter(
            AuditLog.entity_type == "maintenance_schedule",
            AuditLog.entity_id == schedule_id,
            AuditLog.action == "maintenance_schedule_created",
        ).all()
        assert len(logs) == 1
        assert "created" in logs[0].description.lower()

    def test_delete_logs_audit(self, api_client: TestClient, db_session: Session):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        create_resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token),
        )
        schedule_id = create_resp.json()["id"]

        api_client.delete(
            f"/api/customer/maintenance/schedules/{schedule_id}",
            headers=_auth_header(token),
        )

        logs = db_session.query(AuditLog).filter(
            AuditLog.entity_type == "maintenance_schedule",
            AuditLog.entity_id == schedule_id,
            AuditLog.action == "maintenance_schedule_deleted",
        ).all()
        assert len(logs) == 1


# ── Repository Tests ──────────────────────────────────────────


class TestMaintenanceScheduleRepository:
    """Tests for the repository layer (direct DB operations)."""

    def test_create_and_get(self, db_session: Session):
        customer = _seed_customer(db_session)
        repo = MaintenanceScheduleRepository(db_session)

        schedule = repo.create(
            customer_id=customer.id,
            name="Test Schedule",
            enabled=True,
            frequency="daily",
            timezone="UTC",
            schedule_time="02:00",
            tasks=["junk_cleaning"],
        )
        db_session.commit()

        fetched = repo.get_by_id(schedule.id)
        assert fetched is not None
        assert fetched.name == "Test Schedule"
        assert fetched.frequency == "daily"

    def test_list_by_customer(self, db_session: Session):
        customer = _seed_customer(db_session)
        customer2 = _seed_customer(db_session, email="other@example.com", phone="+12025550099")
        repo = MaintenanceScheduleRepository(db_session)

        repo.create(customer_id=customer.id, name="S1", enabled=True, frequency="daily", timezone="UTC", schedule_time="01:00", tasks=["temp_files"])
        repo.create(customer_id=customer.id, name="S2", enabled=True, frequency="daily", timezone="UTC", schedule_time="02:00", tasks=["temp_files"])
        repo.create(customer_id=customer2.id, name="S3", enabled=True, frequency="daily", timezone="UTC", schedule_time="03:00", tasks=["temp_files"])
        db_session.commit()

        schedules = repo.list_by_customer(customer.id)
        assert len(schedules) == 2
        assert all(s.customer_id == customer.id for s in schedules)

    def test_count_by_customer(self, db_session: Session):
        customer = _seed_customer(db_session)
        repo = MaintenanceScheduleRepository(db_session)

        repo.create(customer_id=customer.id, name="S1", enabled=True, frequency="daily", timezone="UTC", schedule_time="01:00", tasks=["temp_files"])
        repo.create(customer_id=customer.id, name="S2", enabled=True, frequency="daily", timezone="UTC", schedule_time="02:00", tasks=["temp_files"])
        db_session.commit()

        assert repo.count_by_customer(customer.id) == 2

    def test_delete(self, db_session: Session):
        customer = _seed_customer(db_session)
        repo = MaintenanceScheduleRepository(db_session)

        schedule = repo.create(
            customer_id=customer.id, name="To Delete", enabled=True,
            frequency="daily", timezone="UTC", schedule_time="01:00", tasks=["temp_files"],
        )
        db_session.commit()

        repo.delete(schedule)
        db_session.commit()

        assert repo.get_by_id(schedule.id) is None


# ── Service Tests ─────────────────────────────────────────────


class TestMaintenanceScheduleService:
    """Tests for the service layer (business rules)."""

    def test_create_schedule_service(self, db_session: Session):
        customer = _seed_customer(db_session)
        service = MaintenanceScheduleService(db_session)

        data = ScheduleCreate(
            name="Service Test",
            frequency="daily",
            timezone="UTC",
            schedule_time="04:00",
            tasks=["junk_cleaning", "temp_files"],
        )
        schedule = service.create_schedule(customer.id, data)
        assert schedule.id is not None
        assert schedule.name == "Service Test"
        assert schedule.tasks == ["junk_cleaning", "temp_files"]

    def test_update_schedule_service(self, db_session: Session):
        customer = _seed_customer(db_session)
        service = MaintenanceScheduleService(db_session)

        data = ScheduleCreate(
            name="Original",
            frequency="daily",
            timezone="UTC",
            schedule_time="04:00",
            tasks=["junk_cleaning"],
        )
        schedule = service.create_schedule(customer.id, data)

        update = ScheduleUpdate(name="Renamed", enabled=False)
        updated = service.update_schedule(schedule.id, customer.id, update)
        assert updated is not None
        assert updated.name == "Renamed"
        assert updated.enabled is False

    def test_delete_schedule_service(self, db_session: Session):
        customer = _seed_customer(db_session)
        service = MaintenanceScheduleService(db_session)

        data = ScheduleCreate(
            name="To Delete",
            frequency="daily",
            timezone="UTC",
            schedule_time="04:00",
            tasks=["junk_cleaning"],
        )
        schedule = service.create_schedule(customer.id, data)

        assert service.delete_schedule(schedule.id, customer.id) is True
        assert service.get_schedule(schedule.id, customer.id) is None

    def test_toggle_schedule_service(self, db_session: Session):
        customer = _seed_customer(db_session)
        service = MaintenanceScheduleService(db_session)

        data = ScheduleCreate(
            name="Toggle Test",
            frequency="daily",
            timezone="UTC",
            schedule_time="04:00",
            tasks=["junk_cleaning"],
        )
        schedule = service.create_schedule(customer.id, data)

        disabled = service.toggle_schedule(schedule.id, customer.id, enabled=False)
        assert disabled is not None
        assert disabled.enabled is False

        enabled = service.toggle_schedule(schedule.id, customer.id, enabled=True)
        assert enabled is not None
        assert enabled.enabled is True


# ── Regression Tests ──────────────────────────────────────────


class TestMaintenanceRegression:
    """Regression tests ensuring existing functionality is unaffected."""

    def test_customer_auth_still_works(self, api_client: TestClient):
        """Customer registration and login should work as before."""
        resp = _register(api_client, email="regression@example.com", phone="+12025550030")
        assert resp.status_code == 201

        resp = _login(api_client, identifier="regression@example.com")
        assert resp.status_code == 200
        assert "access_token" in resp.json()

    def test_dashboard_still_works(self, api_client: TestClient):
        """Customer dashboard should work as before."""
        _register(api_client, email="dash@example.com", phone="+12025550040")
        token = _login(api_client, identifier="dash@example.com").json()["access_token"]

        resp = api_client.get(
            "/api/customer/dashboard",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200

    def test_maintenance_schedule_model_registered(self, db_session: Session):
        """The MaintenanceSchedule model should be queryable."""
        from app.database.connection import Base
        assert "maintenance_schedules" in Base.metadata.tables
