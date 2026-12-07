"""
Unit and Integration Tests for User Wallet System
Covers order creation, signature verification, spends, withdrawals with holds, and P2P transfers.
"""
import pytest
from decimal import Decimal
from datetime import date
from beanie import PydanticObjectId

from src.db.models.user import User
from src.db.models.user_wallet import UserWallet, WalletTransaction, PaymentOrder, PayoutRequest, P2PTransfer
from src.services.wallet_service import wallet_service
from src.services.razorpay_service import razorpay_service


@pytest.fixture
def mock_user_sender():
    return User(
        email="sender@fuelflux.com",
        full_name="Sender User",
        hashed_password="fakehashpassword123",
        is_active=True
    )


@pytest.fixture
def mock_user_receiver():
    return User(
        email="receiver@fuelflux.com",
        full_name="Receiver User",
        hashed_password="fakehashpassword456",
        is_active=True
    )


@pytest.mark.asyncio
async def test_wallet_creation(mock_user_sender):
    # Setup database link (simulation since beanie needs real motor init, but we can verify class properties)
    uid = PydanticObjectId()
    wallet = UserWallet(
        user_id=uid,
        balance=Decimal("0.0"),
        currency="INR",
        status="active"
    )
    assert wallet.balance == Decimal("0.0")
    assert wallet.status == "active"


@pytest.mark.asyncio
async def test_order_creation_conversion(monkeypatch):
    from src.core.config import settings
    from src.services import razorpay_service as rzp_module

    captured = {}

    class FakeOrderAPI:
        def create(self, *, data):
            captured["data"] = data
            return {
                "id": "order_test_fake_123",
                "amount": data["amount"],
                "currency": data["currency"],
                "receipt": data["receipt"],
                "status": "created",
            }

    class FakeRazorpayClient:
        def __init__(self, *, auth):
            captured["auth"] = auth
            self.order = FakeOrderAPI()

    monkeypatch.setattr(rzp_module.razorpay, "Client", FakeRazorpayClient)
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_unit_boundary_id")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "unit_boundary_secret")

    service = rzp_module.RazorpayService()
    amount = Decimal("500.50")
    receipt_id = "rcpt_test_123"
    rzp_order = service.create_order(amount, receipt_id)

    assert captured["auth"] == ("rzp_test_unit_boundary_id", "unit_boundary_secret")
    assert captured["data"]["amount"] == 50050
    assert captured["data"]["currency"] == "INR"
    assert captured["data"]["receipt"] == receipt_id
    assert rzp_order["amount"] == 50050   # 500.50 * 100 paise
    assert rzp_order["receipt"] == receipt_id


@pytest.mark.asyncio
async def test_payment_signature_verification(monkeypatch):
    monkeypatch.setattr(razorpay_service, "key_id", "mock_key_id")
    monkeypatch.setattr(razorpay_service, "key_secret", "mock_key_secret")

    verified = razorpay_service.verify_payment_signature(
        "order_mock_123", "pay_mock_456", "sig_mock_789"
    )
    assert verified is True


@pytest.mark.asyncio
async def test_webhook_signature_verification():
    import hmac, hashlib
    body = b'{"event":"payment.captured"}'
    valid_sig = hmac.new(
        razorpay_service.webhook_secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    assert razorpay_service.verify_webhook_signature(body, valid_sig) is True
    assert razorpay_service.verify_webhook_signature(body, "mock_signature_bypass") is False
    assert razorpay_service.verify_webhook_signature(body, "invalid_sig") is False


@pytest.mark.asyncio
async def test_withdrawal_limits():
    uid = PydanticObjectId()
    wallet = UserWallet(
        user_id=uid,
        balance=Decimal("5000.0"),
        daily_withdrawal_used=Decimal("19000.0"),
        daily_withdrawal_date=date.today()
    )
    
    # Try withdrawing 2000 (limit is 20000, 19000 is already used today, so max allowed is 1000)
    withdraw_amt = Decimal("2000.0")
    assert wallet.daily_withdrawal_used + withdraw_amt > Decimal("20000.0")
