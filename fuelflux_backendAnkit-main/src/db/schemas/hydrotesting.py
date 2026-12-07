from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class HydroTestBase(BaseModel):
    vehicle_plate: str
    test_type: str = "hydrotesting"
    status: str = "pending"


class HydroTestCreate(HydroTestBase):
    pump_id: str  # MongoDB ObjectId string
    confidence: Optional[float] = Field(default=1.0, ge=0.0, le=1.0)
    source: str = "GATEWAY_CHECK"
    remarks: Optional[str] = None


class HydroTestResponse(HydroTestBase):
    id: str
    pump_id: str
    tested_at: datetime
    anpr_confidence: Optional[float] = None


class CngVehicleCreate(BaseModel):
    pump_id: str
    plateNumber: str
    vehicleCategory: str = "CNG_CAR"
    make: Optional[str] = None
    model: Optional[str] = None
    ownerName: Optional[str] = None
    driverPhone: Optional[str] = None
    notes: Optional[str] = None


class CngAssetCreate(BaseModel):
    pump_id: str
    vehicleId: str
    assetCode: str
    assetType: str = "CNG_CYLINDER"
    serialNumber: Optional[str] = None
    manufacturer: Optional[str] = None
    installationDate: Optional[str] = None


class CngAssetUpdate(BaseModel):
    assetCode: Optional[str] = None
    assetType: Optional[str] = None
    serialNumber: Optional[str] = None
    manufacturer: Optional[str] = None
    installationDate: Optional[str] = None
    active: Optional[bool] = None


class HydrotestRecordCreate(BaseModel):
    pump_id: str
    assetId: str
    testDate: str
    nextDueDate: str
    performedBy: str
    result: str  # PASS | FAIL | PENDING
    certificateReference: Optional[str] = None
    notes: Optional[str] = None


class HydrotestRecordUpdate(BaseModel):
    testDate: Optional[str] = None
    nextDueDate: Optional[str] = None
    performedBy: Optional[str] = None
    result: Optional[str] = None
    certificateReference: Optional[str] = None
    notes: Optional[str] = None


class LiveFrameScanRequest(BaseModel):
    pump_id: str
    image: str


class PlateVerifyRequest(BaseModel):
    pump_id: str
    plate: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    operatorConfirmed: bool = False
    reviewReason: Optional[str] = None
    source: str = "MANUAL_LOOKUP"
