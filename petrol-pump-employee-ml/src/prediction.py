"""Load the trained model and predict NORMAL / WARNING / VIOLATION for one activity.
Predictions and confidence come from the model - nothing is hardcoded."""
from datetime import datetime
from pathlib import Path
import joblib
import pandas as pd
from src.preprocessing import FEATURES

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "employee_activity_model.pkl"
REQUIRED = ["employee_distance_from_station", "allowed_geofence_radius", "outside_location_duration_minutes"]
_model = None


def _load_model():
    global _model
    if _model is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError("Model not found. Run `python train_model.py` first.")
        _model = joblib.load(MODEL_PATH)
    return _model


def _shift_from_hour(h):
    return "morning" if 6 <= h < 14 else ("evening" if 14 <= h < 22 else "night")


def build_features(data: dict) -> dict:
    """Validate input, fill optional fields with sensible defaults."""
    data = {k.lower(): v for k, v in data.items()}          # accept GPS_accuracy or gps_accuracy
    missing = [k for k in REQUIRED if k not in data]
    if missing:
        raise ValueError(f"Missing required fields: {missing}")
    now = datetime.now()
    f = dict(data)
    for k in REQUIRED + ["gps_accuracy", "previous_warning_count", "previous_violation_count"]:
        if k in f:
            try:
                f[k] = float(f[k])
            except (TypeError, ValueError):
                raise ValueError(f"{k} must be a number")
            if f[k] < 0:
                raise ValueError(f"{k} cannot be negative")
    if f["allowed_geofence_radius"] <= 0:
        raise ValueError("allowed_geofence_radius must be greater than 0")
    f.setdefault("distance_outside_geofence",
                 max(0.0, f["employee_distance_from_station"] - f["allowed_geofence_radius"]))
    f.setdefault("previous_warning_count", 0)
    f.setdefault("previous_violation_count", 0)
    f.setdefault("gps_accuracy", 10.0)
    f.setdefault("employee_shift_duration", 8)
    f.setdefault("attendance_history", 0.95)
    f.setdefault("previous_outside_location_frequency", 0.5)
    f.setdefault("time_of_day", now.hour + now.minute / 60)
    f.setdefault("day_of_week", now.weekday())
    f.setdefault("shift_type", _shift_from_hour(f["time_of_day"]))
    return f


def recommended_action(label, confidence, gps_accuracy):
    if gps_accuracy > 50:
        return "GPS signal is weak - do not count this as a violation; wait for a better reading"
    if label == "NORMAL":
        return "No action needed"
    if label == "WARNING":
        return "Monitor the employee; send a reminder if they stay outside"
    if confidence < 0.6:
        return "Low confidence - verify employee location manually before any warning"
    return "Review activity and verify employee location"


def predict_activity(data: dict) -> dict:
    f = build_features(data)
    row = pd.DataFrame([{k: f[k] for k in FEATURES}])
    model = _load_model()
    probs = model.predict_proba(row)[0]
    i = int(probs.argmax())
    label, conf = str(model.classes_[i]), float(probs[i])
    return {
        "prediction": label,
        "confidence": round(conf, 3),
        "probabilities": {str(c): round(float(p), 3) for c, p in zip(model.classes_, probs)},
        "input_used": {k: f[k] for k in FEATURES},
        "recommended_action": recommended_action(label, conf, f["gps_accuracy"]),
    }
