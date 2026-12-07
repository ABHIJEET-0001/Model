"""Preprocessing feature list for the trained Random Forest model."""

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
    from sklearn.compose import ColumnTransformer
    from sklearn.preprocessing import OneHotEncoder

    return ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL_FEATURES)],
        remainder="passthrough",
    )
