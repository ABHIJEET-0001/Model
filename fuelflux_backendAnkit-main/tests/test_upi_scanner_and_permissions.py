from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import ASGITransport, AsyncClient

from main import app
from src.core.database import _seed_canonical_plans
from src.core.security import create_access_token, hash_password
from src.services.razorpay_service import razorpay_service
from src.db.models.pump import Pump
from src.db.models.subscription import (
    PumpSubscription,
    SubscriptionInvoice,
    SubscriptionPayment,
    SubscriptionPlan,
)
from src.db.models.transaction import Transaction
from src.db.models.attendant import Attendant
from src.db.models.user import User


def _webhook_signature(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


async def _setup_owner_pump_and_plans():
    owner = User(
        full_name="UPI Station Owner",
        email="upi_owner@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    admin = User(
        full_name="Platform Admin",
        email="upi_admin@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["admin"],
        is_active=True,
    )
    await admin.insert()

    await _seed_canonical_plans(SubscriptionPlan)
    core = await SubscriptionPlan.find_one(SubscriptionPlan.slug == "core")
    all_plan = await SubscriptionPlan.find_one(SubscriptionPlan.slug == "hydrotesting")

    limited_plan = SubscriptionPlan(
        slug="basic_sales_only",
        name="Basic Sales Only",
        description="Sales module only without inventory or accounting",
        price_monthly=4000.0,
        price_annual=43200.0,
        gst_rate=18.0,
        is_active=True,
        feature_sales=True,
        feature_inventory=False,
        feature_crm=False,
        feature_udhaar=False,
        feature_analytics=False,
        feature_accounting=False,
        feature_logistic=False,
        feature_multi_pump=False,
        feature_api_access=False,
        feature_priority_support=False,
        feature_hydrotesting=False,
        default_trial_days=0,
    )
    await limited_plan.insert()

    pump = Pump(
        owner_id=owner.id,
        name="Scanner UPI Hub",
        address="SG Highway, Ahmedabad",
        pump_type="petrol_cng",
        fuel_types="petrol, diesel, cng",
    )
    await pump.insert()

    owner_hdr = {"Authorization": f"Bearer {create_access_token({'sub': owner.email, 'role': 'pump_owner', 'scope': 'pump_owner'})}"}
    admin_hdr = {"Authorization": f"Bearer {create_access_token({'sub': admin.email, 'role': 'admin', 'scope': 'admin'})}"}
    return owner, admin, pump, core, all_plan, limited_plan, owner_hdr, admin_hdr


@pytest.mark.asyncio
async def test_payment_methods_free_trial_removal_and_unsubscribed_access_blocks(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_xxxxxxxxxxxxxx")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "secret_xxxxxxxxxxxxxx")

    owner, admin, pump, core, all_plan, _, owner_hdr, admin_hdr = await _setup_owner_pump_and_plans()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Payment methods: ONLY UPI active; others labeled Coming Soon and disabled; includes direct_upi config
        monkeypatch.setenv("FUELFLUX_UPI_VPA", "fuelflux.company@icici")
        monkeypatch.setenv("FUELFLUX_UPI_NUMBER", "9876543210")
        pm_res = await client.get("/api/v1/subscriptions/payment-methods")
        assert pm_res.status_code == 200
        methods = pm_res.json()["data"]["payment_methods"]
        direct_upi = pm_res.json()["data"]["direct_upi"]
        assert direct_upi["upi_vpa"] == "fuelflux.company@icici"
        assert direct_upi["upi_number"] == "9876543210"
        assert "qr_image_url" not in direct_upi
        assert direct_upi["gateway_fee"] == 0.0
        assert direct_upi["configured"] is True
        active = [m for m in methods if m["enabled"]]
        disabled = [m for m in methods if not m["enabled"]]
        assert [m["id"] for m in active] == ["upi"]
        assert active[0]["status"] == "available"
        assert active[0]["badge"] == "Active"
        assert {"card", "netbanking", "wallet", "emi"}.issubset({m["id"] for m in disabled})
        for m in disabled:
            assert m["status"] == "coming_soon"
            assert m["badge"] == "Coming Soon"

        # 2. Pump creation via API does NOT auto-assign any free trial
        create_pump_res = await client.post(
            "/api/v1/pumps/",
            json={
                "name": "Fresh No-Trial Pump",
                "address": "Plot 9, Pune",
                "pump_type": "petrol",
                "fuel_types": "petrol,diesel",
            },
            headers=owner_hdr,
        )
        assert create_pump_res.status_code in (200, 201)
        new_pump_id = create_pump_res.json()["id"]
        all_subs = await PumpSubscription.find(PumpSubscription.owner_id == owner.id).to_list()
        assert len(all_subs) == 0

        # Unsubscribed pump starts NOT_SUBSCRIBED & is blocked from direct API routes
        my_sub = await client.get(f"/api/v1/subscriptions/my-subscription?pump_id={new_pump_id}", headers=owner_hdr)
        assert my_sub.status_code == 200
        assert my_sub.json()["data"]["subscription_state"] == "NOT_SUBSCRIBED"
        assert my_sub.json()["data"]["is_active"] is False
        assert my_sub.json()["data"]["is_trial"] is False

        tank_blocked = await client.get(f"/api/v1/tank/list/{new_pump_id}", headers=owner_hdr)
        assert tank_blocked.status_code == 403
        assert tank_blocked.json()["detail"]["code"] == "NO_SUBSCRIPTION"
        assert tank_blocked.json()["detail"]["required_plan"] == "Core Station Suite"

        recon_blocked = await client.get(f"/api/v1/reconciliation/summary/{new_pump_id}", headers=owner_hdr)
        assert recon_blocked.status_code == 403

        shifts_blocked = await client.get("/api/v1/shifts/weekly?start_date=2026-06-01", headers=owner_hdr)
        assert shifts_blocked.status_code == 403

        # 3. Historical 'trial' subscription row grants ZERO access
        trial_sub = PumpSubscription(
            pump_id=pump.id,
            plan_id=core.id,
            owner_id=owner.id,
            billing_cycle="monthly",
            status="trial",
            start_date=datetime.now(timezone.utc),
            end_date=datetime.now(timezone.utc) + timedelta(days=14),
            trial_end=datetime.now(timezone.utc) + timedelta(days=14),
            trial_days_granted=14,
        )
        await trial_sub.insert()

        trial_gate_res = await client.get(f"/api/v1/tank/list/{pump.id}", headers=owner_hdr)
        assert trial_gate_res.status_code == 403
        assert trial_gate_res.json()["detail"]["code"] == "NO_SUBSCRIPTION"

        trial_status_res = await client.get(f"/api/v1/subscriptions/my-subscription?pump_id={pump.id}", headers=owner_hdr)
        assert trial_status_res.status_code == 200
        assert trial_status_res.json()["data"]["subscription_state"] == "NOT_SUBSCRIBED"
        assert trial_status_res.json()["data"]["is_trial"] is False

        # 4. Admin trial assignment & extension endpoints are rejected/discontinued
        reject_assign = await client.post(
            "/api/v1/admin/subscriptions/pump-subscriptions/assign",
            json={"pump_id": str(pump.id), "plan_id": str(core.id), "trial_days": 14},
            headers=admin_hdr,
        )
        assert reject_assign.status_code == 400

        reject_trial_patch = await client.patch(
            f"/api/v1/admin/subscriptions/pump-subscriptions/{trial_sub.id}/trial",
            json={"trial_days": 14},
            headers=admin_hdr,
        )
        assert reject_trial_patch.status_code == 410

        # 5. Legacy Starter plan is excluded from public & admin plans, rejected on checkout, and deactivated on seed
        legacy_starter = SubscriptionPlan(
            name="Starter",
            price_monthly=1200.0,
            price_annual=12000.0,
            is_active=True,
        )
        await legacy_starter.insert()

        pub_plans = await client.get("/api/v1/subscriptions/plans")
        assert pub_plans.status_code == 200
        pub_names = {p["name"] for p in pub_plans.json()["data"]["plans"]}
        assert "Starter" not in pub_names
        assert {"Core Station Suite", "All Features Plan"}.issubset(pub_names)

        adm_plans = await client.get("/api/v1/admin/subscriptions/plans", headers=admin_hdr)
        assert adm_plans.status_code == 200
        adm_names = {p["name"] for p in adm_plans.json()["data"]["plans"]}
        assert "Starter" not in adm_names

        bad_starter_order = await client.post(
            "/api/v1/subscriptions/create-order",
            json={"pump_id": str(pump.id), "plan_id": str(legacy_starter.id), "billing_cycle": "monthly", "payment_method": "upi"},
            headers=owner_hdr,
        )
        assert bad_starter_order.status_code == 404

        await _seed_canonical_plans(SubscriptionPlan)
        reloaded_starter = await SubscriptionPlan.get(legacy_starter.id)
        assert reloaded_starter.is_active is False


@pytest.mark.asyncio
async def test_upi_scanner_dynamic_amounts_rejects_coming_soon_and_tampering(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_xxxxxxxxxxxxxx")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "secret_xxxxxxxxxxxxxx")
    monkeypatch.delenv("FUELFLUX_UPI_VPA", raising=False)
    monkeypatch.delenv("UPI_MERCHANT_VPA", raising=False)

    _, _, pump, core, all_plan, _, owner_hdr, _ = await _setup_owner_pump_and_plans()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Reject Coming Soon payment methods
        for bad_method in ("card", "netbanking", "wallet", "emi", "crypto"):
            bad_res = await client.post(
                "/api/v1/subscriptions/create-order",
                json={
                    "pump_id": str(pump.id),
                    "plan_id": str(core.id),
                    "billing_cycle": "monthly",
                    "payment_method": bad_method,
                },
                headers=owner_hdr,
            )
            assert bad_res.status_code == 400

        # Reject tampered client amounts
        for tampered_payload in (
            {"pump_id": str(pump.id), "plan_id": str(core.id), "billing_cycle": "monthly", "payment_method": "upi", "amount": 100},
            {"pump_id": str(pump.id), "plan_id": str(core.id), "billing_cycle": "monthly", "payment_method": "upi", "total_amount": 1},
            {"pump_id": str(pump.id), "plan_id": str(core.id), "billing_cycle": "monthly", "payment_method": "upi", "subtotal_amount": 1},
            {"pump_id": str(pump.id), "plan_id": str(core.id), "billing_cycle": "monthly", "payment_method": "upi", "gst_amount": 0},
        ):
            tamp_res = await client.post("/api/v1/subscriptions/create-order", json=tampered_payload, headers=owner_hdr)
            assert tamp_res.status_code == 400

        # Dynamic Scanner amounts match plan + billing cycle (Core monthly/annual, All Features monthly/annual)
        expected_matrix = [
            (core, "monthly", 7080.0, 708000),
            (core, "annual", 76464.0, 7646400),
            (all_plan, "monthly", 9440.0, 944000),
            (all_plan, "annual", 101952.0, 10195200),
        ]
        for plan, cycle, exp_inr, exp_paise in expected_matrix:
            res = await client.post(
                "/api/v1/subscriptions/create-order",
                json={
                    "pump_id": str(pump.id),
                    "plan_id": str(plan.id),
                    "billing_cycle": cycle,
                    "payment_method": "upi",
                },
                headers=owner_hdr,
            )
            assert res.status_code == 200
            data = res.json()["data"]
            assert data["payment_method"] == "upi"
            assert data["allowed_methods"] == ["upi"]
            assert data["total_amount"] == exp_inr
            assert data["amount"] == exp_paise
            assert data["subscription_state"] == "PAYMENT_PENDING"
            assert data["upi_intent_uri"] is None

        # When a merchant UPI VPA is explicitly configured, upi_intent_uri includes dynamic exact amount & order ref
        monkeypatch.setenv("FUELFLUX_UPI_VPA", "merchant@upi")
        with_vpa = await client.post(
            "/api/v1/subscriptions/create-order",
            json={
                "pump_id": str(pump.id),
                "plan_id": str(core.id),
                "billing_cycle": "monthly",
                "payment_method": "upi",
            },
            headers=owner_hdr,
        )
        assert with_vpa.status_code == 200
        vpa_data = with_vpa.json()["data"]
        parsed = parse_qs(urlparse(vpa_data["upi_intent_uri"]).query)
        assert parsed["pa"] == ["merchant@upi"]
        assert parsed["am"] == ["7080.00"]
        assert parsed["tr"] == [vpa_data["order_id"]]
        assert parsed["cu"] == ["INR"]


@pytest.mark.asyncio
async def test_upi_failure_pending_webhook_idempotency_plan_gates_and_expiry(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_xxxxxxxxxxxxxx")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "secret_xxxxxxxxxxxxxx")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "whsec_test_upi_secret")
    monkeypatch.setattr(razorpay_service, "webhook_secret", "whsec_test_upi_secret")

    _, _, pump, _, _, limited_plan, owner_hdr, _ = await _setup_owner_pump_and_plans()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Create pending UPI order -> subscription remains inactive (PAYMENT_PENDING)
        order_res = await client.post(
            "/api/v1/subscriptions/create-order",
            json={
                "pump_id": str(pump.id),
                "plan_id": str(limited_plan.id),
                "billing_cycle": "monthly",
                "payment_method": "upi",
            },
            headers=owner_hdr,
        )
        assert order_res.status_code == 200
        od = order_res.json()["data"]

        pending_state = await client.get(f"/api/v1/subscriptions/my-subscription?pump_id={pump.id}", headers=owner_hdr)
        assert pending_state.status_code == 200
        assert pending_state.json()["data"]["subscription_state"] == "PAYMENT_PENDING"
        assert pending_state.json()["data"]["is_active"] is False
        assert (await client.get(f"/api/v1/tank/list/{pump.id}", headers=owner_hdr)).status_code == 403

        # 2. Failed/cancelled UPI payment leaves subscription inactive
        fail_res = await client.post(
            "/api/v1/subscriptions/payment-failed",
            json={"razorpay_order_id": od["order_id"], "status": "failed", "reason": "UPI PIN declined"},
            headers=owner_hdr,
        )
        assert fail_res.status_code == 200
        assert fail_res.json()["data"]["subscription_state"] == "PAYMENT_FAILED"

        failed_state = await client.get(f"/api/v1/subscriptions/my-subscription?pump_id={pump.id}", headers=owner_hdr)
        assert failed_state.status_code == 200
        assert failed_state.json()["data"]["subscription_state"] == "PAYMENT_FAILED"
        assert failed_state.json()["data"]["is_active"] is False
        assert (await client.get(f"/api/v1/tank/list/{pump.id}", headers=owner_hdr)).status_code == 403

        # 3. Webhook payment.failed keeps order failed & inactive
        fail_hook_body = json.dumps({
            "event": "payment.failed",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_fail_upi_1",
                        "order_id": od["order_id"],
                        "amount": od["amount"],
                        "method": "upi",
                        "error_description": "Bank server timeout",
                    }
                }
            },
        }).encode("utf-8")
        fail_hook = await client.post(
            "/api/v1/webhooks/razorpay/payment",
            content=fail_hook_body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _webhook_signature("whsec_test_upi_secret", fail_hook_body),
            },
        )
        assert fail_hook.status_code == 200
        assert (await client.get(f"/api/v1/tank/list/{pump.id}", headers=owner_hdr)).status_code == 403

        # 4. Verified payment.captured webhook activates subscription cleanly & idempotently
        cap_body = json.dumps({
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_upi_captured_9001",
                        "order_id": od["order_id"],
                        "amount": od["amount"],
                        "method": "upi",
                    }
                }
            },
        }).encode("utf-8")
        cap_sig = _webhook_signature("whsec_test_upi_secret", cap_body)

        cap_res1 = await client.post(
            "/api/v1/webhooks/razorpay/payment",
            content=cap_body,
            headers={"Content-Type": "application/json", "X-Razorpay-Signature": cap_sig},
        )
        assert cap_res1.status_code == 200
        sub_id = cap_res1.json()["subscription_id"]
        assert sub_id is not None

        # Duplicate webhook & verify callback replay produce NO duplicate subscriptions or invoices
        cap_res2 = await client.post(
            "/api/v1/webhooks/razorpay/payment",
            content=cap_body,
            headers={"Content-Type": "application/json", "X-Razorpay-Signature": cap_sig},
        )
        assert cap_res2.status_code == 200
        assert cap_res2.json()["message"] == "Already processed"

        verify_replay = await client.post(
            "/api/v1/subscriptions/verify-payment",
            json={
                "razorpay_order_id": od["order_id"],
                "razorpay_payment_id": "pay_upi_captured_9001",
                "razorpay_signature": od["mock_signature"],
                "pump_id": str(pump.id),
                "payment_method": "upi",
            },
            headers=owner_hdr,
        )
        assert verify_replay.status_code == 200
        assert verify_replay.json()["data"]["subscription_id"] == sub_id

        all_invoices = await SubscriptionInvoice.find(SubscriptionInvoice.pump_id == pump.id).to_list()
        assert len(all_invoices) == 1

        # 5. Active limited plan unlocks INCLUDED feature (sales -> /shifts/weekly)
        #    while EXCLUDED features (inventory -> /tank, analytics -> /reconciliation) return 403 FEATURE_LOCKED
        sales_ok = await client.get("/api/v1/shifts/weekly?start_date=2026-06-01", headers=owner_hdr)
        assert sales_ok.status_code == 200

        inv_locked = await client.get(f"/api/v1/tank/list/{pump.id}", headers=owner_hdr)
        assert inv_locked.status_code == 403
        assert inv_locked.json()["detail"]["code"] == "FEATURE_LOCKED"
        assert inv_locked.json()["detail"]["required_plan"] == "Core Station Suite"

        # 6. Expired subscription revokes access automatically
        active_sub = await PumpSubscription.get(sub_id)
        active_sub.end_date = datetime.now(timezone.utc) - timedelta(days=1)
        await active_sub.save()

        expired_sales = await client.get("/api/v1/shifts/weekly?start_date=2026-06-01", headers=owner_hdr)
        assert expired_sales.status_code == 403
        assert expired_sales.json()["detail"]["code"] == "NO_SUBSCRIPTION"

        expired_status = await client.get(f"/api/v1/subscriptions/my-subscription?pump_id={pump.id}", headers=owner_hdr)
        assert expired_status.status_code == 200
        assert expired_status.json()["data"]["subscription_state"] == "EXPIRED"
        assert expired_status.json()["data"]["is_active"] is False


@pytest.mark.asyncio
async def test_dashboard_pumps_strict_user_scoping_and_zero_baseline_real_time_stats():
    owner_a = User(
        full_name="Owner A",
        email="owner_a_dash@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner_a.insert()

    owner_b_admin = User(
        full_name="Owner B Admin",
        email="owner_b_admin_dash@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner", "admin"],
        is_active=True,
    )
    await owner_b_admin.insert()

    pump_a = Pump(
        owner_id=owner_a.id,
        name="Owner A Station",
        address="NH-48 Surat",
        pump_type="petrol",
        fuel_types="petrol,diesel",
        status="approved",
    )
    await pump_a.insert()

    hdr_a = {"Authorization": f"Bearer {create_access_token({'sub': owner_a.email, 'role': 'pump_owner', 'scope': 'pump_owner'})}"}
    hdr_b = {"Authorization": f"Bearer {create_access_token({'sub': owner_b_admin.email, 'role': 'pump_owner', 'scope': 'pump_owner'})}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Owner B (even with admin role) must NOT see Owner A's pumps on /dashboard/pumps or /dashboard/overview
        b_pumps = await client.get("/api/v1/dashboard/pumps", headers=hdr_b)
        assert b_pumps.status_code == 200
        assert b_pumps.json()["pumps"] == []

        b_ov = await client.get("/api/v1/dashboard/overview", headers=hdr_b)
        assert b_ov.status_code == 200
        assert b_ov.json()["status"] == "no_pump"
        assert b_ov.json()["pumps_count"] == 0
        assert b_ov.json()["stats"]["today_revenue"] == 0.0
        assert b_ov.json()["stats"]["today_sales_count"] == 0
        assert b_ov.json()["stats"]["today_vehicles_count"] == 0

        # Cannot view Owner A's pump overview via pump_id query
        b_idor = await client.get(f"/api/v1/dashboard/overview?pump_id={pump_a.id}", headers=hdr_b)
        assert b_idor.status_code == 404

        # 2. Owner A starts at strictly 0 across all KPIs & empty real-time feed before any operations
        a_pumps = await client.get("/api/v1/dashboard/pumps", headers=hdr_a)
        assert a_pumps.status_code == 200
        assert [p["id"] for p in a_pumps.json()["pumps"]] == [str(pump_a.id)]

        ov_zero = await client.get(f"/api/v1/dashboard/overview?pump_id={pump_a.id}", headers=hdr_a)
        assert ov_zero.status_code == 200
        s0 = ov_zero.json()["stats"]
        assert s0["total_sales_count"] == 0
        assert s0["today_sales_count"] == 0
        assert s0["today_vehicles_count"] == 0
        assert s0["today_revenue"] == 0.0
        assert s0["active_attendants"] == 0
        assert ov_zero.json()["forecourt_activities"] == []

        # 3. Real operation (adding attendant & recording nozzle sale) increments live dashboard stats accurately
        att = Attendant(
            pump_id=pump_a.id,
            employee_id="EMP001",
            name="Ramesh Patel",
            phone="9876543210",
            hashed_password=hash_password("Pin1234!"),
            is_active=True,
        )
        await att.insert()

        txn = Transaction(
            pump_id=pump_a.id,
            attendant_id=att.id,
            nozzle_id=2,
            vehicle_plate="GJ05AB1234",
            volume=15.5,
            amount=1550.0,
            event_type="nozzle_sale",
            payment_mode="UPI",
        )
        await txn.insert()

        ov_live = await client.get(f"/api/v1/dashboard/overview?pump_id={pump_a.id}", headers=hdr_a)
        assert ov_live.status_code == 200
        s1 = ov_live.json()["stats"]
        assert s1["total_sales_count"] == 1
        assert s1["today_sales_count"] == 1
        assert s1["today_vehicles_count"] == 1
        assert s1["today_revenue"] == 1550.0
        assert s1["active_attendants"] == 1
        assert len(ov_live.json()["forecourt_activities"]) == 1
        assert ov_live.json()["forecourt_activities"][0]["amount"] == 1550.0
        assert ov_live.json()["forecourt_activities"][0]["vehicle_plate"] == "GJ05AB1234"
