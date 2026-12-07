"""Optional integration tests against an isolated, disposable local Mongo database.

Run with FUELFLUX_TEST_MONGO_URL=mongodb://127.0.0.1:27017 and unittest discovery.
These tests never use the application's configured database or real payment gateway.
"""
import os
import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from beanie import PydanticObjectId, init_beanie
from httpx import ASGITransport, AsyncClient
from motor.motor_asyncio import AsyncIOMotorClient

from main import app
from src.core.config import settings
from src.core.database import _seed_canonical_plans
from src.core.feature_availability import require_hydrotesting_launch
from src.core.security import create_access_token
from src.db.models.compliance import ComplianceDocument, ComplianceDocumentType
from src.db.models.pump import Pump
from src.db.models.subscription import PumpSubscription, SubscriptionInvoice, SubscriptionPayment, SubscriptionPlan
from src.db.models.user import BlacklistedToken, User
from src.api.v1.reports import get_report_data
from src.api.v1.subscriptions import create_razorpay_order, plan_to_dict
from src.api.v1.admin_subscriptions import _parse_optional_price_annual
from src.core.pricing import (
    ALL_FEATURES_ANNUAL_PRICE,
    CORE_ANNUAL_PRICE,
    PRICING_REVISION,
    canonical_plan_specs,
)
from fastapi import HTTPException


class AvailabilityGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_company_quote_and_hydrotesting_guard_without_database_access(self):
        with patch.object(settings, "HYDROTESTING_LAUNCHED", False):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                quote = await client.get("/api/v1/subscriptions/company-quote?pump_count=21")
                self.assertEqual(quote.status_code, 200)
                self.assertEqual(quote.json()["data"]["total_amount"], 195880)
                self.assertEqual((await client.get("/api/v1/subscriptions/company-quote?pump_count=0")).status_code, 422)
                for method, path in (("GET", "/api/v1/hydrotesting/summary"), ("POST", "/api/v1/hydrotesting/check"), ("POST", "/api/v1/hydrotesting/scan/live-frame")):
                    response = await client.request(method, path, json={})
                    self.assertEqual(response.status_code, 503, response.text)
                    self.assertEqual(response.json()["detail"]["code"], "FEATURE_COMING_SOON")

    async def test_invalid_billing_cycle_and_hydrotesting_guards_without_database_access(self):
        with self.assertRaises(HTTPException) as rejected:
            await create_razorpay_order({"billing_cycle": "weekly"}, user=None)
        self.assertEqual(rejected.exception.status_code, 400)
        self.assertEqual(_parse_optional_price_annual(86400), 86400.0)
        with self.assertRaises(HTTPException):
            _parse_optional_price_annual(-100)
        with patch.object(settings, "HYDROTESTING_LAUNCHED", False):
            with self.assertRaises(HTTPException) as stopped:
                await get_report_data(None, "hydrotesting", datetime.now(timezone.utc), datetime.now(timezone.utc))
            self.assertEqual(stopped.exception.status_code, 503)
        with patch.object(settings, "HYDROTESTING_LAUNCHED", True):
            await require_hydrotesting_launch()

    async def test_price_serialization_reports_monthly_and_annual_totals(self):
        with patch.object(settings, "HYDROTESTING_LAUNCHED", False):
            for spec, monthly_total, annual_total in zip(
                canonical_plan_specs(),
                (7080.0, 9440.0),
                (76464.0, 101952.0),
            ):
                plan = SimpleNamespace(**spec, id="test-plan", created_at=datetime.now(timezone.utc))
                result = plan_to_dict(plan)
                self.assertEqual(result["pricing_breakdown"]["monthly"]["total_amount"], monthly_total)
                self.assertEqual(result["pricing_breakdown"]["annual"]["total_amount"], annual_total)
                self.assertEqual(result["price_annual"], spec["price_annual"])
                self.assertEqual(result["feature_availability"]["hydrotesting"], "coming_soon")


class CatalogueMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_catalogue_is_migrated_once_without_deleting_legacy_records(self):
        class Field:
            def __init__(self, name): self.name = name
            def __eq__(self, value): return self.name, value

        class InMemoryPlan:
            slug = Field("slug")
            name = Field("name")
            rows = []

            def __init__(self, **values):
                self.__dict__.update({"id": uuid.uuid4().hex, "is_active": True, "is_default": False, "pricing_revision": 0, **values})

            async def insert(self):
                self.rows.append(self)
                return self

            async def save(self):
                return self

            @classmethod
            async def find_one(cls, query):
                field, value = query
                return next((item for item in cls.rows if getattr(item, field, None) == value), None)

        core = await InMemoryPlan(slug="core", name="Core Station Suite", price_monthly=6000, price_annual=None, pricing_revision=2, feature_hydrotesting=False, max_staff=99).insert()
        full = await InMemoryPlan(slug="hydrotesting", name="CNG Hydrotesting Module", price_monthly=8000, price_annual=None, pricing_revision=0).insert()
        legacy = await InMemoryPlan(slug="bundle", name="Complete FuelFlux Bundle", price_monthly=14000, price_annual=151200).insert()
        custom = await InMemoryPlan(slug="custom", name="Custom", price_monthly=12500).insert()
        ids = [item.id for item in InMemoryPlan.rows]
        selected = await _seed_canonical_plans(InMemoryPlan)
        await _seed_canonical_plans(InMemoryPlan)
        self.assertEqual(ids, [item.id for item in InMemoryPlan.rows])
        self.assertIs(selected, full)
        self.assertEqual(core.price_annual, CORE_ANNUAL_PRICE)
        self.assertEqual(full.price_annual, ALL_FEATURES_ANNUAL_PRICE)
        self.assertEqual(core.pricing_revision, PRICING_REVISION)
        self.assertEqual(core.max_staff, 99)
        self.assertFalse(core.feature_hydrotesting)
        self.assertTrue(full.feature_inventory)
        self.assertTrue(full.feature_hydrotesting)
        self.assertFalse(legacy.is_active)
        self.assertEqual(legacy.price_monthly, 14000)
        self.assertEqual(custom.price_monthly, 12500)


@unittest.skipUnless(os.environ.get("FUELFLUX_TEST_MONGO_URL"), "Set FUELFLUX_TEST_MONGO_URL to run isolated Mongo integration tests")
class PricingRolloutTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.mongo = AsyncIOMotorClient(os.environ["FUELFLUX_TEST_MONGO_URL"], serverSelectionTimeoutMS=3000)
        self.database_name = f"fuelflux_test_pricing_{uuid.uuid4().hex}"
        self.addAsyncCleanup(self.cleanup_database)
        await init_beanie(database=self.mongo[self.database_name], document_models=[
            User, BlacklistedToken, Pump, SubscriptionPlan, PumpSubscription,
            SubscriptionPayment, SubscriptionInvoice, ComplianceDocument, ComplianceDocumentType,
        ])
        self.gateway_patch = patch.dict(os.environ, {"RAZORPAY_KEY_ID": "rzp_test_xxxxxxxxxxxxxx", "RAZORPAY_KEY_SECRET": "secret_xxxxxxxxxxxxxx"})
        self.gateway_patch.start()
        self.addCleanup(self.gateway_patch.stop)
        for name, value in (("ALLOW_MOCK_PAYMENTS", True), ("ENVIRONMENT", "testing"), ("HYDROTESTING_LAUNCHED", False)):
            patcher = patch.object(settings, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.owner = await User(email="pricing-test@example.com", hashed_password="test-only", roles=["pump_owner"]).insert()
        self.pump = await Pump(owner_id=self.owner.id, name="Pricing Test Pump", address="Test only").insert()
        self.headers = {"Authorization": f"Bearer {create_access_token({'sub': self.owner.email, 'roles': self.owner.roles})}"}
        self.http = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.http.aclose)

    async def cleanup_database(self):
        assert self.database_name.startswith("fuelflux_test_pricing_")
        await self.mongo.drop_database(self.database_name)
        self.mongo.close()

    async def test_catalogue_migration_preserves_ids_and_old_payments(self):
        core = await SubscriptionPlan(slug="core", name="Core Station Suite", price_monthly=6000, price_annual=64800).insert()
        full = await SubscriptionPlan(slug="hydrotesting", name="CNG Hydrotesting Module", price_monthly=8000, price_annual=86400).insert()
        old = await SubscriptionPlan(slug="bundle", name="Complete FuelFlux Bundle", price_monthly=14000, price_annual=151200).insert()
        historical = await SubscriptionPayment(pump_subscription_id=PydanticObjectId(), pump_id=self.pump.id, owner_id=self.owner.id, plan_id=old.id, subtotal_amount=14000, gst_amount=2520, amount=16520, status="paid").insert()
        await _seed_canonical_plans(SubscriptionPlan)
        await _seed_canonical_plans(SubscriptionPlan)
        self.assertEqual(await SubscriptionPlan.count(), 3)
        self.assertEqual((await SubscriptionPlan.find_one(SubscriptionPlan.slug == "core")).id, core.id)
        self.assertEqual((await SubscriptionPlan.find_one(SubscriptionPlan.slug == "hydrotesting")).id, full.id)
        self.assertFalse((await SubscriptionPlan.get(old.id)).is_active)
        self.assertEqual((await SubscriptionPayment.get(historical.id)).amount, 16520)
        response = await self.http.get("/api/v1/subscriptions/plans")
        self.assertEqual(response.status_code, 200)
        plans = {plan["slug"]: plan for plan in response.json()["data"]["plans"]}
        self.assertEqual(set(plans), {"core", "hydrotesting"})
        self.assertEqual(plans["core"]["pricing_breakdown"]["monthly"]["total_amount"], 7080)
        self.assertEqual(plans["core"]["pricing_breakdown"]["annual"]["total_amount"], 76464)
        self.assertEqual(plans["hydrotesting"]["pricing_breakdown"]["monthly"]["total_amount"], 9440)
        self.assertEqual(plans["hydrotesting"]["pricing_breakdown"]["annual"]["total_amount"], 101952)
        self.assertTrue(all(plans["hydrotesting"]["features"].values()))
        self.assertFalse(plans["core"]["features"]["hydrotesting"])
        self.assertEqual(plans["hydrotesting"]["price_annual"], ALL_FEATURES_ANNUAL_PRICE)
        self.assertEqual(plans["hydrotesting"]["feature_availability"]["hydrotesting"], "coming_soon")

    async def test_monthly_and_annual_checkout_and_invoices(self):
        await _seed_canonical_plans(SubscriptionPlan)
        bad_cycle = await self.http.post("/api/v1/subscriptions/create-order", headers=self.headers, json={"pump_id": str(self.pump.id), "plan_id": "core", "billing_cycle": "quarterly"})
        self.assertEqual(bad_cycle.status_code, 400)
        self.assertEqual(await SubscriptionPayment.count(), 0)
        for slug, cycle, subtotal in (
            ("core", "monthly", 6000),
            ("core", "annual", 64800),
            ("hydrotesting", "monthly", 8000),
            ("bundle", "annual", 86400),
        ):
            order = await self.http.post("/api/v1/subscriptions/create-order", headers=self.headers, json={"pump_id": str(self.pump.id), "plan_id": slug, "billing_cycle": cycle})
            self.assertEqual(order.status_code, 200, order.text)
            data = order.json()["data"]
            self.assertEqual(data["subtotal_amount"], subtotal)
            self.assertEqual(data["billing_cycle"], cycle)
            self.assertEqual(data["amount"], round(subtotal * 1.18 * 100))
        paid = await self.http.post("/api/v1/subscriptions/verify-payment", headers=self.headers, json={"pump_id": str(self.pump.id), "razorpay_order_id": data["order_id"], "razorpay_payment_id": data["mock_payment_id"], "razorpay_signature": data["mock_signature"], "billing_cycle": "annual"})
        self.assertEqual(paid.status_code, 200, paid.text)
        invoice = paid.json()["data"]["invoice"]
        self.assertEqual(invoice["plan_name"], "All Features Plan")
        self.assertEqual(invoice["billing_cycle"], "annual")
        self.assertEqual(invoice["total_amount"], 101952)
        pdf = await self.http.get(f"/api/v1/subscriptions/invoices/{invoice['id']}/pdf", headers=self.headers)
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    async def test_company_quote_and_paused_hydrotesting_leave_compliance_active(self):
        quote = await self.http.get("/api/v1/subscriptions/company-quote?pump_count=21")
        self.assertEqual(quote.status_code, 200)
        self.assertEqual(quote.json()["data"]["total_amount"], 195880)
        self.assertEqual((await self.http.get("/api/v1/subscriptions/company-quote?pump_count=0")).status_code, 422)
        for method, path, body in (("GET", f"/api/v1/hydrotesting/summary?pump_id={self.pump.id}", None), ("POST", "/api/v1/hydrotesting/check", {"pump_id": str(self.pump.id), "vehicle_plate": "GJ01AB1234"})):
            result = await self.http.request(method, path, headers=self.headers, json=body)
            self.assertEqual(result.status_code, 503)
            self.assertEqual(result.json()["detail"]["code"], "FEATURE_COMING_SOON")
        with self.assertRaises(HTTPException) as stopped:
            await get_report_data(self.pump, "hydrotesting", datetime.now(timezone.utc), datetime.now(timezone.utc))
        self.assertEqual(stopped.exception.status_code, 503)
        compliance = await self.http.get(f"/api/v1/compliance/documents?pump_id={self.pump.id}", headers=self.headers)
        self.assertEqual(compliance.status_code, 200, compliance.text)
        with patch.object(settings, "HYDROTESTING_LAUNCHED", True):
            await require_hydrotesting_launch()


if __name__ == "__main__":
    unittest.main()
