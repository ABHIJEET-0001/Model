from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from beanie import Document, Indexed, PydanticObjectId
from pydantic import Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class CngVehicle(Document):
    pump_id: PydanticObjectId
    plate_number: str
    plate_number_normalized: Indexed(str)
    vehicle_category: str = "CNG_CAR"  # CNG_CAR | CNG_VAN | CNG_BUS | CNG_COMMERCIAL | OTHER_CNG
    make: Optional[str] = None
    model: Optional[str] = None
    owner_name: Optional[str] = None
    driver_phone: Optional[str] = None
    notes: Optional[str] = None
    record_source: str = "OPERATOR"  # DEMO | OPERATOR
    active: bool = True
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)

    class Settings:
        name = "cng_vehicles"


class CngAsset(Document):
    pump_id: PydanticObjectId
    vehicle_id: PydanticObjectId
    asset_code: Indexed(str)
    asset_type: str = "CNG_CYLINDER"  # CNG_CYLINDER | CNG_TANK | CNG_EQUIPMENT
    serial_number: Optional[str] = None
    manufacturer: Optional[str] = None
    installation_date: Optional[str] = None  # YYYY-MM-DD
    record_source: str = "OPERATOR"
    active: bool = True
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)

    class Settings:
        name = "cng_assets"


class HydrotestRecord(Document):
    pump_id: PydanticObjectId
    asset_id: PydanticObjectId
    vehicle_id: PydanticObjectId
    test_date: str  # YYYY-MM-DD
    next_due_date: str  # YYYY-MM-DD
    performed_by: str
    result: str = "PENDING"  # PASS | FAIL | PENDING
    certificate_reference: Optional[str] = None
    notes: Optional[str] = None
    record_source: str = "OPERATOR"
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)

    class Settings:
        name = "hydrotest_records"


class HydrotestVerification(Document):
    pump_id: PydanticObjectId
    source: str = "MANUAL_LOOKUP"  # LIVE_CAMERA | MANUAL_UPLOAD | MANUAL_LOOKUP | GATEWAY_CHECK
    detected_plate: str
    normalized_plate: str
    confidence: Optional[float] = None
    vehicle_id: Optional[PydanticObjectId] = None
    vehicle_plate: Optional[str] = None
    decision: str
    hydrotest_status: str
    fueling_eligibility: str
    reason_codes: List[str] = []
    explanation: str
    asset_evaluations: List[Dict[str, Any]] = []
    operator_confirmed: bool = False
    review_reason: Optional[str] = None
    manual_review_required: bool = False
    original_filename: Optional[str] = None
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)

    class Settings:
        name = "hydrotest_verifications"
