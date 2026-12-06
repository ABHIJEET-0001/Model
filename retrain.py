"""
Automatic retraining with a safety check.

Usage:   python retrain.py                       (uses data/employee_activity_dataset.csv)
         python retrain.py --data data/real_labelled_data.csv

What it does:
  1. Loads the CSV and checks it has the needed columns and enough rows.
  2. Trains a NEW model (same settings as train_model.py).
  3. Tests the new model AND your current model on the same unseen employees.
  4. Replaces the current model ONLY if the new one is at least as good (macro-F1).
  5. Keeps a backup of the old model in models/archive/ and logs every run.
"""
import argparse, json, shutil
from datetime import datetime
from pathlib import Path
import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import f1_score, recall_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import Pipeline
from src.preprocessing import FEATURES, TARGET, CLASS_ORDER, build_preprocessor

MODEL_PATH = Path("models/employee_activity_model.pkl")
ARCHIVE = Path("models/archive")
LOG = Path("models/retrain_log.csv")

parser = argparse.ArgumentParser()
parser.add_argument("--data", default="data/employee_activity_dataset.csv")
parser.add_argument("--min-rows", type=int, default=1000, help="refuse to train on less data than this")
args = parser.parse_args()

# 1. Load and validate
df = pd.read_csv(args.data)
missing_cols = [c for c in FEATURES + [TARGET, "employee_id"] if c not in df.columns]
if missing_cols:
    raise SystemExit(f"STOP: CSV is missing columns: {missing_cols}")
df = df.dropna(subset=FEATURES + [TARGET])
if len(df) < args.min_rows:
    raise SystemExit(f"STOP: only {len(df)} usable rows (need {args.min_rows}). Collect more data first.")
source = df["data_source"].iloc[0] if "data_source" in df.columns else "UNKNOWN"
print(f"Loaded {len(df)} rows from {args.data} (data_source={source})")

# 2. Split by employee, train the new model
X, y, groups = df[FEATURES], df[TARGET], df["employee_id"]
tr, te = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=42).split(X, y, groups))
new_model = Pipeline([
    ("prep", build_preprocessor()),
    ("rf", RandomForestClassifier(n_estimators=300, min_samples_leaf=3, class_weight="balanced",
                                  random_state=42, n_jobs=-1)),
]).fit(X.iloc[tr], y.iloc[tr])


def score(model):
    p = model.predict(X.iloc[te])
    return (f1_score(y.iloc[te], p, average="macro", labels=CLASS_ORDER),
            recall_score(y.iloc[te], p, labels=["VIOLATION"], average="macro", zero_division=0))


# 3. Compare with current model on the same unseen employees
new_f1, new_rec = score(new_model)
old_f1 = old_rec = None
if MODEL_PATH.exists():
    old_f1, old_rec = score(joblib.load(MODEL_PATH))
print(f"NEW model: macro-F1 {new_f1:.3f} | VIOLATION recall {new_rec:.3f}")
print("OLD model:", "none yet" if old_f1 is None else f"macro-F1 {old_f1:.3f} | VIOLATION recall {old_rec:.3f}")

# 4. Replace only if not worse
replace = old_f1 is None or new_f1 >= old_f1
if replace:
    if MODEL_PATH.exists():
        ARCHIVE.mkdir(parents=True, exist_ok=True)
        shutil.copy(MODEL_PATH, ARCHIVE / f"model_{datetime.now():%Y%m%d_%H%M%S}.pkl")
    joblib.dump(new_model, MODEL_PATH)
    print("RESULT: new model saved (old one backed up in models/archive/).")
else:
    print("RESULT: new model is WORSE - keeping your current model.")

# 5. Log the run
row = pd.DataFrame([dict(time=datetime.now().isoformat(timespec="seconds"), data=args.data,
                         data_source=source, rows=len(df), new_f1=round(new_f1, 3),
                         old_f1=None if old_f1 is None else round(old_f1, 3), replaced=replace)])
row.to_csv(LOG, mode="a", header=not LOG.exists(), index=False)