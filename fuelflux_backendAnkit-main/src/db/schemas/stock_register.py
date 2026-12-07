from datetime import date
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class StockRegisterLineInput(BaseModel):
    item_id: str
    closing_quantity: float = Field(ge=0, allow_inf_nan=False)
    ocr_quantity: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)


class StockRegisterCreate(BaseModel):
    pump_id: str
    operator_name: str = Field(min_length=1, max_length=100)
    shift_type: Literal["morning", "evening", "night", "custom"]
    register_date: date
    sales_shift_id: Optional[str] = None
    items: List[StockRegisterLineInput] = Field(min_length=1, max_length=500)

    @field_validator("operator_name")
    @classmethod
    def clean_operator_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Operator name is required")
        return normalized
