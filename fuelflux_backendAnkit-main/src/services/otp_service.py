"""
Hardened OTP generation, hashed storage, MongoDB-shared multi-worker rate limiting,
cooldown enforcement, attempt lockout, and single-use atomic invalidation shared by
user auth and admin 2FA endpoints.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import math
import secrets
from typing import List, Optional, Tuple

from pymongo.errors import DuplicateKeyError

from src.core.config import settings
from src.db.models.user import OTPCode, OTPRateLimit


OTP_TTL_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 30
OTP_SEND_WINDOW_SECONDS = 900       # 15 minutes
OTP_MAX_SENDS_PER_WINDOW = 5
OTP_VERIFY_WINDOW_SECONDS = 900     # 15 minutes
OTP_MAX_VERIFY_ATTEMPTS = 10
OTP_LOCKOUT_SECONDS = 900           # 15 minutes


class OTPRateLimitError(Exception):
    def __init__(self, message: str, retry_after: int = 30):
        super().__init__(message)
        self.message = message
        self.retry_after = max(1, int(retry_after))


class OTPVerificationError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def as_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def reset_otp_rate_limits() -> None:
    """Backward-compatible no-op; shared OTP rate limits are persisted in MongoDB."""
    return None


def hash_otp(code: str, purpose: str) -> str:
    """Compute keyed HMAC-SHA256 digest of OTP code bound to purpose."""
    key = settings.SECRET_KEY.encode("utf-8")
    msg = f"{purpose}:{code.strip()}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def _verify_otp_digest(otp_entry: OTPCode, submitted_code: str, purpose: Optional[str]) -> bool:
    code_clean = submitted_code.strip()
    if otp_entry.code_hash:
        effective_purpose = purpose or otp_entry.purpose
        expected_hash = hash_otp(code_clean, effective_purpose)
        return hmac.compare_digest(otp_entry.code_hash, expected_hash)
    # Backward compatibility only for legacy DB records created without code_hash
    if otp_entry.code:
        return hmac.compare_digest(str(otp_entry.code).strip(), code_clean)
    return False


def _alias_query(candidates: List[str], purpose: Optional[str] = None) -> dict:
    clean_candidates = list(dict.fromkeys(c for c in candidates if c))
    query: dict = {
        "$or": [
            {"identifier": {"$in": clean_candidates}},
            {"identifiers": {"$in": clean_candidates}},
        ]
    }
    if purpose:
        query["purpose"] = purpose
    return query


def _active_timestamps(raw: List[datetime], now: datetime, window_seconds: int) -> List[datetime]:
    cutoff = now - timedelta(seconds=window_seconds)
    valid = [as_utc_naive(ts) for ts in (raw or []) if as_utc_naive(ts) > cutoff]
    valid.sort()
    return valid


async def _load_rate_window(rate_key: str, purpose: str, action: str, window_seconds: int, now: datetime) -> List[datetime]:
    doc = await OTPRateLimit.find_one(
        OTPRateLimit.rate_key == rate_key.lower(),
        OTPRateLimit.purpose == purpose,
        OTPRateLimit.action == action,
    )
    if not doc:
        return []
    return _active_timestamps(doc.timestamps, now, window_seconds)


async def _append_rate_event(rate_key: str, purpose: str, action: str, window_seconds: int, now: datetime) -> None:
    clean_key = rate_key.lower()
    cutoff = now - timedelta(seconds=window_seconds)
    expires_at = now + timedelta(seconds=window_seconds)

    for _ in range(2):
        doc = await OTPRateLimit.find_one(
            OTPRateLimit.rate_key == clean_key,
            OTPRateLimit.purpose == purpose,
            OTPRateLimit.action == action,
        )
        if not doc:
            try:
                await OTPRateLimit(
                    rate_key=clean_key,
                    purpose=purpose,
                    action=action,
                    timestamps=[now],
                    updated_at=now,
                    expires_at=expires_at,
                ).insert()
                return
            except DuplicateKeyError:
                continue

        valid = [as_utc_naive(ts) for ts in (doc.timestamps or []) if as_utc_naive(ts) > cutoff]
        valid.append(now)
        doc.timestamps = valid
        doc.updated_at = now
        doc.expires_at = expires_at
        await doc.save()
        return


async def _clear_rate_window(rate_key: str, purpose: str, action: str) -> None:
    await OTPRateLimit.find(
        OTPRateLimit.rate_key == rate_key.lower(),
        OTPRateLimit.purpose == purpose,
        OTPRateLimit.action == action,
    ).delete()


async def check_send_rate_limit(
    rate_key: str,
    purpose: str,
    *,
    enforce_cooldown: bool = True,
    search_identifiers: Optional[List[str]] = None,
) -> None:
    """Enforce resend cooldown and sliding-window OTP send limits via shared MongoDB state."""
    now = utc_now_naive()
    valid_sends = await _load_rate_window(
        rate_key, purpose, "send", OTP_SEND_WINDOW_SECONDS, now
    )

    if len(valid_sends) >= OTP_MAX_SENDS_PER_WINDOW:
        oldest = valid_sends[0]
        retry_after = max(
            1, math.ceil((oldest + timedelta(seconds=OTP_SEND_WINDOW_SECONDS) - now).total_seconds())
        )
        raise OTPRateLimitError(
            f"Too many OTP requests. Please try again in {retry_after} seconds.",
            retry_after=retry_after,
        )

    if enforce_cooldown:
        if valid_sends:
            elapsed = (now - valid_sends[-1]).total_seconds()
            if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
                wait_sec = max(1, math.ceil(OTP_RESEND_COOLDOWN_SECONDS - elapsed))
                raise OTPRateLimitError(
                    f"Please wait {wait_sec} seconds before requesting another OTP.",
                    retry_after=wait_sec,
                )

        if search_identifiers:
            recent = (
                await OTPCode.find(
                    {**_alias_query(search_identifiers, purpose), "is_used": False}
                )
                .sort("-created_at")
                .first_or_none()
            )
            if recent and recent.created_at:
                elapsed_db = (now - as_utc_naive(recent.created_at)).total_seconds()
                if elapsed_db < OTP_RESEND_COOLDOWN_SECONDS:
                    wait_sec = max(1, math.ceil(OTP_RESEND_COOLDOWN_SECONDS - elapsed_db))
                    raise OTPRateLimitError(
                        f"Please wait {wait_sec} seconds before requesting another OTP.",
                        retry_after=wait_sec,
                    )


async def record_send_event(rate_key: str, purpose: str) -> None:
    await _append_rate_event(rate_key, purpose, "send", OTP_SEND_WINDOW_SECONDS, utc_now_naive())


async def issue_otp(
    canonical_identifier: str,
    alias_identifiers: List[str],
    purpose: str,
    otp_type: str = "email",
) -> Tuple[str, OTPCode]:
    """
    Invalidate any previous unused OTPs for these identifiers + purpose,
    issue a single cryptographic 6-digit OTP stored ONLY as an HMAC-SHA256 hash.
    """
    now = utc_now_naive()
    aliases = list(dict.fromkeys(a for a in [canonical_identifier, *alias_identifiers] if a))

    # Mark all older unused OTPs as used so only the newest issued OTP can verify
    await OTPCode.find({**_alias_query(aliases, purpose), "is_used": False}).update(
        {"$set": {"is_used": True}}
    )

    otp_code = f"{secrets.randbelow(900000) + 100000:06d}"
    expires_at = now + timedelta(minutes=OTP_TTL_MINUTES)

    otp_entry = OTPCode(
        identifier=canonical_identifier,
        identifiers=aliases,
        code="",
        code_hash=hash_otp(otp_code, purpose),
        otp_type=otp_type,
        purpose=purpose,
        is_used=False,
        attempts=0,
        max_attempts=OTP_MAX_ATTEMPTS,
        created_at=now,
        expires_at=expires_at,
    )
    await otp_entry.insert()
    return otp_code, otp_entry


async def verify_otp_submission(
    rate_key: str,
    search_identifiers: List[str],
    submitted_code: str,
    purpose: Optional[str] = None,
) -> OTPCode:
    """
    Verify OTP securely with MongoDB-shared brute-force throttle, attempt tracking,
    expiration enforcement, constant-time hash check, and multi-alias single-use invalidation.
    """
    now = utc_now_naive()
    verify_purpose = purpose or "*"
    verify_key = rate_key.lower()

    valid_verifies = await _load_rate_window(
        verify_key, verify_purpose, "verify", OTP_VERIFY_WINDOW_SECONDS, now
    )
    if len(valid_verifies) >= OTP_MAX_VERIFY_ATTEMPTS:
        retry_after = max(
            1, math.ceil((valid_verifies[0] + timedelta(seconds=OTP_VERIFY_WINDOW_SECONDS) - now).total_seconds())
        )
        raise OTPRateLimitError(
            "Too many failed verification attempts. Please request a new OTP later.",
            retry_after=retry_after,
        )

    # Check if an entry is currently locked out
    locked_entry = (
        await OTPCode.find(
            {**_alias_query(search_identifiers, purpose), "locked_until": {"$gt": now}}
        )
        .sort("-created_at")
        .first_or_none()
    )
    if locked_entry and locked_entry.locked_until:
        retry_after = max(
            1, math.ceil((as_utc_naive(locked_entry.locked_until) - now).total_seconds())
        )
        raise OTPRateLimitError(
            "Maximum verification attempts exceeded. Please wait before trying again.",
            retry_after=retry_after,
        )

    # Fetch newest unused OTP entry for these identifiers
    otp_entry = (
        await OTPCode.find({**_alias_query(search_identifiers, purpose), "is_used": False})
        .sort("-created_at")
        .first_or_none()
    )
    if not otp_entry:
        await _append_rate_event(verify_key, verify_purpose, "verify", OTP_VERIFY_WINDOW_SECONDS, now)
        raise OTPVerificationError(400, "Invalid or already used OTP. Please request a new one.")

    # Expiration check (before revealing hash match)
    if as_utc_naive(otp_entry.expires_at) <= now:
        otp_entry.is_used = True
        await otp_entry.save()
        raise OTPVerificationError(400, "OTP has expired. Please request a new one.")

    # Max attempts guard
    if otp_entry.attempts >= otp_entry.max_attempts:
        otp_entry.is_used = True
        otp_entry.locked_until = now + timedelta(seconds=OTP_LOCKOUT_SECONDS)
        await otp_entry.save()
        raise OTPRateLimitError(
            "Maximum verification attempts exceeded. Please request a new OTP.",
            retry_after=OTP_LOCKOUT_SECONDS,
        )

    if not _verify_otp_digest(otp_entry, submitted_code, purpose):
        await _append_rate_event(verify_key, verify_purpose, "verify", OTP_VERIFY_WINDOW_SECONDS, now)
        otp_entry.attempts += 1
        if otp_entry.attempts >= otp_entry.max_attempts:
            otp_entry.is_used = True
            otp_entry.locked_until = now + timedelta(seconds=OTP_LOCKOUT_SECONDS)
            await otp_entry.save()
            raise OTPRateLimitError(
                "Maximum verification attempts exceeded. Please request a new OTP.",
                retry_after=OTP_LOCKOUT_SECONDS,
            )
        await otp_entry.save()
        remaining = max(0, otp_entry.max_attempts - otp_entry.attempts)
        raise OTPVerificationError(
            400, f"Invalid OTP. Please check and try again ({remaining} attempt(s) remaining)."
        )

    # Success: invalidate this entry AND any sibling alias records so OTP cannot be replayed
    all_aliases = list(
        dict.fromkeys(
            a for a in [otp_entry.identifier, *(otp_entry.identifiers or []), *search_identifiers] if a
        )
    )
    await OTPCode.find(
        {**_alias_query(all_aliases, otp_entry.purpose), "is_used": False}
    ).update({"$set": {"is_used": True}})

    otp_entry.is_used = True
    await _clear_rate_window(verify_key, verify_purpose, "verify")
    return otp_entry
