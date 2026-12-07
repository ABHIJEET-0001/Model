from datetime import date, datetime
from typing import List, Optional

from beanie import Document, PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import IndexModel


class StockRegisterLine(BaseModel):
    item_id: PydanticObjectId
    item_name: str
    unit: str
    opening_quantity: float
    closing_quantity: float
    ocr_quantity: Optional[float] = None


class StockRegister(Document):
    pump_id: PydanticObjectId
    operator_name: str
    shift_type: str
    register_date: date
    sales_shift_id: Optional[PydanticObjectId] = None
    photo_filename: str
    items: List[StockRegisterLine]
    created_by: PydanticObjectId
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "stock_registers"
        indexes = [
            [("pump_id", 1), ("register_date", -1)],
            IndexModel(
                [("pump_id", 1), ("register_date", 1), ("shift_type", 1)],
                unique=True,
                name="one_register_per_pump_date_shift",
            ),
        ]
