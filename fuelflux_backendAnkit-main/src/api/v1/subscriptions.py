# src/api/v1/subscriptions.py
# Public + Pump Owner Subscription API
# (Admin-only routes have moved to src/api/v1/admin_subscriptions.py)

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse, Response
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
from pathlib import Path
import re
import uuid
import structlog
from urllib.parse import quote
from beanie import PydanticObjectId
from beanie.operators import In
from dotenv import load_dotenv
load_dotenv()

from src.db.models.subscription import (
    SubscriptionPlan,
    PumpSubscription,
    SubscriptionPayment,
    SubscriptionInvoice,
)
from src.db.models.pump import Pump
from src.db.models.user import User
from src.core.config import settings
from src.core.pricing import (
    SUBSCRIPTION_PAYMENT_METHODS,
    company_pricing_quote,
    normalize_billing_cycle,
    normalize_subscription_payment_method,
    resolve_plan_cycle_price,
)
from src.core.feature_gate import (
    FEATURE_LABELS,
    FEATURE_REQUIRED_PLAN,
    serialize_plan_features,
)
from src.core.dependencies import require_role
from src.services.subscription_invoice_service import (
    compute_gst_breakdown,
    render_subscription_invoice_pdf,
    subscription_invoice_to_dict,
)
from src.services.subscription_receipt_service import (
    activate_verified_subscription_payment,
    build_receipt_file_response,
    save_receipt_file,
    serialize_subscription_payment,
)
from src.services.notification_service import send_email_with_attachment

log = structlog.get_logger()
router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


_PLAN_ALIASES = {
    "standard": "core",
    "core": "core",
    "hydrotest": "hydrotesting",
    "hydrotesting": "hydrotesting",
    "all-features": "hydrotesting",
    "full": "hydrotesting",
    "professional": "hydrotesting",
    "pro": "hydrotesting",
    "bundle": "hydrotesting",
}


def _is_retired_plan(plan: SubscriptionPlan | None) -> bool:
    if not plan:
        return True
    slug = (getattr(plan, "slug", None) or "").strip().lower()
    name = (getattr(plan, "name", None) or "").strip().lower()
    return slug in ("bundle", "starter") or name == "starter"


async def _resolve_plan(plan_ref: str) -> SubscriptionPlan | None:
    """Resolve a plan by ObjectId, slug, alias, or case-insensitive name."""
    if not plan_ref:
        return None
    try:
        plan = await SubscriptionPlan.get(PydanticObjectId(plan_ref))
        if plan:
            if plan.slug == "bundle":
                return await SubscriptionPlan.find_one(SubscriptionPlan.slug == "hydrotesting")
            return plan
    except Exception:
        pass
    normalized = plan_ref.strip().lower()
    mapped_slug = _PLAN_ALIASES.get(normalized, normalized)
    plan = await SubscriptionPlan.find_one(SubscriptionPlan.slug == mapped_slug)
    if plan:
        return plan
    return await SubscriptionPlan.find_one(
        {"name": {"$regex": f"^{re.escape(plan_ref.strip())}$", "$options": "i"}}
    )


def _sign_mock_payment(order_id: str, payment_id: str, user_id: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"mock|{order_id}|{payment_id}|{user_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


_BACKEND_ENV_PATH = Path(__file__).resolve().parents[3] / ".env"


def _read_raw_dotenv_key(env_path: Path, key: str) -> str:
    """Read KEY=VALUE literally from .env without corrupting Windows backslashes like \\a or \\f."""
    try:
        for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            if k.strip() == key:
                val = v.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                    val = val[1:-1].strip()
                return val
    except OSError:
        return ""
    return ""


def _read_upi_env(key: str) -> str:
    """Read UPI config with pytest isolation and live .env reload support."""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return (os.getenv(key) or "").strip().strip('"').strip("'")
    if _BACKEND_ENV_PATH.exists():
        raw_val = _read_raw_dotenv_key(_BACKEND_ENV_PATH, key)
        if raw_val:
            return raw_val
    return (os.getenv(key) or "").strip().strip('"').strip("'")


def _get_direct_upi_config() -> dict:
    upi_vpa = (_read_upi_env("FUELFLUX_UPI_VPA") or _read_upi_env("UPI_MERCHANT_VPA")) or None
    upi_number = (_read_upi_env("FUELFLUX_UPI_NUMBER") or _read_upi_env("UPI_MERCHANT_NUMBER")) or None
    merchant_name = _read_upi_env("FUELFLUX_UPI_MERCHANT_NAME") or "FuelFlux"
    return {
        "upi_vpa": upi_vpa,
        "upi_number": upi_number,
        "merchant_name": merchant_name,
        "configured": bool(upi_vpa or upi_number),
        "gateway_fee": 0.0,
    }


def _build_upi_intent_uri(order_id: str, total_amount: float, plan_name: str, cycle: str) -> str | None:
    cfg = _get_direct_upi_config()
    vpa = cfg["upi_vpa"]
    if not vpa:
        return None
    merchant_name = cfg["merchant_name"]
    note = f"FuelFlux {plan_name} ({cycle})"
    return (
        f"upi://pay?pa={quote(vpa)}&pn={quote(merchant_name)}"
        f"&am={total_amount:.2f}&cu=INR&tr={quote(order_id)}&tn={quote(note)}"
    )


# ── Helpers ──────────────────────────────────────────────────
def plan_to_dict(p: SubscriptionPlan) -> dict:
    gst_rate = float(getattr(p, "gst_rate", 18.0) or 18.0)
    monthly_breakdown = compute_gst_breakdown(p.price_monthly, gst_rate)
    raw_annual = getattr(p, "price_annual", None)
    annual_price = float(raw_annual) if (raw_annual is not None and float(raw_annual) > 0) else None
    annual_breakdown = compute_gst_breakdown(annual_price, gst_rate) if annual_price is not None else None
    return {
        "id":            str(p.id),
        "slug":          getattr(p, "slug", None),
        "name":          p.name,
        "description":   p.description,
        "price_monthly": p.price_monthly,
        "price_annual":  annual_price,
        "gst_rate":      gst_rate,
        "infrastructure_cost_note": getattr(
            p,
            "infrastructure_cost_note",
            "Infrastructure (edge cameras, servers & cloud hosting) billed separately",
        ),
        "pricing_breakdown": {
            "monthly": monthly_breakdown,
            "annual": annual_breakdown,
        },
        "is_active":     p.is_active,
        "is_default":    p.is_default,
        "features": {
            "sales":            p.feature_sales,
            "inventory":        p.feature_inventory,
            "crm":              p.feature_crm,
            "udhaar":           p.feature_udhaar,
            "analytics":        p.feature_analytics,
            "accounting":       p.feature_accounting,
            "logistic":         p.feature_logistic,
            "multi_pump":       p.feature_multi_pump,
            "api_access":       p.feature_api_access,
            "priority_support": p.feature_priority_support,
            "hydrotesting":     getattr(p, "feature_hydrotesting", False),
        },
        "limits": {
            "max_staff":           p.max_staff,
            "max_pumps":           p.max_pumps,
            "max_tanks":           p.max_tanks,
            "report_history_days": p.report_history_days,
        },
        "default_trial_days": 0,
        # Availability is separate from a plan's future Hydrotesting entitlement.
        "feature_availability": {
            "hydrotesting": "available" if settings.HYDROTESTING_LAUNCHED else "coming_soon",
        },
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


# ═══════════════════════════════════════════════════════════════
#  PUBLIC — PLANS LIST & PAYMENT METHODS
# ═══════════════════════════════════════════════════════════════

@router.get("/payment-methods")
async def list_payment_methods():
    """Returns supported subscription payment methods (UPI active; all others Coming Soon) + Direct UPI config."""
    return {
        "success": True,
        "data": {
            "payment_methods": SUBSCRIPTION_PAYMENT_METHODS,
            "default_method": "upi",
            "direct_upi": _get_direct_upi_config(),
        },
    }


@router.get("/plans")
async def list_active_plans():
    """Returns active canonical subscription plans — shown to pump owner on upgrade page."""
    raw_plans = await SubscriptionPlan.find(SubscriptionPlan.is_active == True).sort("price_monthly").to_list()
    plans = [p for p in raw_plans if not _is_retired_plan(p)]
    return {
        "success": True,
        "data": {
            "plans": [plan_to_dict(p) for p in plans],
            "payment_methods": SUBSCRIPTION_PAYMENT_METHODS,
            "direct_upi": _get_direct_upi_config(),
        },
    }


@router.get("/company-quote")
async def get_company_quote(pump_count: int = Query(..., ge=1, le=9_007_199_254)):
    """Company monthly quote: first 20 pumps at INR 8,000 each, additional pumps at INR 6,000 each."""
    return {"success": True, "data": company_pricing_quote(pump_count)}


# ═══════════════════════════════════════════════════════════════
#  PUMP OWNER — MY SUBSCRIPTION
# ═══════════════════════════════════════════════════════════════

@router.get("/my-subscription")
async def get_my_subscription(
    pump_id: str = Query(...),
    user:    User    = Depends(require_role(["pump_owner"])),
):
    """
    Returns current paid active subscription (or pending/failed/expired/not_subscribed state)
    for a pump. Free trials are disabled and never grant access.
    """
    try:
        pump_oid = PydanticObjectId(pump_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid pump_id")

    sub = await PumpSubscription.find_one(
        PumpSubscription.pump_id  == pump_oid,
        PumpSubscription.owner_id == PydanticObjectId(user.id),
        PumpSubscription.status   == "active",
    )

    now = _utcnow()
    if sub:
        end_utc = _as_utc(sub.end_date)
        if end_utc and end_utc <= now:
            sub.status = "expired"
            sub.updated_at = now
            await sub.save()
            sub = None

    all_feature_keys = list(FEATURE_LABELS.keys())
    feature_requirements = {
        k: {
            "label": FEATURE_LABELS[k],
            "required_plan": FEATURE_REQUIRED_PLAN.get(k, "Core Station Suite"),
        }
        for k in all_feature_keys
    }

    if not sub:
        latest_payment = (
            await SubscriptionPayment.find(
                SubscriptionPayment.pump_id == pump_oid,
                SubscriptionPayment.owner_id == PydanticObjectId(user.id),
                In(SubscriptionPayment.status, ["pending", "pending_verification", "failed", "rejected"]),
            )
            .sort("-created_at")
            .first_or_none()
        )
        if latest_payment:
            pending_plan = await SubscriptionPlan.get(latest_payment.plan_id)
            serialized = serialize_subscription_payment(
                latest_payment,
                plan=pending_plan,
            )
            if latest_payment.status == "pending_verification":
                return {
                    "success": True,
                    "data": {
                        "status": "pending_verification",
                        "subscription_state": "PAYMENT_PENDING",
                        "is_active": False,
                        "is_trial": False,
                        "trial_days_left": None,
                        "trial_end": None,
                        "plan": plan_to_dict(pending_plan) if pending_plan else None,
                        "features": {},
                        "entitlements": {k: False for k in all_feature_keys},
                        "locked_features": all_feature_keys,
                        "feature_requirements": feature_requirements,
                        "pending_payment": serialized,
                        "latest_payment": serialized,
                        "message": "Payment receipt submitted. Features remain locked until verified and approved by Admin.",
                    },
                }
            if latest_payment.status == "pending":
                return {
                    "success": True,
                    "data": {
                        "status": "payment_pending",
                        "subscription_state": "PAYMENT_PENDING",
                        "is_active": False,
                        "is_trial": False,
                        "trial_days_left": None,
                        "trial_end": None,
                        "plan": plan_to_dict(pending_plan) if pending_plan else None,
                        "features": {},
                        "entitlements": {k: False for k in all_feature_keys},
                        "locked_features": all_feature_keys,
                        "feature_requirements": feature_requirements,
                        "pending_payment": serialized,
                        "latest_payment": serialized,
                        "message": "UPI payment is pending verification. Complete UPI payment to unlock plan features.",
                    },
                }
            if latest_payment.status == "failed":
                return {
                    "success": True,
                    "data": {
                        "status": "payment_failed",
                        "subscription_state": "PAYMENT_FAILED",
                        "is_active": False,
                        "is_trial": False,
                        "trial_days_left": None,
                        "trial_end": None,
                        "plan": plan_to_dict(pending_plan) if pending_plan else None,
                        "features": {},
                        "entitlements": {k: False for k in all_feature_keys},
                        "locked_features": all_feature_keys,
                        "feature_requirements": feature_requirements,
                        "latest_payment": serialized,
                        "message": latest_payment.failure_reason or "UPI payment failed or was cancelled. Please retry.",
                    },
                }
            return {
                "success": True,
                "data": {
                    "status": "rejected",
                    "subscription_state": "PAYMENT_FAILED",
                    "is_active": False,
                    "is_trial": False,
                    "trial_days_left": None,
                    "trial_end": None,
                    "plan": plan_to_dict(pending_plan) if pending_plan else None,
                    "features": {},
                    "entitlements": {k: False for k in all_feature_keys},
                    "locked_features": all_feature_keys,
                    "feature_requirements": feature_requirements,
                    "latest_payment": serialized,
                    "message": latest_payment.rejection_reason
                    or "Payment receipt verification was rejected. Please retry payment.",
                },
            }

        latest_inactive_sub = (
            await PumpSubscription.find(
                PumpSubscription.pump_id == pump_oid,
                PumpSubscription.owner_id == PydanticObjectId(user.id),
                In(PumpSubscription.status, ["expired", "cancelled"]),
            )
            .sort("-updated_at")
            .first_or_none()
        )
        if latest_inactive_sub and latest_inactive_sub.status == "expired":
            expired_plan = await SubscriptionPlan.get(latest_inactive_sub.plan_id)
            return {
                "success": True,
                "data": {
                    "subscription_id": str(latest_inactive_sub.id),
                    "status": "expired",
                    "subscription_state": "EXPIRED",
                    "is_active": False,
                    "is_trial": False,
                    "trial_days_left": None,
                    "trial_end": None,
                    "end_date": latest_inactive_sub.end_date.isoformat() if latest_inactive_sub.end_date else None,
                    "plan": plan_to_dict(expired_plan) if expired_plan else None,
                    "features": {},
                    "entitlements": {k: False for k in all_feature_keys},
                    "locked_features": all_feature_keys,
                    "feature_requirements": feature_requirements,
                    "message": "Your subscription has expired. Renew with UPI to regain access.",
                },
            }

        return {
            "success": True,
            "data": {
                "status": "no_plan",
                "subscription_state": "NOT_SUBSCRIBED",
                "is_active": False,
                "is_trial": False,
                "trial_days_left": None,
                "trial_end": None,
                "plan": None,
                "features": {},
                "entitlements": {k: False for k in all_feature_keys},
                "locked_features": all_feature_keys,
                "feature_requirements": feature_requirements,
                "message": "No active subscription. Choose a plan and pay via UPI to unlock FuelFlux.",
            },
        }

    plan = await SubscriptionPlan.get(sub.plan_id)
    plan_dict = plan_to_dict(plan) if plan else None
    entitlements = serialize_plan_features(plan) if plan else {k: False for k in all_feature_keys}
    locked_features = [k for k in all_feature_keys if not entitlements.get(k, False)]

    return {
        "success": True,
        "data": {
            "subscription_id":      str(sub.id),
            "status":               "active",
            "subscription_state":   "ACTIVE",
            "is_active":            True,
            "billing_cycle":        sub.billing_cycle,
            "start_date":           sub.start_date.isoformat() if sub.start_date else None,
            "end_date":             sub.end_date.isoformat() if sub.end_date else None,
            "is_trial":             False,
            "trial_days_left":      None,
            "trial_end":            None,
            "plan":                 plan_dict,
            "features":             plan_dict["features"] if plan_dict else {},
            "entitlements":         entitlements,
            "locked_features":      locked_features,
            "feature_requirements": feature_requirements,
            "limits":               plan_dict["limits"] if plan_dict else {},
        },
    }


# ═══════════════════════════════════════════════════════════════
#  RAZORPAY — CREATE ORDER + VERIFY PAYMENT + GST INVOICES
# ═══════════════════════════════════════════════════════════════

@router.post("/create-order")
async def create_razorpay_order(
    payload: dict,
    user:    User    = Depends(require_role(["pump_owner"])),
):
    """
    Creates a UPI-only Razorpay subscription order for monthly or annual billing with +18% GST.
    Accepts plan_id as ObjectId or canonical slug. Rejects non-UPI ("Coming Soon") methods and tampered amounts.
    """
    try:
        pump_id = str(payload.get("pump_id") or "")
        plan_ref = str(payload.get("plan_id") or "")
        try:
            payment_method = normalize_subscription_payment_method(payload.get("payment_method", "upi"))
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))

        try:
            cycle = normalize_billing_cycle(payload.get("billing_cycle", "monthly"))
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))

        try:
            pump_oid = PydanticObjectId(pump_id)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid pump_id")

        pump = await Pump.find_one(Pump.id == pump_oid, Pump.owner_id == PydanticObjectId(user.id))
        if not pump:
            raise HTTPException(status_code=403, detail="Pump not found or not owned by you")

        plan = await _resolve_plan(plan_ref)
        if not plan or not plan.is_active or _is_retired_plan(plan):
            raise HTTPException(status_code=404, detail="Plan is not available.")

        try:
            base_amount = resolve_plan_cycle_price(plan, cycle)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))

        gst_rate = float(getattr(plan, "gst_rate", 18.0) or 18.0)
        breakdown = compute_gst_breakdown(base_amount, gst_rate)
        amount_paise = breakdown["amount_paise"]

        # Reject tampered client-supplied amounts/GST if provided
        if payload.get("amount") is not None:
            try:
                client_amount = float(payload["amount"])
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Invalid client amount.")
            if abs(client_amount - float(amount_paise)) > 0.01:
                raise HTTPException(
                    status_code=400,
                    detail="Amount mismatch: client-supplied amount does not match server plan pricing.",
                )
        for field_name, expected_val in (
            ("total_amount", breakdown["total_amount"]),
            ("subtotal_amount", breakdown["subtotal_amount"]),
            ("gst_amount", breakdown["gst_amount"]),
        ):
            if payload.get(field_name) is not None:
                try:
                    client_val = float(payload[field_name])
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail=f"Invalid {field_name}.")
                if abs(client_val - float(expected_val)) > 0.01:
                    raise HTTPException(
                        status_code=400,
                        detail=f"{field_name} mismatch: client-supplied value cannot override server pricing.",
                    )

        key_id     = (os.getenv("RAZORPAY_KEY_ID") or "").strip()
        key_secret = (os.getenv("RAZORPAY_KEY_SECRET") or "").strip()

        creds_missing = (
            not key_id
            or not key_secret
            or "xxx" in key_id.lower()
            or "placeholder" in key_id.lower()
            or "your_" in key_id.lower()
            or "xxx" in key_secret.lower()
            or "placeholder" in key_secret.lower()
            or "your_" in key_secret.lower()
        )
        if creds_missing:
            if not settings.ALLOW_MOCK_PAYMENTS or settings.ENVIRONMENT == "production":
                raise HTTPException(status_code=503, detail="Razorpay credentials not configured on server.")

            mock_order_id = f"mock_order_{uuid.uuid4().hex[:16]}"
            mock_payment_id = f"mock_pay_{uuid.uuid4().hex[:12]}"
            mock_signature = _sign_mock_payment(mock_order_id, mock_payment_id, str(user.id))
            upi_intent_uri = _build_upi_intent_uri(mock_order_id, breakdown["total_amount"], plan.name, cycle)

            payment = SubscriptionPayment(
                pump_subscription_id = None,
                pump_id              = pump.id,
                owner_id             = PydanticObjectId(user.id),
                plan_id              = plan.id,
                subtotal_amount      = breakdown["subtotal_amount"],
                gst_rate             = breakdown["gst_rate"],
                gst_amount           = breakdown["gst_amount"],
                amount               = breakdown["total_amount"],
                billing_cycle        = cycle,
                status               = "pending",
                payment_method       = payment_method,
                razorpay_order_id    = mock_order_id,
                upi_intent_uri       = upi_intent_uri,
            )
            await payment.insert()

            log.info("Razorpay test mock UPI order created", order_id=mock_order_id, billing_cycle=cycle, total_inr=breakdown["total_amount"])
            return {
                "success": True,
                "mock":    True,
                "data": {
                    "order_id":        mock_order_id,
                    "mock_payment_id": mock_payment_id,
                    "mock_signature":  mock_signature,
                    "amount":          amount_paise,
                    "subtotal_amount": breakdown["subtotal_amount"],
                    "gst_rate":        breakdown["gst_rate"],
                    "gst_amount":      breakdown["gst_amount"],
                    "total_amount":    breakdown["total_amount"],
                    "billing_cycle":   cycle,
                    "currency":        "INR",
                    "key_id":          key_id or "rzp_test_sandbox",
                    "plan_id":         str(plan.id),
                    "plan_slug":       getattr(plan, "slug", None),
                    "plan_name":       plan.name,
                    "payment_method":  payment_method,
                    "allowed_methods": ["upi"],
                    "upi_intent_uri":  upi_intent_uri,
                    "subscription_state": "PAYMENT_PENDING",
                    "payment_methods": SUBSCRIPTION_PAYMENT_METHODS,
                    "infrastructure_cost_note": getattr(plan, "infrastructure_cost_note", "Infrastructure billed separately"),
                }
            }

        import razorpay
        client = razorpay.Client(auth=(key_id, key_secret))
        order  = client.order.create({
            "amount":   amount_paise,
            "currency": "INR",
            "notes": {
                "pump_id":        str(pump.id),
                "plan_id":        str(plan.id),
                "owner_id":       str(user.id),
                "cycle":          cycle,
                "payment_method": payment_method,
            }
        })
        upi_intent_uri = _build_upi_intent_uri(order["id"], breakdown["total_amount"], plan.name, cycle)

        payment = SubscriptionPayment(
            pump_subscription_id = None,
            pump_id              = pump.id,
            owner_id             = PydanticObjectId(user.id),
            plan_id              = plan.id,
            subtotal_amount      = breakdown["subtotal_amount"],
            gst_rate             = breakdown["gst_rate"],
            gst_amount           = breakdown["gst_amount"],
            amount               = breakdown["total_amount"],
            billing_cycle        = cycle,
            status               = "pending",
            payment_method       = payment_method,
            razorpay_order_id    = order["id"],
            upi_intent_uri       = upi_intent_uri,
        )
        await payment.insert()

        return {
            "success": True,
            "data": {
                "order_id":        order["id"],
                "amount":          amount_paise,
                "subtotal_amount": breakdown["subtotal_amount"],
                "gst_rate":        breakdown["gst_rate"],
                "gst_amount":      breakdown["gst_amount"],
                "total_amount":    breakdown["total_amount"],
                "billing_cycle":   cycle,
                "currency":        "INR",
                "key_id":          key_id,
                "plan_id":         str(plan.id),
                "plan_slug":       getattr(plan, "slug", None),
                "plan_name":       plan.name,
                "payment_method":  payment_method,
                "allowed_methods": ["upi"],
                "upi_intent_uri":  upi_intent_uri,
                "subscription_state": "PAYMENT_PENDING",
                "payment_methods": SUBSCRIPTION_PAYMENT_METHODS,
                "infrastructure_cost_note": getattr(plan, "infrastructure_cost_note", "Infrastructure billed separately"),
            }
        }

    except ImportError:
        return JSONResponse(status_code=500, content={"success": False, "message": "razorpay package not installed."})
    except HTTPException:
        raise
    except Exception as e:
        log.error("Razorpay order error", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/verify-payment")
async def verify_razorpay_payment(
    payload: dict,
    user:    User    = Depends(require_role(["pump_owner"])),
):
    """
    Verifies Razorpay UPI payment signature, validates ordered plan/cycle/amount,
    activates subscription (30d monthly / 365d annual), and issues GST Tax Invoice.
    """
    try:
        order_id   = str(payload.get("razorpay_order_id") or "")
        payment_id = str(payload.get("razorpay_payment_id") or "")
        signature  = str(payload.get("razorpay_signature") or "")
        pump_id    = str(payload.get("pump_id") or "")
        req_plan_id = str(payload.get("plan_id") or "").strip()
        req_cycle = payload.get("billing_cycle")

        if payload.get("payment_method") is not None:
            try:
                normalize_subscription_payment_method(payload.get("payment_method"))
            except ValueError as err:
                raise HTTPException(status_code=400, detail=str(err))

        if not order_id or not payment_id or not signature:
            return JSONResponse(status_code=400, content={"success": False, "message": "Missing payment verification fields."})

        pay = await SubscriptionPayment.find_one(
            SubscriptionPayment.razorpay_order_id == order_id
        )
        if not pay:
            log.error("Payment record not found for order_id", order_id=order_id)
            return JSONResponse(status_code=404, content={"success": False, "message": "Payment record not found."})

        if str(pay.owner_id) != str(user.id):
            raise HTTPException(status_code=403, detail="Unauthorized payment order.")

        if pump_id and str(pay.pump_id) != pump_id:
            raise HTTPException(status_code=400, detail="Pump mismatch on payment order.")

        if req_plan_id:
            resolved_req_plan = await _resolve_plan(req_plan_id)
            if not resolved_req_plan or str(resolved_req_plan.id) != str(pay.plan_id):
                raise HTTPException(status_code=400, detail="Plan mismatch on payment verification.")

        if req_cycle is not None and str(req_cycle).strip():
            try:
                norm_req_cycle = normalize_billing_cycle(req_cycle)
            except ValueError as err:
                raise HTTPException(status_code=400, detail=str(err))
            if norm_req_cycle != pay.billing_cycle:
                raise HTTPException(status_code=400, detail="Billing cycle mismatch on payment verification.")

        # Idempotent replay if already paid
        if pay.status == "paid":
            existing_inv = await SubscriptionInvoice.find_one(SubscriptionInvoice.payment_id == pay.id)
            return {
                "success": True,
                "message": "Payment already verified.",
                "data": {
                    "subscription_id": str(pay.pump_subscription_id),
                    "subscription_state": "ACTIVE",
                    "billing_cycle": pay.billing_cycle,
                    "invoice": subscription_invoice_to_dict(existing_inv) if existing_inv else None,
                },
            }

        if pay.status not in ("pending", "failed"):
            raise HTTPException(status_code=409, detail=f"Payment order is in '{pay.status}' state and cannot be verified.")

        # Signature verification BEFORE claiming/activating
        if order_id.startswith("mock_order_"):
            if not settings.ALLOW_MOCK_PAYMENTS or settings.ENVIRONMENT == "production":
                return JSONResponse(status_code=403, content={"success": False, "message": "Mock payments disabled."})
            expected_mock = _sign_mock_payment(order_id, payment_id, str(user.id))
            if not hmac.compare_digest(expected_mock, signature):
                return JSONResponse(status_code=400, content={"success": False, "message": "Mock payment signature invalid."})
        else:
            secret = (os.getenv("RAZORPAY_KEY_SECRET") or "").strip()
            if not secret or secret == "secret_xxx":
                return JSONResponse(status_code=503, content={"success": False, "message": "Razorpay secret not configured."})
            gen_sig = hmac.new(
                secret.encode("utf-8"),
                f"{order_id}|{payment_id}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if not hmac.compare_digest(gen_sig, signature):
                return JSONResponse(status_code=400, content={"success": False, "message": "Payment signature invalid."})

        sub, invoice, already_processed = await activate_verified_subscription_payment(
            pay,
            payment_id=payment_id,
            signature=signature,
            payment_method="upi",
            owner=user,
        )

        if already_processed:
            return {
                "success": True,
                "message": "Payment already verified.",
                "data": {
                    "subscription_id": str(sub.id) if sub else None,
                    "subscription_state": "ACTIVE",
                    "billing_cycle": pay.billing_cycle,
                    "invoice": subscription_invoice_to_dict(invoice) if invoice else None,
                },
            }

        log.info(
            "Subscription UPI payment verified & activated",
            payment_id=str(pay.id),
            sub_id=str(sub.id),
            billing_cycle=sub.billing_cycle,
            invoice_number=invoice.invoice_number if invoice else None,
        )
        return {
            "success": True,
            "message": "UPI payment verified. Subscription activated and GST invoice generated!",
            "data": {
                "subscription_id": str(sub.id),
                "subscription_state": "ACTIVE",
                "billing_cycle": sub.billing_cycle,
                "end_date": sub.end_date.isoformat() if sub.end_date else None,
                "invoice": subscription_invoice_to_dict(invoice) if invoice else None,
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        log.error("Payment verify error", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/payment-failed")
async def record_subscription_payment_failure(
    payload: dict,
    user: User = Depends(require_role(["pump_owner"])),
):
    """
    Records a failed or user-cancelled UPI payment attempt cleanly without activating any subscription.
    """
    order_id = str(payload.get("razorpay_order_id") or payload.get("order_id") or "").strip()
    if not order_id:
        raise HTTPException(status_code=400, detail="order_id is required.")

    pay = await SubscriptionPayment.find_one(SubscriptionPayment.razorpay_order_id == order_id)
    if not pay:
        raise HTTPException(status_code=404, detail="Payment order not found.")
    if str(pay.owner_id) != str(user.id):
        raise HTTPException(status_code=403, detail="Unauthorized payment order.")

    if pay.status == "paid":
        return {
            "success": True,
            "message": "Payment already verified and active.",
            "data": {"status": "paid", "subscription_state": "ACTIVE"},
        }

    req_status = str(payload.get("status") or "failed").strip().lower()
    reason = str(
        payload.get("reason")
        or payload.get("error_description")
        or ("UPI checkout cancelled by user." if req_status == "cancelled" else "UPI payment failed.")
    ).strip()[:300]

    pay.status = "failed"
    pay.failure_reason = reason
    if payload.get("razorpay_payment_id"):
        pay.razorpay_payment_id = str(payload["razorpay_payment_id"])
    pay.updated_at = _utcnow()
    await pay.save()

    return {
        "success": True,
        "message": reason,
        "data": {
            "order_id": order_id,
            "status": "failed",
            "subscription_state": "PAYMENT_FAILED",
            "failure_reason": reason,
        },
    }


@router.get("/payments/{order_id}/status")
async def get_subscription_payment_status(
    order_id: str,
    user: User = Depends(require_role(["pump_owner"])),
):
    """
    Polls current status of a UPI subscription order for FuelFlux Scanner verification.
    """
    pay = await SubscriptionPayment.find_one(SubscriptionPayment.razorpay_order_id == order_id)
    if not pay:
        raise HTTPException(status_code=404, detail="Payment order not found.")
    if str(pay.owner_id) != str(user.id):
        raise HTTPException(status_code=403, detail="Unauthorized payment order.")

    invoice = await SubscriptionInvoice.find_one(SubscriptionInvoice.payment_id == pay.id)
    state_map = {
        "paid": "ACTIVE",
        "pending": "PAYMENT_PENDING",
        "verifying": "PAYMENT_PENDING",
        "pending_verification": "PAYMENT_PENDING",
        "failed": "PAYMENT_FAILED",
        "rejected": "PAYMENT_FAILED",
    }
    return {
        "success": True,
        "data": {
            "order_id": order_id,
            "status": pay.status,
            "subscription_state": state_map.get(pay.status, "NOT_SUBSCRIBED"),
            "payment_method": pay.payment_method,
            "failure_reason": getattr(pay, "failure_reason", None),
            "subscription_id": str(pay.pump_subscription_id) if pay.pump_subscription_id else None,
            "invoice": subscription_invoice_to_dict(invoice) if invoice else None,
        },
    }


# ═══════════════════════════════════════════════════════════════
#  MANUAL PAYMENT + RECEIPT UPLOAD (ADMIN APPROVAL WORKFLOW)
# ═══════════════════════════════════════════════════════════════

@router.post("/submit-receipt")
async def submit_subscription_receipt(
    pump_id: str = Form(...),
    plan_id: str = Form(...),
    billing_cycle: str = Form("monthly"),
    transaction_reference: str = Form(...),
    manual_note: str = Form(""),
    payment_method: str = Form("upi"),
    receipt: UploadFile = File(...),
    user: User = Depends(require_role(["pump_owner"])),
):
    """
    Pump Owner pays via FuelFlux Scanner UPI and uploads the payment receipt / UTR
    for Admin verification. Features remain LOCKED until Admin verifies and approves the receipt.
    """
    if payment_method and payment_method.strip().lower() != "manual_receipt":
        try:
            normalize_subscription_payment_method(payment_method)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))

    try:
        cycle = normalize_billing_cycle(billing_cycle)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    txn_ref = transaction_reference.strip()
    if len(txn_ref) < 4 or len(txn_ref) > 120:
        raise HTTPException(
            status_code=400,
            detail="Valid transaction / UTR reference (4 to 120 characters) is required.",
        )

    try:
        pump_oid = PydanticObjectId(pump_id.strip())
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid pump_id")

    pump = await Pump.find_one(Pump.id == pump_oid, Pump.owner_id == PydanticObjectId(user.id))
    if not pump:
        raise HTTPException(status_code=403, detail="Pump not found or not owned by you")

    plan = await _resolve_plan(plan_id.strip())
    if not plan or not plan.is_active or _is_retired_plan(plan):
        raise HTTPException(status_code=404, detail="Plan is not available.")

    try:
        base_amount = resolve_plan_cycle_price(plan, cycle)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    dup = await SubscriptionPayment.find_one(
        SubscriptionPayment.transaction_reference == txn_ref,
        In(SubscriptionPayment.status, ["pending_verification", "paid"]),
    )
    if dup:
        raise HTTPException(
            status_code=409,
            detail="A payment with this transaction reference is already submitted or verified.",
        )

    orig_name, media_type, stored_name = await save_receipt_file(receipt)

    gst_rate = float(getattr(plan, "gst_rate", 18.0) or 18.0)
    breakdown = compute_gst_breakdown(base_amount, gst_rate)

    # Mark earlier unapproved pending_verification rows cancelled so only latest submission stays queued
    await PumpSubscription.find(
        PumpSubscription.pump_id == pump.id,
        PumpSubscription.status == "pending_verification",
    ).update({"$set": {"status": "cancelled", "updated_at": _utcnow()}})

    pending_sub = PumpSubscription(
        pump_id=pump.id,
        plan_id=plan.id,
        owner_id=PydanticObjectId(user.id),
        billing_cycle=cycle,
        status="pending_verification",
        admin_note=manual_note.strip() or None,
    )
    await pending_sub.insert()

    payment = SubscriptionPayment(
        pump_subscription_id=pending_sub.id,
        pump_id=pump.id,
        owner_id=PydanticObjectId(user.id),
        plan_id=plan.id,
        subtotal_amount=breakdown["subtotal_amount"],
        gst_rate=breakdown["gst_rate"],
        gst_amount=breakdown["gst_amount"],
        amount=breakdown["total_amount"],
        billing_cycle=cycle,
        status="pending_verification",
        payment_method="manual_receipt",
        transaction_reference=txn_ref,
        receipt_filename=orig_name,
        receipt_content_type=media_type,
        receipt_path=stored_name,
        is_manual=True,
        manual_note=manual_note.strip() or None,
    )
    await payment.insert()

    log.info(
        "Subscription receipt submitted for admin verification",
        payment_id=str(payment.id),
        pump_id=str(pump.id),
        txn_ref=txn_ref,
    )
    return {
        "success": True,
        "message": "Payment receipt uploaded! Admin verification is required before plan features unlock.",
        "data": {
            "status": "pending_verification",
            "subscription_state": "PAYMENT_PENDING",
            "payment": serialize_subscription_payment(payment, pump=pump, plan=plan, owner=user),
        },
    }


@router.get("/my-payments")
async def list_my_subscription_payments(
    pump_id: str | None = Query(None),
    user: User = Depends(require_role(["pump_owner"])),
):
    """List pump owner's subscription payments and manual receipt verification statuses."""
    filters = [SubscriptionPayment.owner_id == PydanticObjectId(user.id)]
    if pump_id:
        try:
            filters.append(SubscriptionPayment.pump_id == PydanticObjectId(pump_id))
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid pump_id")

    payments = await SubscriptionPayment.find(*filters).sort("-created_at").to_list()
    pump_ids = list({p.pump_id for p in payments if p.pump_id})
    plan_ids = list({p.plan_id for p in payments if p.plan_id})
    inv_ids = list({p.invoice_id for p in payments if p.invoice_id})

    pumps = {p.id: p for p in await Pump.find(In(Pump.id, pump_ids)).to_list()} if pump_ids else {}
    plans = {p.id: p for p in await SubscriptionPlan.find(In(SubscriptionPlan.id, plan_ids)).to_list()} if plan_ids else {}
    invoices = {i.id: i for i in await SubscriptionInvoice.find(In(SubscriptionInvoice.id, inv_ids)).to_list()} if inv_ids else {}

    return {
        "success": True,
        "data": {
            "payments": [
                serialize_subscription_payment(
                    p,
                    pump=pumps.get(p.pump_id),
                    plan=plans.get(p.plan_id),
                    owner=user,
                    invoice=invoices.get(p.invoice_id) if p.invoice_id else None,
                )
                for p in payments
            ]
        },
    }


@router.get("/payments/{payment_id}/receipt")
async def download_my_payment_receipt(
    payment_id: str,
    user: User = Depends(require_role(["pump_owner"])),
):
    """Stream the uploaded payment receipt file strictly to its owning Pump Owner."""
    try:
        pay_oid = PydanticObjectId(payment_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid payment_id")

    pay = await SubscriptionPayment.find_one(
        SubscriptionPayment.id == pay_oid,
        SubscriptionPayment.owner_id == PydanticObjectId(user.id),
    )
    if not pay:
        raise HTTPException(status_code=404, detail="Payment record not found")

    return build_receipt_file_response(pay)


@router.get("/invoices")
async def list_my_subscription_invoices(
    pump_id: str | None = Query(None),
    user: User = Depends(require_role(["pump_owner"])),
):
    """List GST tax invoices generated for the pump owner's subscriptions."""
    filters = [SubscriptionInvoice.owner_id == PydanticObjectId(user.id)]
    if pump_id:
        try:
            filters.append(SubscriptionInvoice.pump_id == PydanticObjectId(pump_id))
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid pump_id")

    invoices = await SubscriptionInvoice.find(*filters).sort("-issued_at").to_list()
    return {
        "success": True,
        "data": {"invoices": [subscription_invoice_to_dict(inv) for inv in invoices]},
    }


@router.get("/invoices/{invoice_id}/pdf")
async def download_subscription_invoice_pdf(
    invoice_id: str,
    user: User = Depends(require_role(["pump_owner"])),
):
    """Download a subscription GST tax invoice as PDF."""
    try:
        inv_oid = PydanticObjectId(invoice_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid invoice_id")

    inv = await SubscriptionInvoice.find_one(
        SubscriptionInvoice.id == inv_oid,
        SubscriptionInvoice.owner_id == PydanticObjectId(user.id),
    )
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


@router.post("/invoices/{invoice_id}/resend")
async def resend_subscription_invoice_email(
    invoice_id: str,
    user: User = Depends(require_role(["pump_owner"])),
):
    """Resend subscription GST tax invoice PDF via email."""
    try:
        inv_oid = PydanticObjectId(invoice_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid invoice_id")

    inv = await SubscriptionInvoice.find_one(
        SubscriptionInvoice.id == inv_oid,
        SubscriptionInvoice.owner_id == PydanticObjectId(user.id),
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    to_email = inv.recipient_email or user.email
    if not to_email:
        raise HTTPException(status_code=400, detail="No recipient email found on invoice")

    pdf_bytes = render_subscription_invoice_pdf(inv)
    sent = send_email_with_attachment(
        to_email=to_email,
        subject=f"FuelFlux Tax Invoice {inv.invoice_number} — {inv.plan_name}",
        body=(
            f"Dear {inv.recipient_name or 'Customer'},\n\n"
            f"Please find attached your GST Tax Invoice {inv.invoice_number} for {inv.plan_name} "
            f"(Subtotal: INR {inv.subtotal_amount:,.2f}, GST {inv.gst_rate:.0f}%: INR {inv.gst_amount:,.2f}, "
            f"Total: INR {inv.total_amount:,.2f}).\n"
            f"Note: {inv.infrastructure_note}\n\n"
            f"Regards,\nFuelFlux Billing Team"
        ),
        attachment_bytes=pdf_bytes,
        attachment_filename=f"{inv.invoice_number}.pdf",
    )
    return {
        "success": bool(sent),
        "message": f"Invoice {inv.invoice_number} emailed to {to_email}" if sent else "Failed to deliver email",
    }
