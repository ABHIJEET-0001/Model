"""FastAPI backend. Run from the project root:  uvicorn api.main:app --reload
Docs: http://127.0.0.1:8000/docs     Dashboard: http://127.0.0.1:8000/
The employee/pump registry is built from the SIMULATED dataset (demo only)."""
import base64, json, os
from datetime import date as date_type, datetime
from pathlib import Path
from typing import Literal, Optional
import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from src.geofencing import haversine_m
from src.prediction import predict_activity
from src.warning_manager import Policy, WarningManager

ROOT = Path(__file__).resolve().parent.parent
USE_ML = os.getenv("USE_ML", "0") == "1"   # default: simple rules only. Set USE_ML=1 to use the ML model
MANAGER_KEY = os.getenv("MANAGER_KEY", "manager123")   # change this for real use!
app = FastAPI(title="Petrol Pump Employee Monitoring API",
              description="Geofence monitoring, ML prediction, warnings and attendance (demo on simulated data).")
wm = WarningManager(Policy(), store_path=str(ROOT / "data" / "warning_store.json"))

# ---- demo registry from the simulated dataset ----
_df = pd.read_csv(ROOT / "data" / "employee_activity_dataset.csv")
PUMPS = _df.drop_duplicates("pump_id").set_index("pump_id")[["pump_lat", "pump_lon", "allowed_geofence_radius"]].to_dict("index")
_prof = _df.groupby("employee_id").agg(pump_id=("pump_id", "first"), shift=("employee_shift_duration", "first"),
                                       att=("attendance_history", "mean"),
                                       freq=("previous_outside_location_frequency", "mean")).sort_index().head(30)
EMPLOYEES = _prof.to_dict("index")
STATE = {e: {"inside": None, "distance": None, "since": None, "prediction": None, "confidence": None,
             "action": None, "minutes": None} for e in EMPLOYEES}
SNAPSHOTS: dict[str, str] = {}


def require_manager(x_manager_key: Optional[str] = Header(None)):
    if x_manager_key != MANAGER_KEY:
        raise HTTPException(401, "Valid X-Manager-Key header required")


def get_emp(employee_id):
    if employee_id not in EMPLOYEES:
        raise HTTPException(404, f"Unknown employee {employee_id}")
    return EMPLOYEES[employee_id]


class ActivityInput(BaseModel):
    employee_distance_from_station: float = Field(ge=0)
    allowed_geofence_radius: float = Field(gt=0)
    outside_location_duration_minutes: float = Field(ge=0)
    previous_warning_count: Optional[int] = Field(None, ge=0)
    previous_violation_count: Optional[int] = Field(None, ge=0)
    gps_accuracy: Optional[float] = Field(None, ge=0)
    employee_shift_duration: Optional[float] = Field(None, gt=0)
    attendance_history: Optional[float] = Field(None, ge=0, le=1)
    previous_outside_location_frequency: Optional[float] = Field(None, ge=0)
    time_of_day: Optional[float] = Field(None, ge=0, lt=24)
    day_of_week: Optional[int] = Field(None, ge=0, le=6)


class LocationInput(BaseModel):
    employee_id: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    gps_accuracy: float = Field(10, ge=0)
    timestamp: Optional[datetime] = None     # optional: lets you simulate time


class ReviewInput(BaseModel):
    incident_id: str
    manager_id: str
    decision: Literal["approve_exception", "uphold"]
    note: str = ""


class ExplanationInput(BaseModel):
    incident_id: str
    text: str = Field(min_length=3, max_length=1000)


class AttendanceInput(BaseModel):
    date: date_type
    status: Literal["PRESENT", "ABSENT"]
    manager_id: str = Field(min_length=1)
    note: str = Field("", max_length=500)


class BreakInput(BaseModel):
    minutes: int = Field(gt=0, le=240)
    manager_id: str


class CameraInput(BaseModel):
    employee_id: str
    camera_id: str = Field("CAM-01", min_length=1, max_length=40)
    person_detected: bool
    confidence: float = Field(0.95, ge=0, le=1)
    timestamp: Optional[datetime] = None
    snapshot: Optional[str] = Field(None, max_length=400_000)


@app.post("/predict")
def predict(body: ActivityInput):
    try:
        return predict_activity(body.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/employee/location")
def employee_location(loc: LocationInput):
    emp = get_emp(loc.employee_id)
    pump = PUMPS[emp["pump_id"]]
    radius = float(pump["allowed_geofence_radius"])
    ts = (loc.timestamp or datetime.now()).replace(tzinfo=None)
    dist = float(haversine_m(pump["pump_lat"], pump["pump_lon"], loc.latitude, loc.longitude))
    st = STATE[loc.employee_id]
    inside = dist <= radius
    if loc.gps_accuracy > wm.policy.max_gps_accuracy_m:
        # Weak GPS must not start/reset the outside timer, mark present, or close an open incident.
        minutes = 0.0 if st["since"] is None else max(0.0, (ts - st["since"]).total_seconds() / 60)
        st["action"] = "unreliable_ignored"
        return {"employee_id": loc.employee_id, "pump_id": emp["pump_id"], "distance_m": round(dist, 1),
                "allowed_radius_m": radius, "inside_geofence": inside, "outside_minutes": round(minutes, 1),
                "mode": "ML" if USE_ML else "SIMPLE_RULES", "ml_prediction": "NORMAL", "confidence": 0.0,
                "recommended_action": "GPS signal is weak - do not count this reading; wait for a better signal",
                "decision": {"action": "unreliable_ignored",
                             "message": "GPS weak (> 50 m) - not counted",
                             "incident_id": wm.s["open"].get(loc.employee_id), "warning_level": None}}
    if inside:
        st["since"] = None
    elif st["since"] is None:
        st["since"] = ts
    minutes = 0.0 if inside else max(0.0, (ts - st["since"]).total_seconds() / 60)
    wm.mark_present(loc.employee_id, ts)
    n_warn = len(wm._active_warnings(loc.employee_id))
    n_viol = sum(1 for i in wm.s["incidents"].values()
                 if i["employee_id"] == loc.employee_id and i["outcome"] in ("warning", "absent", "flagged_for_review"))
    if USE_ML:   # optional: ML model gives the label
        pred = predict_activity({
            "employee_distance_from_station": dist, "allowed_geofence_radius": radius,
            "outside_location_duration_minutes": minutes, "gps_accuracy": loc.gps_accuracy,
            "previous_warning_count": n_warn, "previous_violation_count": n_viol,
            "employee_shift_duration": emp["shift"], "attendance_history": emp["att"],
            "previous_outside_location_frequency": emp["freq"],
            "time_of_day": ts.hour + ts.minute / 60, "day_of_week": ts.weekday()})
        label = "NORMAL" if inside else pred["prediction"]
        conf, advice = pred["confidence"], pred["recommended_action"]
    else:        # SIMPLE RULE: outside for 5+ minutes = violation
        if inside:
            label, advice = "NORMAL", "No action needed"
        elif minutes >= wm.policy.min_outside_minutes:
            label, advice = "VIOLATION", "Outside the allowed area too long - warning rules apply"
        else:
            label, advice = "WARNING", "Outside the allowed area - watching (not 5 minutes yet)"
        conf = 1.0
    decision = wm.process_event(loc.employee_id, label, conf, loc.gps_accuracy, minutes, now=ts)
    if decision["action"] != "duplicate_ignored":
        st["action"] = decision["action"]
    st.update(inside=inside, distance=round(dist, 1), prediction=label, confidence=conf, minutes=round(minutes, 1))
    return {"employee_id": loc.employee_id, "pump_id": emp["pump_id"], "distance_m": round(dist, 1),
            "allowed_radius_m": radius, "inside_geofence": inside, "outside_minutes": round(minutes, 1),
            "mode": "ML" if USE_ML else "SIMPLE_RULES", "ml_prediction": label, "confidence": conf,
            "recommended_action": advice, "decision": decision}


@app.post("/employee/camera")
def employee_camera(cam: CameraInput):
    """Process a CCTV camera check using the same 5+ min -> warning -> absent rules."""
    get_emp(cam.employee_id)
    st = STATE[cam.employee_id]
    ts = (cam.timestamp or datetime.now()).replace(tzinfo=None)
    inside = cam.person_detected
    if cam.confidence < wm.policy.min_confidence:
        minutes = 0.0 if st["since"] is None else max(0.0, (ts - st["since"]).total_seconds() / 60)
        st["action"] = "unreliable_ignored"
        return {"employee_id": cam.employee_id, "camera_id": cam.camera_id, "person_detected": inside,
                "outside_minutes": round(minutes, 1), "confidence": cam.confidence,
                "decision": {"action": "unreliable_ignored",
                             "message": "Camera unsure (< 0.6 confidence) - not counted",
                             "incident_id": wm.s["open"].get(cam.employee_id), "warning_level": None}}
    if inside:
        st["since"] = None
    elif st["since"] is None:
        st["since"] = ts
    minutes = 0.0 if inside else max(0.0, (ts - st["since"]).total_seconds() / 60)
    wm.mark_present(cam.employee_id, ts)
    label = "NORMAL" if inside else ("VIOLATION" if minutes >= wm.policy.min_outside_minutes else "WARNING")
    decision = wm.process_event(cam.employee_id, label, cam.confidence, 10.0, minutes, now=ts)
    if cam.snapshot and cam.snapshot.startswith("data:image/") and decision.get("incident_id"):
        SNAPSHOTS[decision["incident_id"]] = cam.snapshot
    if decision["action"] != "duplicate_ignored":
        st["action"] = decision["action"]
    st.update(inside=inside, distance=0.0 if inside else st["distance"],
              prediction=label, confidence=cam.confidence, minutes=round(minutes, 1))
    return {"employee_id": cam.employee_id, "camera_id": cam.camera_id, "person_detected": inside,
            "outside_minutes": round(minutes, 1), "confidence": cam.confidence, "decision": decision}


@app.get("/camera/snapshot/{incident_id}")
def camera_snapshot(incident_id: str):
    snap = SNAPSHOTS.get(incident_id)
    if not snap or "," not in snap:
        raise HTTPException(404, "No snapshot for this incident")
    header, b64 = snap.split(",", 1)
    mime = header.split(";")[0].replace("data:", "") or "image/jpeg"
    return Response(content=base64.b64decode(b64), media_type=mime)


@app.get("/employee/{employee_id}/warnings")
def warnings(employee_id: str):
    get_emp(employee_id)
    ws = wm.get_warnings(employee_id)
    return {"employee_id": employee_id, "warnings": ws,
            "incidents": [i for i in wm.s["incidents"].values() if i["employee_id"] == employee_id]}


@app.get("/employee/{employee_id}/attendance")
def attendance(employee_id: str):
    get_emp(employee_id)
    return {"employee_id": employee_id, "records": wm.get_attendance(employee_id)}


@app.post("/employee/{employee_id}/attendance", dependencies=[Depends(require_manager)])
def set_attendance(employee_id: str, body: AttendanceInput):
    """Admin/manager manually marks an employee PRESENT or ABSENT for a date."""
    get_emp(employee_id)
    wm.set_attendance_manual(employee_id, body.date.isoformat(), body.status, body.manager_id, body.note)
    return {"employee_id": employee_id, "date": body.date.isoformat(), "status": body.status}


@app.get("/model/metrics")
def model_metrics():
    p = ROOT / "models" / "metrics.json"
    if not p.exists():
        raise HTTPException(404, "metrics.json not found - run train_model.py")
    return json.loads(p.read_text())


@app.post("/employee/{employee_id}/review", dependencies=[Depends(require_manager)])
def review(employee_id: str, body: ReviewInput):
    get_emp(employee_id)
    inc = wm.s["incidents"].get(body.incident_id)
    if not inc or inc["employee_id"] != employee_id:
        raise HTTPException(404, "Incident not found for this employee")
    wm.manager_review(body.incident_id, body.manager_id, body.decision, body.note)
    return {"incident_id": body.incident_id, "review": wm.s["incidents"][body.incident_id]["review"]}


@app.post("/employee/{employee_id}/explanation")
def explanation(employee_id: str, body: ExplanationInput):
    get_emp(employee_id)
    inc = wm.s["incidents"].get(body.incident_id)
    if not inc or inc["employee_id"] != employee_id:
        raise HTTPException(404, "Incident not found for this employee")
    wm.submit_explanation(body.incident_id, body.text)
    return {"ok": True}


@app.post("/employee/{employee_id}/break", dependencies=[Depends(require_manager)])
def authorise_break(employee_id: str, body: BreakInput):
    get_emp(employee_id)
    wm.grant_break(employee_id, body.minutes, body.manager_id)
    return {"ok": True, "minutes": body.minutes}


@app.post("/demo/reset", dependencies=[Depends(require_manager)])
def reset():
    wm.s.update(warnings=[], attendance=[], incidents={}, breaks={}, open={}, counter=0)
    wm._save()
    SNAPSHOTS.clear()
    for st in STATE.values():
        st.update(inside=None, distance=None, since=None, prediction=None, confidence=None, action=None, minutes=None)
    return {"ok": True}


@app.get("/dashboard/summary")
def summary():
    pending = {i["employee_id"] for i in wm.pending_reviews()}
    rows = []
    for e, prof in EMPLOYEES.items():
        st, pump = STATE[e], PUMPS[prof["pump_id"]]
        n = len(wm._active_warnings(e))
        recs = [a for a in wm.get_attendance(e) if not a.get("superseded")]
        recs.sort(key=lambda a: (a["date"], a["timestamp"]))
        color = ("red" if e in pending else "yellow" if st["action"] in ("warning", "watching", "unreliable_ignored", "too_short")
                 or st["prediction"] == "WARNING" else "green")
        rows.append({"employee_id": e, "pump_id": prof["pump_id"], "pump_lat": pump["pump_lat"],
                     "pump_lon": pump["pump_lon"], "radius": pump["allowed_geofence_radius"],
                     "inside": st["inside"], "distance": st["distance"], "minutes": st["minutes"], "prediction": st["prediction"],
                     "confidence": st["confidence"], "action": st["action"], "warnings": n, "color": color,
                     "attendance": recs[-1]["status"] if recs else None,
                     "attendance_date": recs[-1]["date"] if recs else None})
    revs = [{**i, "has_snapshot": i["incident_id"] in SNAPSHOTS} for i in wm.pending_reviews()]
    return {"total": len(rows), "inside": sum(r["inside"] is True for r in rows),
            "outside": sum(r["inside"] is False for r in rows),
            "warning1": sum(r["warnings"] == 1 and r["attendance"] != "ABSENT" for r in rows),
            "warning2": sum(r["warnings"] >= 2 and r["attendance"] != "ABSENT" for r in rows),
            "pending_reviews": revs, "employees": rows}


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(ROOT / "api" / "dashboard.html", headers={"Cache-Control": "no-store"})
