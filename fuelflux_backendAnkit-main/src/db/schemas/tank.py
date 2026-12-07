from pydantic import BaseModel, Field, model_validator
from typing import Optional
from datetime import datetime

class TankBase(BaseModel):
    tank_number: str = Field(min_length=1, max_length=100)
    capacity_liters: float = Field(gt=0)
    fuel_type: str = Field(default="Diesel", min_length=1, max_length=100)

class TankCreate(TankBase):
    pump_id: str
    current_level_liters: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def level_must_fit_capacity(self):
        if self.current_level_liters > self.capacity_liters:
            raise ValueError("Current level cannot exceed tank capacity")
        return self

class TankReconciliationCreate(BaseModel):
    measured_level_liters: float = Field(ge=0)
    note: Optional[str] = Field(default=None, max_length=500)

class TankDeliveryCreate(BaseModel):
    quantity_liters: float = Field(gt=0)
    supplier_name: str = Field(min_length=1, max_length=150)
    delivery_reference: Optional[str] = Field(default=None, max_length=100)
    vehicle_number: Optional[str] = Field(default=None, max_length=30)
    notes: Optional[str] = Field(default=None, max_length=500)

class TankResponse(TankBase):
    id: str
    pump_id: str
    current_level_liters: float
    temperature: Optional[float] = None
    last_updated: datetime
    last_reading_source: str = "manual"

    class Config:
        from_attributes = True