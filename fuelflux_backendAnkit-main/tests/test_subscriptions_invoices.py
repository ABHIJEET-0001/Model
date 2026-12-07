from datetime import datetime, timezone
import pytest
from httpx import AsyncClient, ASGITransport

from main import app
from src.core.database import _seed_canonical_plans
from src.core.security import create_access_token, hash_password
from src.db.models.pump import Pump
from src.db.models.subscription import SubscriptionInvoice, SubscriptionPayment, SubscriptionPlan
from src.db.models.udhaar import (
    UdhaarContract,
    UdhaarCustomer,
    UdhaarInvoice,
    UdhaarTransaction,
)
from src.db.models.user import User


async def _seed_plan(slug: str, name: str, price_monthly: float, *, hydro: bool, all_core: bool = True) -> SubscriptionPlan:
    plan = SubscriptionPlan(
        slug=slug,
        name=name,
        description=f"{name} plan",
        price_monthly=price_monthly,
        price_annual=round(price_monthly * 10.8, 2),
        gst_rate=18.0,
        infrastructure_cost_note="Infrastructure cost billed separately",
        is_active=True,
        is_default=(slug == "core"),
        feature_sales=True,
        feature_inventory=all_core,
        feature_crm=all_core,
        feature_udhaar=all_core,
        feature_analytics=True,
        feature_accounting=all_core,
        feature_logistic=all_core,
        feature_multi_pump=all_core,
        feature_api_access=True,
        feature_priority_support=(slug == "bundle"),
        feature_hydrotesting=hydro,
    )
    await plan.insert()
    return plan


@pytest.mark.asyncio
async def test_subscription_costing_gst_checkout_and_pdf(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_xxxxxxxxxxxxxx")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "secret_xxxxxxxxxxxxxx")
    owner = User(
        full_name="Pump Owner",
        email="sub_owner@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    other_owner = User(
        full_name="Other Owner",
        email="other_sub@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await other_owner.insert()

    pump = Pump(
        owner_id=owner.id,
        name="Highway FuelFlux Hub",
        address="NH-8, Ahmedabad, GJ",
        pump_type="petrol_cng",
        fuel_types="petrol, diesel, cng",
    )
    await pump.insert()

    core = await _seed_plan("core", "Core Station Suite", 6000.0, hydro=False, all_core=True)
    hydro = await _seed_plan("hydrotesting", "CNG Hydrotesting Module", 8000.0, hydro=True, all_core=False)
    bundle = await _seed_plan("bundle", "Complete FuelFlux Bundle", 8000.0, hydro=True, all_core=True)
    await _seed_canonical_plans(SubscriptionPlan)

    owner_token = create_access_token({"sub": owner.email, "role": "pump_owner", "scope": "pump_owner"})
    other_token = create_access_token({"sub": other_owner.email, "role": "pump_owner", "scope": "pump_owner"})
    owner_hdr = {"Authorization": f"Bearer {owner_token}"}
    other_hdr = {"Authorization": f"Bearer {other_token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Public plans expose official monthly + annual GST totals; legacy bundle stays retired.
        plans_res = await client.get("/api/v1/subscriptions/plans")
        assert plans_res.status_code == 200
        plans = {p["slug"]: p for p in plans_res.json()["data"]["plans"]}
        assert plans["core"]["pricing_breakdown"]["monthly"]["subtotal_amount"] == 6000.0
        assert plans["core"]["pricing_breakdown"]["monthly"]["gst_amount"] == 1080.0
        assert plans["core"]["pricing_breakdown"]["monthly"]["total_amount"] == 7080.0
        assert plans["core"]["pricing_breakdown"]["annual"]["subtotal_amount"] == 64800.0
        assert plans["core"]["pricing_breakdown"]["annual"]["gst_amount"] == 11664.0
        assert plans["core"]["pricing_breakdown"]["annual"]["total_amount"] == 76464.0
        assert plans["hydrotesting"]["pricing_breakdown"]["monthly"]["total_amount"] == 9440.0
        assert plans["hydrotesting"]["pricing_breakdown"]["annual"]["subtotal_amount"] == 86400.0
        assert plans["hydrotesting"]["pricing_breakdown"]["annual"]["gst_amount"] == 15552.0
        assert plans["hydrotesting"]["pricing_breakdown"]["annual"]["total_amount"] == 101952.0
        assert "bundle" not in plans
        assert plans["hydrotesting"]["price_annual"] == 86400.0
        assert all(plans["hydrotesting"]["features"].values())
        assert plans["core"]["features"]["hydrotesting"] is False
        assert plans["hydrotesting"]["features"]["hydrotesting"] is True
        # The bundle document is preserved, but not sold as an active plan.
        assert (await SubscriptionPlan.get(bundle.id)).is_active is False
        assert "separately" in plans["core"]["infrastructure_cost_note"].lower()

        # 2. Other owner cannot create order for another user's pump (IDOR check)
        idor_order = await client.post(
            "/api/v1/subscriptions/create-order",
            json={"pump_id": str(pump.id), "plan_id": "core", "billing_cycle": "monthly"},
            headers=other_hdr,
        )
        assert idor_order.status_code == 403

        # 3. Resolve plan by slug ("core") & compute INR 7080 incl. GST
        order_res = await client.post(
            "/api/v1/subscriptions/create-order",
            json={"pump_id": str(pump.id), "plan_id": str(core.slug), "billing_cycle": "monthly"},
            headers=owner_hdr,
        )
        assert order_res.status_code == 200
        od = order_res.json()["data"]
        assert od["subtotal_amount"] == 6000.0
        assert od["gst_amount"] == 1080.0
        assert od["total_amount"] == 7080.0
        assert od["amount"] == 708000

        # 4. Reject forged mock signature
        bad_verify = await client.post(
            "/api/v1/subscriptions/verify-payment",
            json={
                "razorpay_order_id": od["order_id"],
                "razorpay_payment_id": od["mock_payment_id"],
                "razorpay_signature": "mock_sig",
                "pump_id": str(pump.id),
                "billing_cycle": "monthly",
            },
            headers=owner_hdr,
        )
        assert bad_verify.status_code == 400

        # 5. Valid mock HMAC signature activates subscription & creates GST invoice
        ok_verify = await client.post(
            "/api/v1/subscriptions/verify-payment",
            json={
                "razorpay_order_id": od["order_id"],
                "razorpay_payment_id": od["mock_payment_id"],
                "razorpay_signature": od["mock_signature"],
                "pump_id": str(pump.id),
                "billing_cycle": "monthly",
            },
            headers=owner_hdr,
        )
        assert ok_verify.status_code == 200
        inv = ok_verify.json()["data"]["invoice"]
        assert inv is not None
        assert inv["invoice_number"].startswith("FF-SUB-")
        assert inv["cgst_amount"] == 540.0
        assert inv["sgst_amount"] == 540.0
        assert inv["total_amount"] == 7080.0

        # 6. Idempotent verify replay returns existing invoice without creating a 2nd one
        replay = await client.post(
            "/api/v1/subscriptions/verify-payment",
            json={
                "razorpay_order_id": od["order_id"],
                "razorpay_payment_id": od["mock_payment_id"],
                "razorpay_signature": od["mock_signature"],
                "pump_id": str(pump.id),
                "billing_cycle": "monthly",
            },
            headers=owner_hdr,
        )
        assert replay.status_code == 200
        assert await SubscriptionInvoice.find().count() == 1

        # 7. Download PDF works for owner & blocked for non-owner
        pdf_res = await client.get(f"/api/v1/subscriptions/invoices/{inv['id']}/pdf", headers=owner_hdr)
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"] == "application/pdf"
        assert pdf_res.content.startswith(b"%PDF")

        other_pdf = await client.get(f"/api/v1/subscriptions/invoices/{inv['id']}/pdf", headers=other_hdr)
        assert other_pdf.status_code == 404

        # 8. Core excludes Hydrotesting; the 8000 plan retains entitlement for future launch.
        assert bundle.id != hydro.id
        sub_check = await client.get(f"/api/v1/subscriptions/my-subscription?pump_id={pump.id}", headers=owner_hdr)
        assert sub_check.status_code == 200
        assert sub_check.json()["data"]["features"]["hydrotesting"] is False


@pytest.mark.asyncio
async def test_udhaar_invoice_customer_access_and_pdf():
    owner = User(
        full_name="Station Owner",
        email="inv_owner@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    fleet = User(
        full_name="Fleet Partner",
        email="fleet_inv@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["logistic"],
        verification_status="verified",
        is_active=True,
    )
    await fleet.insert()

    stranger_fleet = User(
        full_name="Other Fleet",
        email="other_fleet@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["logistic"],
        verification_status="verified",
        is_active=True,
    )
    await stranger_fleet.insert()

    pump = Pump(owner_id=owner.id, name="Metro Pump", address="Ring Road, Surat", pump_type="petrol", fuel_types="diesel")
    await pump.insert()

    customer = UdhaarCustomer(
        pump_id=pump.id,
        name="Western Logistics Pvt Ltd",
        contact_email="fleet_inv@example.com",
        party_account_id=fleet.id,
    )
    await customer.insert()

    now = datetime.now(timezone.utc)
    contract = UdhaarContract(
        customer_id=customer.id,
        pump_id=pump.id,
        valid_from=now,
        valid_to=now,
        total_credit_limit=100000.0,
    )
    await contract.insert()

    inv = UdhaarInvoice(
        contract_id=contract.id,
        customer_id=customer.id,
        pump_id=pump.id,
        cycle_start=now,
        cycle_end=now,
        total_amount=5250.0,
        rounded_amount=5250.0,
        invoice_number="FF-UDH-2026-0001",
    )
    await inv.insert()

    txn = UdhaarTransaction(
        contract_id=contract.id,
        customer_id=customer.id,
        pump_id=pump.id,
        item_name="Diesel",
        quantity=55.0,
        amount=5250.0,
        invoice_id=inv.id,
    )
    await txn.insert()

    fleet_tok = create_access_token({"sub": fleet.email, "role": "logistic", "scope": "logistic"})
    stranger_tok = create_access_token({"sub": stranger_fleet.email, "role": "logistic", "scope": "logistic"})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        my_inv = await client.get("/api/v1/udhaar/my-invoices", headers={"Authorization": f"Bearer {fleet_tok}"})
        assert my_inv.status_code == 200
        assert len(my_inv.json()["invoices"]) == 1
        assert my_inv.json()["invoices"][0]["invoice_number"] == "FF-UDH-2026-0001"

        pdf_ok = await client.get(
            f"/api/v1/udhaar/invoices/{inv.id}/pdf",
            headers={"Authorization": f"Bearer {fleet_tok}"},
        )
        assert pdf_ok.status_code == 200
        assert pdf_ok.content.startswith(b"%PDF")

        pdf_denied = await client.get(
            f"/api/v1/udhaar/invoices/{inv.id}/pdf",
            headers={"Authorization": f"Bearer {stranger_tok}"},
        )
        assert pdf_denied.status_code == 403


@pytest.mark.asyncio
async def test_manual_receipt_upload_admin_verification_and_feature_unlock():
    from pathlib import Path
    from src.core.feature_gate import enforce_pump_feature
    from fastapi import HTTPException

    owner = User(
        full_name="Manual Pay Owner",
        email="manual_sub_owner@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    admin = User(
        full_name="Platform Admin",
        email="receipt_admin@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["admin"],
        is_active=True,
    )
    await admin.insert()

    pump = Pump(
        owner_id=owner.id,
        name="Receipt Gate Station",
        address="NH-48, Pune, MH",
        pump_type="petrol_cng",
        fuel_types="petrol, diesel, cng",
        status="approved",
    )
    await pump.insert()

    bundle = await _seed_plan("bundle", "Complete FuelFlux Bundle", 14000.0, hydro=True, all_core=True)
    await _seed_canonical_plans(SubscriptionPlan)
    owner_token = create_access_token({"sub": owner.email, "role": "pump_owner", "scope": "pump_owner"})
    admin_token = create_access_token({"sub": admin.email, "role": "admin", "scope": "admin"})
    owner_hdr = {"Authorization": f"Bearer {owner_token}"}
    admin_hdr = {"Authorization": f"Bearer {admin_token}"}

    created_paths: list[Path] = []
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Before payment/approval, features are strictly locked (403 NO_SUBSCRIPTION)
            with pytest.raises(HTTPException) as exc_before:
                await enforce_pump_feature(pump.id, "inventory", owner)
            assert exc_before.value.status_code == 403
            assert exc_before.value.detail["code"] == "NO_SUBSCRIPTION"

            # 2. Owner uploads receipt for Bundle plan
            receipt_bytes = b"%PDF-1.4 sample receipt proof\n%%EOF"
            sub_res = await client.post(
                "/api/v1/subscriptions/submit-receipt",
                data={
                    "pump_id": str(pump.id),
                    "plan_id": "bundle",
                    "billing_cycle": "monthly",
                    "transaction_reference": "UTR9988776655",
                    "manual_note": "NEFT transfer from HDFC",
                },
                files={"receipt": ("hdfc_receipt.pdf", receipt_bytes, "application/pdf")},
                headers=owner_hdr,
            )
            assert sub_res.status_code == 200
            pay_id = sub_res.json()["data"]["payment"]["id"]

            pay_doc = await SubscriptionPayment.get(pay_id)
            if pay_doc and pay_doc.receipt_path:
                created_paths.append(Path("private_uploads/subscription_receipts") / pay_doc.receipt_path)

            # 3. Duplicate UTR rejected with 409
            dup_res = await client.post(
                "/api/v1/subscriptions/submit-receipt",
                data={
                    "pump_id": str(pump.id),
                    "plan_id": "bundle",
                    "billing_cycle": "monthly",
                    "transaction_reference": "UTR9988776655",
                },
                files={"receipt": ("dup.pdf", receipt_bytes, "application/pdf")},
                headers=owner_hdr,
            )
            assert dup_res.status_code == 409

            # 4. While pending_verification, my-subscription reflects pending & features REMAIN LOCKED
            my_sub_pending = await client.get(
                f"/api/v1/subscriptions/my-subscription?pump_id={pump.id}",
                headers=owner_hdr,
            )
            assert my_sub_pending.status_code == 200
            assert my_sub_pending.json()["data"]["status"] == "pending_verification"
            assert my_sub_pending.json()["data"]["features"] == {}

            with pytest.raises(HTTPException) as exc_pending:
                await enforce_pump_feature(pump.id, "hydrotesting", owner)
            assert exc_pending.value.status_code == 403

            # 5. Pump owner cannot access admin approval endpoints
            non_admin = await client.get(
                "/api/v1/admin/subscriptions/receipt-verifications",
                headers=owner_hdr,
            )
            assert non_admin.status_code in (401, 403)

            # 6. Admin lists pending receipts & inspects uploaded file
            queue_res = await client.get(
                "/api/v1/admin/subscriptions/receipt-verifications?status=pending_verification",
                headers=admin_hdr,
            )
            assert queue_res.status_code == 200
            verifs = queue_res.json()["data"]["verifications"]
            assert len(verifs) == 1
            assert verifs[0]["transaction_reference"] == "UTR9988776655"
            assert verifs[0]["has_receipt"] is True

            file_res = await client.get(
                f"/api/v1/admin/subscriptions/payments/{pay_id}/receipt",
                headers=admin_hdr,
            )
            assert file_res.status_code == 200
            assert file_res.content == receipt_bytes

            # 7. Reject without reason fails (400); reject with reason marks rejected & keeps locked
            bad_rej = await client.post(
                f"/api/v1/admin/subscriptions/payments/{pay_id}/reject",
                json={"reason": ""},
                headers=admin_hdr,
            )
            assert bad_rej.status_code == 400

            rej_res = await client.post(
                f"/api/v1/admin/subscriptions/payments/{pay_id}/reject",
                json={"reason": "UTR not visible cleanly"},
                headers=admin_hdr,
            )
            assert rej_res.status_code == 200

            sub_rej = await client.get(
                f"/api/v1/subscriptions/my-subscription?pump_id={pump.id}",
                headers=owner_hdr,
            )
            assert sub_rej.json()["data"]["status"] == "rejected"
            assert sub_rej.json()["data"]["features"] == {}

            # 8. Owner re-submits corrected receipt, Admin approves -> features UNLOCK + GST invoice generated
            resub = await client.post(
                "/api/v1/subscriptions/submit-receipt",
                data={
                    "pump_id": str(pump.id),
                    "plan_id": str(bundle.id),
                    "billing_cycle": "monthly",
                    "transaction_reference": "UTR9988776699",
                },
                files={"receipt": ("clear_receipt.png", b"\x89PNG\r\n\x1a\nfakeimg", "image/png")},
                headers=owner_hdr,
            )
            assert resub.status_code == 200
            pay2_id = resub.json()["data"]["payment"]["id"]
            pay2_doc = await SubscriptionPayment.get(pay2_id)
            if pay2_doc and pay2_doc.receipt_path:
                created_paths.append(Path("private_uploads/subscription_receipts") / pay2_doc.receipt_path)

            app_res = await client.post(
                f"/api/v1/admin/subscriptions/payments/{pay2_id}/approve",
                json={"admin_note": "Verified in HDFC statement"},
                headers=admin_hdr,
            )
            assert app_res.status_code == 200
            assert app_res.json()["data"]["status"] == "active"
            assert app_res.json()["data"]["invoice"]["total_amount"] == 9440.0

            # Double-approve is blocked cleanly (409)
            dup_app = await client.post(
                f"/api/v1/admin/subscriptions/payments/{pay2_id}/approve",
                json={},
                headers=admin_hdr,
            )
            assert dup_app.status_code == 409

            # Features are NOW unlocked on backend & my-subscription!
            await enforce_pump_feature(pump.id, "inventory", owner)
            await enforce_pump_feature(pump.id, "hydrotesting", owner)

            my_sub_active = await client.get(
                f"/api/v1/subscriptions/my-subscription?pump_id={pump.id}",
                headers=owner_hdr,
            )
            assert my_sub_active.status_code == 200
            assert my_sub_active.json()["data"]["status"] == "active"
            assert my_sub_active.json()["data"]["billing_cycle"] == "monthly"
            assert my_sub_active.json()["data"]["features"]["inventory"] is True
            assert my_sub_active.json()["data"]["features"]["hydrotesting"] is True
    finally:
        for p in created_paths:
            if p.exists():
                p.unlink()


@pytest.mark.asyncio
async def test_annual_razorpay_annual_receipt_security_and_admin_management(monkeypatch):
    from pathlib import Path
    from src.db.models.subscription import PumpSubscription

    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_xxxxxxxxxxxxxx")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "secret_xxxxxxxxxxxxxx")

    owner = User(
        full_name="Annual Station Owner",
        email="annual_owner@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    admin = User(
        full_name="Billing Admin",
        email="annual_admin@example.com",
        hashed_password=hash_password("Pass1234!"),
        roles=["admin"],
        is_active=True,
    )
    await admin.insert()

    pump = Pump(
        owner_id=owner.id,
        name="Annual Energy Station",
        address="SG Highway, Ahmedabad",
        pump_type="petrol_cng",
        fuel_types="petrol, diesel, cng",
        status="approved",
    )
    await pump.insert()

    await _seed_canonical_plans(SubscriptionPlan)
    monthly_only_plan = SubscriptionPlan(
        slug="monthly_only_custom",
        name="Monthly Only Custom",
        description="Monthly only test plan",
        price_monthly=5000.0,
        price_annual=None,
        is_active=True,
    )
    await monthly_only_plan.insert()

    inactive_plan = SubscriptionPlan(
        slug="retired_custom",
        name="Retired Custom",
        description="Inactive plan",
        price_monthly=5000.0,
        price_annual=54000.0,
        is_active=False,
    )
    await inactive_plan.insert()

    owner_hdr = {"Authorization": f"Bearer {create_access_token({'sub': owner.email, 'role': 'pump_owner', 'scope': 'pump_owner'})}"}
    admin_hdr = {"Authorization": f"Bearer {create_access_token({'sub': admin.email, 'role': 'admin', 'scope': 'admin'})}"}

    created_paths: list[Path] = []
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Missing annual price & inactive plan reject cleanly without falling back to monthly
            no_annual_order = await client.post(
                "/api/v1/subscriptions/create-order",
                json={"pump_id": str(pump.id), "plan_id": "monthly_only_custom", "billing_cycle": "annual"},
                headers=owner_hdr,
            )
            assert no_annual_order.status_code == 400

            inactive_order = await client.post(
                "/api/v1/subscriptions/create-order",
                json={"pump_id": str(pump.id), "plan_id": "retired_custom", "billing_cycle": "monthly"},
                headers=owner_hdr,
            )
            assert inactive_order.status_code == 404

            # 2. Razorpay annual checkout (All Features: 86,400 + 18% GST = 1,01,952 -> 10,195,200 paise)
            ann_order = await client.post(
                "/api/v1/subscriptions/create-order",
                json={"pump_id": str(pump.id), "plan_id": "hydrotesting", "billing_cycle": "annual"},
                headers=owner_hdr,
            )
            assert ann_order.status_code == 200
            od = ann_order.json()["data"]
            assert od["billing_cycle"] == "annual"
            assert od["subtotal_amount"] == 86400.0
            assert od["gst_amount"] == 15552.0
            assert od["total_amount"] == 101952.0
            assert od["amount"] == 10195200

            # Reject plan/billing_cycle tampering on verify
            cycle_mismatch = await client.post(
                "/api/v1/subscriptions/verify-payment",
                json={
                    "razorpay_order_id": od["order_id"],
                    "razorpay_payment_id": od["mock_payment_id"],
                    "razorpay_signature": od["mock_signature"],
                    "pump_id": str(pump.id),
                    "billing_cycle": "monthly",
                },
                headers=owner_hdr,
            )
            assert cycle_mismatch.status_code == 400

            # Admin cannot manually approve a non-manual Razorpay payment
            rzp_pay = await SubscriptionPayment.find_one(SubscriptionPayment.razorpay_order_id == od["order_id"])
            assert rzp_pay is not None
            non_manual_app = await client.post(
                f"/api/v1/admin/subscriptions/payments/{rzp_pay.id}/approve",
                json={},
                headers=admin_hdr,
            )
            assert non_manual_app.status_code == 400

            # Tampered stored amount cannot verify
            rzp_pay.amount = 100.0
            await rzp_pay.save()
            tampered_verify = await client.post(
                "/api/v1/subscriptions/verify-payment",
                json={
                    "razorpay_order_id": od["order_id"],
                    "razorpay_payment_id": od["mock_payment_id"],
                    "razorpay_signature": od["mock_signature"],
                    "pump_id": str(pump.id),
                    "billing_cycle": "annual",
                },
                headers=owner_hdr,
            )
            assert tampered_verify.status_code == 400
            rzp_pay.amount = 101952.0
            await rzp_pay.save()

            # Valid annual verification creates 365-day active subscription + annual GST invoice
            ok_ann = await client.post(
                "/api/v1/subscriptions/verify-payment",
                json={
                    "razorpay_order_id": od["order_id"],
                    "razorpay_payment_id": od["mock_payment_id"],
                    "razorpay_signature": od["mock_signature"],
                    "pump_id": str(pump.id),
                    "billing_cycle": "annual",
                },
                headers=owner_hdr,
            )
            assert ok_ann.status_code == 200
            ann_inv = ok_ann.json()["data"]["invoice"]
            assert ann_inv["billing_cycle"] == "annual"
            assert ann_inv["subtotal_amount"] == 86400.0
            assert ann_inv["gst_amount"] == 15552.0
            assert ann_inv["total_amount"] == 101952.0
            assert ann_inv["payment_method"] == "upi"

            ann_sub = await PumpSubscription.get(ok_ann.json()["data"]["subscription_id"])
            assert ann_sub.billing_cycle == "annual"
            assert (ann_sub.end_date - ann_sub.start_date).days == 365

            # 3. Manual receipt upload validation (fake magic bytes, missing annual price, inactive plan)
            fake_png = await client.post(
                "/api/v1/subscriptions/submit-receipt",
                data={"pump_id": str(pump.id), "plan_id": "core", "billing_cycle": "annual", "transaction_reference": "UTRFAKEPNG01"},
                files={"receipt": ("evil.png", b"<html>not an image</html>", "image/png")},
                headers=owner_hdr,
            )
            assert fake_png.status_code == 400

            inactive_manual = await client.post(
                "/api/v1/subscriptions/submit-receipt",
                data={"pump_id": str(pump.id), "plan_id": "retired_custom", "billing_cycle": "annual", "transaction_reference": "UTRINACTIVE1"},
                files={"receipt": ("ok.pdf", b"%PDF-1.4 ok\n%%EOF", "application/pdf")},
                headers=owner_hdr,
            )
            assert inactive_manual.status_code == 404

            # 4. Annual manual receipt (Core Annual: 64,800 + 18% GST = 76,464) -> Admin approval validates amount & grants 365d
            core_ann_res = await client.post(
                "/api/v1/subscriptions/submit-receipt",
                data={
                    "pump_id": str(pump.id),
                    "plan_id": "core",
                    "billing_cycle": "annual",
                    "transaction_reference": "UTRCOREANN2026",
                    "manual_note": "IMPS Annual Core transfer",
                },
                files={"receipt": ("core_ann.pdf", b"%PDF-1.4 valid receipt\n%%EOF", "application/pdf")},
                headers=owner_hdr,
            )
            assert core_ann_res.status_code == 200
            pay_ann_id = core_ann_res.json()["data"]["payment"]["id"]
            pay_ann_doc = await SubscriptionPayment.get(pay_ann_id)
            if pay_ann_doc and pay_ann_doc.receipt_path:
                created_paths.append(Path("private_uploads/subscription_receipts") / pay_ann_doc.receipt_path)
            assert pay_ann_doc.billing_cycle == "annual"
            assert pay_ann_doc.amount == 76464.0

            # Tampered amount on manual payment cannot be approved by Admin
            pay_ann_doc.amount = 7080.0
            await pay_ann_doc.save()
            tampered_app = await client.post(
                f"/api/v1/admin/subscriptions/payments/{pay_ann_id}/approve",
                json={},
                headers=admin_hdr,
            )
            assert tampered_app.status_code == 400
            pay_ann_doc.amount = 76464.0
            await pay_ann_doc.save()

            # Valid Admin approval issues annual GST invoice with manual_receipt method & reference
            ok_manual_app = await client.post(
                f"/api/v1/admin/subscriptions/payments/{pay_ann_id}/approve",
                json={"admin_note": "Verified INR 76,464 NEFT"},
                headers=admin_hdr,
            )
            assert ok_manual_app.status_code == 200
            man_inv = ok_manual_app.json()["data"]["invoice"]
            assert man_inv["billing_cycle"] == "annual"
            assert man_inv["subtotal_amount"] == 64800.0
            assert man_inv["gst_amount"] == 11664.0
            assert man_inv["total_amount"] == 76464.0
            assert man_inv["payment_method"] == "manual_receipt"
            assert man_inv["transaction_reference"] == "UTRCOREANN2026"

            # 5. Admin plan create/update with annual pricing + assign annual subscription + block bundle reactivation
            create_plan = await client.post(
                "/api/v1/admin/subscriptions/plans",
                json={
                    "slug": "custom_annual",
                    "name": "Custom Annual Tier",
                    "price_monthly": 7000,
                    "price_annual": 75600,
                    "features": {"sales": True, "inventory": True},
                },
                headers=admin_hdr,
            )
            assert create_plan.status_code == 200
            new_plan_id = create_plan.json()["data"]["plan"]["id"]
            assert create_plan.json()["data"]["plan"]["price_annual"] == 75600.0

            assign_ann = await client.post(
                "/api/v1/admin/subscriptions/pump-subscriptions/assign",
                json={"pump_id": str(pump.id), "plan_id": new_plan_id, "billing_cycle": "annual"},
                headers=admin_hdr,
            )
            assert assign_ann.status_code == 200
            assigned_sub_id = assign_ann.json()["data"]["subscription"]["id"]
            assigned_sub = await PumpSubscription.get(assigned_sub_id)
            assert assigned_sub.billing_cycle == "annual"
            assert (assigned_sub.end_date - assigned_sub.start_date).days == 365

            bundle_plan = await SubscriptionPlan.find_one(SubscriptionPlan.slug == "bundle")
            if bundle_plan:
                reactivate = await client.patch(
                    f"/api/v1/admin/subscriptions/plans/{bundle_plan.id}",
                    json={"is_active": True},
                    headers=admin_hdr,
                )
                assert reactivate.status_code == 400
    finally:
        for p in created_paths:
            if p.exists():
                p.unlink()
