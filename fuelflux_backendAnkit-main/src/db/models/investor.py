from datetime import datetime
from typing import Literal

from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel


class InvestorPortfolio(Document):
    investor_id: PydanticObjectId
    name: str
    pump_ids: list[PydanticObjectId] = Field(default_factory=list)
    updated_by: PydanticObjectId
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "investor_portfolios"
        indexes = [IndexModel([("investor_id", 1)], unique=True)]


class InvestorReport(Document):
    investor_id: PydanticObjectId
    portfolio_id: PydanticObjectId
    pump_ids: list[PydanticObjectId] = Field(default_factory=list)
    name: str
    category: Literal["portfolio", "revenue"]
    file_name: str
    content_type: str = "text/csv"
    content: str
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "investor_reports"
        indexes = [
            [("investor_id", 1), ("created_at", -1)],
            [("investor_id", 1), ("_id", 1)],
        ]
