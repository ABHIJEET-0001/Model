# src/core/feature_gate.py
# Feature Gate — Har protected route pe laga do
# Usage: Depends(require_feature("inventory"))
# Fully async — uses Beanie (MongoDB ODM)

from fastapi import Depends, HTTPException, status, Query
from datetime import datetime, timezone

from src.core.dependencies import get_current_active_user, is_admin_user
from src.db.models.user import User
from src.db.models.subscription import PumpSubscription, SubscriptionPlan
from beanie import PydanticObjectId

# ── Feature name → DB field mapping ─────────────────────────
FEATURE_MAP = {
    "sales":            "feature_sales",
    "inventory":        "feature_inventory",
    "crm":              "feature_crm",
    "udhaar":           "feature_udhaar",
    "analytics":        "feature_analytics",
    "accounting":       "feature_accounting",
    "logistic":         "feature_logistic",
    "multi_pump":       "feature_multi_pump",
    "api_access":       "feature_api_access",
    "priority_support": "feature_priority_support",
    "hydrotesting":     "feature_hydrotesting",
}

FEATURE_LABELS = {
    "sales":            "POS & Sales Billing",
    "inventory":        "Inventory & Tank Monitoring",
    "crm":              "Customers & Loyalty CRM",
    "udhaar":           "Udhaar Credit Management",
    "analytics":        "Analytics & Reconciliation",
    "accounting":       "Accounting & Ledgers",
    "logistic":         "Logistics & Fleet",
    "multi_pump":       "Multi-Pump Management",
    "api_access":       "API Access",
    "priority_support": "Priority Support",
    "hydrotesting":     "CNG Cylinder Hydrotesting",
}

FEATURE_REQUIRED_PLAN = {
    feature: ("All Features Plan" if feature == "hydrotesting" else "Core Station Suite")
    for feature in FEATURE_MAP
}


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def required_plan_for_feature(feature_name: str) -> str:
    """Return human-readable plan name required to unlock a gated feature."""
    return "All Features Plan" if feature_name == "hydrotesting" else "Core Station Suite"


def serialize_plan_features(plan: SubscriptionPlan | None) -> dict[str, bool]:
    if not plan:
        return {}
    return {
        feature: bool(getattr(plan, attr, False))
        for feature, attr in FEATURE_MAP.items()
    }


async def get_pump_subscription(pump_id: PydanticObjectId) -> tuple[PumpSubscription | None, SubscriptionPlan | None]:
    """
    Returns active paid subscription + plan for a pump.
    Free trials are discontinued: only verified 'active' subscriptions within their validity period grant access.
    """
    sub = await PumpSubscription.find_one(
        PumpSubscription.pump_id == pump_id,
        {"status": "active"},
    )

    if not sub:
        return None, None

    now = _utc_now_naive()

    # Check subscription expiry
    if sub.end_date and now > _as_utc_naive(sub.end_date):
        sub.status = "expired"
        await sub.save()
        return None, None

    plan = await SubscriptionPlan.get(sub.plan_id)
    if not plan:
        return None, None
    return sub, plan


async def get_pump_entitlements(pump_id: PydanticObjectId) -> dict:
    """Centralized permission lookup returning active subscription, plan, and feature flags."""
    sub, plan = await get_pump_subscription(pump_id)
    if not sub or not plan:
        return {
            "active": False,
            "subscription": None,
            "plan": None,
            "features": {},
        }
    return {
        "active": True,
        "subscription": sub,
        "plan": plan,
        "features": serialize_plan_features(plan),
    }


async def enforce_pump_feature(
    pump_id: str | PydanticObjectId,
    feature_name: str,
    user: User,
) -> User:
    """
    Server-side subscription feature enforcement helper usable for query, path,
    body, or entity-resolved pump_id values. Preserves admin/superadmin access.
    """
    if feature_name not in FEATURE_MAP:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unknown feature: '{feature_name}'",
        )

    if is_admin_user(user):
        return user

    try:
        oid = pump_id if isinstance(pump_id, PydanticObjectId) else PydanticObjectId(str(pump_id))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid pump_id format")

    entitlements = await get_pump_entitlements(oid)
    sub = entitlements["subscription"]
    plan = entitlements["plan"]
    req_plan = required_plan_for_feature(feature_name)

    if not sub or not plan:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code":          "NO_SUBSCRIPTION",
                "feature":       feature_name,
                "required_plan": req_plan,
                "message":       f"Active paid subscription required ({req_plan}). Please complete UPI payment to unlock '{feature_name}'.",
                "locked":        True,
            }
        )

    has_feature = bool(entitlements["features"].get(feature_name, False))

    if not has_feature:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code":          "FEATURE_LOCKED",
                "feature":       feature_name,
                "plan":          plan.name,
                "required_plan": req_plan,
                "message":       f"'{feature_name}' requires the {req_plan}. Your active '{plan.name}' plan does not include this module.",
                "locked":        True,
            }
        )

    return user  # Pass through if feature allowed


def require_feature(feature_name: str):
    """
    FastAPI dependency — blocks route if pump doesn't have this feature.

    Usage in any route:
        @router.get("/inventory")
        async def get_inventory(
            pump_id: str = Query(...),
            _: None = Depends(require_feature("inventory")),
            ...
        ):

    Returns 403 with clear message if feature is locked.
    """
    async def checker(
        pump_id: str  = Query(..., description="Pump ID"),
        user:    User = Depends(get_current_active_user),
    ):
        return await enforce_pump_feature(pump_id, feature_name, user)

    return checker