"""Try the model.
   python predict.py                     -> runs 5 demo scenarios
   python predict.py --file my_input.json -> predicts for your own JSON file
"""
import argparse, json
from src.prediction import predict_activity

DEMOS = {
    "Inside the pump": {"employee_distance_from_station": 20, "allowed_geofence_radius": 50,
                        "outside_location_duration_minutes": 0},
    "GPS glitch (weak signal)": {"employee_distance_from_station": 140, "allowed_geofence_radius": 50,
                                 "outside_location_duration_minutes": 3, "gps_accuracy": 150},
    "Just outside, 4 min": {"employee_distance_from_station": 62, "allowed_geofence_radius": 50,
                            "outside_location_duration_minutes": 4},
    "150 m away, 20 min, 1 warning": {"employee_distance_from_station": 150, "allowed_geofence_radius": 50,
                                      "outside_location_duration_minutes": 20, "previous_warning_count": 1,
                                      "gps_accuracy": 10},
    "300 m away, 45 min, repeat": {"employee_distance_from_station": 300, "allowed_geofence_radius": 50,
                                   "outside_location_duration_minutes": 45, "previous_warning_count": 2,
                                   "previous_violation_count": 2},
}

parser = argparse.ArgumentParser()
parser.add_argument("--file", help="JSON file with one employee activity")
args = parser.parse_args()

if args.file:
    r = predict_activity(json.load(open(args.file)))
    print(json.dumps({k: r[k] for k in ("prediction", "confidence", "recommended_action")}, indent=2))
else:
    for name, d in DEMOS.items():
        r = predict_activity(d)
        print(f"{name:32s} -> {r['prediction']:9s} conf {r['confidence']:.2f} | {r['recommended_action']}")
