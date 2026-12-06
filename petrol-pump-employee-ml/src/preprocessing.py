"""Preprocessing: which columns the model uses and how they are encoded.

The ColumnTransformer lives INSIDE the sklearn Pipeline, so it is fitted on
training data only (no data leakage) and is saved together with the model.
employee_id / pump_id / scenario / coordinates are NOT features.
"""
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder

NUMERIC_FEATURES = [
    "employee_distance_from_station", "allowed_geofence_radius", "distance_outside_geofence",
    "outside_location_duration_minutes", "previous_warning_count", "previous_violation_count",
    "gps_accuracy", "employee_shift_duration", "attendance_history",
    "previous_outside_location_frequency", "time_of_day", "day_of_week",
]
CATEGORICAL_FEATURES = ["shift_type"]
FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES
TARGET = "label"
CLASS_ORDER = ["NORMAL", "WARNING", "VIOLATION"]


def build_preprocessor():
    """One-hot encode shift_type; numeric columns pass through (trees need no scaling)."""
    return ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL_FEATURES)],
        remainder="passthrough",
    )
