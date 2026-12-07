from beanie import Document, Indexed
from pydantic import Field, EmailStr
from pymongo import IndexModel
from typing import List, Optional, Annotated
from datetime import datetime
import enum


class User(Document):
    email: Indexed(str, unique=True)
    phone: Optional[Indexed(str, unique=True)] = None
    full_name: Optional[str] = None
    hashed_password: str
    roles: List[str] = Field(default_factory=lambda: ["pump_owner"])
    is_active: bool = True
    # Logistic partner profile fields
    company_name: Optional[str] = None
    gstin: Optional[str] = None
    billing_address: Optional[str] = None
    fleet_size: Optional[int] = None          # how many vehicles in fleet
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    # ── Verification (for logistic partners) ─────────────────────────────────
    # "pending" → registered, waiting admin approval
    # "verified" → admin approved, full portal access
    # "rejected" → admin rejected, cannot use portal
    # None / missing → pump_owner / admin users (no KYC required)
    verification_status: Optional[str] = None   # "pending" | "verified" | "rejected"
    verification_notes: Optional[str] = None    # reason shown to user on rejection
    verified_at: Optional[datetime] = None
    verified_by: Optional[str] = None           # admin email who approved/rejected

    # ── KYC Documents (for logistic partners) ─────────────────────────────────
    # Each entry: {"doc_type": str, "file_url": str, "original_name": str, "uploaded_at": str}
    # doc_type values: "gstin_certificate", "pan_card", "company_registration", "transport_license"
    kyc_documents: Optional[List[dict]] = None

    # ── Bank Account (for wallet / payment receipts) ──────────────────────────
    bank_account_holder: Optional[str] = None
    bank_account_number: Optional[str] = None
    bank_ifsc_code: Optional[str] = None
    bank_name: Optional[str] = None
    bank_upi_id: Optional[str] = None
    bank_verified: bool = False

    class Settings:
        name = "users"
        indexes = [
            [("email", 1)],
            [("phone", 1)],
        ]

    class Config:
        populate_by_name = True


class BlacklistedToken(Document):
    token: Indexed(str, unique=True)
    blacklisted_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime

    class Settings:
        name = "blacklisted_tokens"


class OTPCode(Document):
    identifier: Indexed(str)                # canonical email or phone
    identifiers: List[str] = Field(default_factory=list)  # normalized aliases (email/phone variants)
    code: str = ""                          # kept empty for new OTPs; only used to verify legacy plaintext rows
    code_hash: Optional[str] = None         # HMAC-SHA256 hash of OTP
    otp_type: str = "email"                 # "email" or "sms"
    purpose: str = "verification"           # "verification", "reset", or "admin_2fa"
    is_used: bool = False
    attempts: int = 0
    max_attempts: int = 5
    locked_until: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime

    class Settings:
        name = "otp_codes"


class OTPRateLimit(Document):
    """Shared MongoDB-backed OTP sliding-window rate-limit state across multiple workers."""
    rate_key: Indexed(str)
    purpose: str = "verification"
    action: str = "send"                    # "send" | "verify"
    timestamps: List[datetime] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "otp_rate_limits"
        indexes = [
            IndexModel([("rate_key", 1), ("purpose", 1), ("action", 1)], unique=True),
            IndexModel([("expires_at", 1)], expireAfterSeconds=0),
        ]