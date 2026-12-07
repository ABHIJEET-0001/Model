"""
FastAPI Router for Razorpay & RazorpayX Webhooks
Processes captured payments and payout processed/failed events with signature verification.
"""
from fastapi import APIRouter, Request, Header, HTTPException, status
from typing import Dict, Any
from decimal import Decimal
from datetime import datetime
from pymongo.errors import DuplicateKeyError
import json
import structlog

from src.services.razorpay_service import razorpay_service
from src.services.subscription_invoice_service import compute_gst_breakdown
from src.services.subscription_receipt_service import activate_verified_subscription_payment
from src.core.database import mongo_transaction
from src.core.pricing import normalize_billing_cycle, resolve_plan_cycle_price
from src.db.models.pump import Pump
from src.db.models.subscription import SubscriptionPayment, SubscriptionPlan
from src.db.models.wallet import PumpWallet
from src.db.models.user_wallet import (
    UserWallet, WalletTransaction, PaymentOrder, PayoutRequest, WalletAuditLog
)

log = structlog.get_logger()
router = APIRouter(prefix="/webhooks/razorpay", tags=["webhooks"])


@router.post("/payment")
async def handle_payment_webhook(
    request: Request,
    x_signature: str = Header(..., alias="X-Razorpay-Signature")
):
    """
    Handles Razorpay standard payment webhooks (e.g. payment.captured).
    Credits user wallet balance safely.
    """
    body = await request.body()
    
    # 1. Signature check
    verified = razorpay_service.verify_webhook_signature(body, x_signature)
    if not verified:
        log.error("webhook_signature_verification_failed", type="payment")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")

    # 2. Parse payload
    try:
        event = json.loads(body.decode('utf-8'))
        event_name = event.get("event")
        log.info("payment_webhook_received", webhook_event=event_name)
    except Exception as e:
        log.error("webhook_json_parse_failed", error=str(e))
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    if event_name not in ("payment.captured", "payment.failed"):
        return {"status": "skipped", "message": f"Event {event_name} not handled"}

    # Extract details
    try:
        payment_entity = event["payload"]["payment"]["entity"]
        payment_id = payment_entity.get("id")
        order_id = payment_entity["order_id"]
        amount_paise = payment_entity.get("amount", 0)
        amount_inr = Decimal(amount_paise) / Decimal("100")
    except KeyError as e:
        log.error("webhook_missing_fields", error=str(e))
        raise HTTPException(status_code=400, detail="Missing required webhook payload fields")

    if event_name == "payment.failed":
        sub_pay = await SubscriptionPayment.find_one(
            SubscriptionPayment.razorpay_order_id == order_id
        )
        if not sub_pay:
            return {"status": "ignored", "message": "Associated payment order not found"}
        if sub_pay.status == "paid":
            return {"status": "ok", "message": "Payment already settled"}
        reason = str(
            payment_entity.get("error_description")
            or payment_entity.get("error_reason")
            or "UPI payment failed"
        ).strip()[:300]
        sub_pay.status = "failed"
        sub_pay.failure_reason = reason
        if payment_id:
            sub_pay.razorpay_payment_id = payment_id
        sub_pay.updated_at = datetime.utcnow()
        await sub_pay.save()
        log.info("subscription_webhook_payment_failed", order_id=order_id, reason=reason)
        return {"status": "ok", "message": "Subscription payment marked failed"}

    if not payment_id:
        raise HTTPException(status_code=400, detail="Missing payment id in captured webhook")

    payment_method = str(payment_entity.get("method") or "upi").strip().lower()

    # 3. Process credit atomically
    async with mongo_transaction() as session:
        # Check payment order
        order = await PaymentOrder.find_one(
            PaymentOrder.razorpay_order_id == order_id,
            session=session
        )
        if not order:
            return await _process_subscription_payment_captured(
                order_id=order_id,
                payment_id=payment_id,
                amount_paise=int(amount_paise),
                payment_method=payment_method,
            )

        if order.status == "paid":
            log.info("webhook_payment_already_processed", payment_id=payment_id)
            return {"status": "ok", "message": "Already processed"}

        if int(amount_paise) != int(order.amount):
            log.error(
                "webhook_amount_mismatch",
                payment_id=payment_id,
                order_id=order_id,
                expected_paise=order.amount,
                received_paise=amount_paise,
            )
            raise HTTPException(status_code=400, detail="Payment amount mismatch")

        # Idempotency check on WalletTransaction (supports both user wallet & pump wallet recharges)
        existing_txn = await WalletTransaction.find_one(
            {
                "$or": [
                    {"reference_id": payment_id},
                    {"idempotency_key": f"add_money:{payment_id}"},
                    {"idempotency_key": f"pump_recharge:{payment_id}"},
                ]
            },
            session=session,
        )
        if existing_txn:
            log.warning("webhook_duplicate_txn_prevented", payment_id=payment_id)
            order.status = "paid"
            await order.save(session=session)
            return {"status": "ok", "message": "Already credited"}

        # Fetch wallet (UserWallet first, then PumpWallet)
        user_wallet = await UserWallet.find_one(UserWallet.id == order.wallet_id, session=session)
        pump_wallet = None
        if not user_wallet:
            pump_wallet = await PumpWallet.find_one(PumpWallet.id == order.wallet_id, session=session)
        if not user_wallet and not pump_wallet:
            log.error("webhook_wallet_not_found", wallet_id=str(order.wallet_id))
            return {"status": "error", "message": "Wallet not found"}

        if user_wallet:
            balance_before = user_wallet.balance
            balance_after = balance_before + order.amount_inr
            idempotency_key = f"add_money:{payment_id}"
            category = "add_money"
            audit_user_id = user_wallet.user_id
            audit_action = "ADD_MONEY_WEBHOOK"
        else:
            balance_before = Decimal(str(pump_wallet.balance))
            balance_after = balance_before + Decimal(str(order.amount_inr))
            idempotency_key = f"pump_recharge:{payment_id}"
            category = "pump_recharge"
            pump_doc = await Pump.get(pump_wallet.pump_id, session=session)
            audit_user_id = pump_doc.owner_id if pump_doc else order.wallet_id
            audit_action = "PUMP_WALLET_RECHARGE_WEBHOOK"

        # Insert ledger transaction BEFORE mutating balance so DuplicateKeyError stops double-credit
        txn = WalletTransaction(
            wallet_id=order.wallet_id,
            type="credit",
            amount=Decimal(str(order.amount_inr)),
            balance_after=balance_after,
            category=category,
            reference_id=payment_id,
            status="success",
            idempotency_key=idempotency_key,
            metadata={"webhook_event": event_name, "rzp_order_id": order_id}
        )
        try:
            await txn.insert(session=session)
        except DuplicateKeyError:
            log.warning("webhook_duplicate_key_prevented", payment_id=payment_id)
            order.status = "paid"
            await order.save(session=session)
            return {"status": "ok", "message": "Already credited"}

        # Update wallet balance & order status
        if user_wallet:
            user_wallet.balance = balance_after
            user_wallet.updated_at = datetime.utcnow()
            await user_wallet.save(session=session)
        else:
            pump_wallet.balance = float(balance_after)
            pump_wallet.updated_at = datetime.utcnow()
            await pump_wallet.save(session=session)

        order.status = "paid"
        await order.save(session=session)

        # Audit trail
        audit = WalletAuditLog(
            wallet_id=order.wallet_id,
            user_id=audit_user_id,
            action=audit_action,
            amount=Decimal(str(order.amount_inr)),
            balance_before=balance_before,
            balance_after=balance_after,
            performed_by="webhook",
            metadata_json=f'{{"payment_id": "{payment_id}", "event": "{event_name}"}}'
        )
        await audit.insert(session=session)

    log.info("webhook_payment_captured_success", payment_id=payment_id, amount=str(amount_inr))
    return {"status": "ok", "message": "Wallet credited successfully"}


async def _process_subscription_payment_captured(
    *,
    order_id: str,
    payment_id: str,
    amount_paise: int,
    payment_method: str,
) -> Dict[str, Any]:
    sub_pay = await SubscriptionPayment.find_one(
        SubscriptionPayment.razorpay_order_id == order_id
    )
    if not sub_pay:
        log.error("webhook_order_not_found", order_id=order_id)
        return {"status": "ignored", "message": "Associated payment order not found"}

    if sub_pay.status == "paid":
        log.info("subscription_webhook_already_processed", payment_id=payment_id, order_id=order_id)
        return {"status": "ok", "message": "Already processed"}

    if payment_method and payment_method != "upi":
        raise HTTPException(
            status_code=400,
            detail=f"Payment method '{payment_method}' is not enabled for subscriptions. Only UPI is supported.",
        )

    plan = await SubscriptionPlan.get(sub_pay.plan_id) if sub_pay.plan_id else None
    if not plan or not plan.is_active or getattr(plan, "slug", None) == "bundle":
        raise HTTPException(status_code=400, detail="Ordered plan is inactive or retired")

    cycle = normalize_billing_cycle(sub_pay.billing_cycle)
    expected_base = resolve_plan_cycle_price(plan, cycle)
    expected = compute_gst_breakdown(expected_base, float(getattr(plan, "gst_rate", 18.0) or 18.0))
    if int(amount_paise) != int(expected["amount_paise"]):
        log.error(
            "subscription_webhook_amount_mismatch",
            payment_id=payment_id,
            order_id=order_id,
            expected_paise=expected["amount_paise"],
            received_paise=amount_paise,
        )
        raise HTTPException(status_code=400, detail="Payment amount mismatch")

    sub, _, already_processed = await activate_verified_subscription_payment(
        sub_pay,
        payment_id=payment_id,
        payment_method="upi",
    )
    log.info(
        "subscription_webhook_payment_captured",
        order_id=order_id,
        payment_id=payment_id,
        subscription_id=str(sub.id) if sub else None,
        already_processed=already_processed,
    )
    return {
        "status": "ok",
        "message": "Already processed" if already_processed else "Subscription activated via webhook",
        "subscription_id": str(sub.id) if sub else None,
    }


@router.post("/payout")
async def handle_payout_webhook(
    request: Request,
    x_signature: str = Header(..., alias="X-Razorpay-Signature")
):
    """
    Handles RazorpayX Payout webhooks (e.g. payout.processed, payout.failed, payout.reversed).
    Settles or reverses pending withdrawal balances atomically.
    """
    body = await request.body()

    # 1. Signature check
    verified = razorpay_service.verify_webhook_signature(body, x_signature)
    if not verified:
        log.error("webhook_signature_verification_failed", type="payout")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")

    # 2. Parse payload
    try:
        event = json.loads(body.decode('utf-8'))
        event_name = event.get("event")
        log.info("payout_webhook_received", webhook_event=event_name)
    except Exception as e:
        log.error("webhook_json_parse_failed", error=str(e))
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    if event_name not in ("payout.processed", "payout.failed", "payout.reversed"):
        return {"status": "skipped", "message": f"Event {event_name} not handled"}

    # Extract details
    try:
        payout_entity = event["payload"]["payout"]["entity"]
        payout_id = payout_entity["id"]
        reference_id = payout_entity.get("reference_id")
        amount_paise = payout_entity["amount"]
        amount_inr = Decimal(amount_paise) / Decimal("100")
    except KeyError as e:
        log.error("payout_webhook_missing_fields", error=str(e))
        raise HTTPException(status_code=400, detail="Missing required webhook payload fields")

    # 3. Process status change atomically
    async with mongo_transaction() as session:
        # Find associated payout request
        payout = await PayoutRequest.find_one(
            (PayoutRequest.razorpay_payout_id == payout_id) | (PayoutRequest.idempotency_key == reference_id),
            session=session
        )
        if not payout:
            log.error("webhook_payout_request_not_found", payout_id=payout_id, reference_id=reference_id)
            return {"status": "ignored", "message": "Payout request match not found"}

        # Find ledger transaction
        txn = await WalletTransaction.find_one(
            WalletTransaction.reference_id == payout_id,
            session=session
        )
        if not txn:
            # Fallback check on idempotency key
            txn = await WalletTransaction.find_one(
                WalletTransaction.idempotency_key == payout.idempotency_key,
                session=session
            )
            if not txn:
                log.error("webhook_payout_transaction_not_found", payout_id=payout_id)
                return {"status": "error", "message": "Ledger transaction match not found"}

        wallet = await UserWallet.find_one(UserWallet.id == payout.wallet_id, session=session)
        if not wallet:
            log.error("webhook_payout_wallet_not_found", wallet_id=str(payout.wallet_id))
            return {"status": "error", "message": "Wallet not found"}

        # Event handlers
        if event_name == "payout.processed":
            if payout.status == "processed":
                return {"status": "ok", "message": "Already processed"}

            # Successful processed → Balance permanently deducted now
            balance_before = wallet.balance
            balance_after = balance_before - amount_inr

            # Deduct balance
            wallet.balance = balance_after
            wallet.updated_at = datetime.utcnow()
            await wallet.save(session=session)

            # Update transaction
            txn.status = "success"
            txn.balance_after = balance_after
            txn.reference_id = payout_id
            await txn.save(session=session)

            # Update payout request
            payout.status = "processed"
            payout.processed_at = datetime.utcnow()
            await payout.save(session=session)

            # Audit trail
            audit = WalletAuditLog(
                wallet_id=wallet.id,
                user_id=wallet.user_id,
                action="WITHDRAWAL_PROCESSED_WEBHOOK",
                amount=amount_inr,
                balance_before=balance_before,
                balance_after=balance_after,
                performed_by="webhook",
                metadata_json=f'{{"payout_id": "{payout_id}"}}'
            )
            await audit.insert(session=session)
            log.info("webhook_payout_processed_success", payout_id=payout_id, user_id=str(wallet.user_id))

        elif event_name in ("payout.failed", "payout.reversed"):
            if payout.status in ("failed", "reversed"):
                return {"status": "ok", "message": "Already failed/reversed"}

            # Release daily limit hold so they can retry
            wallet.daily_withdrawal_used = max(Decimal("0.0"), wallet.daily_withdrawal_used - amount_inr)
            await wallet.save(session=session)

            # Update transaction status (balance was never deducted, so no credit refund needed)
            txn.status = "reversed" if event_name == "payout.reversed" else "failed"
            txn.reference_id = payout_id
            await txn.save(session=session)

            # Update payout request
            payout.status = "reversed" if event_name == "payout.reversed" else "failed"
            payout.failure_reason = payout_entity.get("status_details", {}).get("description") or f"Gateway reported: {event_name}"
            await payout.save(session=session)

            # Audit trail
            audit = WalletAuditLog(
                wallet_id=wallet.id,
                user_id=wallet.user_id,
                action="WITHDRAWAL_FAILED_WEBHOOK",
                amount=amount_inr,
                balance_before=wallet.balance,
                balance_after=wallet.balance,
                performed_by="webhook",
                metadata_json=f'{{"payout_id": "{payout_id}", "status": "{event_name}"}}'
            )
            await audit.insert(session=session)
            log.info("webhook_payout_failure_reconciled", payout_id=payout_id, event=event_name)

    return {"status": "ok", "message": "Webhook processed successfully"}
