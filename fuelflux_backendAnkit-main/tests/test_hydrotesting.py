import pytest
from httpx import AsyncClient, ASGITransport

from datetime import datetime, timedelta, timezone
from main import app
from src.core.config import settings
from src.core.security import create_access_token, hash_password
from src.db.models.pump import Pump
from src.db.models.subscription import PumpSubscription, SubscriptionPlan
from src.db.models.user import User
from src.services.hydrotesting_domain import (
    asset_status,
    decision_for_assets,
    normalize_plate,
    validate_plate,
)
from src.services.hydrotesting_service import seed_hydrotesting_data_for_pump


def test_hydrotesting_domain_rules():
    assert normalize_plate("gj-01 ab 1234") == "GJ01AB1234"
    ok, norm, _ = validate_plate("RJ14-CV-0002")
    assert ok is True and norm == "RJ14CV0002"
    assert asset_status(None) == "NO_RECORD"
    assert asset_status({"result": "FAIL", "next_due_date": "2030-01-01"}, today="2026-11-29") == "FAILED"
    assert asset_status({"result": "PASS", "next_due_date": "2026-11-01"}, today="2026-11-29") == "OVERDUE"
    assert asset_status({"result": "PASS", "next_due_date": "2026-12-10"}, today="2026-11-29") == "DUE_SOON"
    assert asset_status({"result": "PASS", "next_due_date": "2028-01-01"}, today="2026-11-29") == "VALID"

    dec_ok, _ = decision_for_assets(["VALID"], 0.90)
    assert dec_ok == "DISPENSING_ALLOWED"
    dec_fail, _ = decision_for_assets(["FAILED"], 0.99)
    assert dec_fail == "DO_NOT_DISPENSE_FAILED"
    dec_low, _ = decision_for_assets(["VALID"], 0.40)
    assert dec_low == "HOLD_LOW_OCR_CONFIDENCE"


@pytest.mark.asyncio
async def test_hydrotesting_api_end_to_end_and_idor(monkeypatch):
    # Retained implementation is exercised explicitly in launched mode.
    monkeypatch.setattr(settings, "HYDROTESTING_LAUNCHED", True)
    owner = User(
        email="hydro.owner@fuelflux.com",
        full_name="Hydro Owner",
        hashed_password=hash_password("Pass@1234"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    other_owner = User(
        email="other.owner@fuelflux.com",
        full_name="Other Owner",
        hashed_password=hash_password("Pass@1234"),
        roles=["pump_owner"],
        is_active=True,
    )
    await other_owner.insert()

    pump = Pump(
        name="CNG Hydro Station",
        address="Plot 10",
        city="Ahmedabad",
        state="Gujarat",
        pincode="380054",
        contact_number="+919876543210",
        status="approved",
        owner_id=owner.id,
        is_active=True,
    )
    await pump.insert()
    await seed_hydrotesting_data_for_pump(pump.id)

    bundle_plan = SubscriptionPlan(
        slug="bundle",
        name="Complete FuelFlux Bundle",
        price_monthly=14000.0,
        price_annual=151200.0,
        feature_sales=True,
        feature_inventory=True,
        feature_crm=True,
        feature_udhaar=True,
        feature_analytics=True,
        feature_accounting=True,
        feature_logistic=True,
        feature_multi_pump=True,
        feature_hydrotesting=True,
    )
    await bundle_plan.insert()
    await PumpSubscription(
        pump_id=pump.id,
        plan_id=bundle_plan.id,
        owner_id=owner.id,
        billing_cycle="monthly",
        status="active",
        start_date=datetime.now(timezone.utc),
        end_date=datetime.now(timezone.utc) + timedelta(days=365),
    ).insert()

    owner_tok = create_access_token({"sub": owner.email, "roles": owner.roles})
    other_tok = create_access_token({"sub": other_owner.email, "roles": other_owner.roles})
    pid = str(pump.id)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Summary reflects seeded statuses
        r_sum = await client.get(f"/api/v1/hydrotesting/summary?pump_id={pid}", headers={"Authorization": f"Bearer {owner_tok}"})
        assert r_sum.status_code == 200
        s = r_sum.json()
        assert s["totalAssets"] == 8
        assert s["valid"] >= 1 and s["failed"] >= 1 and s["overdue"] >= 1 and s["dueSoon"] >= 1

        # 2. IDOR: another owner cannot read or write this station's hydrotests
        r_idor = await client.get(f"/api/v1/hydrotesting/summary?pump_id={pid}", headers={"Authorization": f"Bearer {other_tok}"})
        assert r_idor.status_code == 403

        # 3. Legacy /check now accepts ObjectId string pump_id & applies real compliance rules
        r_chk_pass = await client.post(
            "/api/v1/hydrotesting/check",
            json={"pump_id": pid, "vehicle_plate": "RJ14CV0002", "confidence": 0.95},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert r_chk_pass.status_code == 200
        assert r_chk_pass.json()["decision"] == "DISPENSING_ALLOWED"
        assert r_chk_pass.json()["status"] == "passed"

        r_chk_fail = await client.post(
            "/api/v1/hydrotesting/check",
            json={"pump_id": pid, "vehicle_plate": "HR26CE7674", "confidence": 0.95},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert r_chk_fail.status_code == 200
        assert r_chk_fail.json()["decision"] == "DO_NOT_DISPENSE_FAILED"
        assert r_chk_fail.json()["status"] == "failed"

        # 4. Create vehicle, asset, reject invalid dates (400), reject duplicate cert (409)
        rv = await client.post(
            "/api/v1/hydrotesting/vehicles",
            json={"pump_id": pid, "plateNumber": "GJ01ZZ9999", "make": "Tata", "model": "Tiago CNG", "ownerName": "Test Driver"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert rv.status_code == 201
        vid = rv.json()["id"]

        ra = await client.post(
            "/api/v1/hydrotesting/assets",
            json={"pump_id": pid, "vehicleId": vid, "assetCode": "CNG-CYL-NEW-99", "assetType": "CNG_CYLINDER", "serialNumber": "SN-999"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert ra.status_code == 201
        aid = ra.json()["id"]

        # nextDueDate before testDate -> 400
        r_bad_dt = await client.post(
            "/api/v1/hydrotesting/records",
            json={"pump_id": pid, "assetId": aid, "testDate": "2026-05-10", "nextDueDate": "2025-05-10", "performedBy": "Lab A", "result": "PASS"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert r_bad_dt.status_code == 400

        # Valid record creation -> 201, duplicate certificate -> 409
        r_rec = await client.post(
            "/api/v1/hydrotesting/records",
            json={
                "pump_id": pid,
                "assetId": aid,
                "testDate": "2026-05-10",
                "nextDueDate": "2029-05-10",
                "performedBy": "PESO Test Lab",
                "result": "PASS",
                "certificateReference": "CERT-UNIQUE-99",
            },
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert r_rec.status_code == 201
        rec_id = r_rec.json()["id"]

        r_dup = await client.post(
            "/api/v1/hydrotesting/records",
            json={
                "pump_id": pid,
                "assetId": aid,
                "testDate": "2026-05-10",
                "nextDueDate": "2029-05-10",
                "performedBy": "PESO Test Lab",
                "result": "PASS",
                "certificateReference": "CERT-UNIQUE-99",
            },
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert r_dup.status_code == 409

        # PATCH record updates result cleanly
        r_upd = await client.patch(
            f"/api/v1/hydrotesting/records/{rec_id}?pump_id={pid}",
            json={"notes": "Updated inspection notes"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert r_upd.status_code == 200
        assert r_upd.json()["notes"] == "Updated inspection notes"
