from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import os
import pytest
from httpx import AsyncClient, ASGITransport

from main import app
from src.core.config import settings
from src.core.security import create_access_token, hash_password
from src.db.models.customer import Customer
from src.db.models.pump import Pump
from src.db.models.subscription import PumpSubscription, SubscriptionPlan
from src.db.models.tank import Tank
from src.db.models.payment import PaymentRequest
from src.db.models.udhaar import Udhaar, UdhaarContract, UdhaarCustomer, ContractStatus
from src.db.models.user import OTPCode, OTPRateLimit, User
from src.db.models.user_wallet import PaymentOrder, UserWallet, WalletTransaction
from src.db.models.wallet import PumpWallet
from src.db.models.transaction import Transaction
from src.db.models.vehicle import Vehicle
from src.services.razorpay_service import razorpay_service


async def _make_user(email: str, roles: list[str]) -> User:
    u = User(
        email=email,
        full_name=email.split("@")[0],
        hashed_password=hash_password("Pass@1234"),
        roles=roles,
        is_active=True,
        verification_status="verified",
    )
    await u.insert()
    return u


async def _attach_subscription(pump: Pump, owner: User, *, slug: str = "bundle", hydro: bool = True, all_core: bool = True) -> PumpSubscription:
    plan = SubscriptionPlan(
        slug=slug,
        name=f"{slug.title()} Plan",
        price_monthly=6000.0 if not hydro else 14000.0,
        price_annual=64800.0,
        feature_sales=True,
        feature_inventory=all_core,
        feature_crm=all_core,
        feature_udhaar=all_core,
        feature_analytics=True,
        feature_accounting=all_core,
        feature_logistic=all_core,
        feature_multi_pump=all_core,
        feature_hydrotesting=hydro,
    )
    await plan.insert()
    sub = PumpSubscription(
        pump_id=pump.id,
        plan_id=plan.id,
        owner_id=owner.id,
        billing_cycle="monthly",
        status="active",
        start_date=datetime.now(timezone.utc),
        end_date=datetime.now(timezone.utc) + timedelta(days=30),
    )
    await sub.insert()
    return sub


def test_seeding_environment_guards(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "ENABLE_DEV_SEED", True)
    assert settings.is_production() is True
    assert settings.is_dev_seeding_enabled() is False

    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    assert settings.is_dev_seeding_enabled() is False

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "ENABLE_DEV_SEED", False)
    assert settings.is_dev_seeding_enabled() is False

    monkeypatch.setattr(settings, "ENABLE_DEV_SEED", True)
    assert settings.is_dev_seeding_enabled() is True


def test_production_config_validation(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SECRET_KEY", "change-this-secret-in-your-environment")
    monkeypatch.setattr(settings, "ALLOW_MOCK_PAYMENTS", True)
    monkeypatch.setattr(settings, "ENABLE_DEV_SEED", True)
    monkeypatch.setattr(settings, "MONGODB_URL", "mongodb://localhost:27017")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", None)
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", None)
    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", None)

    issues = settings.validate_production_security()
    assert len(issues) >= 5

    monkeypatch.setattr(settings, "SECRET_KEY", "a-very-long-32plus-char-production-jwt-secret-key")
    monkeypatch.setattr(settings, "ALLOW_MOCK_PAYMENTS", False)
    monkeypatch.setattr(settings, "ENABLE_DEV_SEED", False)
    monkeypatch.setattr(settings, "MONGODB_URL", "mongodb+srv://cluster0.example.mongodb.net/fuelflux")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_live_example123")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "live_secret_value")
    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "live_webhook_secret")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "SMTP_USER", "mailer")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "configured-mail-secret")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "no-reply@example.com")
    monkeypatch.setattr(settings, "PRIVATE_STOCK_REGISTER_DIR", os.path.abspath("private_stock_register"))
    monkeypatch.setattr(settings, "CORS_ORIGINS", "https://app.example.com")
    assert settings.validate_production_security() == []


def test_production_config_rejects_wildcard_or_insecure_cors(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SECRET_KEY", "a-very-long-32plus-char-production-jwt-secret-key")
    monkeypatch.setattr(settings, "ALLOW_MOCK_PAYMENTS", False)
    monkeypatch.setattr(settings, "ENABLE_DEV_SEED", False)
    monkeypatch.setattr(settings, "MONGODB_URL", "mongodb+srv://cluster0.example.mongodb.net/fuelflux")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_live_example123")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "live_secret_value")
    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "live_webhook_secret")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "SMTP_USER", "mailer")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "configured-mail-secret")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "no-reply@example.com")
    monkeypatch.setattr(settings, "PRIVATE_STOCK_REGISTER_DIR", os.path.abspath("private_stock_register"))
    monkeypatch.setattr(settings, "CORS_ORIGINS", "https://*.example.com")

    assert any("CORS_ORIGINS" in issue for issue in settings.validate_production_security())


@pytest.mark.asyncio
async def test_production_startup_fails_before_initializing_with_unsafe_config(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SECRET_KEY", "change-this-secret-in-your-environment")
    monkeypatch.setattr(settings, "ALLOW_MOCK_PAYMENTS", True)
    monkeypatch.setattr(settings, "ENABLE_DEV_SEED", True)
    monkeypatch.setattr(settings, "MONGODB_URL", "mongodb://localhost:27017")

    with pytest.raises(RuntimeError, match="Unsafe production configuration"):
        async with app.router.lifespan_context(app):
            pytest.fail("Unsafe production configuration must prevent startup")


@pytest.mark.asyncio
async def test_init_db_skips_demo_users_in_production(monkeypatch):
    import mongomock_motor
    import src.core.database as db_mod

    mock_client = mongomock_motor.AsyncMongoMockClient()
    monkeypatch.setattr(db_mod, "get_mongo_client", lambda: mock_client)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "ENABLE_DEV_SEED", True)

    await db_mod.init_db()
    assert await User.count() == 0
    assert await Pump.count() == 0
    assert await SubscriptionPlan.find_one(SubscriptionPlan.slug == "core") is not None

    # Failing DB connection in production must fail closed (never fall back to ephemeral mock DB)
    class FailingDB:
        async def command(self, *a, **kw):
            raise ConnectionError("atlas unreachable")

    class FailingClient:
        def __getitem__(self, _name):
            return FailingDB()

    monkeypatch.setattr(db_mod, "get_mongo_client", lambda: FailingClient())
    with pytest.raises(RuntimeError, match="production"):
        await db_mod.init_db()


@pytest.mark.asyncio
async def test_logistic_read_routes_do_not_fall_back_to_other_partners():
    partner = await _make_user("fleet.empty@fuelflux.com", ["logistic"])
    other_partner = await _make_user("fleet.owner@fuelflux.com", ["logistic"])
    pump_owner = await _make_user("fleet.pump-owner@fuelflux.com", ["pump_owner"])
    pump = Pump(owner_id=pump_owner.id, name="Other Partner Pump", address="Station A")
    await pump.insert()
    vehicle = Vehicle(
        partner_id=other_partner.id,
        vehicle_plate="GJ01ZZ9999",
        vehicle_type="truck",
        is_active=True,
    )
    await vehicle.insert()
    await Transaction(
        pump_id=pump.id,
        vehicle_plate=vehicle.vehicle_plate,
        volume=50,
        amount=5000,
        payment_mode="wallet",
    ).insert()
    await PaymentRequest(
        logistic_partner_id=other_partner.id,
        amount=10000,
        payment_type="wallet_topup",
        status="approved",
        transaction_reference="other-partner-payment",
    ).insert()

    headers = {
        "Authorization": f"Bearer {create_access_token({'sub': partner.email, 'role': 'logistic', 'scope': 'logistic'})}"
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        vehicles_response = await client.get("/api/v1/logistic/vehicles", headers=headers)
        transactions_response = await client.get("/api/v1/logistic/transactions", headers=headers)
        wallet_response = await client.get("/api/v1/logistic/wallet", headers=headers)

    assert vehicles_response.status_code == 200
    assert vehicles_response.json() == []
    assert transactions_response.status_code == 200
    assert transactions_response.json() == []
    assert wallet_response.status_code == 200
    assert wallet_response.json()["balance"] == 0
    assert wallet_response.json()["transactions"] == []


@pytest.mark.asyncio
async def test_user_supplied_gateway_reference_does_not_approve_wallet_payment():
    partner = await _make_user("fleet.payment@fuelflux.com", ["logistic"])
    headers = {
        "Authorization": f"Bearer {create_access_token({'sub': partner.email, 'role': 'logistic', 'scope': 'logistic'})}"
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/payment/request",
            headers=headers,
            json={
                "amount": 1000,
                "payment_type": "wallet_topup",
                "transaction_reference": "razorpay-verified-by-client",
            },
        )

    assert response.status_code == 200
    assert response.json()["status"] == "pending"


@pytest.mark.asyncio
async def test_cross_user_ownership_idor_and_admin_access():
    owner = await _make_user("idor.owner@fuelflux.com", ["pump_owner"])
    attacker = await _make_user("idor.attacker@fuelflux.com", ["pump_owner"])
    admin_user = await _make_user("idor.admin@fuelflux.com", ["admin", "superadmin", "pump_owner"])

    pump = Pump(owner_id=owner.id, name="Owner Station", address="Plot 1")
    await pump.insert()
    await _attach_subscription(pump, owner, slug="bundle", hydro=True, all_core=True)

    tank = Tank(pump_id=pump.id, tank_number="T-1", fuel_type="Petrol", capacity_liters=10000, current_level_liters=5000)
    await tank.insert()
    cust = Customer(pump_id=pump.id, name="VIP Fleet", phone="+919900112233", vehicle_plate="GJ01AB1234", credit_limit=10000, outstanding_amount=9000)
    await cust.insert()
    u_cust = UdhaarCustomer(pump_id=pump.id, name="Credit Co")
    await u_cust.insert()
    await UdhaarContract(
        customer_id=u_cust.id,
        pump_id=pump.id,
        valid_from=datetime.utcnow(),
        valid_to=datetime.utcnow() + timedelta(days=30),
        total_credit_limit=50000.0,
        current_spend=1200.0,
        status=ContractStatus.active,
    ).insert()
    udhaar_doc = Udhaar(pump_id=pump.id, customer_id=u_cust.id, amount=500.0, fuel_type="Diesel", status="approved")
    await udhaar_doc.insert()

    att_hdr = {"Authorization": f"Bearer {create_access_token({'sub': attacker.email, 'roles': attacker.roles})}"}
    adm_hdr = {"Authorization": f"Bearer {create_access_token({'sub': admin_user.email, 'roles': admin_user.roles})}"}
    pid = str(pump.id)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Cross-user IDOR attempts must all return 403
        assert (await client.get(f"/api/v1/crm/customers?pump_id={pid}", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/crm/risk-alerts?pump_id={pid}", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/inventory/groups?pump_id={pid}", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/inventory/items?pump_id={pid}", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/inventory/purchases?pump_id={pid}", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/inventory/adjustments?pump_id={pid}", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/inventory/summary?pump_id={pid}", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/tank/list/{pid}", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/tank/level/{tank.id}", headers=att_hdr)).status_code == 403
        assert (await client.post(f"/api/v1/reconciliation/shift?pump_id={pid}&shift_date=2026-01-01", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/reconciliation/summary/{pid}", headers=att_hdr)).status_code == 403
        assert (await client.post(f"/api/v1/reconciliation/manual?pump_id={pid}&expected_amount=100&actual_amount=100", headers=att_hdr)).status_code == 403
        assert (await client.post("/api/v1/udhaar/add", json={"pump_id": pid, "amount": 250.0}, headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/udhaar/history?pump_id={pid}&customer_id={u_cust.id}", headers=att_hdr)).status_code == 403
        assert (await client.delete(f"/api/v1/udhaar/{udhaar_doc.id}", headers=att_hdr)).status_code == 403
        assert (await client.post(f"/api/v1/udhaar/settle/{u_cust.id}?amount=100", headers=att_hdr)).status_code == 403
        assert (await client.get(f"/api/v1/udhaar/outstanding/{u_cust.id}", headers=att_hdr)).status_code == 403

        # Admin access is preserved
        assert (await client.get(f"/api/v1/crm/customers?pump_id={pid}", headers=adm_hdr)).status_code == 200
        assert (await client.get(f"/api/v1/tank/list/{pid}", headers=adm_hdr)).status_code == 200
        assert (await client.get(f"/api/v1/reconciliation/summary/{pid}", headers=adm_hdr)).status_code == 200
        assert (await client.get(f"/api/v1/udhaar/outstanding/{u_cust.id}", headers=adm_hdr)).status_code == 200


@pytest.mark.asyncio
async def test_wallet_recharge_and_duplicate_callbacks_security(monkeypatch):
    monkeypatch.setattr(razorpay_service, "key_id", "mock_key_id")
    monkeypatch.setattr(razorpay_service, "key_secret", "mock_key_secret")
    monkeypatch.setattr(razorpay_service, "webhook_secret", "test_wh_secret")
    owner = await _make_user("wal.owner@fuelflux.com", ["pump_owner"])
    admin_u = await _make_user("wal.admin@fuelflux.com", ["admin", "superadmin"])

    pump = Pump(owner_id=owner.id, name="Wallet Station", address="NH-8")
    await pump.insert()
    pid = str(pump.id)

    owner_hdr = {"Authorization": f"Bearer {create_access_token({'sub': owner.email, 'roles': owner.roles})}"}
    admin_hdr = {"Authorization": f"Bearer {create_access_token({'sub': admin_u.email, 'roles': admin_u.roles, 'scope': 'admin'})}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Bare unverified recharge payload is rejected
        r_bare = await client.post(f"/api/v1/wallet/recharge?pump_id={pid}", json={"amount": 5000}, headers=owner_hdr)
        assert r_bare.status_code == 422

        # 2. Fake signature / nonexistent order is rejected (never increases balance)
        r_forged = await client.post(
            f"/api/v1/wallet/recharge?pump_id={pid}",
            json={"razorpay_order_id": "order_fake_1", "razorpay_payment_id": "pay_fake_1", "razorpay_signature": "bad"},
            headers=owner_hdr,
        )
        assert r_forged.status_code in (400, 404)

        # 3. Non-admin cannot call /wallet/settle
        r_settle_owner = await client.post(f"/api/v1/wallet/settle?pump_id={pid}", json={"amount": 2500}, headers=owner_hdr)
        assert r_settle_owner.status_code in (401, 403)
        r_settle_admin = await client.post(f"/api/v1/wallet/settle?pump_id={pid}", json={"amount": 2500}, headers=admin_hdr)
        assert r_settle_admin.status_code == 200
        assert r_settle_admin.json()["gateway_settled"] == 2500.0

        # 4. Valid order creation + verified payment credits once; duplicate verify/webhook does NOT double credit
        r_ord = await client.post(f"/api/v1/wallet/recharge/create-order?pump_id={pid}", json={"amount": 1500}, headers=owner_hdr)
        assert r_ord.status_code == 200
        order_id = r_ord.json()["order_id"]

        r_ok = await client.post(
            f"/api/v1/wallet/recharge?pump_id={pid}",
            json={"razorpay_order_id": order_id, "razorpay_payment_id": "pay_pump_001", "razorpay_signature": "sim_sig"},
            headers=owner_hdr,
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["new_balance"] == 1500.0

        # Duplicate callback replay returns idempotent response with unchanged balance
        r_dup = await client.post(
            f"/api/v1/wallet/recharge?pump_id={pid}",
            json={"razorpay_order_id": order_id, "razorpay_payment_id": "pay_pump_001", "razorpay_signature": "sim_sig"},
            headers=owner_hdr,
        )
        assert r_dup.status_code == 200
        assert r_dup.json()["already_processed"] is True
        assert r_dup.json()["new_balance"] == 1500.0

        # Duplicate Razorpay webhook for same payment_id also does not double-credit
        wh_payload = json.dumps({
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_pump_001", "order_id": order_id, "amount": 150000}}},
        }).encode("utf-8")
        wh_sig = hmac.new(b"test_wh_secret", wh_payload, hashlib.sha256).hexdigest()
        r_wh = await client.post("/api/v1/webhooks/razorpay/payment", content=wh_payload, headers={"X-Razorpay-Signature": wh_sig})
        assert r_wh.status_code == 200
        pw = await PumpWallet.find_one(PumpWallet.pump_id == pump.id)
        assert pw.balance == 1500.0

        # Webhook amount mismatch is rejected & webhook on fresh order credits once
        r_ord2 = await client.post(f"/api/v1/wallet/recharge/create-order?pump_id={pid}", json={"amount": 500}, headers=owner_hdr)
        assert r_ord2.status_code == 200
        order_id2 = r_ord2.json()["order_id"]

        bad_wh = json.dumps({
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_pump_002", "order_id": order_id2, "amount": 100}}},
        }).encode("utf-8")
        bad_sig = hmac.new(b"test_wh_secret", bad_wh, hashlib.sha256).hexdigest()
        assert (await client.post("/api/v1/webhooks/razorpay/payment", content=bad_wh, headers={"X-Razorpay-Signature": bad_sig})).status_code == 400

        ok_wh = json.dumps({
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_pump_002", "order_id": order_id2, "amount": 50000}}},
        }).encode("utf-8")
        ok_sig = hmac.new(b"test_wh_secret", ok_wh, hashlib.sha256).hexdigest()
        assert (await client.post("/api/v1/webhooks/razorpay/payment", content=ok_wh, headers={"X-Razorpay-Signature": ok_sig})).status_code == 200
        # Replay webhook must stay idempotent
        assert (await client.post("/api/v1/webhooks/razorpay/payment", content=ok_wh, headers={"X-Razorpay-Signature": ok_sig})).status_code == 200
        pw = await PumpWallet.find_one(PumpWallet.pump_id == pump.id)
        assert pw.balance == 2000.0


@pytest.mark.asyncio
async def test_otp_hashing_expiry_attempts_cooldown_and_reuse_prevention(monkeypatch, capfd):
    from src.api.v1 import auth as auth_mod, admin as admin_mod

    sent_codes = []
    monkeypatch.setattr(auth_mod, "send_2fa_email", lambda to_email, otp_code, account_email=None: sent_codes.append(otp_code) or True)
    monkeypatch.setattr(admin_mod, "send_2fa_email", lambda to_email, otp_code, account_email=None: sent_codes.append(otp_code) or True)

    user = await _make_user("otp.user@fuelflux.com", ["pump_owner"])

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Send OTP -> stored hashed, resend within cooldown hits 429
        r1 = await client.post("/api/v1/auth/send-otp", json={"identifier": user.email, "purpose": "verification"})
        assert r1.status_code == 200
        otp1 = sent_codes[-1]

        otp_doc = await OTPCode.find_one(OTPCode.identifier == user.email)
        assert otp_doc is not None
        assert otp_doc.code == ""
        assert otp_doc.code_hash and otp_doc.code_hash != otp1

        r_fast = await client.post("/api/v1/auth/send-otp", json={"identifier": user.email, "purpose": "verification"})
        assert r_fast.status_code == 429
        # 2. Reuse prevention: valid verify consumes OTP; second verify fails
        assert (await client.post("/api/v1/auth/verify-otp", json={"identifier": user.email, "code": otp1, "purpose": "verification"})).status_code == 200
        assert (await client.post("/api/v1/auth/verify-otp", json={"identifier": user.email, "code": otp1, "purpose": "verification"})).status_code == 400

        # 3. Expired OTP is rejected even with correct code
        expired_doc = OTPCode(
            identifier="exp.user@fuelflux.com",
            identifiers=["exp.user@fuelflux.com"],
            code="",
            code_hash=hmac.new(settings.SECRET_KEY.encode(), b"verification:654321", hashlib.sha256).hexdigest(),
            purpose="verification",
            is_used=False,
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1),
        )
        await expired_doc.insert()
        r_exp = await client.post("/api/v1/auth/verify-otp", json={"identifier": "exp.user@fuelflux.com", "code": "654321", "purpose": "verification"})
        assert r_exp.status_code == 400

        # 4. Max failed attempts locks out after 5 bad guesses (returns 429)
        admin_u = await _make_user("sec.admin@fuelflux.com", ["admin"])
        r_adm = await client.post("/api/v1/admin/auth/login", json={"email": admin_u.email, "password": "Pass@1234"})
        assert r_adm.status_code == 200
        adm_otp = sent_codes[-1]
        assert adm_otp not in r_adm.text
        assert adm_otp not in capfd.readouterr().out

        for idx in range(4):
            bad = await client.post("/api/v1/admin/auth/verify-2fa", json={"email": admin_u.email, "code": "000000"})
            assert bad.status_code == 400, f"Attempt {idx+1} expected 400"
        fifth = await client.post("/api/v1/admin/auth/verify-2fa", json={"email": admin_u.email, "code": "000000"})
        assert fifth.status_code == 429

        # Even correct OTP must now fail after lockout
        after_lock = await client.post("/api/v1/admin/auth/verify-2fa", json={"email": admin_u.email, "code": adm_otp})
        assert after_lock.status_code in (400, 429)

        # 5. Multi-worker OTP rate-limit persistence in MongoDB (no in-memory dependency)
        rl_user = await _make_user("worker.otp@fuelflux.com", ["pump_owner"])
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        await OTPRateLimit(
            rate_key=rl_user.email,
            purpose="verification",
            action="send",
            timestamps=[now_utc - timedelta(minutes=i + 1) for i in range(5)],
            updated_at=now_utc,
            expires_at=now_utc + timedelta(minutes=15),
        ).insert()
        # Any worker reading shared MongoDB OTPRateLimit must immediately block with 429
        r_shared_rl = await client.post("/api/v1/auth/send-otp", json={"identifier": rl_user.email, "purpose": "verification"})
        assert r_shared_rl.status_code == 429
        assert "Retry-After" in r_shared_rl.headers


@pytest.mark.asyncio
async def test_otp_endpoints_report_email_delivery_failure(monkeypatch):
    from src.api.v1 import auth as auth_mod, admin as admin_mod

    monkeypatch.setattr(auth_mod, "send_2fa_email", lambda **kwargs: False)
    monkeypatch.setattr(admin_mod, "send_2fa_email", lambda **kwargs: False)
    user = await _make_user("otp.delivery@fuelflux.com", ["pump_owner"])
    admin_user = await _make_user("otp.delivery.admin@fuelflux.com", ["admin"])

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        otp_response = await client.post(
            "/api/v1/auth/send-otp",
            json={"identifier": user.email, "purpose": "verification"},
        )
        admin_response = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": admin_user.email, "password": "Pass@1234"},
        )

    assert otp_response.status_code == 503
    assert admin_response.status_code == 503


@pytest.mark.asyncio
async def test_subscription_feature_enforcement_and_admin_bypass(monkeypatch):
    monkeypatch.setattr(settings, "HYDROTESTING_LAUNCHED", True)
    owner = await _make_user("sub.gate@fuelflux.com", ["pump_owner"])
    admin_u = await _make_user("sub.admin@fuelflux.com", ["admin", "superadmin", "pump_owner"])

    pump = Pump(owner_id=owner.id, name="Feature Pump", address="Surat")
    await pump.insert()
    pid = str(pump.id)

    owner_hdr = {"Authorization": f"Bearer {create_access_token({'sub': owner.email, 'roles': owner.roles})}"}
    adm_hdr = {"Authorization": f"Bearer {create_access_token({'sub': admin_u.email, 'roles': admin_u.roles})}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. No subscription -> 403 NO_SUBSCRIPTION
        r_none = await client.get(f"/api/v1/inventory/items?pump_id={pid}", headers=owner_hdr)
        assert r_none.status_code == 403
        assert r_none.json()["detail"]["code"] == "NO_SUBSCRIPTION"

        # Admin still has access
        assert (await client.get(f"/api/v1/inventory/items?pump_id={pid}", headers=adm_hdr)).status_code == 200

        # 2. Core plan (hydrotesting=False, inventory=True) -> hydrotesting blocked, inventory allowed
        await _attach_subscription(pump, owner, slug="core", hydro=False, all_core=True)
        assert (await client.get(f"/api/v1/inventory/items?pump_id={pid}", headers=owner_hdr)).status_code == 200
        r_hydro_locked = await client.get(f"/api/v1/hydrotesting/summary?pump_id={pid}", headers=owner_hdr)
        assert r_hydro_locked.status_code == 403
        assert r_hydro_locked.json()["detail"]["code"] == "FEATURE_LOCKED"
        assert r_hydro_locked.json()["detail"]["locked"] is True

        # Admin bypasses core hydrotesting lock
        assert (await client.get(f"/api/v1/hydrotesting/summary?pump_id={pid}", headers=adm_hdr)).status_code == 200

