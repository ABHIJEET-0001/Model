"""
MongoDB connection using Motor (async) + Beanie ODM.
Replaces the old SQLAlchemy engine/session setup.
"""
from contextlib import asynccontextmanager
from typing import Optional
from motor.motor_asyncio import AsyncIOMotorClient
import certifi

# Monkeypatch AsyncIOMotorClient to support append_metadata for Beanie compatibility with newer Motor/PyMongo versions
def _append_metadata(self, metadata):
    if hasattr(self.delegate, 'append_metadata'):
        self.delegate.append_metadata(metadata)
AsyncIOMotorClient.append_metadata = _append_metadata

from beanie import init_beanie
from src.core.config import settings
import structlog

log = structlog.get_logger()

# Global Motor client & transaction support flag
_client: Optional[AsyncIOMotorClient] = None
_supports_transactions: bool = False


@asynccontextmanager
async def mongo_transaction():
    """
    Yield a MongoDB ACID transaction session on replica-set deployments,
    or yield None cleanly on standalone MongoDB / mongomock_motor.
    """
    if not _supports_transactions:
        yield None
        return

    client = get_mongo_client()
    async with await client.start_session() as session:
        async with session.start_transaction():
            yield session


def _get_client_kwargs() -> dict:
    kwargs = {
        "serverSelectionTimeoutMS": 3000,
        "connectTimeoutMS": 3000,
    }
    url = settings.MONGODB_URL.lower()
    if "mongodb+srv://" in url or "tls=true" in url or "ssl=true" in url:
        kwargs["tlsCAFile"] = certifi.where()
    return kwargs


def get_mongo_client() -> AsyncIOMotorClient:
    """Return the global Motor client."""
    global _client
    if _client is None:
        _client = AsyncIOMotorClient(settings.MONGODB_URL, **_get_client_kwargs())
    return _client


async def init_db():
    """
    Initialize Beanie with all document models.
    Call this once at FastAPI startup.
    Supports in-memory AsyncMongoMockClient fallback when local MongoDB is not running.
    """
    global _client, _supports_transactions
    use_mock = False
    _supports_transactions = False
    try:
        _client = get_mongo_client()
        database = _client[settings.MONGODB_DB_NAME]
        try:
            # Ping to verify server responsiveness
            await database.command({"ping": 1})
            hello = await database.command({"hello": 1})
            _supports_transactions = bool(hello.get("setName") or hello.get("msg") == "isdbgrid")
            log.info(
                "MongoDB connection verified",
                database=settings.MONGODB_DB_NAME,
                transactions=_supports_transactions,
            )
        except NotImplementedError:
            # Injected AsyncMongoMockClient does not implement database.command()
            _supports_transactions = False
    except Exception as exc:
        if settings.is_production():
            log.critical(
                "Production MongoDB connection failed — refusing ephemeral in-memory fallback",
                error=str(exc),
            )
            raise RuntimeError("MongoDB connection failed in production environment") from exc
        log.warning("Local MongoDB not reachable, initializing resilient in-memory database for execution", error=str(exc))
        from mongomock_motor import AsyncMongoMockClient
        _client = AsyncMongoMockClient()
        database = _client[settings.MONGODB_DB_NAME]
        use_mock = True
        _supports_transactions = False

    # Import all Beanie document models here
    from src.db.models.user import User, BlacklistedToken, OTPCode, OTPRateLimit
    from src.db.models.pump import Pump
    from src.db.models.attendant import Attendant
    from src.db.models.customer import Customer
    from src.db.models.vehicle import Vehicle
    from src.db.models.event import Event
    from src.db.models.tank import Tank
    from src.db.models.tank_delivery import TankDelivery
    from src.db.models.tank_reconciliation import TankReconciliation
    from src.db.models.investor import InvestorPortfolio, InvestorReport
    from src.db.models.transaction import Transaction
    from src.db.models.sales import Shift, ShiftPersonnel, ShiftPoint, SaleLog
    from src.db.models.udhaar import (
        Udhaar, UdhaarCustomer, UdhaarKYCDocument,
        UdhaarVehicle, UdhaarContract, UdhaarSlipBooklet,
        UdhaarItemLimit, UdhaarCustomCondition, UdhaarInvoice, UdhaarTransaction,
        CorporateBillingConfig
    )
    from src.db.models.accounting import AccountGroup, Account, Party, Voucher, VoucherEntry
    from src.db.models.inventory import (
        ItemGroup, StockItem, StockPurchase, StockPurchaseLine, StockAdjustment
    )
    from src.db.models.stock_register import StockRegister
    from src.db.models.subscription import SubscriptionPlan, PumpSubscription, SubscriptionPayment, SubscriptionInvoice
    from src.db.models.payment import PaymentRequest
    from src.db.models.credit_request import CreditRequest
    from src.db.models.credit_usage import CreditUsage
    from src.db.models.audit_log import AuditLog
    from src.db.models.platform_settings import PlatformSettings
    from src.db.models.udhaar_alert import UdhaarAlert
    from src.db.models.support import SupportTicket
    from src.db.models.attendance import AttendanceRecord
    from src.db.models.leave import LeaveRequest
    from src.db.models.salary import SalarySlip
    from src.db.models.announcement import Announcement
    from src.db.models.shift_assignment import ShiftAssignment
    from src.db.models.wallet import PumpWallet, POSDevice, MerchantPayout
    from src.db.models.user_wallet import (
        UserWallet, WalletTransaction, PaymentOrder, PayoutRequest, P2PTransfer, WalletAuditLog
    )
    from src.db.models.compliance import ComplianceDocument, ComplianceDocumentType
    from src.db.models.platform_content import PlatformStatistics, PlatformTestimonial
    from src.db.models.hydrotesting import (
        CngVehicle, CngAsset, HydrotestRecord, HydrotestVerification
    )
    from src.db.models.monitoring import (
        MonitoringState, MonitoringIncident, EmployeeWarning, EmployeeBreak
    )

    await init_beanie(
        database=database,
        document_models=[
            User, BlacklistedToken, OTPCode, OTPRateLimit,
            Pump, Attendant, Customer, Vehicle,
            Event, Tank, TankDelivery, TankReconciliation, InvestorPortfolio, InvestorReport, Transaction,
            Shift, ShiftPersonnel, ShiftPoint, SaleLog,
            Udhaar, UdhaarCustomer, UdhaarKYCDocument,
            UdhaarVehicle, UdhaarContract, UdhaarSlipBooklet,
            UdhaarItemLimit, UdhaarCustomCondition, UdhaarInvoice, UdhaarTransaction,
            AccountGroup, Account, Party, Voucher, VoucherEntry,
            ItemGroup, StockItem, StockPurchase, StockPurchaseLine, StockAdjustment,
            StockRegister,
            SubscriptionPlan, PumpSubscription, SubscriptionPayment, SubscriptionInvoice,
            PaymentRequest, CreditRequest, CreditUsage,
            AuditLog, PlatformSettings, UdhaarAlert, SupportTicket, AttendanceRecord,
            LeaveRequest, SalarySlip, Announcement, ShiftAssignment,
            PumpWallet, POSDevice, MerchantPayout,
            UserWallet, WalletTransaction, PaymentOrder, PayoutRequest, P2PTransfer, WalletAuditLog,
            ComplianceDocument, ComplianceDocumentType,
            CorporateBillingConfig,
            PlatformStatistics, PlatformTestimonial,
            CngVehicle, CngAsset, HydrotestRecord, HydrotestVerification,
            MonitoringState, MonitoringIncident, EmployeeWarning, EmployeeBreak,
        ]
    )
    log.info("MongoDB connected and Beanie initialized", db=settings.MONGODB_DB_NAME)

    # Canonical subscription plan definitions are safe and required in all environments.
    all_features_plan_doc = None
    try:
        all_features_plan_doc = await _seed_canonical_plans(SubscriptionPlan)
    except Exception as plan_err:
        log.warning("Canonical plan seeding notice", error=str(plan_err))

    # Never seed demo accounts, default passwords, or sample records outside explicit dev envs.
    if not settings.is_dev_seeding_enabled():
        log.info(
            "Skipping demo data seeding",
            environment=settings.ENVIRONMENT,
            enable_dev_seed=settings.ENABLE_DEV_SEED,
        )
        return

    # Seed demo users and forecourt / fleet / transaction records (non-production dev only)
    try:
        from src.core.security import hash_password
        from datetime import datetime, timedelta, timezone
        from decimal import Decimal
        default_hash = hash_password("Password@123")
        demo_accounts = [
            {"email": "gohilbansirajsinh@gmail.com", "full_name": "Bansirajsinh Gohil", "roles": ["pump_owner", "logistic", "investor", "admin", "superadmin"]},
            {"email": "owner@fuelflux.com", "full_name": "Demo Station Owner", "roles": ["pump_owner", "logistic", "investor", "admin"]},
            {"email": "transporter@fuelflux.com", "full_name": "Demo Transporter", "roles": ["logistic", "pump_owner"]},
            {"email": "admin@fuelflux.com", "full_name": "Platform Administrator", "roles": ["admin", "superadmin", "pump_owner", "logistic", "investor"]},
        ]
        user_map = {}
        for acc in demo_accounts:
            existing = await User.find_one(User.email == acc["email"])
            if not existing:
                u = User(
                    email=acc["email"],
                    full_name=acc["full_name"],
                    roles=acc["roles"],
                    hashed_password=default_hash,
                    is_active=True,
                    verification_status="verified",
                    company_name="Apex Energy Logistics",
                    gstin="24AAACA1234A1Z5",
                    billing_address="Plot 42, S.G. Highway, Ahmedabad, Gujarat",
                )
                await u.insert()
                user_map[acc["email"]] = u
                log.info("Seeded user account", email=acc["email"])
            else:
                existing.roles = acc["roles"]
                existing.verification_status = "verified"
                existing.is_active = True
                existing.company_name = existing.company_name or "Apex Energy Logistics"
                existing.gstin = existing.gstin or "24AAACA1234A1Z5"
                existing.billing_address = existing.billing_address or "Plot 42, S.G. Highway, Ahmedabad, Gujarat"
                await existing.save()
                user_map[acc["email"]] = existing

        primary_owner = user_map.get("owner@fuelflux.com") or user_map.get("gohilbansirajsinh@gmail.com")
        if primary_owner:
            # 1. Seed Pumps
            pumps_count = await Pump.count()
            if pumps_count == 0:
                pump1 = Pump(
                    name="Apex Express Forecourt - Station #01",
                    org_name="Apex Energy Hub",
                    address="Plot 42, S.G. Highway, Bodakdev",
                    city="Ahmedabad",
                    state="Gujarat",
                    pincode="380054",
                    contact_number="+91 98765 43210",
                    opening_time="06:00",
                    closing_time="23:00",
                    status="approved",
                    fuel_types="Petrol, Diesel, CNG, EV",
                    tanks_count=4,
                    nozzles_count=12,
                    daily_capacity=45000,
                    owner_id=primary_owner.id,
                    is_active=True,
                )
                await pump1.insert()

                pump2 = Pump(
                    name="GK Highway Energy Hub - Station #02",
                    org_name="GK Petroleum Corp",
                    address="NH-48 Corridor, Hazira Bypass",
                    city="Surat",
                    state="Gujarat",
                    pincode="395007",
                    contact_number="+91 98250 12345",
                    opening_time="00:00",
                    closing_time="23:59",
                    status="approved",
                    fuel_types="Petrol, Diesel",
                    tanks_count=2,
                    nozzles_count=8,
                    daily_capacity=25000,
                    owner_id=primary_owner.id,
                    is_active=True,
                )
                await pump2.insert()

                # 2. Seed Tanks for Pump1
                await Tank(pump_id=pump1.id, tank_number="Tank-MS-01", capacity_liters=20000.0, current_level_liters=16800.0, fuel_type="Petrol", temperature=28.5).insert()
                await Tank(pump_id=pump1.id, tank_number="Tank-HSD-02", capacity_liters=30000.0, current_level_liters=24500.0, fuel_type="Diesel", temperature=29.1).insert()
                await Tank(pump_id=pump1.id, tank_number="Tank-CNG-03", capacity_liters=15000.0, current_level_liters=11200.0, fuel_type="CNG", temperature=24.0).insert()

                # 3. Seed Attendant for Pump1
                await Attendant(
                    pump_id=pump1.id,
                    name="Ramesh Patel",
                    phone="+919876543210",
                    employee_id="FF-001",
                    designation="Senior Attendant",
                    shift="Morning",
                    hashed_password=default_hash,
                    is_active=True,
                ).insert()

            # Seed Fleet Vehicles
            vehicles_count = await Vehicle.count()
            if vehicles_count == 0:
                v1 = Vehicle(
                    partner_id=primary_owner.id,
                    vehicle_plate="AP-09-CD-1234",
                    vehicle_type="Private Car",
                    make_model="Tata Safari XZA+",
                    fuel_type="Diesel",
                    driver_name="Rajesh Kumar",
                    driver_phone="+91 98765 11111",
                    credit_limit=50000.0,
                    outstanding_amount=0.0,
                    is_active=True,
                )
                await v1.insert()

                v2 = Vehicle(
                    partner_id=primary_owner.id,
                    vehicle_plate="TS-08-EJ-9921",
                    vehicle_type="Commercial Fleet",
                    make_model="BharatBenz 2823R",
                    fuel_type="Diesel",
                    driver_name="Sunil Verma",
                    driver_phone="+91 98765 22222",
                    credit_limit=150000.0,
                    outstanding_amount=42850.0,
                    is_active=True,
                )
                await v2.insert()

                v3 = Vehicle(
                    partner_id=primary_owner.id,
                    vehicle_plate="KA-51-MM-8921",
                    vehicle_type="Individual Auto",
                    make_model="Bajaj Compact RE",
                    fuel_type="CNG",
                    driver_name="Vikram Singh",
                    driver_phone="+91 98765 33333",
                    credit_limit=15000.0,
                    outstanding_amount=150.0,
                    is_active=True,
                )
                await v3.insert()

                v4 = Vehicle(
                    partner_id=primary_owner.id,
                    vehicle_plate="MH-12-PQ-3049",
                    vehicle_type="Corporate Cab",
                    make_model="Maruti Suzuki Ertiga",
                    fuel_type="CNG",
                    driver_name="Amit Patil",
                    driver_phone="+91 98765 44444",
                    credit_limit=60000.0,
                    outstanding_amount=8290.0,
                    is_active=True,
                )
                await v4.insert()

            # Seed Approved Wallet Top-ups (PaymentRequest)
            active_pump = await Pump.find_one(Pump.is_active == True)
            pump_id_val = active_pump.id if active_pump else None
            topups_count = await PaymentRequest.count()
            if topups_count == 0:
                await PaymentRequest(
                    logistic_partner_id=primary_owner.id,
                    pump_id=pump_id_val,
                    amount=200000.0,
                    payment_type="wallet_topup",
                    status="approved",
                    transaction_reference="RAZORPAY-TOPUP-101",
                    remarks="Razorpay Corporate NetBanking",
                ).insert()
                await PaymentRequest(
                    logistic_partner_id=primary_owner.id,
                    pump_id=pump_id_val,
                    amount=50000.0,
                    payment_type="wallet_topup",
                    status="approved",
                    transaction_reference="RAZORPAY-TOPUP-102",
                    remarks="Auto-sweep recharge",
                ).insert()

            # Seed Transactions
            txns_count = await Transaction.count()
            if txns_count == 0 and pump_id_val:
                now = datetime.now(timezone.utc).replace(tzinfo=None)
                t1 = Transaction(
                    pump_id=pump_id_val,
                    vehicle_plate="TS-08-EJ-9921",
                    amount=16200.0,
                    volume=180.0,
                    payment_mode="wallet",
                    event_type="nozzle_sale",
                    timestamp=now - timedelta(minutes=45),
                    created_at=now - timedelta(minutes=45),
                )
                await t1.insert()

                t2 = Transaction(
                    pump_id=pump_id_val,
                    vehicle_plate="AP-09-CD-1234",
                    amount=3150.0,
                    volume=35.0,
                    payment_mode="wallet",
                    event_type="nozzle_sale",
                    timestamp=now - timedelta(hours=2),
                    created_at=now - timedelta(hours=2),
                )
                await t2.insert()

                t3 = Transaction(
                    pump_id=pump_id_val,
                    vehicle_plate="MH-12-PQ-3049",
                    amount=3600.0,
                    volume=40.0,
                    payment_mode="credit",
                    event_type="nozzle_sale",
                    timestamp=now - timedelta(days=1),
                    created_at=now - timedelta(days=1),
                )
                await t3.insert()

                t4 = Transaction(
                    pump_id=pump_id_val,
                    vehicle_plate="KA-51-MM-8921",
                    amount=900.0,
                    volume=10.0,
                    payment_mode="wallet",
                    event_type="nozzle_sale",
                    timestamp=now - timedelta(days=2),
                    created_at=now - timedelta(days=2),
                )
                await t4.insert()

            if pump_id_val:
                from src.services.hydrotesting_service import seed_hydrotesting_data_for_pump
                await seed_hydrotesting_data_for_pump(pump_id_val)

            if pump_id_val and all_features_plan_doc:
                existing_pump_sub = await PumpSubscription.find_one(
                    PumpSubscription.pump_id == pump_id_val,
                    {"status": "active"},
                )
                if not existing_pump_sub:
                    demo_pump_doc = await Pump.get(pump_id_val)
                    if demo_pump_doc:
                        now_utc = datetime.now(timezone.utc)
                        await PumpSubscription(
                            pump_id=demo_pump_doc.id,
                            plan_id=all_features_plan_doc.id,
                            owner_id=demo_pump_doc.owner_id,
                            billing_cycle="monthly",
                            status="active",
                            start_date=now_utc,
                            end_date=now_utc + timedelta(days=365),
                            activated_at=now_utc,
                            admin_note="Demo station All Features Plan access",
                        ).insert()
    except Exception as seed_err:
        log.warning("Data seeding notice", error=str(seed_err))


async def _seed_canonical_plans(SubscriptionPlan):
    """Migrate built-in offers once, preserving IDs and historical billing records."""
    from src.core.pricing import canonical_plan_specs, PRICING_REVISION

    all_features_plan_doc = None
    for spec in canonical_plan_specs():
        existing_plan = await SubscriptionPlan.find_one(SubscriptionPlan.slug == spec["slug"])
        if not existing_plan:
            old_name = "CNG Hydrotesting Module" if spec["slug"] == "hydrotesting" else spec["name"]
            existing_plan = await SubscriptionPlan.find_one(SubscriptionPlan.name == old_name)
        if not existing_plan:
            existing_plan = SubscriptionPlan(**spec)
            await existing_plan.insert()
        elif getattr(existing_plan, "pricing_revision", 0) < PRICING_REVISION:
            current_rev = getattr(existing_plan, "pricing_revision", 0)
            if current_rev in (2, 3):
                # Revision 2/3 -> 4 restores official annual pricing and removes default trials
                # without overwriting unrelated admin-configured limits or activation toggles.
                for field in (
                    "name",
                    "description",
                    "price_monthly",
                    "price_annual",
                    "gst_rate",
                    "infrastructure_cost_note",
                    "default_trial_days",
                    "pricing_revision",
                ):
                    setattr(existing_plan, field, spec[field])
            else:
                for field, value in spec.items():
                    setattr(existing_plan, field, value)
            await existing_plan.save()
        if spec["slug"] == "hydrotesting":
            all_features_plan_doc = existing_plan

    # Legacy bundle and starter plans are no longer offered. Keep documents for
    # historical subscriptions/invoices instead of deleting billing history.
    for query in (
        SubscriptionPlan.slug == "bundle",
        SubscriptionPlan.slug == "starter",
        SubscriptionPlan.name == "Starter",
    ):
        legacy_plan = await SubscriptionPlan.find_one(query)
        if legacy_plan and getattr(legacy_plan, "is_active", False):
            legacy_plan.is_active = False
            legacy_plan.is_default = False
            await legacy_plan.save()
    return all_features_plan_doc


# Retired catalogue implementation (commented out, not executed).
# Kept for future reference; new monthly offers are defined in core/pricing.py.
# async def _seed_canonical_plans(SubscriptionPlan):
#     """Ensure the canonical FuelFlux costing plans exist in any environment (without demo users)."""
#     infra_note = "Infrastructure cost (edge hardware, ANPR/CCTV cameras & cloud servers) billed separately"
#     canonical_plans = [
#         {
#             "slug": "core",
#             "name": "Core Station Suite",
#             "description": "All station management features (Sales, Inventory, CRM, Udhaar, Accounting, Fleet & Reports) excluding Hydrotesting. +18% GST.",
#             "price_monthly": 6000.0,
#             "price_annual": 64800.0,
#             "gst_rate": 18.0,
#             "infrastructure_cost_note": infra_note,
#             "is_active": True,
#             "is_default": True,
#             "default_trial_days": 14,
#             "feature_sales": True,
#             "feature_inventory": True,
#             "feature_crm": True,
#             "feature_udhaar": True,
#             "feature_analytics": True,
#             "feature_accounting": True,
#             "feature_logistic": True,
#             "feature_multi_pump": True,
#             "feature_api_access": True,
#             "feature_priority_support": False,
#             "feature_hydrotesting": False,
#             "max_staff": 0,
#             "max_pumps": 0,
#             "max_tanks": 0,
#             "report_history_days": 365,
#         },
#         {
#             "slug": "hydrotesting",
#             "name": "CNG Hydrotesting Module",
#             "description": "Dedicated PESO/PNGRB CNG cylinder verification, ANPR plate scan & live compliance interlocks. +18% GST.",
#             "price_monthly": 8000.0,
#             "price_annual": 86400.0,
#             "gst_rate": 18.0,
#             "infrastructure_cost_note": infra_note,
#             "is_active": True,
#             "is_default": False,
#             "default_trial_days": 7,
#             "feature_sales": True,
#             "feature_inventory": False,
#             "feature_crm": False,
#             "feature_udhaar": False,
#             "feature_analytics": True,
#             "feature_accounting": False,
#             "feature_logistic": False,
#             "feature_multi_pump": False,
#             "feature_api_access": True,
#             "feature_priority_support": False,
#             "feature_hydrotesting": True,
#             "max_staff": 0,
#             "max_pumps": 0,
#             "max_tanks": 0,
#             "report_history_days": 365,
#         },
#         {
#             "slug": "bundle",
#             "name": "Complete FuelFlux Bundle",
#             "description": "Complete Core Station Suite + CNG Hydrotesting Compliance Engine + Priority Support. +18% GST.",
#             "price_monthly": 14000.0,
#             "price_annual": 151200.0,
#             "gst_rate": 18.0,
#             "infrastructure_cost_note": infra_note,
#             "is_active": True,
#             "is_default": False,
#             "default_trial_days": 14,
#             "feature_sales": True,
#             "feature_inventory": True,
#             "feature_crm": True,
#             "feature_udhaar": True,
#             "feature_analytics": True,
#             "feature_accounting": True,
#             "feature_logistic": True,
#             "feature_multi_pump": True,
#             "feature_api_access": True,
#             "feature_priority_support": True,
#             "feature_hydrotesting": True,
#             "max_staff": 0,
#             "max_pumps": 0,
#             "max_tanks": 0,
#             "report_history_days": 0,
#         },
#     ]
#     bundle_plan_doc = None
#     for spec in canonical_plans:
#         existing_plan = await SubscriptionPlan.find_one(SubscriptionPlan.slug == spec["slug"])
#         if not existing_plan:
#             existing_plan = await SubscriptionPlan.find_one(SubscriptionPlan.name == spec["name"])
#         if not existing_plan:
#             existing_plan = SubscriptionPlan(**spec)
#             await existing_plan.insert()
#         if spec["slug"] == "bundle":
#             bundle_plan_doc = existing_plan
#     return bundle_plan_doc

async def close_db():
    """Close the Motor client on shutdown."""
    global _client
    if _client:
        _client.close()
        _client = None
        log.info("MongoDB connection closed")


# ─── Compatibility shim ───────────────────────────────────────────────────────
# Old code imported `engine`, `Base`, `SessionLocal`, `get_db` from here.
# These are kept as stubs to avoid import errors during migration.
# Remove them once all API files are fully migrated.

class _FakeBase:
    """Stub — remove after all models are converted to Beanie Documents."""
    metadata = type("metadata", (), {"create_all": lambda *a, **kw: None})()

Base = _FakeBase()
engine = None
SessionLocal = None


def get_db():
    """
    DEPRECATED — Only kept so old routes don't crash immediately.
    Migrated routes should NOT use this. Remove once all routes are updated.
    """
    raise RuntimeError(
        "get_db() is no longer available. This project uses MongoDB/Beanie. "
        "Remove the Session dependency from your route."
    )
