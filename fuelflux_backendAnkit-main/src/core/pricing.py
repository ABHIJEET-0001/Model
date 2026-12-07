"""Authoritative monthly & annual pricing catalogue. Historical payments and invoices remain unchanged."""

from typing import Any

CORE_MONTHLY_PRICE = 6000.0
CORE_ANNUAL_PRICE = 64800.0  # 10% savings vs 12 x 6,000 (INR 72,000); +18% GST = INR 76,464
ALL_FEATURES_MONTHLY_PRICE = 8000.0
ALL_FEATURES_ANNUAL_PRICE = 86400.0  # 10% savings vs 12 x 8,000 (INR 96,000); +18% GST = INR 1,01,952
COMPANY_FIRST_TIER_PUMPS = 20
COMPANY_FIRST_TIER_PRICE = 8000.0
COMPANY_ADDITIONAL_PUMP_PRICE = 6000.0
GST_RATE = 18.0
PRICING_REVISION = 4
VALID_BILLING_CYCLES = {"monthly", "annual"}

SUBSCRIPTION_PAYMENT_METHODS = [
    {
        "id": "upi",
        "name": "UPI",
        "description": "Instant payment via FuelFlux Scanner, GPay, PhonePe, Paytm, or BHIM UPI",
        "enabled": True,
        "status": "available",
        "badge": "Active",
    },
    {
        "id": "card",
        "name": "Credit / Debit Card",
        "description": "Visa, Mastercard, RuPay cards",
        "enabled": False,
        "status": "coming_soon",
        "badge": "Coming Soon",
    },
    {
        "id": "netbanking",
        "name": "NetBanking",
        "description": "Direct bank portal transfers",
        "enabled": False,
        "status": "coming_soon",
        "badge": "Coming Soon",
    },
    {
        "id": "wallet",
        "name": "Wallets",
        "description": "Paytm Wallet, Amazon Pay, PhonePe Wallet",
        "enabled": False,
        "status": "coming_soon",
        "badge": "Coming Soon",
    },
    {
        "id": "emi",
        "name": "EMI / Pay Later",
        "description": "Credit card EMI and pay-later options",
        "enabled": False,
        "status": "coming_soon",
        "badge": "Coming Soon",
    },
]
COMING_SOON_PAYMENT_METHODS = {m["id"] for m in SUBSCRIPTION_PAYMENT_METHODS if not m["enabled"]}


def normalize_subscription_payment_method(payment_method: Any, *, allow_manual_upi: bool = False) -> str:
    """Validate subscription payment method. Only UPI is enabled; other methods return Coming Soon error."""
    method = str(payment_method or "upi").strip().lower()
    if not method:
        method = "upi"
    if method == "upi":
        return "upi"
    if allow_manual_upi and method == "manual_receipt":
        return "manual_receipt"
    if method in COMING_SOON_PAYMENT_METHODS:
        raise ValueError(f"Payment method '{method}' is coming soon. Please use UPI to complete your subscription.")
    raise ValueError("Only UPI payments are currently enabled. All other payment methods are coming soon.")


def normalize_billing_cycle(billing_cycle: Any) -> str:
    """Validate and normalize subscription billing cycle ('monthly' or 'annual')."""
    cycle = str(billing_cycle or "").strip().lower()
    if cycle not in VALID_BILLING_CYCLES:
        raise ValueError("billing_cycle must be 'monthly' or 'annual'.")
    return cycle


def resolve_plan_cycle_price(plan: Any, billing_cycle: Any) -> float:
    """
    Resolve the server-side base subscription price for the requested billing cycle.
    Never silently falls back from annual to monthly.
    """
    cycle = normalize_billing_cycle(billing_cycle)
    if cycle == "annual":
        annual = getattr(plan, "price_annual", None)
        if annual is None or float(annual) <= 0:
            raise ValueError("Annual billing is not available for the selected plan.")
        return float(annual)

    monthly = getattr(plan, "price_monthly", None)
    if monthly is None or float(monthly) < 0:
        raise ValueError("Monthly pricing is invalid for the selected plan.")
    return float(monthly)


def canonical_plan_specs() -> list[dict]:
    features = {f"feature_{name}": True for name in (
        "sales", "inventory", "crm", "udhaar", "analytics", "accounting",
        "logistic", "multi_pump", "api_access", "priority_support", "hydrotesting",
    )}
    common = {
        **features,
        "gst_rate": GST_RATE,
        "infrastructure_cost_note": "Infrastructure (edge hardware, ANPR/CCTV cameras & cloud servers) is charged separately as an extra cost",
        "is_active": True,
        "pricing_revision": PRICING_REVISION,
        "max_staff": 0, "max_pumps": 0, "max_tanks": 0, "report_history_days": 365,
    }
    return [
        {
            **common,
            "slug": "core", "name": "Core Station Suite",
            "description": "All features except Hydrotesting. Monthly or annual billing +18% GST. Infrastructure is charged separately.",
            "price_monthly": CORE_MONTHLY_PRICE,
            "price_annual": CORE_ANNUAL_PRICE,
            "feature_hydrotesting": False, "is_default": True, "default_trial_days": 0,
        },
        {
            **common,
            # Keep the existing slug and document ID so existing links and subscriptions keep working.
            "slug": "hydrotesting", "name": "All Features Plan",
            "description": "All features plan. Hydrotesting & Safety — Coming Soon. Monthly or annual billing +18% GST. Infrastructure is charged separately.",
            "price_monthly": ALL_FEATURES_MONTHLY_PRICE,
            "price_annual": ALL_FEATURES_ANNUAL_PRICE,
            "is_default": False, "default_trial_days": 0,
        },
    ]


def company_pricing_quote(pump_count: int) -> dict:
    if isinstance(pump_count, bool) or not isinstance(pump_count, int) or not 1 <= pump_count <= 9_007_199_254:
        raise ValueError("Enter a positive whole number of pumps")
    first_tier_pumps = min(pump_count, COMPANY_FIRST_TIER_PUMPS)
    additional_pumps = max(0, pump_count - COMPANY_FIRST_TIER_PUMPS)
    subtotal = first_tier_pumps * COMPANY_FIRST_TIER_PRICE + additional_pumps * COMPANY_ADDITIONAL_PUMP_PRICE
    gst = round(subtotal * GST_RATE / 100, 2)
    return {
        "pump_count": pump_count,
        "first_tier_pumps": first_tier_pumps,
        "additional_pumps": additional_pumps,
        "first_tier_price_per_pump": COMPANY_FIRST_TIER_PRICE,
        "additional_price_per_pump": COMPANY_ADDITIONAL_PUMP_PRICE,
        "billing_cycle": "monthly", "currency": "INR",
        "subtotal_amount": subtotal, "gst_rate": GST_RATE,
        "gst_amount": gst, "total_amount": round(subtotal + gst, 2),
        "infrastructure_cost_note": "Infrastructure is charged extra",
    }
