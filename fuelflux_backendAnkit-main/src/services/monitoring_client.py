"""Async HTTP client for the employee-monitoring microservice with local rule fallback."""
from datetime import datetime
from math import asin, cos, radians, sin, sqrt
from typing import Any, Optional

import httpx
import structlog

from src.core.config import settings

log = structlog.get_logger()

MAX_GPS_ACCURACY_M = 50.0
MIN_OUTSIDE_MINUTES = 5.0
WARNINGS_BEFORE_ABSENT = 2


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 coordinates."""
    r = 6_371_000.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * r * asin(sqrt(a))


def evaluate_location_locally(
    *,
    employee_id: str,
    pump_id: str,
    pump_lat: float,
    pump_lon: float,
    radius_m: float,
    latitude: float,
    longitude: float,
    gps_accuracy: float,
    ts: datetime,
    outside_since: Optional[datetime],
    previous_warning_count: int,
    has_active_break: bool,
    open_incident_id: Optional[str],
    open_incident_outcome: Optional[str],
) -> dict[str, Any]:
    """Simple-rule fallback matching WarningManager policy when port 8000 service is unreachable."""
    dist = float(haversine_m(pump_lat, pump_lon, latitude, longitude))
    inside = dist <= radius_m

    if gps_accuracy > MAX_GPS_ACCURACY_M:
        minutes = 0.0 if outside_since is None else max(0.0, (ts - outside_since).total_seconds() / 60)
        return {
            "employee_id": employee_id,
            "pump_id": pump_id,
            "distance_m": round(dist, 1),
            "allowed_radius_m": radius_m,
            "inside_geofence": inside,
            "outside_minutes": round(minutes, 1),
            "outside_since": outside_since.isoformat() if outside_since else None,
            "mode": "LOCAL_FALLBACK",
            "ml_prediction": "NORMAL",
            "confidence": 0.0,
            "recommended_action": "GPS signal is weak - do not count this reading; wait for a better signal",
            "decision": {
                "action": "unreliable_ignored",
                "message": "GPS weak (> 50 m) - not counted",
                "incident_id": open_incident_id,
                "warning_level": None,
            },
            "service_fallback": True,
        }

    new_since = None if inside else (outside_since or ts)
    minutes = 0.0 if inside else max(0.0, (ts - new_since).total_seconds() / 60)

    if inside:
        label, advice = "NORMAL", "No action needed"
        decision = {"action": "none", "message": "Normal activity", "incident_id": open_incident_id, "warning_level": None}
    elif minutes < MIN_OUTSIDE_MINUTES:
        label, advice = "WARNING", "Outside the allowed area - watching (not 5 minutes yet)"
        decision = {
            "action": "watching",
            "message": "Minor activity - monitoring only",
            "incident_id": open_incident_id or "INC-LOCAL",
            "warning_level": None,
        }
    else:
        label, advice = "VIOLATION", "Outside the allowed area too long - warning rules apply"
        if open_incident_outcome in ("warning", "absent", "flagged_for_review"):
            decision = {
                "action": "duplicate_ignored",
                "message": "Same continuous incident - no new warning",
                "incident_id": open_incident_id,
                "warning_level": None,
            }
        elif has_active_break:
            decision = {
                "action": "authorised_break",
                "message": "Authorised break approved by manager",
                "incident_id": open_incident_id or "INC-LOCAL",
                "warning_level": None,
            }
        elif previous_warning_count < WARNINGS_BEFORE_ABSENT:
            level = previous_warning_count + 1
            decision = {
                "action": "warning",
                "message": f"Warning {level} issued",
                "incident_id": open_incident_id or "INC-LOCAL",
                "warning_level": level,
            }
        else:
            decision = {
                "action": "absent",
                "message": "Marked ABSENT per policy (manager can reverse)",
                "incident_id": open_incident_id or "INC-LOCAL",
                "warning_level": None,
            }

    return {
        "employee_id": employee_id,
        "pump_id": pump_id,
        "distance_m": round(dist, 1),
        "allowed_radius_m": radius_m,
        "inside_geofence": inside,
        "outside_minutes": round(minutes, 1),
        "outside_since": new_since.isoformat() if new_since else None,
        "mode": "LOCAL_FALLBACK",
        "ml_prediction": label,
        "confidence": 1.0,
        "recommended_action": advice,
        "decision": decision,
        "service_fallback": True,
    }


async def evaluate_location(
    *,
    employee_id: str,
    pump_id: str,
    pump_lat: float,
    pump_lon: float,
    radius_m: float,
    latitude: float,
    longitude: float,
    gps_accuracy: float,
    ts: datetime,
    shift_duration: float,
    attendance_history: float,
    outside_frequency: float,
    outside_since: Optional[datetime],
    previous_warning_count: int,
    previous_violation_count: int,
    has_active_break: bool,
    open_incident_id: Optional[str],
    open_incident_outcome: Optional[str],
) -> dict[str, Any]:
    """Call monitoring microservice on port 8000 with timeout and graceful local fallback."""
    url = f"{settings.MONITORING_SERVICE_URL.rstrip('/')}/employee/location"
    payload = {
        "employee_id": employee_id,
        "pump_id": pump_id,
        "pump_lat": pump_lat,
        "pump_lon": pump_lon,
        "allowed_geofence_radius": radius_m,
        "latitude": latitude,
        "longitude": longitude,
        "gps_accuracy": gps_accuracy,
        "timestamp": ts.isoformat(),
        "shift_duration": shift_duration,
        "attendance_history": attendance_history,
        "outside_frequency": outside_frequency,
        "state_synced": True,
        "outside_since": outside_since.isoformat() if outside_since else None,
        "previous_warning_count": previous_warning_count,
        "previous_violation_count": previous_violation_count,
        "has_active_break": has_active_break,
        "open_incident_id": open_incident_id,
        "open_incident_outcome": open_incident_outcome,
    }

    try:
        async with httpx.AsyncClient(timeout=settings.MONITORING_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            data["service_fallback"] = False
            return data
    except (httpx.HTTPError, ValueError) as exc:
        log.warning(
            "Monitoring service unavailable; using local policy fallback",
            url=url,
            error=str(exc),
        )
        return evaluate_location_locally(
            employee_id=employee_id,
            pump_id=pump_id,
            pump_lat=pump_lat,
            pump_lon=pump_lon,
            radius_m=radius_m,
            latitude=latitude,
            longitude=longitude,
            gps_accuracy=gps_accuracy,
            ts=ts,
            outside_since=outside_since,
            previous_warning_count=previous_warning_count,
            has_active_break=has_active_break,
            open_incident_id=open_incident_id,
            open_incident_outcome=open_incident_outcome,
        )


async def check_monitoring_health() -> dict[str, Any]:
    """Check monitoring microservice availability without failing caller."""
    url = f"{settings.MONITORING_SERVICE_URL.rstrip('/')}/health"
    try:
        async with httpx.AsyncClient(timeout=min(settings.MONITORING_TIMEOUT_SECONDS, 2.0)) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return {"reachable": True, **resp.json()}
    except (httpx.HTTPError, ValueError) as exc:
        return {"reachable": False, "error": str(exc)}
