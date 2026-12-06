"""
Synthetic data generator for the petrol-pump employee activity model.

*** ALL DATA PRODUCED HERE IS SIMULATED. It contains no real employee data. ***

How we avoid an "obvious shortcut":
  * The label is decided from the TRUE state (true distance, true duration,
    history, authorised break) plus noise.
  * The model only sees OBSERVED features, which include GPS error.
  * ~3% of labels are shifted to a neighbouring class (reviewer disagreement).
So no single column perfectly predicts the label.

Run from the project root:   python -m src.data_generation
"""
from pathlib import Path
import numpy as np
import pandas as pd
from src.geofencing import haversine_m, destination_point

SEED = 42
N_RECORDS = 6000
N_PUMPS = 25
N_EMPLOYEES = 220
OUT_PATH = Path("data/employee_activity_dataset.csv")


def make_pumps(rng):
    """25 simulated pumps around Rajasthan with different geofence radii."""
    return pd.DataFrame({
        "pump_id": [f"PP{str(i).zfill(3)}" for i in range(1, N_PUMPS + 1)],
        "pump_lat": 26.4499 + rng.uniform(-1.5, 1.5, N_PUMPS),
        "pump_lon": 74.6399 + rng.uniform(-1.5, 1.5, N_PUMPS),
        "allowed_geofence_radius": rng.choice([30, 40, 50, 75, 100, 150], N_PUMPS,
                                              p=[.1, .15, .3, .25, .12, .08]),
    })


def make_employees(rng, pumps):
    """Each employee has a hidden 'tendency' that shapes their history."""
    tend = rng.choice(["compliant", "occasional", "repeat"], N_EMPLOYEES, p=[.6, .28, .12])
    base = {"compliant": (0.97, 0.2, 0.1), "occasional": (0.93, 1.0, 0.6), "repeat": (0.86, 3.0, 1.5)}
    emp = pd.DataFrame({
        "employee_id": [f"EMP{str(i).zfill(4)}" for i in range(1, N_EMPLOYEES + 1)],
        "pump_id": rng.choice(pumps["pump_id"], N_EMPLOYEES),
        "tendency": tend,
        "shift_type": rng.choice(["morning", "evening", "night"], N_EMPLOYEES, p=[.4, .4, .2]),
        "employee_shift_duration": rng.choice([8, 10, 12], N_EMPLOYEES, p=[.6, .25, .15]),
    })
    emp["_att"] = [np.clip(rng.normal(base[t][0], 0.03), 0.6, 1.0) for t in tend]
    emp["_freq"] = [rng.gamma(2, base[t][1] / 2 + 0.05) for t in tend]
    emp["_warn_rate"] = [base[t][2] for t in tend]
    return emp


SCENARIOS = ["inside_normal", "gps_glitch", "authorised_break", "marginal_outside", "unauthorised_outside"]
SCENARIO_P = {  # probability of each scenario, by employee tendency
    "compliant":  [.80, .05, .10, .04, .01],
    "occasional": [.55, .05, .12, .10, .18],
    "repeat":     [.30, .04, .06, .10, .50],
}
START_HOUR = {"morning": 6, "evening": 14, "night": 22}


def generate(n=N_RECORDS, seed=SEED):
    rng = np.random.default_rng(seed)
    pumps = make_pumps(rng)
    emps = make_employees(rng, pumps).merge(pumps, on="pump_id")
    rows = []
    for _ in range(n):
        e = emps.iloc[rng.integers(len(emps))]
        scen = rng.choice(SCENARIOS, p=SCENARIO_P[e.tendency])
        R = float(e.allowed_geofence_radius)

        # GPS accuracy (metres): usually good, sometimes poor
        acc = float(np.clip(rng.lognormal(np.log(8), 0.5), 3, 40))
        if rng.random() < 0.10:
            acc = float(rng.uniform(40, 200))

        authorised, duration = 0, 0.0
        if scen == "inside_normal":
            true_d = R * rng.beta(2, 2) * 0.95
        elif scen == "gps_glitch":          # really inside, GPS says outside
            true_d = R * rng.beta(2, 2) * 0.95
            acc = float(rng.uniform(60, 250))
            duration = float(rng.uniform(1, 6))
        elif scen == "authorised_break":    # genuinely outside, valid reason
            true_d = R + rng.exponential(60) + 3
            duration = float(rng.uniform(2, 25)); authorised = 1
        elif scen == "marginal_outside":    # just over the line
            true_d = R + rng.uniform(2, 25)
            duration = float(rng.uniform(1, 15))
        else:                               # unauthorised_outside
            true_d = R + rng.exponential(120) + 10
            duration = float(np.clip(rng.lognormal(np.log(15), 0.7), 3, 120))

        # observed distance = truth + GPS error (glitches jump much further)
        if scen == "gps_glitch":
            obs_d = true_d + rng.uniform(0.5, 1.5) * acc
        else:
            obs_d = max(0.0, true_d + rng.normal(0, acc * 0.4))

        warn = int(min(rng.poisson(e._warn_rate), 5))
        viol = int(min(rng.poisson(e._warn_rate * 0.5), 4))
        freq = float(e._freq * rng.uniform(0.7, 1.3))
        att = float(np.clip(e._att + rng.normal(0, 0.02), 0.5, 1.0))

        # ---- label from the TRUE state + noise (mimics a careful reviewer) ----
        true_out = max(0.0, true_d - R)
        if true_out == 0:
            label = 0
        else:
            s = (0.8 * np.log1p(true_out) / np.log1p(300) + 1.2 * duration / 30
                 + 0.12 * warn + 0.10 * viol + 0.06 * freq
                 - 0.9 * authorised + rng.normal(0, 0.25))
            label = 0 if s < 0.6 else (1 if s < 1.6 else 2)
        if rng.random() < 0.03:             # reviewer disagreement
            label = int(np.clip(label + rng.choice([-1, 1]), 0, 2))

        hour = (START_HOUR[e.shift_type] + rng.uniform(0, e.employee_shift_duration)) % 24
        lat, lon = destination_point(e.pump_lat, e.pump_lon, obs_d, rng.uniform(0, 360))
        rows.append({
            "record_id": len(rows) + 1, "employee_id": e.employee_id, "pump_id": e.pump_id,
            "pump_lat": round(e.pump_lat, 6), "pump_lon": round(e.pump_lon, 6),
            "employee_lat": round(float(lat), 6), "employee_lon": round(float(lon), 6),
            "employee_distance_from_station": 0.0,   # filled from coordinates below
            "allowed_geofence_radius": R, "distance_outside_geofence": 0.0,
            "outside_location_duration_minutes": round(duration, 1),
            "previous_warning_count": warn, "previous_violation_count": viol,
            "gps_accuracy": round(acc, 1),
            "employee_shift_duration": int(e.employee_shift_duration), "shift_type": e.shift_type,
            "attendance_history": round(att, 3),
            "previous_outside_location_frequency": round(freq, 2),
            "time_of_day": round(hour, 2), "day_of_week": int(rng.integers(0, 7)),
            "scenario": scen,                # analysis only - NOT a model feature
            "label": ["NORMAL", "WARNING", "VIOLATION"][label],
            "data_source": "SIMULATED",
        })
    df = pd.DataFrame(rows)
    # distance computed from coordinates, exactly like the live system will do
    df["employee_distance_from_station"] = haversine_m(
        df.pump_lat, df.pump_lon, df.employee_lat, df.employee_lon).round(1)
    df["distance_outside_geofence"] = (
        df.employee_distance_from_station - df.allowed_geofence_radius).clip(lower=0).round(1)
    return df


if __name__ == "__main__":
    df = generate()
    OUT_PATH.parent.mkdir(exist_ok=True)
    df.to_csv(OUT_PATH, index=False)
    print(f"Saved {len(df)} SIMULATED records to {OUT_PATH}")
    print(df["label"].value_counts(normalize=True).round(3))
