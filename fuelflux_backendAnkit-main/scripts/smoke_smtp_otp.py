"""
Safe SMTP OTP Delivery Smoke Test (Phase 1 Verification).

Uses existing notification_service.send_2fa_email and environment variables
(SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM_EMAIL) without storing
or persisting any OTP in MongoDB.

Usage:
    python scripts/smoke_smtp_otp.py --to ops-test@your-domain.example
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
from src.services.notification_service import send_2fa_email


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify live SMTP 2FA OTP email delivery.")
    parser.add_argument("--to", required=True, help="Recipient email address for smoke test email")
    args = parser.parse_args()

    load_dotenv(override=True)
    required = ["SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"]
    missing = [k for k in required if not (os.getenv(k) or "").strip()]
    if missing:
        print(f"FAIL: Missing required SMTP configuration: {', '.join(missing)}")
        return 1

    # Sends an inert non-persisted smoke-test code so no active OTP is stored in otp_codes.
    delivered = send_2fa_email(
        to_email=args.to.strip(),
        otp_code="000000",
        account_email="smtp-smoke-test@fuelflux.local",
    )
    if not delivered:
        print("FAIL: SMTP send_2fa_email returned False; inspect backend logs for TLS/auth errors.")
        return 1

    print(f"SUCCESS: SMTP 2FA smoke test email delivered to {args.to.strip()}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

