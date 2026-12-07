from datetime import datetime, timedelta, timezone
import pytest
from httpx import AsyncClient, ASGITransport

from main import app
from src.core.security import create_access_token, hash_password
from src.db.models.pump import Pump
from src.db.models.investor import InvestorPortfolio
from src.db.models.sales import PaymentMode, SaleLog
from src.db.models.subscription import PumpSubscription, SubscriptionPlan
from src.db.models.support import SupportTicket
from src.db.models.user import User


@pytest.mark.asyncio
async def test_investor_live_aggregations_and_public_support_and_aliases():
    owner = User(
        full_name="Pump Owner",
        email="inv_real_owner@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    investor = User(
        full_name="Seed Investor",
        email="investor_live@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["investor"],
        is_active=True,
    )
    await investor.insert()

    pump = Pump(
        owner_id=owner.id,
        name="Real Alpha Station",
        address="SG Highway, Ahmedabad",
        pump_type="petrol_cng",
        fuel_types="petrol, diesel, cng",
        is_active=True,
        status="approved",
    )
    await pump.insert()
    await InvestorPortfolio(
        investor_id=investor.id,
        name="Seed Investor Portfolio",
        pump_ids=[pump.id],
        updated_by=investor.id,
    ).insert()

    plan = SubscriptionPlan(
        slug="core",
        name="Core Station Suite",
        price_monthly=6000.0,
        price_annual=64800.0,
        feature_sales=True,
        feature_analytics=True,
    )
    await plan.insert()
    await PumpSubscription(
        pump_id=pump.id,
        plan_id=plan.id,
        owner_id=owner.id,
        billing_cycle="monthly",
        status="active",
        start_date=datetime.now(timezone.utc),
        end_date=datetime.now(timezone.utc) + timedelta(days=30),
    ).insert()

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    await SaleLog(
        pump_id=pump.id,
        item_name="Petrol",
        rate=95.0,
        quantity=100.0,
        amount=9500.0,
        payment_mode=PaymentMode.upi,
        timestamp=now_utc,
    ).insert()

    inv_hdr = {"Authorization": f"Bearer {create_access_token({'sub': investor.email, 'role': 'investor', 'scope': 'investor'})}"}
    owner_hdr = {"Authorization": f"Bearer {create_access_token({'sub': owner.email, 'role': 'pump_owner', 'scope': 'pump_owner'})}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Investor dashboard reflects only assigned portfolio data
        dash = await client.get("/api/v1/investor/dashboard", headers=inv_hdr)
        assert dash.status_code == 200
        d = dash.json()
        assert d["platform_stats"]["total_pumps"] == 1
        assert d["portfolio"]["name"] == "Seed Investor Portfolio"
        assert d["platform_stats"]["monthly_revenue"] == 9500.0
        assert d["top_performing_pumps"][0]["name"] == "Real Alpha Station"
        assert d["top_performing_pumps"][0]["sales"] == 9500.0

        # 2. All-pumps summary returns real aggregated stations
        all_p = await client.get("/api/v1/investor/all-pumps", headers=inv_hdr)
        assert all_p.status_code == 200
        assert all_p.json()["monthly_revenue"] == 9500.0

        # 3. Public support ticket submission works unauthenticated & persists
        sup = await client.post(
            "/api/v1/support/tickets",
            json={
                "name": "Enterprise Prospect",
                "email": "cto@fleetcorp.in",
                "category": "Enterprise Sales",
                "message": "Need quote for 12 CNG highway stations + ANPR hardware.",
            },
        )
        assert sup.status_code == 201
        assert sup.json()["data"]["priority"] == "high"
        assert sup.json()["data"]["reference"].startswith("FF-TKT-")
        assert await SupportTicket.find().count() == 1

        # 4. /api/v1/pumps without trailing slash returns 200 (no 307)
        pumps_res = await client.get("/api/v1/pumps")
        assert pumps_res.status_code == 200
        assert len(pumps_res.json()) == 1

        # 5. GET /api/v1/sales/rates works cleanly
        rates_res = await client.get(f"/api/v1/sales/rates?pump_id={pump.id}", headers=owner_hdr)
        assert rates_res.status_code == 200
        assert len(rates_res.json()["rates"]) >= 1
