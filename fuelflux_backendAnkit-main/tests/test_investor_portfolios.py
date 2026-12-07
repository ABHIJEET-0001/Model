from datetime import datetime, timezone
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from main import app
from src.core.security import create_access_token
from src.db.models.investor import InvestorPortfolio, InvestorReport
from src.db.models.pump import Pump
from src.db.models.sales import PaymentMode, SaleLog
from src.db.models.transaction import Transaction
from src.db.models.user import User


def _headers(user: User) -> dict[str, str]:
    token = create_access_token(
        {"sub": user.email, "role": user.roles[0], "scope": "user"}
    )
    return {"Authorization": f"Bearer {token}"}


async def _create_user(role: str) -> User:
    user = User(
        email=f"{role}-{uuid4().hex}@fuelflux.com",
        hashed_password="unused",
        roles=[role],
        is_active=True,
    )
    await user.insert()
    return user


@pytest.mark.asyncio
async def test_investor_portfolio_and_reports_are_scoped_to_assigned_pumps():
    investor_a = await _create_user("investor")
    investor_b = await _create_user("investor")
    unassigned_investor = await _create_user("investor")
    owner = await _create_user("pump_owner")
    pump_a = Pump(
        owner_id=owner.id,
        name="Assigned Station",
        address="Station A",
        status="approved",
        is_active=True,
    )
    pump_b = Pump(
        owner_id=owner.id,
        name="Private Station",
        address="Station B",
        status="approved",
        is_active=True,
    )
    await pump_a.insert()
    await pump_b.insert()
    await InvestorPortfolio(
        investor_id=investor_a.id,
        name="Investor A Portfolio",
        pump_ids=[pump_a.id],
        updated_by=owner.id,
    ).insert()
    await InvestorPortfolio(
        investor_id=investor_b.id,
        name="Investor B Portfolio",
        pump_ids=[pump_b.id],
        updated_by=owner.id,
    ).insert()
    timestamp = datetime.now(timezone.utc).replace(tzinfo=None)
    await SaleLog(
        pump_id=pump_a.id,
        item_name="Petrol",
        rate=125,
        quantity=100,
        amount=12500,
        payment_mode=PaymentMode.cash,
        timestamp=timestamp,
    ).insert()
    await SaleLog(
        pump_id=pump_b.id,
        item_name="Diesel",
        rate=150,
        quantity=300,
        amount=45000,
        payment_mode=PaymentMode.cash,
        timestamp=timestamp,
    ).insert()
    await Transaction(
        pump_id=pump_a.id,
        volume=1000,
        amount=999999,
        event_type="nozzle_sale",
        timestamp=timestamp,
    ).insert()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/investor/portfolio", headers=_headers(investor_a))
        assert response.status_code == 200
        data = response.json()
        assert data["portfolio"]["name"] == "Investor A Portfolio"
        assert data["summary"]["revenue_last_30_days"] == 12500
        assert [pump["name"] for pump in data["pumps"]] == ["Assigned Station"]
        assert "revenue_by_month_pump" not in data

        unassigned_response = await client.get(
            "/api/v1/investor/portfolio",
            headers=_headers(unassigned_investor),
        )
        assert unassigned_response.status_code == 200
        assert unassigned_response.json()["pumps"] == []
        assert unassigned_response.json()["summary"]["revenue_last_30_days"] == 0

        report_response = await client.post(
            "/api/v1/investor/reports",
            headers=_headers(investor_a),
            json={"name": "Investor A Revenue", "category": "revenue"},
        )
        assert report_response.status_code == 201
        report = report_response.json()
        assert report["status"] == "available"
        assert report["file_size_bytes"] > 0
        assert await InvestorReport.count() == 1

        download = await client.get(
            f"/api/v1/investor/reports/{report['id']}/download",
            headers=_headers(investor_a),
        )
        assert download.status_code == 200
        assert "Assigned Station" in download.text
        assert "Private Station" not in download.text

        other_reports = await client.get("/api/v1/investor/reports", headers=_headers(investor_b))
        assert other_reports.status_code == 200
        assert other_reports.json() == []

        denied_download = await client.get(
            f"/api/v1/investor/reports/{report['id']}/download",
            headers=_headers(investor_b),
        )
        assert denied_download.status_code == 404

        portfolio = await InvestorPortfolio.find_one(
            InvestorPortfolio.investor_id == investor_a.id
        )
        portfolio.pump_ids = []
        await portfolio.save()
        revoked_reports = await client.get(
            "/api/v1/investor/reports",
            headers=_headers(investor_a),
        )
        assert revoked_reports.status_code == 200
        assert revoked_reports.json() == []
        revoked_download = await client.get(
            f"/api/v1/investor/reports/{report['id']}/download",
            headers=_headers(investor_a),
        )
        assert revoked_download.status_code == 404


@pytest.mark.asyncio
async def test_only_admin_can_assign_investor_portfolio():
    investor = await _create_user("investor")
    owner = await _create_user("pump_owner")
    pump = Pump(owner_id=owner.id, name="Assigned Station", address="Station A")
    await pump.insert()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        denied = await client.put(
            f"/api/v1/admin/investor-portfolios/{investor.id}",
            headers=_headers(investor),
            json={"name": "Investor Portfolio", "pump_ids": [str(pump.id)]},
        )
        assert denied.status_code == 403

        admin = await _create_user("admin")
        assigned = await client.put(
            f"/api/v1/admin/investor-portfolios/{investor.id}",
            headers=_headers(admin),
            json={"name": "Investor Portfolio", "pump_ids": [str(pump.id)]},
        )
        assert assigned.status_code == 200
        assert assigned.json()["pump_ids"] == [str(pump.id)]
        fetched = await client.get(
            f"/api/v1/admin/investor-portfolios/{investor.id}",
            headers=_headers(admin),
        )
        assert fetched.status_code == 200
        assert fetched.json()["pump_ids"] == [str(pump.id)]
