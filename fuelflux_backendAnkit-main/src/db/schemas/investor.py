from typing import Literal

from pydantic import BaseModel, Field, field_validator


class InvestorPortfolioAssignment(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    pump_ids: list[str] = Field(default_factory=list, max_length=500)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Portfolio name cannot be empty")
        return value


class InvestorReportCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: Literal["portfolio", "revenue"]

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Report name cannot be empty")
        return value
