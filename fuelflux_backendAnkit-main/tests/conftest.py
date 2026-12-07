import pytest
from mongomock_motor import AsyncMongoMockClient
from beanie import init_beanie
from src.db.models.user import User, BlacklistedToken, OTPCode, OTPRateLimit
from src.db.models.user_wallet import UserWallet, WalletTransaction, PaymentOrder, PayoutRequest, P2PTransfer
from src.db.models.pump import Pump
from src.db.models.vehicle import Vehicle
from src.db.models.credit_request import CreditRequest
from src.db.models.payment import PaymentRequest
from src.db.models.udhaar import (
    Udhaar, UdhaarCustomer, UdhaarVehicle, UdhaarContract, UdhaarKYCDocument,
    UdhaarSlipBooklet, UdhaarItemLimit, UdhaarCustomCondition,
    UdhaarTransaction, UdhaarInvoice, CorporateBillingConfig
)
from src.db.models.subscription import SubscriptionPlan, PumpSubscription, SubscriptionPayment, SubscriptionInvoice
from src.db.models.hydrotesting import CngVehicle, CngAsset, HydrotestRecord, HydrotestVerification
from src.db.models.transaction import Transaction
from src.db.models.attendant import Attendant
from src.db.models.sales import SaleLog, Shift, ShiftPersonnel, ShiftPoint
from src.db.models.tank import Tank
from src.db.models.tank_delivery import TankDelivery
from src.db.models.tank_reconciliation import TankReconciliation
from src.db.models.investor import InvestorPortfolio, InvestorReport
from src.db.models.attendance import AttendanceRecord
from src.db.models.salary import SalarySlip
from src.db.models.compliance import ComplianceDocument
from src.db.models.support import SupportTicket
from src.db.models.inventory import StockItem, ItemGroup, StockPurchase, StockPurchaseLine, StockAdjustment
from src.db.models.stock_register import StockRegister
from src.db.models.accounting import AccountGroup, Account, Party, Voucher, VoucherEntry
from src.db.models.customer import Customer
from src.db.models.wallet import PumpWallet, POSDevice, MerchantPayout
from src.db.models.user_wallet import WalletAuditLog
from src.db.models.audit_log import AuditLog
from src.db.models.monitoring import MonitoringState, MonitoringIncident, EmployeeWarning, EmployeeBreak
from src.services.otp_service import reset_otp_rate_limits
from src.services.copilot_service import reset_copilot_rate_limits

@pytest.fixture(autouse=True)
async def init_test_db():
    reset_otp_rate_limits()
    reset_copilot_rate_limits()
    client = AsyncMongoMockClient()
    await init_beanie(
        database=client.test_db,
        document_models=[
            User, BlacklistedToken, OTPCode, OTPRateLimit,
            UserWallet, WalletTransaction, PaymentOrder, PayoutRequest, P2PTransfer, WalletAuditLog,
            PumpWallet, POSDevice, MerchantPayout, AuditLog,
            Pump, Vehicle, Customer, CreditRequest, PaymentRequest,
            Udhaar, UdhaarCustomer, UdhaarVehicle, UdhaarContract, UdhaarKYCDocument,
            UdhaarSlipBooklet, UdhaarItemLimit, UdhaarCustomCondition,
            UdhaarTransaction, UdhaarInvoice, CorporateBillingConfig,
            SubscriptionPlan, PumpSubscription, SubscriptionPayment, SubscriptionInvoice,
            CngVehicle, CngAsset, HydrotestRecord, HydrotestVerification,
            Transaction, Attendant, SaleLog, Shift, ShiftPersonnel, ShiftPoint, Tank, TankDelivery, TankReconciliation, InvestorPortfolio, InvestorReport, AttendanceRecord, SalarySlip, ComplianceDocument, SupportTicket,
            StockItem, ItemGroup, StockPurchase, StockPurchaseLine, StockAdjustment,
            StockRegister,
            AccountGroup, Account, Party, Voucher, VoucherEntry,
            MonitoringState, MonitoringIncident, EmployeeWarning, EmployeeBreak,
        ]
    )
