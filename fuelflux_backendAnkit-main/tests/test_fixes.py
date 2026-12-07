import pytest
import datetime
from decimal import Decimal
from beanie import PydanticObjectId

from src.db.models.user import User
from src.db.models.pump import Pump
from src.db.models.vehicle import Vehicle
from src.db.models.credit_request import CreditRequest
from src.db.schemas.credit_request import CreditRequestCreate
from src.db.models.udhaar import UdhaarContract, BillingCycle, ContractStatus, BillingFrequency, BillBy
from src.services.invoice_service import get_current_billing_period


@pytest.mark.asyncio
async def test_invoice_billing_period_month_ends():
    # Contract starting Jan 31
    contract_start = datetime.datetime(2024, 1, 31, 10, 0, 0)
    contract = UdhaarContract(
        customer_id=PydanticObjectId(),
        pump_id=PydanticObjectId(),
        billing_cycle=BillingCycle.monthly,
        billing_start_date=contract_start,
        valid_from=contract_start,
        valid_to=contract_start + datetime.timedelta(days=365),
        status=ContractStatus.active,
        billing_frequency=BillingFrequency.recurring,
        bill_by=BillBy.customer
    )
    # Reference date in Feb (non-leap or leap, Jan 31 must clamp to Feb 29 without ValueError)
    ref_date = datetime.datetime(2024, 2, 15, 12, 0, 0)
    start, end = get_current_billing_period(contract, ref_date)
    assert start is not None
    assert end is not None
    assert end > start


@pytest.mark.asyncio
async def test_credit_request_create_schema():
    # Test schema accepts both vehicle_id and vehicle_ids
    req1 = CreditRequestCreate(
        pump_id="65f1a2b3c4d5e6f7a8b9c0d1",
        vehicle_ids=["65f1a2b3c4d5e6f7a8b9c0d2"],
        requested_limit=5000.0
    )
    assert req1.vehicle_ids == ["65f1a2b3c4d5e6f7a8b9c0d2"]

    req2 = CreditRequestCreate(
        pump_id="65f1a2b3c4d5e6f7a8b9c0d1",
        vehicle_id="65f1a2b3c4d5e6f7a8b9c0d3",
        requested_limit=10000.0
    )
    assert req2.vehicle_id == "65f1a2b3c4d5e6f7a8b9c0d3"


@pytest.mark.asyncio
async def test_credit_request_model_insert():
    uid = PydanticObjectId()
    pid = PydanticObjectId()
    vid = PydanticObjectId()

    cr = CreditRequest(
        logistic_partner_id=uid,
        vehicle_ids=[vid],
        vehicle_plates=["MH12AB1234"],
        pump_id=pid,
        requested_limit=15000.0,
        status="pending"
    )
    await cr.insert()

    fetched = await CreditRequest.get(cr.id)
    assert fetched is not None
    assert fetched.requested_limit == 15000.0
    assert fetched.status == "pending"
