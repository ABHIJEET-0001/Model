"""Employee geofence monitoring, warnings, incidents, and attendance routes (MongoDB source of truth)."""
import base64
from datetime import date as date_type, datetime, timedelta
from typing import Literal, Optional
from uuid import uuid4

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
import structlog

from src.core.dependencies import get_current_attendant, is_admin_user, require_role
from src.db.models.attendance import AttendanceRecord
from src.db.models.attendant import Attendant
from src.db.models.audit_log import AuditLog
from src.db.models.monitoring import (
    EmployeeBreak,
    EmployeeWarning,
    MonitoringIncident,
    MonitoringState,
)
from src.db.models.pump import Pump
from src.db.models.user import User
from src.services.monitoring_client import (
    MAX_GPS_ACCURACY_M,
    MIN_OUTSIDE_MINUTES,
    WARNINGS_BEFORE_ABSENT,
    check_monitoring_health,
    evaluate_location,
)

log = structlog.get_logger()
router = APIRouter(prefix="/monitoring", tags=["monitoring"])


class LocationCheckBody(BaseModel):
    attendant_id: str  # MongoDB Attendant.id, employee_id code, or "__ALL__"
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    distance_m: Optional[float] = Field(None, ge=0)
    gps_accuracy: float = Field(10.0, ge=0)
    timestamp: Optional[datetime] = None


class SelfLocationBody(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    gps_accuracy: float = Field(10.0, ge=0)
    timestamp: Optional[datetime] = None


class CameraCheckBody(BaseModel):
    attendant_id: str
    camera_id: str = Field("CAM-01", min_length=1, max_length=40)
    person_detected: bool
    confidence: float = Field(0.95, ge=0, le=1)
    timestamp: Optional[datetime] = None
    snapshot: Optional[str] = Field(None, max_length=400_000)


class ReviewBody(BaseModel):
    incident_id: str
    decision: Literal["approve_exception", "uphold"]
    note: str = Field("", max_length=500)


class ExplanationBody(BaseModel):
    incident_id: str
    text: str = Field(..., min_length=3, max_length=1000)


class BreakBody(BaseModel):
    attendant_id: Optional[str] = None
    minutes: int = Field(..., gt=0, le=240)


class AdminAttendanceBody(BaseModel):
    date: date_type
    status: Literal["Present", "Absent", "PRESENT", "ABSENT"]
    note: str = Field("", max_length=500)


async def _authorized_pumps_and_attendants(user: User, pump_id: Optional[str] = None):
    if is_admin_user(user):
        pumps = await Pump.find().to_list()
    else:
        pumps = await Pump.find(Pump.owner_id == user.id).to_list()

    if pump_id:
        pumps = [p for p in pumps if str(p.id) == pump_id]

    pump_map = {p.id: p for p in pumps}
    if not pump_map:
        return pump_map, []

    attendants: list[Attendant] = []
    for pid in pump_map:
        attendants.extend(await Attendant.find(Attendant.pump_id == pid).to_list())
    return pump_map, attendants


async def _find_authorized_attendant(attendant_id: str, user: User) -> tuple[Pump, Attendant]:
    pump_map, attendants = await _authorized_pumps_and_attendants(user)
    match = next(
        (a for a in attendants if str(a.id) == attendant_id or a.employee_id == attendant_id),
        None,
    )
    if not match:
        raise HTTPException(status_code=404, detail="Employee not found on your authorized pump(s)")
    return pump_map[match.pump_id], match


async def _sync_attendance_record(
    attendant: Attendant,
    target_date: date_type,
    status_val: str,
    *,
    is_manual: bool,
    source: str,
    note: Optional[str] = None,
    incident_id: Optional[str] = None,
    updated_by: Optional[str] = None,
    only_if_missing: bool = False,
):
    """Append a new AttendanceRecord while marking any prior active record superseded."""
    existing = await AttendanceRecord.find(
        AttendanceRecord.attendant_id == attendant.id,
        AttendanceRecord.date == target_date,
    ).to_list()
    active = [r for r in existing if not getattr(r, "superseded", False)]
    if only_if_missing and active:
        return active[-1]

    reversed_from = None
    for rec in active:
        reversed_from = rec.status
        rec.superseded = True
        await rec.save()

    new_rec = AttendanceRecord(
        attendant_id=attendant.id,
        pump_id=attendant.pump_id,
        date=target_date,
        status=status_val,
        is_manual=is_manual,
        superseded=False,
        source=source,
        incident_id=incident_id,
        updated_by=updated_by,
        reversed_from=reversed_from if source == "manager-reversal" else None,
        note=note,
        check_in=datetime.utcnow() if status_val == "Present" and not is_manual else None,
    )
    await new_rec.insert()
    return new_rec


async def _attendance_history_ratio(attendant_id: PydanticObjectId) -> float:
    recs = await AttendanceRecord.find(AttendanceRecord.attendant_id == attendant_id).to_list()
    active = [r for r in recs if not getattr(r, "superseded", False)]
    if not active:
        return 1.0
    present = sum(1 for r in active if r.status in ("Present", "Late"))
    return round(present / len(active), 3)


def _format_attendance_status(rec: Optional[AttendanceRecord]) -> Optional[str]:
    if not rec:
        return None
    if getattr(rec, "source", None) == "manager-reversal" and rec.status == "Present":
        return "REVERSED_BY_MANAGER"
    return "ABSENT" if rec.status.upper() == "ABSENT" else "PRESENT"


async def _apply_decision_to_db(
    *,
    attendant: Attendant,
    pump: Pump,
    state: MonitoringState,
    inside: bool,
    dist: Optional[float],
    minutes: float,
    label: str,
    confidence: float,
    action: str,
    warning_level: Optional[int],
    outside_since: Optional[datetime],
    ts: datetime,
    source: str,
    snapshot: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    """Persist MonitoringState, MonitoringIncident, EmployeeWarning, and AttendanceRecord."""
    incident_id = state.open_incident_id
    warning_id: Optional[str] = None

    if action == "unreliable_ignored":
        state.action = "unreliable_ignored"
        state.updated_at = datetime.utcnow()
        await state.save()
        return incident_id, None

    await _sync_attendance_record(
        attendant,
        ts.date(),
        "Present",
        is_manual=False,
        source=source,
        note=f"First {source} check-in",
        only_if_missing=True,
    )

    if inside:
        if incident_id:
            inc = await MonitoringIncident.find_one(MonitoringIncident.incident_id == incident_id)
            if inc and not inc.ended_at:
                inc.ended_at = ts
                await inc.save()
            incident_id = None
    else:
        if not incident_id:
            incident_id = f"INC-{uuid4().hex[:10].upper()}"
            inc = MonitoringIncident(
                incident_id=incident_id,
                attendant_id=attendant.id,
                pump_id=pump.id,
                started_at=outside_since or ts,
                outcome=action if action != "duplicate_ignored" else "watching",
                source=source,
                snapshot_data_url=snapshot if snapshot and snapshot.startswith("data:image/") else None,
            )
            await inc.insert()
        else:
            inc = await MonitoringIncident.find_one(MonitoringIncident.incident_id == incident_id)
            if inc:
                if inc.outcome in (None, "watching", "too_short", "unreliable_ignored", "authorised_break") and action != "duplicate_ignored":
                    inc.outcome = action
                if snapshot and snapshot.startswith("data:image/") and not inc.snapshot_data_url:
                    inc.snapshot_data_url = snapshot
                await inc.save()

        if action == "warning":
            existing_w = await EmployeeWarning.find_one(
                EmployeeWarning.incident_id == incident_id,
                EmployeeWarning.status == "active",
            )
            if not existing_w:
                warning_id = f"WRN-{uuid4().hex[:10].upper()}"
                await EmployeeWarning(
                    warning_id=warning_id,
                    attendant_id=attendant.id,
                    pump_id=pump.id,
                    incident_id=incident_id,
                    level=warning_level or 1,
                    status="active",
                    created_at=ts,
                ).insert()
        elif action == "absent":
            await _sync_attendance_record(
                attendant,
                ts.date(),
                "Absent",
                is_manual=False,
                source="auto-policy",
                incident_id=incident_id,
                note=f"Auto-absent per policy ({incident_id})",
            )

    if action != "duplicate_ignored":
        state.action = action
    state.inside = inside
    state.distance_m = round(dist, 1) if dist is not None else (0.0 if inside else state.distance_m)
    state.outside_since = outside_since
    state.minutes_outside = round(minutes, 1)
    state.prediction = label
    state.confidence = confidence
    state.source = source
    state.open_incident_id = incident_id
    state.updated_at = datetime.utcnow()
    await state.save()
    return incident_id, warning_id


async def _process_gps_for_attendant(
    attendant: Attendant,
    pump: Pump,
    *,
    latitude: Optional[float],
    longitude: Optional[float],
    distance_m: Optional[float],
    gps_accuracy: float,
    ts: datetime,
) -> dict:
    radius = float(getattr(pump, "allowed_geofence_radius", None) or 50.0)
    if latitude is not None and longitude is not None:
        if pump.latitude is None or pump.longitude is None:
            raise HTTPException(status_code=400, detail="Pump latitude/longitude not configured")
        plat, plon = pump.latitude, pump.longitude
        eval_lat, eval_lon = latitude, longitude
    elif distance_m is not None:
        # Convert distance (m) to a north offset from pump center (or origin in simulator mode).
        plat = pump.latitude if pump.latitude is not None else 0.0
        plon = pump.longitude if pump.longitude is not None else 0.0
        eval_lat = plat + (float(distance_m) / 111_320.0)
        eval_lon = plon
    else:
        raise HTTPException(status_code=422, detail="Provide either latitude+longitude or distance_m")

    state = await MonitoringState.find_one(MonitoringState.attendant_id == attendant.id)
    if not state:
        state = MonitoringState(attendant_id=attendant.id, pump_id=pump.id)
        await state.insert()

    active_warnings = await EmployeeWarning.find(
        EmployeeWarning.attendant_id == attendant.id,
        EmployeeWarning.status == "active",
    ).to_list()
    n_warn = sum(1 for w in active_warnings if w.level in (1, 2))

    all_incidents = await MonitoringIncident.find(MonitoringIncident.attendant_id == attendant.id).to_list()
    n_viol = sum(1 for i in all_incidents if i.outcome in ("warning", "absent", "flagged_for_review"))

    open_inc = None
    if state.open_incident_id:
        open_inc = await MonitoringIncident.find_one(MonitoringIncident.incident_id == state.open_incident_id)

    active_breaks = await EmployeeBreak.find(
        EmployeeBreak.attendant_id == attendant.id,
        EmployeeBreak.until >= ts,
    ).to_list()

    att_hist = await _attendance_history_ratio(attendant.id)
    res = await evaluate_location(
        employee_id=str(attendant.id),
        pump_id=str(pump.id),
        pump_lat=plat,
        pump_lon=plon,
        radius_m=radius,
        latitude=eval_lat,
        longitude=eval_lon,
        gps_accuracy=gps_accuracy,
        ts=ts,
        shift_duration=8.0,
        attendance_history=att_hist,
        outside_frequency=float(len(all_incidents)),
        outside_since=state.outside_since,
        previous_warning_count=n_warn,
        previous_violation_count=n_viol,
        has_active_break=bool(active_breaks),
        open_incident_id=state.open_incident_id,
        open_incident_outcome=open_inc.outcome if open_inc else None,
    )

    decision = res["decision"]
    new_since = datetime.fromisoformat(res["outside_since"]) if res.get("outside_since") else None
    incident_id, _ = await _apply_decision_to_db(
        attendant=attendant,
        pump=pump,
        state=state,
        inside=bool(res["inside_geofence"]),
        dist=res.get("distance_m"),
        minutes=float(res.get("outside_minutes") or 0.0),
        label=res.get("ml_prediction") or "NORMAL",
        confidence=float(res.get("confidence") or 1.0),
        action=decision["action"],
        warning_level=decision.get("warning_level"),
        outside_since=new_since,
        ts=ts,
        source="gps",
    )
    decision["incident_id"] = incident_id
    return {
        "attendant_id": str(attendant.id),
        "employee_id": attendant.employee_id,
        "name": attendant.name,
        "pump_id": str(pump.id),
        "distance_m": res.get("distance_m"),
        "allowed_radius_m": radius,
        "inside_geofence": res["inside_geofence"],
        "outside_minutes": res.get("outside_minutes"),
        "mode": res.get("mode", "SIMPLE_RULES"),
        "ml_prediction": res.get("ml_prediction"),
        "confidence": res.get("confidence"),
        "service_fallback": res.get("service_fallback", False),
        "decision": decision,
    }


@router.get("/health")
async def monitoring_health(current_user: User = Depends(require_role(["pump_owner"]))):
    return await check_monitoring_health()


@router.get("/summary")
async def monitoring_summary(
    pump_id: Optional[str] = None,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump_map, attendants = await _authorized_pumps_and_attendants(current_user, pump_id=pump_id)
    att_ids = [a.id for a in attendants]
    today = datetime.now().date()

    states_list = await MonitoringState.find({"attendant_id": {"$in": att_ids}}).to_list() if att_ids else []
    state_map = {s.attendant_id: s for s in states_list}

    warnings_list = (
        await EmployeeWarning.find({"attendant_id": {"$in": att_ids}, "status": "active"}).to_list()
        if att_ids else []
    )
    warn_counts: dict[PydanticObjectId, int] = {}
    for w in warnings_list:
        if w.level in (1, 2):
            warn_counts[w.attendant_id] = warn_counts.get(w.attendant_id, 0) + 1

    today_recs = (
        await AttendanceRecord.find({"attendant_id": {"$in": att_ids}, "date": today}).to_list()
        if att_ids else []
    )
    today_map: dict[PydanticObjectId, AttendanceRecord] = {}
    for r in today_recs:
        if not getattr(r, "superseded", False):
            today_map[r.attendant_id] = r

    incidents = (
        await MonitoringIncident.find({"attendant_id": {"$in": att_ids}}).sort(-MonitoringIncident.created_at).to_list()
        if att_ids else []
    )
    pending_invs = [
        i for i in incidents
        if i.review_decision is None and i.outcome in ("warning", "absent", "flagged_for_review")
    ]
    pending_att_ids = {i.attendant_id for i in pending_invs}

    rows = []
    for a in attendants:
        pump = pump_map[a.pump_id]
        st = state_map.get(a.id)
        n_warn = warn_counts.get(a.id, 0)
        att_status = _format_attendance_status(today_map.get(a.id))
        action = st.action if st else None
        pred = st.prediction if st else None
        color = (
            "red"
            if a.id in pending_att_ids or att_status == "ABSENT"
            else "yellow"
            if action in ("warning", "watching", "unreliable_ignored", "too_short") or pred == "WARNING"
            else "green"
        )
        rows.append({
            "attendant_id": str(a.id),
            "employee_id": a.employee_id,
            "name": a.name,
            "shift": a.shift,
            "pump_id": str(pump.id),
            "pump_name": pump.name,
            "radius": float(getattr(pump, "allowed_geofence_radius", None) or 50.0),
            "gps_configured": pump.latitude is not None and pump.longitude is not None,
            "inside": st.inside if st else None,
            "distance": st.distance_m if st else None,
            "minutes": st.minutes_outside if st else None,
            "prediction": pred,
            "confidence": st.confidence if st else None,
            "action": action,
            "source": st.source if st else None,
            "warnings": n_warn,
            "color": color,
            "attendance": att_status,
        })

    att_lookup = {a.id: a for a in attendants}
    pending_reviews = []
    for inc in pending_invs:
        att_obj = att_lookup.get(inc.attendant_id)
        pending_reviews.append({
            "incident_id": inc.incident_id,
            "attendant_id": str(inc.attendant_id),
            "employee_code": att_obj.employee_id if att_obj else str(inc.attendant_id),
            "employee_name": att_obj.name if att_obj else "Unknown",
            "started": inc.started_at.isoformat(timespec="seconds"),
            "outcome": inc.outcome,
            "explanation": inc.explanation,
            "has_snapshot": bool(inc.snapshot_data_url),
        })

    svc_health = await check_monitoring_health()
    return {
        "mode": "ML" if svc_health.get("mode") == "ML" else "SIMPLE_RULES",
        "service_reachable": svc_health.get("reachable", False),
        "is_admin": is_admin_user(current_user),
        "total": len(rows),
        "inside": sum(r["inside"] is True for r in rows),
        "outside": sum(r["inside"] is False for r in rows),
        "warning1": sum(r["warnings"] == 1 and r["attendance"] != "ABSENT" for r in rows),
        "warning2": sum(r["warnings"] >= 2 and r["attendance"] != "ABSENT" for r in rows),
        "absent": sum(r["attendance"] == "ABSENT" for r in rows),
        "pending_reviews": pending_reviews,
        "employees": rows,
    }


@router.post("/location")
async def monitor_location(
    body: LocationCheckBody,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump_map, attendants = await _authorized_pumps_and_attendants(current_user)
    if not attendants:
        raise HTTPException(status_code=404, detail="No employees found for your pump(s)")

    targets = (
        attendants
        if body.attendant_id == "__ALL__"
        else [a for a in attendants if str(a.id) == body.attendant_id or a.employee_id == body.attendant_id]
    )
    if not targets:
        raise HTTPException(status_code=404, detail="Employee not found")

    ts = (body.timestamp or datetime.now()).replace(tzinfo=None)
    results = [
        await _process_gps_for_attendant(
            a,
            pump_map[a.pump_id],
            latitude=body.latitude,
            longitude=body.longitude,
            distance_m=body.distance_m,
            gps_accuracy=body.gps_accuracy,
            ts=ts,
        )
        for a in targets
    ]
    return {"count": len(results), "results": results, "result": results[0]}


@router.post("/my-location")
async def monitor_my_location(
    body: SelfLocationBody,
    attendant: Attendant = Depends(get_current_attendant),
):
    pump = await Pump.get(attendant.pump_id)
    if not pump:
        raise HTTPException(status_code=404, detail="Assigned pump not found")
    ts = (body.timestamp or datetime.now()).replace(tzinfo=None)
    return await _process_gps_for_attendant(
        attendant,
        pump,
        latitude=body.latitude,
        longitude=body.longitude,
        distance_m=None,
        gps_accuracy=body.gps_accuracy,
        ts=ts,
    )


@router.post("/camera")
async def monitor_camera(
    body: CameraCheckBody,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump_map, attendants = await _authorized_pumps_and_attendants(current_user)
    if not attendants:
        raise HTTPException(status_code=404, detail="No employees found for your pump(s)")

    targets = (
        attendants
        if body.attendant_id == "__ALL__"
        else [a for a in attendants if str(a.id) == body.attendant_id or a.employee_id == body.attendant_id]
    )
    if not targets:
        raise HTTPException(status_code=404, detail="Employee not found")

    ts = (body.timestamp or datetime.now()).replace(tzinfo=None)
    results = []
    for a in targets:
        pump = pump_map[a.pump_id]
        radius = float(getattr(pump, "allowed_geofence_radius", None) or 50.0)
        state = await MonitoringState.find_one(MonitoringState.attendant_id == a.id)
        if not state:
            state = MonitoringState(attendant_id=a.id, pump_id=pump.id)
            await state.insert()

        if body.confidence < 0.6:
            mins = 0.0 if state.outside_since is None else max(0.0, (ts - state.outside_since).total_seconds() / 60)
            inc_id, _ = await _apply_decision_to_db(
                attendant=a,
                pump=pump,
                state=state,
                inside=body.person_detected,
                dist=0.0 if body.person_detected else state.distance_m,
                minutes=mins,
                label="NORMAL",
                confidence=body.confidence,
                action="unreliable_ignored",
                warning_level=None,
                outside_since=state.outside_since,
                ts=ts,
                source=f"camera:{body.camera_id}",
            )
            results.append({
                "attendant_id": str(a.id),
                "employee_id": a.employee_id,
                "name": a.name,
                "pump_id": str(pump.id),
                "distance_m": state.distance_m,
                "allowed_radius_m": radius,
                "inside_geofence": body.person_detected,
                "outside_minutes": round(mins, 1),
                "decision": {
                    "action": "unreliable_ignored",
                    "message": "Camera unsure (< 0.6 confidence) - not counted",
                    "incident_id": inc_id,
                    "warning_level": None,
                },
            })
            continue

        new_since = None if body.person_detected else (state.outside_since or ts)
        mins = 0.0 if body.person_detected else max(0.0, (ts - new_since).total_seconds() / 60)
        open_inc = (
            await MonitoringIncident.find_one(MonitoringIncident.incident_id == state.open_incident_id)
            if state.open_incident_id else None
        )
        active_warnings = await EmployeeWarning.find(
            EmployeeWarning.attendant_id == a.id,
            EmployeeWarning.status == "active",
        ).to_list()
        n_warn = sum(1 for w in active_warnings if w.level in (1, 2))
        active_breaks = await EmployeeBreak.find(
            EmployeeBreak.attendant_id == a.id,
            EmployeeBreak.until >= ts,
        ).to_list()

        warning_level = None
        if body.person_detected:
            label, action, msg = "NORMAL", "none", "Normal activity"
        elif mins < MIN_OUTSIDE_MINUTES:
            label, action, msg = "WARNING", "watching", "Minor activity - monitoring only"
        else:
            label = "VIOLATION"
            if open_inc and open_inc.outcome in ("warning", "absent", "flagged_for_review"):
                action, msg = "duplicate_ignored", "Same continuous incident - no new warning"
            elif active_breaks:
                action, msg = "authorised_break", "Authorised break approved by manager"
            elif n_warn < WARNINGS_BEFORE_ABSENT:
                warning_level = n_warn + 1
                action, msg = "warning", f"Warning {warning_level} issued"
            else:
                action, msg = "absent", "Marked ABSENT per policy (manager can reverse)"

        inc_id, _ = await _apply_decision_to_db(
            attendant=a,
            pump=pump,
            state=state,
            inside=body.person_detected,
            dist=0.0 if body.person_detected else state.distance_m,
            minutes=mins,
            label=label,
            confidence=body.confidence,
            action=action,
            warning_level=warning_level,
            outside_since=new_since,
            ts=ts,
            source=f"camera:{body.camera_id}",
            snapshot=body.snapshot,
        )
        results.append({
            "attendant_id": str(a.id),
            "employee_id": a.employee_id,
            "name": a.name,
            "pump_id": str(pump.id),
            "distance_m": state.distance_m,
            "allowed_radius_m": radius,
            "inside_geofence": body.person_detected,
            "outside_minutes": round(mins, 1),
            "decision": {
                "action": action,
                "message": msg,
                "incident_id": inc_id,
                "warning_level": warning_level,
            },
        })
    return {"count": len(results), "results": results, "result": results[0]}


@router.get("/snapshot/{incident_id}")
async def monitor_snapshot(
    incident_id: str,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump_map, _ = await _authorized_pumps_and_attendants(current_user)
    inc = await MonitoringIncident.find_one(MonitoringIncident.incident_id == incident_id)
    if not inc or inc.pump_id not in pump_map or not inc.snapshot_data_url or "," not in inc.snapshot_data_url:
        raise HTTPException(status_code=404, detail="No snapshot for this incident")
    header, b64 = inc.snapshot_data_url.split(",", 1)
    mime = header.split(";")[0].replace("data:", "") or "image/jpeg"
    return Response(content=base64.b64decode(b64), media_type=mime)


async def _employee_warnings_payload(attendant: Attendant) -> dict:
    ws = await EmployeeWarning.find(EmployeeWarning.attendant_id == attendant.id).sort(-EmployeeWarning.created_at).to_list()
    incs = await MonitoringIncident.find(MonitoringIncident.attendant_id == attendant.id).sort(-MonitoringIncident.created_at).to_list()
    return {
        "attendant_id": str(attendant.id),
        "employee_id": attendant.employee_id,
        "warnings": [
            {
                "warning_id": w.warning_id,
                "incident_id": w.incident_id,
                "level": w.level,
                "status": w.status,
                "timestamp": w.created_at.isoformat(timespec="seconds"),
                "reversed_by": w.reversed_by,
            }
            for w in ws
        ],
        "incidents": [
            {
                "incident_id": i.incident_id,
                "started": i.started_at.isoformat(timespec="seconds"),
                "ended": i.ended_at.isoformat(timespec="seconds") if i.ended_at else None,
                "outcome": i.outcome,
                "explanation": i.explanation,
                "review": {
                    "decision": i.review_decision,
                    "note": i.review_note,
                    "manager_id": i.reviewed_by,
                    "timestamp": i.reviewed_at.isoformat(timespec="seconds") if i.reviewed_at else None,
                } if i.review_decision else None,
            }
            for i in incs
        ],
    }


@router.get("/my-warnings")
async def get_my_warnings(attendant: Attendant = Depends(get_current_attendant)):
    return await _employee_warnings_payload(attendant)


@router.get("/employee/{attendant_id}/warnings")
async def get_employee_warnings(
    attendant_id: str,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    _, attendant = await _find_authorized_attendant(attendant_id, current_user)
    return await _employee_warnings_payload(attendant)


@router.get("/employee/{attendant_id}/attendance")
async def get_employee_monitoring_attendance(
    attendant_id: str,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    _, attendant = await _find_authorized_attendant(attendant_id, current_user)
    recs = await AttendanceRecord.find(AttendanceRecord.attendant_id == attendant.id).sort(-AttendanceRecord.date, -AttendanceRecord.created_at).to_list()
    return {
        "attendant_id": str(attendant.id),
        "employee_id": attendant.employee_id,
        "records": [
            {
                "id": str(r.id),
                "date": r.date.isoformat(),
                "status": _format_attendance_status(r),
                "raw_status": r.status,
                "superseded": getattr(r, "superseded", False),
                "source": getattr(r, "source", None),
                "incident_id": getattr(r, "incident_id", None),
                "updated_by": getattr(r, "updated_by", None),
                "note": r.note,
                "timestamp": r.created_at.isoformat(timespec="seconds"),
            }
            for r in recs
        ],
    }


@router.post("/my-explanation")
async def submit_my_explanation(
    body: ExplanationBody,
    attendant: Attendant = Depends(get_current_attendant),
):
    inc = await MonitoringIncident.find_one(
        MonitoringIncident.incident_id == body.incident_id,
        MonitoringIncident.attendant_id == attendant.id,
    )
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    inc.explanation = body.text
    await inc.save()
    return {"success": True, "incident_id": inc.incident_id}


@router.post("/employee/{attendant_id}/explanation")
async def submit_employee_explanation(
    attendant_id: str,
    body: ExplanationBody,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    _, attendant = await _find_authorized_attendant(attendant_id, current_user)
    inc = await MonitoringIncident.find_one(
        MonitoringIncident.incident_id == body.incident_id,
        MonitoringIncident.attendant_id == attendant.id,
    )
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found for employee")
    inc.explanation = body.text
    await inc.save()
    return {"success": True, "incident_id": inc.incident_id}


async def _perform_review(attendant: Attendant, inc: MonitoringIncident, body: ReviewBody, reviewer: User) -> dict:
    inc.review_decision = body.decision
    inc.review_note = body.note
    inc.reviewed_by = reviewer.email
    inc.reviewed_at = datetime.utcnow()
    await inc.save()

    if body.decision == "approve_exception":
        ws = await EmployeeWarning.find(EmployeeWarning.incident_id == inc.incident_id).to_list()
        for w in ws:
            w.status = "reversed"
            w.reversed_by = reviewer.email
            w.reversed_at = datetime.utcnow()
            await w.save()

        await _sync_attendance_record(
            attendant,
            inc.started_at.date(),
            "Present",
            is_manual=True,
            source="manager-reversal",
            incident_id=inc.incident_id,
            updated_by=reviewer.email,
            note=f"Exception approved ({inc.incident_id}): {body.note}".strip(),
        )

    await AuditLog(
        admin_id=reviewer.id,
        admin_email=reviewer.email,
        action=f"MONITORING_REVIEW:{body.decision}",
        target_type="monitoring_incident",
        target_id=inc.incident_id,
        metadata_json=body.model_dump_json(),
    ).insert()
    return {
        "success": True,
        "incident_id": inc.incident_id,
        "review": {
            "manager_id": reviewer.email,
            "decision": inc.review_decision,
            "note": inc.review_note,
            "timestamp": inc.reviewed_at.isoformat(timespec="seconds"),
        },
    }


@router.post("/review")
async def monitor_review(
    body: ReviewBody,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump_map, attendants = await _authorized_pumps_and_attendants(current_user)
    att_lookup = {a.id: a for a in attendants}
    inc = await MonitoringIncident.find_one(MonitoringIncident.incident_id == body.incident_id)
    if not inc or inc.pump_id not in pump_map or inc.attendant_id not in att_lookup:
        raise HTTPException(status_code=404, detail="Incident not found for your pump(s)")
    return await _perform_review(att_lookup[inc.attendant_id], inc, body, current_user)


@router.post("/employee/{attendant_id}/review")
async def monitor_employee_review(
    attendant_id: str,
    body: ReviewBody,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    _, attendant = await _find_authorized_attendant(attendant_id, current_user)
    inc = await MonitoringIncident.find_one(
        MonitoringIncident.incident_id == body.incident_id,
        MonitoringIncident.attendant_id == attendant.id,
    )
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found for this employee")
    return await _perform_review(attendant, inc, body, current_user)


@router.post("/break")
async def monitor_break(
    body: BreakBody,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    if not body.attendant_id:
        raise HTTPException(status_code=422, detail="attendant_id is required")
    pump, attendant = await _find_authorized_attendant(body.attendant_id, current_user)
    until = datetime.now() + timedelta(minutes=body.minutes)
    await EmployeeBreak(
        attendant_id=attendant.id,
        pump_id=pump.id,
        until=until,
        approved_by=current_user.email,
    ).insert()
    return {"success": True, "minutes": body.minutes, "until": until.isoformat(timespec="seconds")}


@router.post("/employee/{attendant_id}/break")
async def monitor_employee_break(
    attendant_id: str,
    body: BreakBody,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump, attendant = await _find_authorized_attendant(attendant_id, current_user)
    until = datetime.now() + timedelta(minutes=body.minutes)
    await EmployeeBreak(
        attendant_id=attendant.id,
        pump_id=pump.id,
        until=until,
        approved_by=current_user.email,
    ).insert()
    return {"success": True, "minutes": body.minutes, "until": until.isoformat(timespec="seconds")}


@router.post("/admin/attendance/{attendant_id}")
async def admin_set_attendance(
    attendant_id: str,
    body: AdminAttendanceBody,
    current_user: User = Depends(require_role(["admin", "superadmin"])),
):
    """Admin-only override for any date; keeps superseded history and writes AuditLog."""
    _, attendant = await _find_authorized_attendant(attendant_id, current_user)
    normalized = "Present" if body.status.upper() == "PRESENT" else "Absent"
    rec = await _sync_attendance_record(
        attendant,
        body.date,
        normalized,
        is_manual=True,
        source="admin-override",
        updated_by=current_user.email,
        note=body.note or f"Marked {normalized} by admin {current_user.email}",
    )
    await AuditLog(
        admin_id=current_user.id,
        admin_email=current_user.email,
        action=f"ADMIN_ATTENDANCE_OVERRIDE:{normalized}",
        target_type="attendant",
        target_id=str(attendant.id),
        metadata_json=body.model_dump_json(),
    ).insert()
    return {
        "success": True,
        "attendant_id": str(attendant.id),
        "employee_id": attendant.employee_id,
        "date": body.date.isoformat(),
        "status": _format_attendance_status(rec),
        "updated_by": current_user.email,
    }
