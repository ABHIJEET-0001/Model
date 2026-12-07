from datetime import datetime

from beanie import Document, PydanticObjectId
from pydantic import Field


class TankReconciliation(Document):
    pump_id: PydanticObjectId
    tank_id: PydanticObjectId
    previous_level_liters: float
    measured_level_liters: float
    variance_liters: float
    note: str | None = None
    recorded_by: PydanticObjectId
    reading_source: str = "manual"
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "tank_reconciliations"
        indexes = [
            [("pump_id", 1), ("tank_id", 1), ("created_at", -1)],
        ]
