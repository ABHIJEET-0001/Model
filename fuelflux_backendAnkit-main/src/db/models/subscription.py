# src/db/models/subscription.py
# Subscription System — Plans + Pump Subscriptions + Payments

from beanie import Document, PydanticObjectId
from pydantic import Field
from typing import Optional
from datetime import datetime, timezone


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ═══════════════════════════════════════════════════════════════
#  MODEL 1 — SubscriptionPlan
# ═══════════════════════════════════════════════════════════════
class SubscriptionPlan(Document):
    slug: Optional[str] = None                        # core | hydrotesting | bundle
    name: str                                         # Core Station Suite or All Features Plan
    description: Optional[str] = None
    price_monthly: float = 0.0
    price_annual: Optional[float] = None
    gst_rate: float = 18.0
    infrastructure_cost_note: str = "Infrastructure (edge cameras, servers & cloud hosting) billed separately"
    is_active: bool = True
    is_default: bool = False
    pricing_revision: int = 0                         # one-time migration of the built-in pricing catalogue

    # Feature flags
    feature_sales: bool = True
    feature_inventory: bool = False
    feature_crm: bool = False
    feature_udhaar: bool = False
    feature_analytics: bool = False
    feature_accounting: bool = False
    feature_logistic: bool = False
    feature_multi_pump: bool = False
    feature_api_access: bool = False
    feature_priority_support: bool = False
    feature_hydrotesting: bool = False

    # Usage limits (0 = unlimited)
    max_staff: int = 3
    max_pumps: int = 1
    max_tanks: int = 2
    report_history_days: int = 30
    default_trial_days: int = 0

    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)
    created_by: Optional[PydanticObjectId] = None    # ref to User._id

    class Settings:
        name = "subscription_plans"


# ═══════════════════════════════════════════════════════════════
#  MODEL 2 — PumpSubscription
# ═══════════════════════════════════════════════════════════════
class PumpSubscription(Document):
    pump_id: PydanticObjectId           # ref to Pump._id
    plan_id: PydanticObjectId           # ref to SubscriptionPlan._id
    owner_id: PydanticObjectId          # ref to User._id
    billing_cycle: str = "monthly"      # monthly | annual
    status: str = "not_subscribed"      # not_subscribed | payment_pending | pending_verification | payment_failed | active | expired | cancelled | rejected
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    trial_end: Optional[datetime] = None
    trial_days_granted: int = 0
    admin_note: Optional[str] = None
    activated_by: Optional[PydanticObjectId] = None  # ref to User._id
    activated_at: Optional[datetime] = None
    # Razorpay
    razorpay_subscription_id: Optional[str] = None
    razorpay_plan_id: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "pump_subscriptions"
        indexes = [
            [("pump_id", 1)],
            [("owner_id", 1)],
        ]


# ═══════════════════════════════════════════════════════════════
#  MODEL 3 — SubscriptionPayment
# ═══════════════════════════════════════════════════════════════
class SubscriptionPayment(Document):
    pump_subscription_id: Optional[PydanticObjectId] = None  # linked once verified/submitted
    pump_id: PydanticObjectId           # ref to Pump._id
    owner_id: PydanticObjectId          # ref to User._id
    plan_id: PydanticObjectId           # ref to SubscriptionPlan._id
    subtotal_amount: Optional[float] = None
    gst_rate: float = 18.0
    gst_amount: float = 0.0
    amount: float
    currency: str = "INR"
    billing_cycle: str = "monthly"
    status: str = "pending"             # pending | verifying | pending_verification | paid | rejected | failed | cancelled | refunded
    invoice_id: Optional[PydanticObjectId] = None
    # Payment channel & UPI / receipt fields
    payment_method: str = "upi"         # upi | manual_receipt (or legacy razorpay)
    transaction_reference: Optional[str] = None
    upi_intent_uri: Optional[str] = None
    failure_reason: Optional[str] = None
    receipt_filename: Optional[str] = None
    receipt_content_type: Optional[str] = None
    receipt_path: Optional[str] = None
    rejection_reason: Optional[str] = None
    # Razorpay fields
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    razorpay_signature: Optional[str] = None
    # Manual payment
    is_manual: bool = False
    manual_note: Optional[str] = None
    verified_by: Optional[PydanticObjectId] = None   # ref to User._id
    verified_at: Optional[datetime] = None
    paid_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: Optional[datetime] = None

    class Settings:
        name = "subscription_payments"
        indexes = [
            [("pump_id", 1)],
            [("owner_id", 1)],
            [("status", 1)],
        ]


# ═══════════════════════════════════════════════════════════════
#  MODEL 4 — SubscriptionInvoice (GST Tax Invoice)
# ═══════════════════════════════════════════════════════════════
class SubscriptionInvoice(Document):
    invoice_number: str                 # e.g. FF-SUB-2026-0001
    pump_id: PydanticObjectId
    owner_id: PydanticObjectId
    pump_subscription_id: PydanticObjectId
    payment_id: Optional[PydanticObjectId] = None
    plan_id: PydanticObjectId
    plan_name: str
    billing_cycle: str = "monthly"
    subtotal_amount: float
    gst_rate: float = 18.0
    cgst_amount: float = 0.0
    sgst_amount: float = 0.0
    gst_amount: float = 0.0
    total_amount: float
    currency: str = "INR"
    infrastructure_note: str = "Infrastructure (edge cameras, servers & cloud hosting) billed separately"
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    payment_method: str = "razorpay"
    transaction_reference: Optional[str] = None
    status: str = "paid"                # paid | refunded | void
    issued_at: datetime = Field(default_factory=_utc_now)
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    recipient_name: Optional[str] = None
    recipient_email: Optional[str] = None
    pump_name: Optional[str] = None

    class Settings:
        name = "subscription_invoices"
        indexes = [
            [("invoice_number", 1)],
            [("pump_id", 1)],
            [("owner_id", 1)],
        ]
