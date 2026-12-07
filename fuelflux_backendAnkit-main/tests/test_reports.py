from datetime import datetime, timedelta, timezone
import pytest
from httpx import AsyncClient, ASGITransport

from main import app
from src.core.config import settings
from src.core.security import create_access_token, hash_password
from src.db.models.attendant import Attendant
from src.db.models.hydrotesting import CngAsset, CngVehicle, HydrotestRecord, HydrotestVerification
from src.db.models.pump import Pump
from src.db.models.subscription import PumpSubscription, SubscriptionPlan
from src.db.models.transaction import Transaction
from src.db.models.user import User


@pytest.mark.asyncio
async def test_reports_idor_real_aggregations_and_hydrotesting_export(monkeypatch):
    monkeypatch.setattr(settings, "HYDROTESTING_LAUNCHED", True)
    owner = User(
        full_name="Report Owner",
        email="rep_owner@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    stranger = User(
        full_name="Other Owner",
        email="rep_stranger@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await stranger.insert()

    pump = Pump(
        owner_id=owner.id,
        name="Highway CNG Hub",
        address="NH-48, Vadodara",
        pump_type="petrol_cng",
        fuel_types="petrol, diesel, cng",
    )
    await pump.insert()

    analytics_plan = SubscriptionPlan(
        slug="bundle",
        name="Complete FuelFlux Bundle",
        price_monthly=14000.0,
        price_annual=151200.0,
        feature_sales=True,
        feature_analytics=True,
        feature_hydrotesting=True,
    )
    await analytics_plan.insert()
    await PumpSubscription(
        pump_id=pump.id,
        plan_id=analytics_plan.id,
        owner_id=owner.id,
        billing_cycle="monthly",
        status="active",
        start_date=datetime.now(timezone.utc),
        end_date=datetime.now(timezone.utc) + timedelta(days=365),
    ).insert()

    att = Attendant(
        pump_id=pump.id,
        name="Ramesh ShiftLead",
        phone="+919876500111",
        employee_id="EMP-REP-01",
        hashed_password=hash_password("Pass1234!"),
    )
    await att.insert()

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    await Transaction(
        pump_id=pump.id,
        attendant_id=att.id,
        vehicle_plate="GJ06AB1234",
        volume=40.0,
        amount=4000.0,
        payment_mode="upi",
        event_type="nozzle_sale",
        category="CNG",
        timestamp=now_utc,
        created_at=now_utc,
    ).insert()

    veh = CngVehicle(
        pump_id=pump.id,
        plate_number="GJ06AB1234",
        plate_number_normalized="GJ06AB1234",
        vehicle_category="CNG_CAR",
    )
    await veh.insert()
    asset = CngAsset(pump_id=pump.id, vehicle_id=veh.id, asset_code="CYL-REP-01", asset_type="CNG_CYLINDER")
    await asset.insert()
    await HydrotestRecord(
        pump_id=pump.id,
        asset_id=asset.id,
        vehicle_id=veh.id,
        test_date="2025-01-15",
        next_due_date="2028-01-15",
        performed_by="PESO Certified Test Lab",
        result="PASS",
        certificate_reference="PESO-REAL-777",
    ).insert()
    await HydrotestVerification(
        pump_id=pump.id,
        source="MANUAL_LOOKUP",
        detected_plate="GJ06AB1234",
        normalized_plate="GJ06AB1234",
        vehicle_id=veh.id,
        vehicle_plate="GJ06AB1234",
        decision="DISPENSING_ALLOWED",
        hydrotest_status="VALID",
        fueling_eligibility="ELIGIBLE",
        explanation="Valid hydrotest certificate verified.",
    ).insert()

    owner_hdr = {"Authorization": f"Bearer {create_access_token({'sub': owner.email, 'role': 'pump_owner', 'scope': 'pump_owner'})}"}
    stranger_hdr = {"Authorization": f"Bearer {create_access_token({'sub': stranger.email, 'role': 'pump_owner', 'scope': 'pump_owner'})}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. IDOR check on /monthly (previously unauthenticated/unguarded demo endpoint)
        idor_monthly = await client.get(f"/api/v1/reports/monthly?pump_id={pump.id}", headers=stranger_hdr)
        assert idor_monthly.status_code == 403

        # 2. Real /monthly aggregation (not hardcoded 245000.50!)
        ok_monthly = await client.get(f"/api/v1/reports/monthly?pump_id={pump.id}", headers=owner_hdr)
        assert ok_monthly.status_code == 200
        mdata = ok_monthly.json()
        assert mdata["total_amount"] == 4000.0
        assert mdata["total_volume"] == 40.0
        assert mdata["payment_breakdown"]["upi"] == 4000.0

        # 3. Real /daily aggregation (no "Coming soon")
        ok_daily = await client.get(f"/api/v1/reports/daily?pump_id={pump.id}", headers=owner_hdr)
        assert ok_daily.status_code == 200
        ddata = ok_daily.json()
        assert ddata["total_sales"] == 1
        assert isinstance(ddata["top_attendants"], list)
        assert ddata["top_attendants"][0]["name"] == "Ramesh ShiftLead"
        assert isinstance(ddata["peak_hours"], list) and len(ddata["peak_hours"]) == 1

        # 4. /summary includes Hydrotesting summary
        sum_res = await client.get(f"/api/v1/reports/summary?pump_id={pump.id}&date_range=7days", headers=owner_hdr)
        assert sum_res.status_code == 200
        sdata = sum_res.json()
        assert sdata["total_sales"] == 4000.0
        assert sdata["hydrotesting_summary"]["compliant_cylinders"] == 1
        assert sdata["hydrotesting_summary"]["allowed_verifications"] == 1

        # 5. Compliance & Hydrotesting exports contain real PESO-REAL-777 & zero hardcoded PESO-HYD-001
        csv_res = await client.get(
            f"/api/v1/reports/export?pump_id={pump.id}&report_type=compliance&date_range=7days&format=csv",
            headers=owner_hdr,
        )
        assert csv_res.status_code == 200
        csv_text = csv_res.content.decode("utf-8")
        assert "PESO-REAL-777" in csv_text
        assert "PESO-HYD-001" not in csv_text

        xlsx_res = await client.get(
            f"/api/v1/reports/export?pump_id={pump.id}&report_type=hydrotesting&date_range=7days&format=xlsx",
            headers=owner_hdr,
        )
        assert xlsx_res.status_code == 200
        assert xlsx_res.content.startswith(b"PK")

        pdf_res = await client.get(
            f"/api/v1/reports/export?pump_id={pump.id}&report_type=hydrotesting&date_range=7days&format=pdf",
            headers=owner_hdr,
        )
        assert pdf_res.status_code == 200
        assert pdf_res.content.startswith(b"%PDF")
