from datetime import datetime

from beanie import Document, PydanticObjectId
from pydantic import Field


class TankDelivery(Document):
    pump_id: PydanticObjectId
    tank_id: PydanticObjectId
    quantity_liters: float
    supplier_name: str
    delivery_reference: str | None = None
    vehicle_number: str | None = None
    notes: str | None = None
    received_by: PydanticObjectId
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "tank_deliveries"
        indexes = [
            [("pump_id", 1), ("tank_id", 1), ("created_at", -1)],
        ]
