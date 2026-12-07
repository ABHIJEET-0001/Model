"""
Safe MongoDB Atlas Replica-Set Smoke Test (Phase 1 Verification).

Verifies:
1. Replica-set / mongos topology supports ACID multi-document transactions.
2. Unique indexes on PaymentOrder.razorpay_order_id and WalletTransaction.idempotency_key
   reject duplicate inserts with DuplicateKeyError.
3. Uncommitted ACID transaction rollback leaves zero persistent records.
4. OTPRateLimit TTL index (expireAfterSeconds=0) is present on otp_rate_limits.

Usage:
    python scripts/smoke_mongo_replica_set.py
Requires:
    MONGODB_URL pointing to a MongoDB Atlas replica set and MONGODB_DB_NAME set.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from beanie import PydanticObjectId, init_beanie
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import DuplicateKeyError

from src.core.config import settings
from src.db.models.user import OTPRateLimit
from src.db.models.user_wallet import PaymentOrder, WalletTransaction


async def main() -> int:
    url = (settings.MONGODB_URL or "").strip()
    if "localhost" in url or "127.0.0.1" in url:
        print(f"WARN: MONGODB_URL points to local host ({url}). Replica-set transactions require rs0 / Atlas SRV.")

    client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
    db = client[settings.MONGODB_DB_NAME]

    ping = await db.command({"ping": 1})
    hello = await db.command({"hello": 1})
    is_rs = bool(hello.get("setName") or hello.get("msg") == "isdbgrid")
    print(f"[1/4] Mongo ping ok={ping.get('ok')} setName={hello.get('setName')} supports_transactions={is_rs}")
    if not is_rs:
        print("FAIL: Connected MongoDB deployment is standalone; ACID replica-set transactions are NOT active.")
        client.close()
        return 1

    await init_beanie(database=db, document_models=[PaymentOrder, WalletTransaction, OTPRateLimit])

    smoke_tag = f"smoke_{uuid.uuid4().hex[:12]}"
    fake_wallet_id = PydanticObjectId()
    smoke_order_id = f"order_{smoke_tag}"
    smoke_idem_key = f"add_money:{smoke_tag}"

    try:
        # 2. Verify unique indexes reject duplicate inserts
        po = PaymentOrder(
            wallet_id=fake_wallet_id,
            razorpay_order_id=smoke_order_id,
            amount=10000,
            amount_inr=Decimal("100.00"),
            status="created",
        )
        await po.insert()
        try:
            await PaymentOrder(
                wallet_id=fake_wallet_id,
                razorpay_order_id=smoke_order_id,
                amount=10000,
                amount_inr=Decimal("100.00"),
                status="created",
            ).insert()
            print("FAIL: Duplicate razorpay_order_id was not rejected by unique index.")
            return 1
        except DuplicateKeyError:
            print("[2/4] Duplicate PaymentOrder.razorpay_order_id rejected cleanly.")

        txn = WalletTransaction(
            wallet_id=fake_wallet_id,
            type="credit",
            amount=Decimal("100.00"),
            balance_after=Decimal("100.00"),
            category="add_money",
            reference_id=smoke_tag,
            status="success",
            idempotency_key=smoke_idem_key,
        )
        await txn.insert()
        try:
            await WalletTransaction(
                wallet_id=fake_wallet_id,
                type="credit",
                amount=Decimal("100.00"),
                balance_after=Decimal("100.00"),
                category="add_money",
                reference_id=smoke_tag,
                status="success",
                idempotency_key=smoke_idem_key,
            ).insert()
            print("FAIL: Duplicate WalletTransaction.idempotency_key was not rejected.")
            return 1
        except DuplicateKeyError:
            print("[2/4] Duplicate WalletTransaction.idempotency_key rejected cleanly.")

        # 3. Verify ACID session rollback leaves zero rolled-back writes
        rollback_idem = f"rollback:{smoke_tag}"
        try:
            async with await client.start_session() as session:
                async with session.start_transaction():
                    await WalletTransaction(
                        wallet_id=fake_wallet_id,
                        type="credit",
                        amount=Decimal("50.00"),
                        balance_after=Decimal("150.00"),
                        category="add_money",
                        reference_id=f"rb_{smoke_tag}",
                        status="success",
                        idempotency_key=rollback_idem,
                    ).insert(session=session)
                    raise RuntimeError("Intentional transaction rollback check")
        except RuntimeError:
            pass

        leaked = await WalletTransaction.find_one(WalletTransaction.idempotency_key == rollback_idem)
        if leaked:
            print("FAIL: Aborted ACID transaction leaked uncommitted document.")
            return 1
        print("[3/4] ACID transaction rollback confirmed clean.")

        # 4. Verify OTPRateLimit TTL index
        indexes = await db["otp_rate_limits"].index_information()
        has_ttl = any(info.get("expireAfterSeconds") == 0 for info in indexes.values())
        if not has_ttl:
            print("FAIL: TTL index missing on otp_rate_limits.expires_at.")
            return 1
        print("[4/4] otp_rate_limits TTL index verified (expireAfterSeconds=0).")
        print("SUCCESS: All MongoDB Atlas replica-set security smoke checks passed.")
        return 0
    finally:
        await PaymentOrder.find(PaymentOrder.razorpay_order_id == smoke_order_id).delete()
        await WalletTransaction.find(WalletTransaction.idempotency_key == smoke_idem_key).delete()
        await WalletTransaction.find(WalletTransaction.idempotency_key == f"rollback:{smoke_tag}").delete()
        client.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

