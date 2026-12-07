"""Live Geofence, CCTV Camera & ML/Rules Employee Monitoring routes for FuelFlux."""
import base64
import json
import os
from datetime import date as date_type, datetime
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from src.core.dependencies import require_role
from src.db.models.attendance import AttendanceRecord
from src.db.models.attendant import Attendant
from src.db.models.pump import Pump
from src.db.models.user import User
from src.ml_monitor.geofencing import haversine_m
from src.ml_monitor.prediction import predict_activity
from src.ml_monitor.warning_manager import Policy, WarningManager

ROOT = Path(__file__).resolve().parents[3]
USE_ML = os.getenv("USE_ML", "0") == "1"

router = APIRouter(prefix="/monitoring", tags=["monitoring"])
wm = WarningManager(Policy(), store_path=str(ROOT / "data" / "monitoring_store.json"))

STATE: dict[str, dict] = {}
SNAPSHOTS: dict[str, str] = {}


def _state_for(att_id: str) -> dict:
    return STATE.setdefault(
        att_id,
        {
            "inside": None,
            "distance": None,
            "since": None,
            "prediction": None,
            "confidence": None,
            "action": None,
            "minutes": None,
            "source": None,
        },
    )


def _shift_hours(shift: Optional[str]) -> float:
    return 8.0


async def _owner_pumps_and_attendants(owner: User):
    pumps = await Pump.find(Pump.owner_id == owner.id).to_list()
    pump_map = {p.id: p for p in pumps}
    if not pumps:
        return pump_map, []
    pump_ids = list(pump_map.keys())
    attendants = []
    for pid in pump_ids:
        attendants.extend(await Attendant.find(Attendant.pump_id == pid).to_list())
    return pump_map, attendants


async def _sync_attendance_record(
    attendant: Attendant,
    target_date: date_type,
    status_val: str,
    is_manual: bool = False,
    note: Optional[str] = None,
    only_if_missing: bool = False,
):
    """Sync monitoring outcome into MongoDB AttendanceRecord without deleting history."""
    existing = await AttendanceRecord.find(
        AttendanceRecord.attendant_id == attendant.id,
        AttendanceRecord.date == target_date,
    ).to_list()
    active = [r for r in existing if not getattr(r, "superseded", False)]
    if only_if_missing and active:
        return
    for rec in active:
        rec.superseded = True
        await rec.save()
    await AttendanceRecord(
        attendant_id=attendant.id,
        pump_id=attendant.pump_id,
        date=target_date,
        status=status_val,
        is_manual=is_manual,
        note=note,
        check_in=datetime.utcnow() if status_val == "Present" and not is_manual else None,
    ).insert()


async def process_presence_check(
    attendant: Attendant,
    pump: Pump,
    *,
    inside: bool,
    dist: Optional[float],
    gps_accuracy: float,
    confidence: Optional[float],
    ts: datetime,
    source: str,
    snapshot: Optional[str] = None,
) -> dict:
    """Shared GPS + CCTV presence processor feeding WarningManager and AttendanceRecord."""
    key = str(attendant.id)
    st = _state_for(key)
    radius = float(getattr(pump, "allowed_geofence_radius", None) or 50.0)

    # Weak GPS or low-confidence camera readings never start/reset timers or mark present.
    if gps_accuracy > wm.policy.max_gps_accuracy_m or (
        confidence is not None and confidence < wm.policy.min_confidence
    ):
        minutes = 0.0 if st["since"] is None else max(0.0, (ts - st["since"]).total_seconds() / 60)
        st["action"] = "unreliable_ignored"
        msg = (
            "GPS weak (> 50 m) - not counted"
            if gps_accuracy > wm.policy.max_gps_accuracy_m
            else "Camera unsure (< 0.6 confidence) - not counted"
        )
        return {
            "attendant_id": key,
            "employee_id": attendant.employee_id,
            "name": attendant.name,
            "pump_id": str(pump.id),
            "distance_m": round(dist, 1) if dist is not None else None,
            "allowed_radius_m": radius,
            "inside_geofence": inside,
            "outside_minutes": round(minutes, 1),
            "mode": "ML" if USE_ML else "SIMPLE_RULES",
            "ml_prediction": "NORMAL",
            "confidence": confidence or 0.0,
            "decision": {
                "action": "unreliable_ignored",
                "message": msg,
                "incident_id": wm.s["open"].get(key),
                "warning_level": None,
            },
        }

    if inside:
        st["since"] = None
    elif st["since"] is None:
        st["since"] = ts
    minutes = 0.0 if inside else max(0.0, (ts - st["since"]).total_seconds() / 60)

    wm.mark_present(key, ts)
    await _sync_attendance_record(
        attendant,
        ts.date(),
        "Present",
        is_manual=False,
        note=f"First {source} check-in",
        only_if_missing=True,
    )

    if source == "gps" and USE_ML:
        n_warn = len(wm._active_warnings(key))
        n_viol = sum(
            1
            for i in wm.s["incidents"].values()
            if i["employee_id"] == key and i["outcome"] in ("warning", "absent", "flagged_for_review")
        )
        pred = predict_activity(
            {
                "employee_distance_from_station": dist or 0.0,
                "allowed_geofence_radius": radius,
                "outside_location_duration_minutes": minutes,
                "gps_accuracy": gps_accuracy,
                "previous_warning_count": n_warn,
                "previous_violation_count": n_viol,
                "employee_shift_duration": _shift_hours(attendant.shift),
                "time_of_day": ts.hour + ts.minute / 60,
                "day_of_week": ts.weekday(),
                "shift_type": (attendant.shift or "morning").lower(),
            }
        )
        label = "NORMAL" if inside else pred["prediction"]
        conf = pred["confidence"]
    else:
        if inside:
            label = "NORMAL"
        elif minutes >= wm.policy.min_outside_minutes:
            label = "VIOLATION"
        else:
            label = "WARNING"
        conf = confidence if confidence is not None else 1.0

    decision = wm.process_event(key, label, conf, gps_accuracy, minutes, now=ts)
    if snapshot and snapshot.startswith("data:image/") and decision.get("incident_id"):
        SNAPSHOTS[decision["incident_id"]] = snapshot

    if decision["action"] == "absent":
        await _sync_attendance_record(
            attendant,
            ts.date(),
            "Absent",
            is_manual=False,
            note=f"Auto-absent per policy ({decision['incident_id']})",
        )

    if decision["action"] != "duplicate_ignored":
        st["action"] = decision["action"]

    st.update(
        inside=inside,
        distance=round(dist, 1) if dist is not None else (0.0 if inside else st["distance"]),
        prediction=label,
        confidence=conf,
        minutes=round(minutes, 1),
        source=source,
    )

    return {
        "attendant_id": key,
        "employee_id": attendant.employee_id,
        "name": attendant.name,
        "pump_id": str(pump.id),
        "distance_m": st["distance"],
        "allowed_radius_m": radius,
        "inside_geofence": inside,
        "outside_minutes": round(minutes, 1),
        "mode": "ML" if USE_ML else "SIMPLE_RULES",
        "ml_prediction": label,
        "confidence": conf,
        "decision": decision,
    }


class MonitorLocationInput(BaseModel):
    attendant_id: str  # MongoDB Attendant.id or "__ALL__"
    distance_m: Optional[float] = Field(None, ge=0)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    gps_accuracy: float = Field(10.0, ge=0)
    timestamp: Optional[datetime] = None


class MonitorCameraInput(BaseModel):
    attendant_id: str  # MongoDB Attendant.id or "__ALL__"
    camera_id: str = Field("CAM-01", min_length=1, max_length=40)
    person_detected: bool
    confidence: float = Field(0.95, ge=0, le=1)
    timestamp: Optional[datetime] = None
    snapshot: Optional[str] = Field(None, max_length=400_000)


class MonitorReviewInput(BaseModel):
    incident_id: str
    decision: Literal["approve_exception", "uphold"]
    note: str = ""


class MonitorBreakInput(BaseModel):
    attendant_id: str
    minutes: int = Field(gt=0, le=240)


@router.get("/summary")
async def monitoring_summary(current_user: User = Depends(require_role(["pump_owner"]))):
    pump_map, attendants = await _owner_pumps_and_attendants(current_user)
    att_ids = [str(a.id) for a in attendants]
    today = datetime.now().date()

    rows = []
    for a in attendants:
        key = str(a.id)
        pump = pump_map[a.pump_id]
        st = _state_for(key)
        n_warn = len(wm._active_warnings(key))

        db_recs = await AttendanceRecord.find(
            AttendanceRecord.attendant_id == a.id,
            AttendanceRecord.date == today,
        ).to_list()
        active_db = [r for r in db_recs if not getattr(r, "superseded", False)]
        mem_recs = [r for r in wm.get_attendance(key) if not r.get("superseded")]
        mem_recs.sort(key=lambda r: (r["date"], r["timestamp"]))

        att_status = None
        if active_db:
            raw_status = active_db[-1].status.upper()
            att_status = "ABSENT" if raw_status == "ABSENT" else "PRESENT"
            if mem_recs and mem_recs[-1]["status"] == "REVERSED_BY_MANAGER" and raw_status == "PRESENT":
                att_status = "REVERSED_BY_MANAGER"
        elif mem_recs:
            att_status = mem_recs[-1]["status"]

        pending_ids = {i["employee_id"] for i in wm.pending_reviews(att_ids)}
        color = (
            "red"
            if key in pending_ids
            else "yellow"
            if st["action"] in ("warning", "watching", "unreliable_ignored", "too_short") or st["prediction"] == "WARNING"
            else "green"
        )
        rows.append(
            {
                "attendant_id": key,
                "employee_id": a.employee_id,
                "name": a.name,
                "shift": a.shift,
                "pump_id": str(pump.id),
                "pump_name": pump.name,
                "radius": float(getattr(pump, "allowed_geofence_radius", None) or 50.0),
                "gps_configured": pump.latitude is not None and pump.longitude is not None,
                "inside": st["inside"],
                "distance": st["distance"],
                "minutes": st["minutes"],
                "prediction": st["prediction"],
                "confidence": st["confidence"],
                "action": st["action"],
                "source": st["source"],
                "warnings": n_warn,
                "color": color,
                "attendance": att_status,
            }
        )

    pending_revs = []
    att_lookup = {str(a.id): a for a in attendants}
    for inc in wm.pending_reviews(att_ids):
        att_obj = att_lookup.get(inc["employee_id"])
        pending_revs.append(
            {
                **inc,
                "attendant_id": inc["employee_id"],
                "employee_code": att_obj.employee_id if att_obj else inc["employee_id"],
                "employee_name": att_obj.name if att_obj else "Unknown",
                "has_snapshot": inc["incident_id"] in SNAPSHOTS,
            }
        )

    return {
        "mode": "ML" if USE_ML else "SIMPLE_RULES",
        "total": len(rows),
        "inside": sum(r["inside"] is True for r in rows),
        "outside": sum(r["inside"] is False for r in rows),
        "warning1": sum(r["warnings"] == 1 and r["attendance"] != "ABSENT" for r in rows),
        "warning2": sum(r["warnings"] >= 2 and r["attendance"] != "ABSENT" for r in rows),
        "absent": sum(r["attendance"] == "ABSENT" for r in rows),
        "pending_reviews": pending_revs,
        "employees": rows,
    }


@router.post("/location")
async def monitor_location(
    body: MonitorLocationInput,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump_map, attendants = await _owner_pumps_and_attendants(current_user)
    if not attendants:
        raise HTTPException(404, "No employees found for your pump")

    targets = (
        attendants
        if body.attendant_id == "__ALL__"
        else [a for a in attendants if str(a.id) == body.attendant_id or a.employee_id == body.attendant_id]
    )
    if not targets:
        raise HTTPException(404, "Employee not found")

    ts = (body.timestamp or datetime.now()).replace(tzinfo=None)
    results = []
    for a in targets:
        pump = pump_map[a.pump_id]
        radius = float(getattr(pump, "allowed_geofence_radius", None) or 50.0)
        if body.latitude is not None and body.longitude is not None:
            plat = pump.latitude if pump.latitude is not None else 26.4499
            plon = pump.longitude if pump.longitude is not None else 74.6399
            dist = float(haversine_m(plat, plon, body.latitude, body.longitude))
        elif body.distance_m is not None:
            dist = float(body.distance_m)
        else:
            raise HTTPException(422, "Provide either distance_m or latitude+longitude")

        results.append(
            await process_presence_check(
                a,
                pump,
                inside=dist <= radius,
                dist=dist,
                gps_accuracy=body.gps_accuracy,
                confidence=None,
                ts=ts,
                source="gps",
            )
        )
    return {"count": len(results), "results": results, "result": results[0]}


@router.post("/camera")
async def monitor_camera(
    body: MonitorCameraInput,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump_map, attendants = await _owner_pumps_and_attendants(current_user)
    if not attendants:
        raise HTTPException(404, "No employees found for your pump")

    targets = (
        attendants
        if body.attendant_id == "__ALL__"
        else [a for a in attendants if str(a.id) == body.attendant_id or a.employee_id == body.attendant_id]
    )
    if not targets:
        raise HTTPException(404, "Employee not found")

    ts = (body.timestamp or datetime.now()).replace(tzinfo=None)
    results = []
    for a in targets:
        pump = pump_map[a.pump_id]
        results.append(
            await process_presence_check(
                a,
                pump,
                inside=body.person_detected,
                dist=0.0 if body.person_detected else None,
                gps_accuracy=10.0,
                confidence=body.confidence,
                ts=ts,
                source=f"camera:{body.camera_id}",
                snapshot=body.snapshot,
            )
        )
    return {"count": len(results), "results": results, "result": results[0]}


@router.get("/snapshot/{incident_id}")
async def monitor_snapshot(incident_id: str):
    snap = SNAPSHOTS.get(incident_id)
    if not snap or "," not in snap:
        raise HTTPException(404, "No snapshot for this incident")
    header, b64 = snap.split(",", 1)
    mime = header.split(";")[0].replace("data:", "") or "image/jpeg"
    return Response(content=base64.b64decode(b64), media_type=mime)


@router.post("/review")
async def monitor_review(
    body: MonitorReviewInput,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump_map, attendants = await _owner_pumps_and_attendants(current_user)
    att_lookup = {str(a.id): a for a in attendants}
    inc = wm.s["incidents"].get(body.incident_id)
    if not inc or inc["employee_id"] not in att_lookup:
        raise HTTPException(404, "Incident not found for your pump")

    wm.manager_review(body.incident_id, current_user.email, body.decision, body.note)
    if body.decision == "approve_exception":
        att_obj = att_lookup[inc["employee_id"]]
        inc_date = datetime.fromisoformat(inc["started"]).date()
        await _sync_attendance_record(
            att_obj,
            inc_date,
            "Present",
            is_manual=True,
            note=f"Absence reversed by manager ({body.incident_id})",
        )
    return {"success": True, "incident_id": body.incident_id, "review": inc["review"]}


@router.post("/break")
async def monitor_break(
    body: MonitorBreakInput,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    _, attendants = await _owner_pumps_and_attendants(current_user)
    match = next((a for a in attendants if str(a.id) == body.attendant_id or a.employee_id == body.attendant_id), None)
    if not match:
        raise HTTPException(404, "Employee not found")
    wm.grant_break(str(match.id), body.minutes, current_user.email)
    return {"success": True, "minutes": body.minutes}


@router.post("/reset")
async def monitor_reset(current_user: User = Depends(require_role(["pump_owner"]))):
    _, attendants = await _owner_pumps_and_attendants(current_user)
    att_ids = {str(a.id) for a in attendants}

    wm.s["warnings"] = [w for w in wm.s["warnings"] if w["employee_id"] not in att_ids]
    wm.s["attendance"] = [a for a in wm.s["attendance"] if a["employee_id"] not in att_ids]
    for iid in [k for k, v in wm.s["incidents"].items() if v["employee_id"] in att_ids]:
        del wm.s["incidents"][iid]
        SNAPSHOTS.pop(iid, None)
    for aid in att_ids:
        wm.s["breaks"].pop(aid, None)
        wm.s["open"].pop(aid, None)
        STATE.pop(aid, None)
    wm._save()
    return {"success": True}


@router.get("/metrics")
async def monitor_metrics():
    p = ROOT / "models" / "metrics.json"
    if not p.exists():
        raise HTTPException(404, "metrics.json not found")
    return json.loads(p.read_text())
