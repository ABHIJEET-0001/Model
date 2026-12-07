from datetime import datetime
from typing import Optional, Union

from beanie import Document, Indexed, PydanticObjectId
from pydantic import Field


class MonitoringState(Document):
    """Latest geofence/camera monitoring snapshot per attendant (MongoDB source of truth)."""
    attendant_id: Indexed(PydanticObjectId, unique=True)
    pump_id: PydanticObjectId
    inside: Optional[bool] = None
    distance_m: Optional[float] = None
    outside_since: Optional[datetime] = None
    minutes_outside: Optional[float] = None
    prediction: Optional[str] = None
    confidence: Optional[float] = None
    action: Optional[str] = None
    source: Optional[str] = None
    open_incident_id: Optional[str] = None
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "monitoring_states"
        indexes = [
            [("pump_id", 1)],
        ]


class MonitoringIncident(Document):
    """Continuous outside/violation incident with optional explanation and manager review."""
    incident_id: Indexed(str, unique=True)
    attendant_id: PydanticObjectId
    pump_id: PydanticObjectId
    started_at: datetime
    ended_at: Optional[datetime] = None
    outcome: Optional[str] = None  # watching | too_short | unreliable_ignored | authorised_break | warning | absent | flagged_for_review
    explanation: Optional[str] = None
    review_decision: Optional[str] = None  # approve_exception | uphold
    review_note: Optional[str] = None
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    source: str = "gps"
    snapshot_data_url: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "monitoring_incidents"
        indexes = [
            [("attendant_id", 1), ("created_at", -1)],
            [("pump_id", 1), ("outcome", 1)],
        ]


class EmployeeWarning(Document):
    """Issued policy warning linked to an incident; reversed on approved exception."""
    warning_id: Indexed(str, unique=True)
    attendant_id: PydanticObjectId
    pump_id: PydanticObjectId
    incident_id: str
    level: Union[int, str]  # 1 | 2 | "REVIEW"
    status: str = "active"  # active | reversed
    created_at: datetime = Field(default_factory=datetime.utcnow)
    reversed_by: Optional[str] = None
    reversed_at: Optional[datetime] = None

    class Settings:
        name = "monitoring_warnings"
        indexes = [
            [("attendant_id", 1), ("status", 1)],
            [("incident_id", 1)],
        ]


class EmployeeBreak(Document):
    """Authorised break window exempting employee from outside violations."""
    attendant_id: PydanticObjectId
    pump_id: PydanticObjectId
    until: datetime
    approved_by: str
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "monitoring_breaks"
        indexes = [
            [("attendant_id", 1), ("until", -1)],
        ]
