"""Train and evaluate the Random Forest activity classifier.
Run:  python train_model.py
NOTE: results are on SIMULATED data and do not prove real-world performance.
"""
import json
from pathlib import Path
import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from sklearn.ensemble import RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import (accuracy_score, classification_report, confusion_matrix,
                             precision_recall_fscore_support)
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import Pipeline
from src.preprocessing import FEATURES, TARGET, CLASS_ORDER, build_preprocessor

DATA, MODEL_DIR = "data/employee_activity_dataset.csv", Path("models")
MODEL_DIR.mkdir(exist_ok=True)

# 1-2. Load + check missing values
df = pd.read_csv(DATA)
print("Rows:", len(df), "| missing values:", int(df[FEATURES + [TARGET]].isna().sum().sum()))
assert (df["data_source"] == "SIMULATED").all()
df = df.dropna(subset=FEATURES + [TARGET])

# 5. Split BY EMPLOYEE so the same person never appears in both train and test (avoids leakage)
X, y, groups = df[FEATURES], df[TARGET], df["employee_id"]
tr, te = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=42).split(X, y, groups))
X_train, X_test, y_train, y_test = X.iloc[tr], X.iloc[te], y.iloc[tr], y.iloc[te]
print(f"Train {len(X_train)} rows / Test {len(X_test)} rows "
      f"({groups.iloc[tr].nunique()} vs {groups.iloc[te].nunique()} employees)")

# 4-6. Preprocessing + Random Forest in ONE pipeline (fitted on training data only)
model = Pipeline([
    ("prep", build_preprocessor()),
    ("rf", RandomForestClassifier(n_estimators=300, min_samples_leaf=3,
                                  class_weight="balanced", random_state=42, n_jobs=-1)),
])
model.fit(X_train, y_train)

# 7-8. Evaluate on UNSEEN employees
pred = model.predict(X_test)
print("\nAccuracy:", round(accuracy_score(y_test, pred), 4))
print(classification_report(y_test, pred, labels=CLASS_ORDER, digits=3))

# 9. Confusion matrix + per-class false positive / false negative rate
cm = confusion_matrix(y_test, pred, labels=CLASS_ORDER)
per_class = {}
p, r, f, s = precision_recall_fscore_support(y_test, pred, labels=CLASS_ORDER, zero_division=0)
for i, c in enumerate(CLASS_ORDER):
    tp = cm[i, i]; fn = cm[i].sum() - tp; fp = cm[:, i].sum() - tp; tn = cm.sum() - tp - fn - fp
    per_class[c] = dict(precision=round(p[i], 3), recall=round(r[i], 3), f1=round(f[i], 3),
                        support=int(s[i]), false_positive_rate=round(fp / (fp + tn), 4),
                        false_negative_rate=round(fn / (fn + tp), 4))
print("Per-class (FPR = wrongly flagged as this class, FNR = missed this class):")
print(pd.DataFrame(per_class).T)
plt.figure(figsize=(5, 4))
sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", xticklabels=CLASS_ORDER, yticklabels=CLASS_ORDER)
plt.xlabel("Predicted"); plt.ylabel("Actual"); plt.title("Confusion matrix (test, simulated)")
plt.tight_layout(); plt.savefig(MODEL_DIR / "confusion_matrix.png", dpi=120); plt.close()

# 10. Feature importance: built-in (impurity) and permutation on unseen data
names = list(model.named_steps["prep"].get_feature_names_out())
imp = pd.Series(model.named_steps["rf"].feature_importances_, index=names).sort_values()
perm = permutation_importance(model, X_test, y_test, n_repeats=10, random_state=42,
                              scoring="f1_macro", n_jobs=-1)
perm_s = pd.Series(perm.importances_mean, index=FEATURES).sort_values()
print("\nPermutation importance (drop in macro-F1 when shuffled):")
print(perm_s.sort_values(ascending=False).round(4))
fig, ax = plt.subplots(1, 2, figsize=(12, 5))
imp.plot.barh(ax=ax[0], title="Built-in importance"); perm_s.plot.barh(ax=ax[1], title="Permutation importance")
plt.tight_layout(); plt.savefig(MODEL_DIR / "feature_importance.png", dpi=120); plt.close()

# 11. Save model (pipeline includes the encoder) + metrics
joblib.dump(model, MODEL_DIR / "employee_activity_model.pkl")
metrics = dict(data_source="SIMULATED", accuracy=round(accuracy_score(y_test, pred), 4),
               macro_f1=round(float(np.mean(f)), 4), per_class=per_class,
               confusion_matrix=dict(labels=CLASS_ORDER, matrix=cm.tolist()),
               permutation_importance=perm_s.round(4).to_dict(),
               n_train=len(X_train), n_test=len(X_test),
               warning="Trained and tested on simulated data; does not prove real-world performance.")
(MODEL_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2))
print("\nSaved model + metrics to models/")
