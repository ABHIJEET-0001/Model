from datetime import date, datetime, timedelta
import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from main import app
from src.core.security import create_access_token, hash_password
from src.db.models.attendance import AttendanceRecord
from src.db.models.attendant import Attendant
from src.db.models.audit_log import AuditLog
from src.db.models.monitoring import EmployeeWarning, MonitoringIncident, MonitoringState
from src.db.models.pump import Pump
from src.db.models.user import User


async def _seed_pump_and_staff():
    owner = User(
        email="owner_mon@fuelflux.com",
        full_name="Pump Owner",
        hashed_password=hash_password("Pass@1234"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    other_owner = User(
        email="other_mon@fuelflux.com",
        full_name="Other Owner",
        hashed_password=hash_password("Pass@1234"),
        roles=["pump_owner"],
        is_active=True,
    )
    await other_owner.insert()

    admin = User(
        email="admin_mon@fuelflux.com",
        full_name="Platform Admin",
        hashed_password=hash_password("Pass@1234"),
        roles=["admin", "superadmin"],
        is_active=True,
    )
    await admin.insert()

    pump = Pump(
        name="Alpha Fuel Station",
        address="NH-8, Ajmer",
        owner_id=owner.id,
        latitude=26.4500,
        longitude=74.6400,
        allowed_geofence_radius=50.0,
        status="active",
    )
    await pump.insert()

    attendant = Attendant(
        pump_id=pump.id,
        name="Ravi Kumar",
        phone="9998887771",
        employee_id="FF-101",
        designation="Attendant",
        shift="Morning",
        hashed_password=hash_password("Emp@1234"),
        is_active=True,
    )
    await attendant.insert()

    owner_token = create_access_token({"sub": owner.email, "roles": owner.roles})
    other_token = create_access_token({"sub": other_owner.email, "roles": other_owner.roles})
    admin_token = create_access_token({"sub": admin.email, "roles": admin.roles})
    att_token = create_access_token({"sub": str(attendant.id), "scope": "attendant", "pump_id": str(pump.id)})
    return pump, attendant, owner_token, other_token, admin_token, att_token


@pytest.fixture(autouse=True)
def _fallback_when_service_offline(monkeypatch):
    """Simulate port-8000 service being offline without intercepting ASGITransport test calls."""
    orig_post = httpx.AsyncClient.post
    orig_get = httpx.AsyncClient.get

    async def _guarded_post(self, url, *args, **kwargs):
        if ":8000" in str(url):
            raise httpx.ConnectError("monitoring service offline in unit test")
        return await orig_post(self, url, *args, **kwargs)

    async def _guarded_get(self, url, *args, **kwargs):
        if ":8000" in str(url):
            raise httpx.ConnectError("monitoring service offline in unit test")
        return await orig_get(self, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", _guarded_post)
    monkeypatch.setattr(httpx.AsyncClient, "get", _guarded_get)


async def test_five_minute_rule_and_no_duplicate_warning():
    _, attendant, owner_token, _, _, _ = await _seed_pump_and_staff()
    headers = {"Authorization": f"Bearer {owner_token}"}
    base = datetime(2026, 6, 1, 9, 0, 0)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Outside at t=0 -> watching (no warning yet)
        r1 = await client.post("/api/v1/monitoring/location", headers=headers, json={
            "attendant_id": str(attendant.id), "distance_m": 150, "gps_accuracy": 8,
            "timestamp": base.isoformat(),
        })
        assert r1.status_code == 200
        assert r1.json()["result"]["decision"]["action"] == "watching"

        # 2. Outside at t=+3m -> still watching (< 5 min)
        r2 = await client.post("/api/v1/monitoring/location", headers=headers, json={
            "attendant_id": str(attendant.id), "distance_m": 150, "gps_accuracy": 8,
            "timestamp": (base + timedelta(minutes=3)).isoformat(),
        })
        assert r2.json()["result"]["decision"]["action"] == "watching"

        # 3. Outside at t=+5m -> Warning 1
        r3 = await client.post("/api/v1/monitoring/location", headers=headers, json={
            "attendant_id": str(attendant.id), "distance_m": 150, "gps_accuracy": 8,
            "timestamp": (base + timedelta(minutes=5)).isoformat(),
        })
        assert r3.json()["result"]["decision"]["action"] == "warning"
        assert r3.json()["result"]["decision"]["warning_level"] == 1

        # 4. Still outside in same continuous exit at t=+9m -> no duplicate warning
        r4 = await client.post("/api/v1/monitoring/location", headers=headers, json={
            "attendant_id": str(attendant.id), "distance_m": 150, "gps_accuracy": 8,
            "timestamp": (base + timedelta(minutes=9)).isoformat(),
        })
        assert r4.json()["result"]["decision"]["action"] == "duplicate_ignored"

    active_warnings = await EmployeeWarning.find(
        EmployeeWarning.attendant_id == attendant.id,
        EmployeeWarning.status == "active",
    ).to_list()
    assert len(active_warnings) == 1


async def test_two_warnings_then_absent_and_manager_reversal():
    _, attendant, owner_token, _, _, _ = await _seed_pump_and_staff()
    headers = {"Authorization": f"Bearer {owner_token}"}
    base = datetime(2026, 6, 1, 10, 0, 0)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for idx, offset in enumerate([0, 15, 30]):
            t_out = base + timedelta(minutes=offset)
            await client.post("/api/v1/monitoring/location", headers=headers, json={
                "attendant_id": str(attendant.id), "distance_m": 180, "gps_accuracy": 10,
                "timestamp": t_out.isoformat(),
            })
            res = await client.post("/api/v1/monitoring/location", headers=headers, json={
                "attendant_id": str(attendant.id), "distance_m": 180, "gps_accuracy": 10,
                "timestamp": (t_out + timedelta(minutes=6)).isoformat(),
            })
            decision = res.json()["result"]["decision"]
            if idx < 2:
                assert decision["action"] == "warning"
                assert decision["warning_level"] == idx + 1
                # Return inside to close incident before next exit
                await client.post("/api/v1/monitoring/location", headers=headers, json={
                    "attendant_id": str(attendant.id), "distance_m": 10, "gps_accuracy": 10,
                    "timestamp": (t_out + timedelta(minutes=8)).isoformat(),
                })
            else:
                assert decision["action"] == "absent"
                absent_inc_id = decision["incident_id"]

        att_res = await client.get(f"/api/v1/monitoring/employee/{attendant.id}/attendance", headers=headers)
        active_recs = [r for r in att_res.json()["records"] if not r["superseded"]]
        assert active_recs[0]["status"] == "ABSENT"

        # Manager approves exception -> reverses absence and keeps audit trail
        rev = await client.post(f"/api/v1/monitoring/employee/{attendant.id}/review", headers=headers, json={
            "incident_id": absent_inc_id,
            "decision": "approve_exception",
            "note": "Delivery errand approved",
        })
        assert rev.status_code == 200

        att_after = await client.get(f"/api/v1/monitoring/employee/{attendant.id}/attendance", headers=headers)
        recs = att_after.json()["records"]
        active_after = [r for r in recs if not r["superseded"]]
        superseded_after = [r for r in recs if r["superseded"]]
        assert active_after[0]["status"] == "REVERSED_BY_MANAGER"
        assert len(superseded_after) >= 1


async def test_weak_gps_ignored_and_break_exempt():
    _, attendant, owner_token, _, _, _ = await _seed_pump_and_staff()
    headers = {"Authorization": f"Bearer {owner_token}"}
    base = datetime(2026, 6, 1, 11, 0, 0)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Weak GPS (>50 m accuracy) must not count or mark present
        weak = await client.post("/api/v1/monitoring/location", headers=headers, json={
            "attendant_id": str(attendant.id), "distance_m": 500, "gps_accuracy": 85,
            "timestamp": base.isoformat(),
        })
        assert weak.status_code == 200
        assert weak.json()["result"]["decision"]["action"] == "unreliable_ignored"
        assert weak.json()["result"]["service_fallback"] is True

        st = await MonitoringState.find_one(MonitoringState.attendant_id == attendant.id)
        assert st.outside_since is None
        assert len(await AttendanceRecord.find(AttendanceRecord.attendant_id == attendant.id).to_list()) == 0

        # Authorised break exempts 5+ min outside
        await client.post(f"/api/v1/monitoring/employee/{attendant.id}/break", headers=headers, json={"minutes": 30})
        await client.post("/api/v1/monitoring/location", headers=headers, json={
            "attendant_id": str(attendant.id), "distance_m": 200, "gps_accuracy": 8,
            "timestamp": datetime.now().isoformat(),
        })
        br_res = await client.post("/api/v1/monitoring/location", headers=headers, json={
            "attendant_id": str(attendant.id), "distance_m": 200, "gps_accuracy": 8,
            "timestamp": (datetime.now() + timedelta(minutes=7)).isoformat(),
        })
        assert br_res.json()["result"]["decision"]["action"] == "authorised_break"


async def test_role_permissions_and_admin_attendance_override():
    _, attendant, owner_token, other_token, admin_token, att_token = await _seed_pump_and_staff()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Attendant token rejected on manager/admin endpoints
        r_att = await client.get("/api/v1/monitoring/summary", headers={"Authorization": f"Bearer {att_token}"})
        assert r_att.status_code == 401

        # Other pump owner cannot access this attendant
        r_other = await client.get(
            f"/api/v1/monitoring/employee/{attendant.id}/warnings",
            headers={"Authorization": f"Bearer {other_token}"},
        )
        assert r_other.status_code == 404

        # Pump owner cannot call admin-only attendance override
        r_owner_admin = await client.post(
            f"/api/v1/monitoring/admin/attendance/{attendant.id}",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"date": "2026-05-15", "status": "Absent", "note": "No show"},
        )
        assert r_owner_admin.status_code == 403

        # Admin can mark any date and audit history is kept
        r_adm1 = await client.post(
            f"/api/v1/monitoring/admin/attendance/{attendant.id}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"date": "2026-05-15", "status": "Absent", "note": "Initial admin mark"},
        )
        assert r_adm1.status_code == 200

        r_adm2 = await client.post(
            f"/api/v1/monitoring/admin/attendance/{attendant.id}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"date": "2026-05-15", "status": "Present", "note": "Corrected after verification"},
        )
        assert r_adm2.status_code == 200

        recs = await AttendanceRecord.find(
            AttendanceRecord.attendant_id == attendant.id,
            AttendanceRecord.date == date(2026, 5, 15),
        ).to_list()
        assert len(recs) == 2
        assert sum(1 for r in recs if r.superseded) == 1
        assert sum(1 for r in recs if not r.superseded and r.status == "Present") == 1
        assert len(await AuditLog.find(AuditLog.target_id == str(attendant.id)).to_list()) == 2
