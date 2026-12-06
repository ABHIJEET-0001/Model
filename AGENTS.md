# AGENTS.md - READ THIS FIRST (rules for any AI coding tool)

Project: petrol-pump employee geofence + attendance system (Python, scikit-learn, FastAPI). All data is SIMULATED.
Owner is a beginner. Keep everything simple, explain in plain English, and keep answers short.

## 1. Permission rules (MOST IMPORTANT)
- Do NOT run ANY command (terminal, install, train, start server, delete, move, rename) without asking the owner first.
  Show the exact command, say why, and wait for "yes".
- Reading the files listed in section 5 is fine. Before reading anything else, say which file and why.
- Do NOT create, edit, move or delete any file until the owner agrees to your plan.
- Never install packages without asking.

## 2. GitHub and online rules
- Do NOT use git or GitHub at all: no init, commit, push, pull, branch, remote, fork, `gh` commands, or uploading code to any website or service.
- Do NOT send project code or data to any outside service.
- If asked to "save" or "back up", only suggest a local copy and ask first.

## 3. Protected files
NEVER change (ask the owner to do it, or get explicit permission naming the file):
- `data/employee_activity_dataset.csv`, `data/warning_store.json`
- everything in `models/` (`.pkl`, `metrics.json`, `archive/`, `retrain_log.csv`)

ASK FIRST (changes can break the model or the rules):
- `src/preprocessing.py` (changing features makes the saved model unusable until retrained)
- `src/warning_manager.py` (the Policy values and warning/absence rules are company policy)
- `src/geofencing.py`, `src/prediction.py`
- `train_model.py`, `retrain.py`, `src/data_generation.py`, `requirements.txt`, `.gitignore`

SAFE TO EDIT after the owner approves your plan: `api/dashboard.html`, `api/main.py`, `README.md`, `predict.py`.

## 4. Business rules (never break these)
- The ML model NEVER marks absent by itself. It only predicts NORMAL / WARNING / VIOLATION. Rules in `warning_manager.py` decide warnings and absence.
- Weak GPS (> 50 m accuracy) or low confidence (< 0.6) is never counted as a violation.
- One continuous incident = one warning only. No duplicates.
- Authorised breaks and manager exceptions are never penalised.
- Admin/manager actions need the manager key and are logged with time and name. Never delete history; mark old records superseded.
- Employee ID is NOT a model feature. Keep train/test split by employee.
- Keep data labelled `SIMULATED`. Never present simulated results as real-world proof.
- Never say the model was trained or tests passed unless the command really ran and you saw the output.
- Never hardcode secrets. Manager key comes from env var `MANAGER_KEY` (default `manager123` is for demo only).

- DEFAULT MODE IS SIMPLE RULES (no ML): 5+ min outside = warning, 2 warnings then next violation = absent. ML runs only if env `USE_ML=1`. Do not turn ML on or remove it without asking.

## 5. Project map (use this instead of scanning the project)
Run location: the INNER project folder (the one containing `train_model.py`). Windows + PowerShell.

| File | Purpose | Key things |
|---|---|---|
| `src/data_generation.py` | makes simulated CSV | `generate()`, `make_pumps`, `make_employees` |
| `src/preprocessing.py` | feature lists, encoder | `FEATURES`, `NUMERIC_FEATURES`, `CATEGORICAL_FEATURES=["shift_type"]`, `TARGET="label"`, `CLASS_ORDER`, `build_preprocessor()` |
| `src/geofencing.py` | GPS maths | `haversine_m`, `destination_point`, `is_inside_geofence` |
| `src/prediction.py` | model prediction | `predict_activity(dict)`, `build_features` (fills defaults), `recommended_action` |
| `src/warning_manager.py` | rules + storage in `data/warning_store.json` | `Policy`, `WarningManager`: `process_event`, `grant_break`, `submit_explanation`, `manager_review`, `set_attendance_manual`, `mark_present`, `get_warnings`, `get_attendance`, `pending_reviews` |
| `api/main.py` | FastAPI app | endpoints below; demo registry = first 30 employees from the CSV; in-memory `STATE` per employee |
| `api/dashboard.html` | one-file dashboard (HTML+JS) | calls the API; manager key box id `key` |
| `train_model.py` | train + evaluate + save | GroupShuffleSplit by `employee_id`, RandomForest (300 trees, balanced), saves `.pkl` + `metrics.json` |
| `retrain.py` | safe retrain | replaces model only if macro-F1 is not worse; backs up old model |
| `predict.py` | CLI demo | 5 scenarios or `--file x.json` |

Model: 13 inputs = 12 numeric (distance, radius, distance_outside, minutes_outside, previous_warning_count, previous_violation_count, gps_accuracy, shift_duration, attendance_history, outside_frequency, time_of_day, day_of_week) + `shift_type`. Classes: NORMAL, WARNING, VIOLATION.
Last real run (simulated data): accuracy 0.87, macro-F1 0.775, VIOLATION recall 0.824.

Policy defaults: absent_policy="auto", warnings_before_absent=2, max_gps_accuracy_m=50, min_confidence=0.6, min_outside_minutes=5.

Endpoints: POST /predict, POST /employee/location, GET /employee/{id}/warnings, GET /employee/{id}/attendance, POST /employee/{id}/explanation, GET /model/metrics, GET /dashboard/summary, GET /.
Manager-key endpoints (header `X-Manager-Key`): POST /employee/{id}/review, POST /employee/{id}/attendance, POST /employee/{id}/break, POST /demo/reset.

Commands the OWNER runs (you must ask before running any):
`python -m src.data_generation` | `python train_model.py` | `python retrain.py` | `python predict.py` | `python -m uvicorn api.main:app --reload` (use `python -m`, plain `uvicorn` is not found on this PC).

## 6. Save tokens
- Read only the file(s) the task needs, using the map above. Do not read the whole project.
- NEVER open or print `employee_activity_dataset.csv`, `warning_store.json` or `.pkl` files. If you need the CSV columns, use the feature list above.
- Do not re-run training or tests unless the owner asks.
- Do not paste whole files back. Show only the changed lines and name the file.
- Do not repeat explanations that are already in README.md.

## 7. How to work
1. State your plan in 3-5 lines and wait for approval.
2. Make the smallest change that works. Beginner-friendly code with short comments.
3. After the change, list: files changed, what changed, and the command the owner should run to test it.
4. Not built yet: admin accounts/login, analysis notebook, selfie verification, real employee registration.
