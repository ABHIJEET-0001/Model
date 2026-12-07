# src/api/v1/admin_subscriptions.py
# Admin-only Subscription Management API
# All routes here require a valid admin token (scope="admin").
# Mounted at /admin/subscriptions/... so the frontend's simple
# `startsWith('/admin')` token-routing rule works correctly.

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from datetime import datetime, timedelta
import structlog
from beanie import PydanticObjectId
from beanie.operators import In

from src.core.pricing import PRICING_REVISION, normalize_billing_cycle, resolve_plan_cycle_price
from src.db.models.subscription import SubscriptionPlan, PumpSubscription, SubscriptionPayment, SubscriptionInvoice
from src.db.models.pump import Pump
from src.db.models.user import User
from src.api.v1.admin import get_current_admin, write_audit_log
from src.api.v1.subscriptions import plan_to_dict  # reuse the same serializer
from src.services.subscription_invoice_service import (
    render_subscription_invoice_pdf,
    subscription_invoice_to_dict,
)
from src.services.subscription_receipt_service import (
    approve_manual_subscription_payment,
    build_receipt_file_response,
    serialize_subscription_payment,
)

log = structlog.get_logger()
router = APIRouter(prefix="/admin/subscriptions", tags=["admin-subscriptions"])


def _parse_optional_price_annual(raw) -> float | None:
    if raw in (None, "", 0, "0"):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="price_annual must be a valid positive number.")
    if val < 0:
        raise HTTPException(status_code=400, detail="price_annual cannot be negative.")
    return val if val > 0 else None


# ═══════════════════════════════════════════════════════════════
#  ADMIN — PLAN MANAGEMENT
# ═══════════════════════════════════════════════════════════════

@router.get("/plans")
async def admin_list_plans(
    admin: User = Depends(get_current_admin),
):
    """All subscription plans (active + inactive), excluding retired bundle/starter plans. Admin-only."""
    raw_plans = await SubscriptionPlan.find(SubscriptionPlan.slug != "bundle").sort("price_monthly").to_list()
    plans = [
        p for p in raw_plans
        if (getattr(p, "slug", None) or "").strip().lower() not in ("bundle", "starter")
        and (getattr(p, "name", None) or "").strip().lower() != "starter"
    ]
    return {"success": True, "data": {"plans": [plan_to_dict(p) for p in plans]}}


@router.post("/plans")
async def admin_create_plan(
    payload: dict,
    admin:   User = Depends(get_current_admin),
):
    """
    Admin creates a new subscription plan (supporting both monthly & annual pricing).
    """
    slug = (payload.get("slug") or "").strip().lower() or None
    name_clean = str(payload.get("name") or "").strip().lower()
    if slug in ("bundle", "starter") or name_clean == "starter":
        raise HTTPException(status_code=400, detail="Legacy bundle and starter plans are retired and cannot be created.")

    price_annual = _parse_optional_price_annual(payload.get("price_annual"))
    features = payload.get("features", {})
    limits   = payload.get("limits", {})

    existing = await SubscriptionPlan.find_one(
        SubscriptionPlan.name == payload.get("name")
    )
    if existing:
        return JSONResponse(status_code=400, content={"success": False, "message": "Plan name already exists."})

    plan = SubscriptionPlan(
        slug          = slug,
        name          = payload.get("name"),
        description   = payload.get("description", ""),
        price_monthly = float(payload.get("price_monthly", 0)),
        price_annual  = price_annual,
        gst_rate      = float(payload.get("gst_rate", 18.0)),
        infrastructure_cost_note = payload.get("infrastructure_cost_note") or "Infrastructure (edge cameras, servers & cloud hosting) billed separately",
        is_active     = payload.get("is_active", True),
        is_default    = payload.get("is_default", False),
        pricing_revision = PRICING_REVISION,
        created_by    = PydanticObjectId(admin.id),

        # Features
        feature_sales            = features.get("sales", True),
        feature_inventory        = features.get("inventory", False),
        feature_crm              = features.get("crm", False),
        feature_udhaar           = features.get("udhaar", False),
        feature_analytics        = features.get("analytics", False),
        feature_accounting       = features.get("accounting", False),
        feature_logistic         = features.get("logistic", False),
        feature_multi_pump       = features.get("multi_pump", False),
        feature_api_access       = features.get("api_access", False),
        feature_priority_support = features.get("priority_support", False),
        feature_hydrotesting     = features.get("hydrotesting", False),

        # Limits
        max_staff           = int(limits.get("max_staff", 3)),
        max_pumps           = int(limits.get("max_pumps", 1)),
        max_tanks           = int(limits.get("max_tanks", 2)),
        report_history_days = int(limits.get("report_history_days", 30)),
        default_trial_days  = 0,
    )

    # If this is default, unset others
    if plan.is_default:
        await SubscriptionPlan.find(SubscriptionPlan.is_default == True).update({"$set": {"is_default": False}})

    await plan.insert()
    await write_audit_log(
        admin,
        action="SUBSCRIPTION_PLAN_CREATED",
        target_type="subscription_plan",
        target_id=str(plan.id),
        metadata={"name": plan.name, "price_monthly": plan.price_monthly, "price_annual": plan.price_annual},
    )
    return {"success": True, "message": f"Plan '{plan.name}' created.", "data": {"plan": plan_to_dict(plan)}}


@router.patch("/plans/{plan_id}")
async def admin_update_plan(
    plan_id: str,
    payload: dict,
    admin:   User = Depends(get_current_admin),
):
    """Update any field of a subscription plan (including annual pricing)."""
    plan = await SubscriptionPlan.get(PydanticObjectId(plan_id))
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found.")

    if (plan.slug in ("bundle", "starter") or (plan.name or "").strip().lower() == "starter") and payload.get("is_active"):
        raise HTTPException(status_code=400, detail="Legacy bundle and starter plans are discontinued.")
    if payload.get("slug") in ("bundle", "starter") or str(payload.get("name") or "").strip().lower() == "starter":
        raise HTTPException(status_code=400, detail="Cannot use retired bundle or starter plan identifiers.")

    features = payload.get("features", {})
    limits   = payload.get("limits", {})

    if "price_annual" in payload:
        plan.price_annual = _parse_optional_price_annual(payload["price_annual"])

    # Scalar fields (free trials are permanently disabled; force default_trial_days = 0)
    for field in ["slug", "name", "description", "price_monthly", "gst_rate", "infrastructure_cost_note", "is_active", "is_default"]:
        if field in payload:
            setattr(plan, field, payload[field])
    plan.default_trial_days = 0

    # Feature flags
    feature_map = {
        "sales": "feature_sales", "inventory": "feature_inventory",
        "crm": "feature_crm", "udhaar": "feature_udhaar",
        "analytics": "feature_analytics", "accounting": "feature_accounting",
        "logistic": "feature_logistic", "multi_pump": "feature_multi_pump",
        "api_access": "feature_api_access", "priority_support": "feature_priority_support",
        "hydrotesting": "feature_hydrotesting",
    }
    for key, col in feature_map.items():
        if key in features:
            setattr(plan, col, features[key])

    # Limits
    for field in ["max_staff", "max_pumps", "max_tanks", "report_history_days"]:
        if field in limits:
            setattr(plan, field, limits[field])

    if payload.get("is_default"):
        await SubscriptionPlan.find(
            SubscriptionPlan.id != plan.id, SubscriptionPlan.is_default == True
        ).update({"$set": {"is_default": False}})

    plan.pricing_revision = max(getattr(plan, "pricing_revision", 0) or 0, PRICING_REVISION)
    plan.updated_at = datetime.utcnow()
    await plan.save()
    await write_audit_log(
        admin,
        action="SUBSCRIPTION_PLAN_UPDATED",
        target_type="subscription_plan",
        target_id=str(plan.id),
        metadata={"name": plan.name, "price_monthly": plan.price_monthly, "price_annual": plan.price_annual},
    )
    return {"success": True, "message": "Plan updated.", "data": {"plan": plan_to_dict(plan)}}


@router.delete("/plans/{plan_id}")
async def admin_delete_plan(
    plan_id: str,
    admin:   User = Depends(get_current_admin),
):
    """Soft delete — marks plan inactive."""
    plan = await SubscriptionPlan.get(PydanticObjectId(plan_id))
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found.")
    plan.is_active = False
    await plan.save()
    await write_audit_log(
        admin,
        action="SUBSCRIPTION_PLAN_DEACTIVATED",
        target_type="subscription_plan",
        target_id=str(plan.id),
        metadata={"name": plan.name},
    )
    return {"success": True, "message": f"Plan '{plan.name}' deactivated."}


# ═══════════════════════════════════════════════════════════════
#  ADMIN — PUMP SUBSCRIPTION MANAGEMENT
# ═══════════════════════════════════════════════════════════════

@router.get("")
@router.get("/")
@router.get("/pump-subscriptions")
async def admin_list_pump_subscriptions(
    status: str = Query(None),
    page:   int = Query(1, ge=1),
    limit:  int = Query(20, ge=1, le=100),
    admin:  User = Depends(get_current_admin),
):
    """All pump subscriptions with plan + pump details. Admin-only."""
    find_query = {}
    if status:
        find_query["status"] = status

    query = PumpSubscription.find(find_query)
    total = await query.count()
    subs  = await query.skip((page-1)*limit).limit(limit).to_list()

    # Pre-fetch plans & pumps
    plan_ids = list({s.plan_id for s in subs})
    pump_ids = list({s.pump_id for s in subs})

    plans = await SubscriptionPlan.find(In(SubscriptionPlan.id, plan_ids)).to_list()
    pumps = await Pump.find(In(Pump.id, pump_ids)).to_list()

    plan_map = {p.id: p for p in plans}
    pump_map = {p.id: p for p in pumps}

    response_subs = []
    for s in subs:
        plan = plan_map.get(s.plan_id)
        pump = pump_map.get(s.pump_id)
        response_subs.append({
            "id":            str(s.id),
            "pump_id":       str(s.pump_id),
            "pump_name":     pump.name if pump else "N/A",
            "plan_id":       str(s.plan_id),
            "plan_name":     plan.name if plan else "N/A",
            "billing_cycle": s.billing_cycle,
            "status":        s.status,
            "start_date":    s.start_date.isoformat() if s.start_date else None,
            "end_date":      s.end_date.isoformat() if s.end_date else None,
            "trial_end":     s.trial_end.isoformat() if s.trial_end else None,
            "trial_days_granted": s.trial_days_granted,
            "admin_note":    s.admin_note,
            "features":      plan_to_dict(plan)["features"] if plan else {},
            "limits":        plan_to_dict(plan)["limits"] if plan else {},
        })

    return {
        "success": True,
        "subscriptions": response_subs,
        "data": {
            "subscriptions": response_subs,
            "total": total, "page": page,
        }
    }


@router.post("/pump-subscriptions/assign")
async def admin_assign_subscription(
    payload: dict,
    admin:   User = Depends(get_current_admin),
):
    """
    Admin assigns a monthly or annual paid plan to a pump.
    Free trials are permanently discontinued.
    """
    pump_id    = payload.get("pump_id")
    plan_id    = payload.get("plan_id")
    trial_days = int(payload.get("trial_days") or 0)
    if trial_days > 0:
        raise HTTPException(
            status_code=400,
            detail="Free trials are disabled. Assign an active paid subscription instead.",
        )
    note       = payload.get("admin_note", "")
    try:
        cycle = normalize_billing_cycle(payload.get("billing_cycle", "monthly"))
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    pump = await Pump.get(PydanticObjectId(pump_id))
    plan = await SubscriptionPlan.get(PydanticObjectId(plan_id))
    if not pump: raise HTTPException(status_code=404, detail="Pump not found.")
    if not plan or not plan.is_active or plan.slug in ("bundle", "starter") or (plan.name or "").strip().lower() == "starter":
        raise HTTPException(status_code=404, detail="Plan is not available.")

    try:
        resolve_plan_cycle_price(plan, cycle)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    # Deactivate existing active/trial/pending_verification subscriptions
    await PumpSubscription.find(
        PumpSubscription.pump_id == pump.id,
        In(PumpSubscription.status, ["active", "trial", "pending_verification", "payment_pending"])
    ).update({"$set": {"status": "cancelled"}})

    now      = datetime.utcnow()
    end_date = now + timedelta(days=365 if cycle == "annual" else 30)

    sub = PumpSubscription(
        pump_id            = pump.id,
        plan_id            = plan.id,
        owner_id           = pump.owner_id,
        billing_cycle      = cycle,
        status             = "active",
        start_date         = now,
        end_date           = end_date,
        trial_end          = None,
        trial_days_granted = 0,
        admin_note         = note,
        activated_by       = admin.id,
        activated_at       = now,
    )
    await sub.insert()

    await write_audit_log(
        admin,
        action="SUBSCRIPTION_ASSIGNED",
        target_type="pump_subscription",
        target_id=str(sub.id),
        metadata={"pump_id": str(pump.id), "plan_id": str(plan.id), "billing_cycle": cycle},
    )

    # Formatted output
    sub_dict = {
        "id":            str(sub.id),
        "pump_id":       str(sub.pump_id),
        "pump_name":     pump.name,
        "plan_id":       str(sub.plan_id),
        "plan_name":     plan.name,
        "billing_cycle": sub.billing_cycle,
        "status":        sub.status,
        "start_date":    sub.start_date.isoformat() if sub.start_date else None,
        "end_date":      sub.end_date.isoformat() if sub.end_date else None,
        "admin_note":    sub.admin_note,
        "features":      plan_to_dict(plan)["features"],
        "limits":        plan_to_dict(plan)["limits"],
    }

    return {
        "success": True,
        "message": f"Plan '{plan.name}' assigned to '{pump.name}'.",
        "data": {"subscription": sub_dict},
    }


@router.patch("/pump-subscriptions/{sub_id}/trial")
async def admin_update_trial(
    sub_id:  str,
    payload: dict,
    admin:   User = Depends(get_current_admin),
):
    """Free trials are permanently discontinued."""
    raise HTTPException(
        status_code=410,
        detail="Free trials are permanently disabled. Assign or activate a paid subscription plan instead.",
    )


@router.patch("/pump-subscriptions/{sub_id}/activate")
async def admin_activate_subscription(
    sub_id:  str,
    payload: dict,
    admin:   User = Depends(get_current_admin),
):
    """Manually activate a monthly or annual subscription (e.g. after offline payment)."""
    sub = await PumpSubscription.get(PydanticObjectId(sub_id))
    if not sub: raise HTTPException(status_code=404, detail="Subscription not found.")

    plan = await SubscriptionPlan.get(sub.plan_id)
    if not plan or not plan.is_active or plan.slug in ("bundle", "starter") or (plan.name or "").strip().lower() == "starter":
        raise HTTPException(status_code=400, detail="Plan is inactive or retired.")

    try:
        cycle = normalize_billing_cycle(payload.get("billing_cycle") or sub.billing_cycle or "monthly")
        resolve_plan_cycle_price(plan, cycle)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    now      = datetime.utcnow()
    end_date = now + timedelta(days=365 if cycle == "annual" else 30)

    sub.status       = "active"
    sub.billing_cycle = cycle
    sub.start_date   = now
    sub.end_date     = end_date
    sub.activated_by = admin.id
    sub.activated_at = now
    sub.admin_note   = payload.get("admin_note", sub.admin_note)
    sub.updated_at   = datetime.utcnow()
    await sub.save()

    await write_audit_log(
        admin,
        action="SUBSCRIPTION_ACTIVATED",
        target_type="pump_subscription",
        target_id=str(sub.id),
        metadata={"pump_id": str(sub.pump_id), "billing_cycle": cycle},
    )

    return {"success": True, "message": "Subscription activated.", "data": {"billing_cycle": cycle, "end_date": end_date.isoformat()}}


@router.get("/invoices")
async def admin_list_subscription_invoices(
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(get_current_admin),
):
    """List all GST subscription tax invoices across stations. Admin-only."""
    q = SubscriptionInvoice.find_all().sort("-issued_at")
    total = await q.count()
    items = await q.skip((page - 1) * limit).limit(limit).to_list()
    return {
        "success": True,
        "data": {
            "total": total,
            "invoices": [subscription_invoice_to_dict(inv) for inv in items],
        },
    }


@router.get("/invoices/{invoice_id}/pdf")
async def admin_download_subscription_invoice_pdf(
    invoice_id: str,
    admin: User = Depends(get_current_admin),
):
    """Download any subscription GST invoice PDF as Admin."""
    try:
        inv_oid = PydanticObjectId(invoice_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid invoice_id")
    inv = await SubscriptionInvoice.get(inv_oid)
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    pdf_bytes = render_subscription_invoice_pdf(inv)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{inv.invoice_number}.pdf"',
            "Cache-Control": "no-store",
        },
    )


# ═══════════════════════════════════════════════════════════════
#  ADMIN — PAYMENT RECEIPT VERIFICATION & APPROVAL
# ═══════════════════════════════════════════════════════════════

@router.get("/receipt-verifications")
async def admin_list_receipt_verifications(
    status: str = Query("pending_verification"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(get_current_admin),
):
    """
    List pump owner subscription payments with uploaded receipts for Admin verification.
    Supports status=pending_verification | paid | rejected | all.
    """
    base_filter: dict = {"is_manual": True}
    if status and status != "all":
        base_filter["status"] = status

    q = SubscriptionPayment.find(base_filter).sort("-created_at")
    total = await q.count()
    items = await q.skip((page - 1) * limit).limit(limit).to_list()

    pending_cnt = await SubscriptionPayment.find({"is_manual": True, "status": "pending_verification"}).count()
    paid_cnt = await SubscriptionPayment.find({"is_manual": True, "status": "paid"}).count()
    rejected_cnt = await SubscriptionPayment.find({"is_manual": True, "status": "rejected"}).count()

    pump_ids = list({p.pump_id for p in items if p.pump_id})
    plan_ids = list({p.plan_id for p in items if p.plan_id})
    owner_ids = list({p.owner_id for p in items if p.owner_id})
    inv_ids = list({p.invoice_id for p in items if p.invoice_id})

    pumps = {p.id: p for p in await Pump.find(In(Pump.id, pump_ids)).to_list()} if pump_ids else {}
    plans = {p.id: p for p in await SubscriptionPlan.find(In(SubscriptionPlan.id, plan_ids)).to_list()} if plan_ids else {}
    owners = {u.id: u for u in await User.find(In(User.id, owner_ids)).to_list()} if owner_ids else {}
    invoices = {i.id: i for i in await SubscriptionInvoice.find(In(SubscriptionInvoice.id, inv_ids)).to_list()} if inv_ids else {}

    verifications = [
        serialize_subscription_payment(
            pay,
            pump=pumps.get(pay.pump_id),
            plan=plans.get(pay.plan_id),
            owner=owners.get(pay.owner_id),
            invoice=invoices.get(pay.invoice_id) if pay.invoice_id else None,
        )
        for pay in items
    ]

    return {
        "success": True,
        "data": {
            "verifications": verifications,
            "total": total,
            "page": page,
            "counts": {
                "pending_verification": pending_cnt,
                "paid": paid_cnt,
                "rejected": rejected_cnt,
            },
        },
    }


@router.get("/payments/{payment_id}/receipt")
async def admin_view_payment_receipt(
    payment_id: str,
    admin: User = Depends(get_current_admin),
):
    """Stream an uploaded payment receipt for Admin verification preview/download."""
    try:
        pay_oid = PydanticObjectId(payment_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid payment_id")

    pay = await SubscriptionPayment.get(pay_oid)
    if not pay:
        raise HTTPException(status_code=404, detail="Payment record not found.")

    return build_receipt_file_response(pay)


@router.post("/payments/{payment_id}/approve")
async def admin_approve_payment_receipt(
    payment_id: str,
    payload: dict | None = None,
    admin: User = Depends(get_current_admin),
):
    """
    Verify & approve a pump owner's uploaded payment receipt:
    activates PumpSubscription, generates GST Tax Invoice, and unlocks plan features.
    """
    try:
        pay_oid = PydanticObjectId(payment_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid payment_id")

    pay = await SubscriptionPayment.get(pay_oid)
    if not pay:
        raise HTTPException(status_code=404, detail="Payment record not found.")

    if pay.status == "paid":
        raise HTTPException(status_code=409, detail="This payment receipt has already been verified and approved.")

    admin_note = ((payload or {}).get("admin_note") or "").strip() or None
    sub, invoice = await approve_manual_subscription_payment(
        pay,
        admin=admin,
        admin_note=admin_note,
    )

    await write_audit_log(
        admin,
        action="SUBSCRIPTION_RECEIPT_APPROVED",
        target_type="subscription_payment",
        target_id=str(pay.id),
        metadata={
            "pump_id": str(pay.pump_id),
            "plan_id": str(pay.plan_id),
            "amount": pay.amount,
            "transaction_reference": pay.transaction_reference,
            "subscription_id": str(sub.id),
        },
    )

    return {
        "success": True,
        "message": "Payment verified and approved. Subscription activated and plan features unlocked!",
        "data": {
            "subscription_id": str(sub.id),
            "status": sub.status,
            "invoice": subscription_invoice_to_dict(invoice) if invoice else None,
        },
    }


@router.post("/payments/{payment_id}/reject")
async def admin_reject_payment_receipt(
    payment_id: str,
    payload: dict,
    admin: User = Depends(get_current_admin),
):
    """Reject a pending payment receipt submission; features stay locked until resubmitted & approved."""
    reason = str((payload or {}).get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Rejection reason is required.")

    try:
        pay_oid = PydanticObjectId(payment_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid payment_id")

    pay = await SubscriptionPayment.get(pay_oid)
    if not pay:
        raise HTTPException(status_code=404, detail="Payment record not found.")

    if pay.status == "paid":
        raise HTTPException(status_code=409, detail="Cannot reject an already approved payment.")

    now = datetime.utcnow()
    pay.status = "rejected"
    pay.rejection_reason = reason
    pay.verified_by = admin.id
    pay.verified_at = now
    await pay.save()

    if pay.pump_subscription_id:
        pending_sub = await PumpSubscription.get(pay.pump_subscription_id)
        if pending_sub and pending_sub.status == "pending_verification":
            pending_sub.status = "rejected"
            pending_sub.admin_note = reason
            pending_sub.updated_at = now
            await pending_sub.save()

    await write_audit_log(
        admin,
        action="SUBSCRIPTION_RECEIPT_REJECTED",
        target_type="subscription_payment",
        target_id=str(pay.id),
        metadata={
            "pump_id": str(pay.pump_id),
            "transaction_reference": pay.transaction_reference,
            "reason": reason,
        },
    )

    return {
        "success": True,
        "message": "Payment receipt rejected. Pump owner notified on subscription status.",
    }
