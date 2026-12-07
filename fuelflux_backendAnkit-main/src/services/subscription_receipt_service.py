"""
Subscription Receipt Upload, Verification & Activation Service.

Stores uploaded payment receipts privately outside public static directories,
serves them strictly to authorized owners/admins, and unlocks subscription plan
features only after server-side Razorpay verification or explicit Admin approval.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from typing import Any, Dict, Optional, Tuple
import uuid

from beanie.operators import In
from fastapi import HTTPException, UploadFile
from fastapi.responses import Response

from src.core.pricing import normalize_billing_cycle, resolve_plan_cycle_price
from src.db.models.pump import Pump
from src.db.models.subscription import (
    PumpSubscription,
    SubscriptionInvoice,
    SubscriptionPayment,
    SubscriptionPlan,
)
from src.db.models.user import User
from src.services.subscription_invoice_service import (
    compute_gst_breakdown,
    create_subscription_invoice,
    subscription_invoice_to_dict,
)

SUBSCRIPTION_RECEIPTS_DIR = Path("private_uploads/subscription_receipts")
ALLOWED_RECEIPT_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
EXT_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}
ALLOWED_RECEIPT_MIME = set(EXT_MEDIA_TYPES.values()) | {"application/x-pdf"}
MAX_RECEIPT_BYTES = 10 * 1024 * 1024  # 10 MB
RECEIPT_CHUNK_BYTES = 64 * 1024


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_receipt_magic_bytes(ext: str, header: bytes) -> bool:
    if ext == ".pdf":
        return header.startswith(b"%PDF-")
    if ext in {".jpg", ".jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    return False


async def save_receipt_file(file: UploadFile) -> Tuple[str, str, str]:
    """Stream-validate and persist an uploaded subscription receipt outside public static dirs."""
    orig_name = Path(file.filename or "receipt.png").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_RECEIPT_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported receipt file format. Upload JPG, PNG, WEBP, or PDF.",
        )

    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type and content_type not in ALLOWED_RECEIPT_MIME and content_type != "application/octet-stream":
        raise HTTPException(
            status_code=400,
            detail="Invalid receipt MIME type. Upload JPG, PNG, WEBP, or PDF.",
        )

    SUBSCRIPTION_RECEIPTS_DIR.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^\w\-]", "_", Path(orig_name).stem)[:48] or "receipt"
    stored_name = f"{uuid.uuid4().hex[:16]}_{safe_stem}{ext}"
    dest = SUBSCRIPTION_RECEIPTS_DIR / stored_name

    total_bytes = 0
    header = bytearray()
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await file.read(RECEIPT_CHUNK_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_RECEIPT_BYTES:
                    raise HTTPException(status_code=413, detail="Receipt file exceeds 10 MB limit.")
                if len(header) < 16:
                    header.extend(chunk[: 16 - len(header)])
                out.write(chunk)
    except Exception:
        if dest.exists():
            dest.unlink(missing_ok=True)
        raise

    if total_bytes == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded receipt file is empty.")

    if not _validate_receipt_magic_bytes(ext, bytes(header)):
        dest.unlink(missing_ok=True)
        raise HTTPException(
            status_code=400,
            detail="Receipt file content does not match its declared JPG, PNG, WEBP, or PDF format.",
        )

    resolved_media = EXT_MEDIA_TYPES.get(ext, content_type or "application/octet-stream")
    return orig_name, resolved_media, stored_name


def build_receipt_file_response(pay: SubscriptionPayment) -> Response:
    """Safely read and return an uploaded receipt file without exposing directory paths."""
    if not pay.receipt_path:
        raise HTTPException(status_code=404, detail="No receipt uploaded for this payment.")

    base_dir = SUBSCRIPTION_RECEIPTS_DIR.resolve()
    target = (base_dir / Path(pay.receipt_path).name).resolve()
    try:
        target.relative_to(base_dir)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid receipt path.")

    if not target.is_file():
        raise HTTPException(status_code=404, detail="Receipt file not found on server.")

    filename = pay.receipt_filename or target.name
    safe_dl = re.sub(r"[^\w.\-]", "_", filename)
    media_type = pay.receipt_content_type or EXT_MEDIA_TYPES.get(target.suffix.lower(), "application/octet-stream")
    return Response(
        content=target.read_bytes(),
        media_type=media_type,
        headers={
            "Content-Disposition": f'inline; filename="{safe_dl}"',
            "Cache-Control": "no-store",
        },
    )


def serialize_subscription_payment(
    pay: SubscriptionPayment,
    *,
    pump: Optional[Pump] = None,
    plan: Optional[SubscriptionPlan] = None,
    owner: Optional[User] = None,
    invoice: Optional[SubscriptionInvoice] = None,
) -> Dict[str, Any]:
    return {
        "id": str(pay.id),
        "pump_subscription_id": str(pay.pump_subscription_id) if pay.pump_subscription_id else None,
        "pump_id": str(pay.pump_id) if pay.pump_id else None,
        "pump_name": pump.name if pump else None,
        "owner_id": str(pay.owner_id) if pay.owner_id else None,
        "owner_name": owner.full_name if owner else None,
        "owner_email": owner.email if owner else None,
        "owner_phone": owner.phone if owner else None,
        "plan_id": str(pay.plan_id) if pay.plan_id else None,
        "plan_name": plan.name if plan else None,
        "plan_slug": getattr(plan, "slug", None) if plan else None,
        "billing_cycle": pay.billing_cycle,
        "subtotal_amount": pay.subtotal_amount,
        "gst_rate": pay.gst_rate,
        "gst_amount": pay.gst_amount,
        "amount": pay.amount,
        "currency": pay.currency,
        "status": pay.status,
        "payment_method": getattr(pay, "payment_method", "manual_receipt" if pay.is_manual else "upi"),
        "is_manual": bool(pay.is_manual),
        "transaction_reference": getattr(pay, "transaction_reference", None) or pay.razorpay_payment_id,
        "upi_intent_uri": getattr(pay, "upi_intent_uri", None),
        "failure_reason": getattr(pay, "failure_reason", None),
        "manual_note": pay.manual_note,
        "rejection_reason": getattr(pay, "rejection_reason", None),
        "has_receipt": bool(getattr(pay, "receipt_path", None)),
        "receipt_filename": getattr(pay, "receipt_filename", None),
        "receipt_content_type": getattr(pay, "receipt_content_type", None),
        "razorpay_payment_id": pay.razorpay_payment_id,
        "razorpay_order_id": pay.razorpay_order_id,
        "invoice_id": str(pay.invoice_id) if pay.invoice_id else (str(invoice.id) if invoice else None),
        "invoice": subscription_invoice_to_dict(invoice) if invoice else None,
        "verified_at": pay.verified_at.isoformat() if pay.verified_at else None,
        "paid_at": pay.paid_at.isoformat() if pay.paid_at else None,
        "created_at": pay.created_at.isoformat() if pay.created_at else None,
    }


async def activate_verified_subscription_payment(
    pay: SubscriptionPayment,
    *,
    payment_id: str,
    signature: Optional[str] = None,
    payment_method: str = "upi",
    owner: Optional[User] = None,
    admin_note: Optional[str] = None,
) -> Tuple[PumpSubscription, Optional[SubscriptionInvoice], bool]:
    """
    Idempotently verify pricing, claim a pending/failed SubscriptionPayment,
    activate a paid PumpSubscription (30d monthly / 365d annual), and issue GST invoice.
    Returns `(subscription, invoice, already_processed)`.
    """
    if pay.status == "paid":
        existing_sub = await PumpSubscription.get(pay.pump_subscription_id) if pay.pump_subscription_id else None
        existing_inv = await SubscriptionInvoice.find_one(SubscriptionInvoice.payment_id == pay.id)
        return existing_sub, existing_inv, True

    if pay.status not in ("pending", "failed"):
        raise HTTPException(
            status_code=409,
            detail=f"Payment order is in '{pay.status}' state and cannot be verified.",
        )

    dup_pay_id = await SubscriptionPayment.find_one(
        SubscriptionPayment.razorpay_payment_id == payment_id,
        SubscriptionPayment.id != pay.id,
        SubscriptionPayment.status == "paid",
    )
    if dup_pay_id:
        raise HTTPException(status_code=409, detail="Razorpay payment ID already processed.")

    plan = await SubscriptionPlan.get(pay.plan_id) if pay.plan_id else None
    if not plan or not plan.is_active or (getattr(plan, "slug", None) or "").lower() in ("bundle", "starter") or (getattr(plan, "name", None) or "").strip().lower() == "starter":
        raise HTTPException(status_code=400, detail="Ordered plan is inactive or retired.")

    effective_cycle = normalize_billing_cycle(pay.billing_cycle)
    expected_base = resolve_plan_cycle_price(plan, effective_cycle)
    expected = compute_gst_breakdown(expected_base, float(getattr(plan, "gst_rate", 18.0) or 18.0))
    if abs(float(pay.amount or 0.0) - expected["total_amount"]) > 0.01:
        raise HTTPException(
            status_code=400,
            detail="Stored payment amount does not match server plan pricing.",
        )

    previous_status = pay.status
    claim = await SubscriptionPayment.find(
        SubscriptionPayment.id == pay.id,
        In(SubscriptionPayment.status, ["pending", "failed"]),
    ).update({"$set": {"status": "verifying"}})
    if getattr(claim, "modified_count", 1) == 0:
        latest = await SubscriptionPayment.get(pay.id)
        if latest and latest.status == "paid":
            existing_sub = await PumpSubscription.get(latest.pump_subscription_id) if latest.pump_subscription_id else None
            existing_inv = await SubscriptionInvoice.find_one(SubscriptionInvoice.payment_id == latest.id)
            return existing_sub, existing_inv, True
        raise HTTPException(status_code=409, detail="Payment verification already in progress.")

    now = _utc_now()
    try:
        await PumpSubscription.find(
            PumpSubscription.pump_id == pay.pump_id,
            In(PumpSubscription.status, ["active", "trial", "pending_verification", "payment_pending"]),
        ).update({"$set": {"status": "cancelled", "updated_at": now}})

        end_date = now + timedelta(days=365 if effective_cycle == "annual" else 30)
        sub = PumpSubscription(
            pump_id=pay.pump_id,
            plan_id=pay.plan_id,
            owner_id=pay.owner_id,
            billing_cycle=effective_cycle,
            status="active",
            start_date=now,
            end_date=end_date,
            trial_end=None,
            trial_days_granted=0,
            admin_note=admin_note,
            activated_at=now,
        )
        await sub.insert()

        pay.pump_subscription_id = sub.id
        pay.razorpay_payment_id = payment_id
        if signature is not None:
            pay.razorpay_signature = signature
        pay.payment_method = payment_method
        pay.transaction_reference = payment_id
        pay.failure_reason = None
        pay.verified_at = now
        pay.status = "paid"
        pay.paid_at = now
        pay.updated_at = now
        await pay.save()

        pump = await Pump.get(pay.pump_id)
        resolved_owner = owner or (await User.get(pay.owner_id) if pay.owner_id else None)
        invoice = await create_subscription_invoice(
            plan=plan,
            sub=sub,
            payment=pay,
            user=resolved_owner,
            pump=pump,
        )
        return sub, invoice, False
    except Exception:
        await SubscriptionPayment.find(
            SubscriptionPayment.id == pay.id,
            SubscriptionPayment.status == "verifying",
        ).update({"$set": {"status": previous_status}})
        raise


async def approve_manual_subscription_payment(
    pay: SubscriptionPayment,
    *,
    admin: User,
    admin_note: Optional[str] = None,
) -> Tuple[PumpSubscription, Optional[SubscriptionInvoice]]:
    """
    Strictly verify and approve a pending manual subscription payment:
    - Enforces is_manual == True, status == pending_verification, valid receipt & cycle
    - Verifies active non-retired plan, pump ownership, and exact server-side pricing
    - Atomically claims the pending payment to prevent duplicate invoice/activation races
    - Activates the new PumpSubscription (30d monthly / 365d annual) + issues GST invoice
    """
    if not getattr(pay, "is_manual", False) or getattr(pay, "payment_method", "razorpay") != "manual_receipt":
        raise HTTPException(status_code=400, detail="Only manual receipt payments can be approved here.")

    if pay.status == "paid":
        raise HTTPException(status_code=409, detail="This payment receipt has already been verified and approved.")
    if pay.status != "pending_verification":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot approve payment in '{pay.status}' status. Only pending_verification receipts can be approved.",
        )

    if not getattr(pay, "receipt_path", None):
        raise HTTPException(status_code=400, detail="No uploaded payment receipt attached to this record.")

    try:
        cycle = normalize_billing_cycle(pay.billing_cycle)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    plan = await SubscriptionPlan.get(pay.plan_id) if pay.plan_id else None
    if not plan or not plan.is_active or (getattr(plan, "slug", None) or "").lower() in ("bundle", "starter") or (getattr(plan, "name", None) or "").strip().lower() == "starter":
        raise HTTPException(status_code=400, detail="Selected subscription plan is inactive or retired.")

    try:
        expected_base = resolve_plan_cycle_price(plan, cycle)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    gst_rate = float(getattr(plan, "gst_rate", 18.0) or 18.0)
    expected = compute_gst_breakdown(expected_base, gst_rate)

    if (
        pay.subtotal_amount is None
        or abs(float(pay.subtotal_amount) - expected["subtotal_amount"]) > 0.01
        or abs(float(pay.gst_amount or 0.0) - expected["gst_amount"]) > 0.01
        or abs(float(pay.amount or 0.0) - expected["total_amount"]) > 0.01
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Stored payment amount (INR {pay.amount:,.2f}) does not match expected "
                f"server pricing (INR {expected['total_amount']:,.2f}) for {plan.name} ({cycle})."
            ),
        )

    pump = await Pump.get(pay.pump_id) if pay.pump_id else None
    owner = await User.get(pay.owner_id) if pay.owner_id else None
    if not pump or not owner or str(pump.owner_id) != str(owner.id):
        raise HTTPException(status_code=400, detail="Invalid pump or owner relationship on payment record.")

    # Atomic claim to prevent concurrent duplicate approvals
    claim = await SubscriptionPayment.find(
        SubscriptionPayment.id == pay.id,
        SubscriptionPayment.status == "pending_verification",
        SubscriptionPayment.is_manual == True,
    ).update({"$set": {"status": "processing"}})
    if getattr(claim, "modified_count", 1) == 0:
        raise HTTPException(status_code=409, detail="This payment receipt has already been processed.")

    now = _utc_now()
    try:
        await PumpSubscription.find(
            PumpSubscription.pump_id == pay.pump_id,
            In(PumpSubscription.status, ["active", "trial", "pending_verification"]),
        ).update({"$set": {"status": "cancelled", "updated_at": now}})

        end_date = now + timedelta(days=365 if cycle == "annual" else 30)

        sub = PumpSubscription(
            pump_id=pay.pump_id,
            plan_id=pay.plan_id,
            owner_id=pay.owner_id,
            billing_cycle=cycle,
            status="active",
            start_date=now,
            end_date=end_date,
            admin_note=admin_note or pay.manual_note or "Verified manual payment receipt",
            activated_by=admin.id,
            activated_at=now,
        )
        await sub.insert()

        pay.pump_subscription_id = sub.id
        pay.status = "paid"
        pay.verified_by = admin.id
        pay.verified_at = now
        pay.paid_at = now
        pay.rejection_reason = None
        if admin_note:
            pay.manual_note = admin_note
        await pay.save()

        invoice = await create_subscription_invoice(
            plan=plan,
            sub=sub,
            payment=pay,
            user=owner,
            pump=pump,
        )
        return sub, invoice
    except Exception:
        # Roll back intermediate status if activation failed before completion
        await SubscriptionPayment.find(
            SubscriptionPayment.id == pay.id,
            SubscriptionPayment.status == "processing",
        ).update({"$set": {"status": "pending_verification"}})
        raise
