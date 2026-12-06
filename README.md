# Petrol Pump Employee Attendance and Geofencing Monitor

A small machine-learning project that watches employee GPS locations at petrol pumps, decides whether an employee left the work area without permission, gives warnings, and records attendance.

> **IMPORTANT: All data in this project is SIMULATED (made up by a program).**
> No real employee data is used. The model scores below do NOT prove how it will work in real life.
> Retrain on real, manager-checked data before you rely on it.

---

## 1. What does it do? (in simple words)

1. Every petrol pump has a location (latitude, longitude) and an allowed radius, for example 50 metres.
2. The employee's phone sends GPS coordinates. The system measures the distance from the pump.
3. The **ML model** looks at the situation (distance, how long outside, past warnings, GPS quality and more) and says: **NORMAL**, **WARNING** or **VIOLATION**, with a confidence number.
4. The **warning rules** (normal code, not ML) decide what happens next:
   - 1st confirmed violation: **Warning 1**
   - 2nd confirmed violation: **Warning 2**
   - Next confirmed violation: **marked ABSENT** (or sent to a manager, depending on the policy setting)
5. A manager or admin can approve exceptions, reverse an absence, or mark Present/Absent by hand.

**Why the model does not mark absent directly:** absence affects salary. A model can be wrong, so the model only says "this looks like a violation". Fixed rules and managers make the final decision.

**Safety rules built in:**
- Weak GPS signal or low model confidence is never counted as a violation.
- Short exits (under 5 minutes) are not counted.
- Authorised breaks are skipped.
- One continuous incident gives only ONE warning (no duplicates).
- Every warning, absence and admin change is saved with a time and an incident ID.

### Simple mode (default)
By default the system uses **simple rules only, no machine learning**:
- Outside the allowed area for **5 minutes or more** (in a row) = Warning
- After **2 warnings**, the next time = **ABSENT**
- Weak GPS readings, authorised breaks and manager exceptions are never counted

The ML model is still in the project but switched off. To switch it on, set `USE_ML=1` before starting the server (PowerShell: `$env:USE_ML="1"`).

---

## 2. Project folders and files

```
petrol-pump-employee-ml/
├── data/
│   ├── employee_activity_dataset.csv   simulated training data (6,000 rows)
│   └── warning_store.json              warnings and attendance (created when you run the app)
├── models/
│   ├── employee_activity_model.pkl     the trained model
│   ├── metrics.json                    model scores
│   ├── confusion_matrix.png, feature_importance.png
│   └── archive/, retrain_log.csv       backups and log made by retrain.py
├── notebooks/                          (analysis notebook not created yet)
├── src/
│   ├── data_generation.py              makes the simulated dataset
│   ├── preprocessing.py                which columns the model uses
│   ├── geofencing.py                   distance calculation
│   ├── prediction.py                   loads the model and predicts
│   └── warning_manager.py              warning, absence and attendance rules
├── api/
│   ├── main.py                         FastAPI backend
│   └── dashboard.html                  the dashboard page
├── train_model.py                      trains and tests the model
├── retrain.py                          retrains safely (keeps the old model if the new one is worse)
├── predict.py                          try predictions from the terminal
├── requirements.txt
├── README.md                           this file
├── AGENTS.md / CLAUDE.md               rules for AI coding tools (see section 9)
└── .gitignore
```

---

## 3. One-time setup (Windows)

1. Install **Python 3.10 or newer** from python.org. Tick **"Add Python to PATH"**.
2. Open the project folder in VS Code (or any terminal).
3. **Always check that your terminal is inside the inner folder** that contains `train_model.py`. The prompt should end like `...\petrol-pump-employee-ml\petrol-pump-employee-ml>`. If not, use `cd petrol-pump-employee-ml`.
4. Install the libraries:
   ```
   pip install -r requirements.txt
   ```

---

## 4. Commands to run

Run these from the project folder, in this order the first time.

| Step | Command | What it does |
|---|---|---|
| 1 | `python -m src.data_generation` | Creates the simulated dataset |
| 2 | `python train_model.py` | Trains and tests the model, saves it in `models/` |
| 3 | `python predict.py` | Tries 5 example employees |
| 4 | `python -m uvicorn api.main:app --reload` | Starts the backend and dashboard |
| 5 | Open **http://127.0.0.1:8000/** | The dashboard |
| 6 | Open **http://127.0.0.1:8000/docs** | API documentation, test any endpoint |

Stop the server with **Ctrl + C**.

> Use `python -m uvicorn ...`, not just `uvicorn ...`. On many Windows computers the plain `uvicorn` command is not found.

**Retrain later:** `python retrain.py` (or `python retrain.py --data data/your_file.csv`). It trains a new model, compares it with the current one on unseen employees, and only replaces the current model if the new one is at least as good. The old model is backed up in `models/archive/`.

---

## 5. Using the dashboard

- **Top cards:** total employees, inside, outside, Warning 1, Warning 2, absent, awaiting review.
- **Employees table:** a coloured dot (green = normal, yellow = warning/watching, red = needs manager review), pump, inside/outside, distance, minutes outside, number of warnings, attendance, last action. A `-` means no location has been received yet.
- **Click an employee row** to see their attendance and warning history, and the admin buttons **Mark Present / Mark Absent**.
- **Simulator (right side):** pick an employee (or **All employees (all 30)** to test everyone at once), type a distance in metres, press **Send location**. The **+2 min / +10 min / +30 min** buttons move a fake clock forward so you can test without waiting.
- **Demo 1 employee button:** replays Warning 1, Warning 2 and ABSENT for one employee without affecting the rest.
- **Demo all 30 (realistic mix) / Reset demo buttons:** resets cleanly and populates all 30 employees (22 Inside, 4 Warning 1, 2 Warning 2, 2 ABSENT), or clears demo data using the Manager key.
- **Awaiting manager review:** shows flagged or absent incidents. Click **Approve exception** (cancels the warning/absence) or **Uphold**.
- **Manager key:** admin actions need a key. The default is `manager123`. **Change it** before real use. In PowerShell, set it before starting the server:
  ```
  $env:MANAGER_KEY="your-own-secret-key"
  ```
  then type the same key into the Manager key box on the dashboard.

---

## 6. API endpoints

| Method | Address | Who | Purpose |
|---|---|---|---|
| POST | `/predict` | anyone | ML prediction for one activity |
| POST | `/employee/location` | anyone | Send GPS location, get distance, prediction and decision |
| POST | `/employee/camera` | anyone | Send CCTV camera presence check + optional snapshot |
| GET | `/camera/snapshot/{id}` | anyone | View saved CCTV snapshot for an incident |
| GET | `/employee/{id}/warnings` | anyone | Warning and incident history |
| GET | `/employee/{id}/attendance` | anyone | Attendance records |
| POST | `/employee/{id}/explanation` | anyone | Employee explains an incident |
| POST | `/employee/{id}/review` | manager key | Approve exception or uphold an incident |
| POST | `/employee/{id}/attendance` | manager key | Admin marks Present or Absent for a date |
| POST | `/employee/{id}/break` | manager key | Authorise a temporary break |
| GET | `/model/metrics` | anyone | Model scores |
| GET | `/dashboard/summary` | anyone | Data for the dashboard |
| POST | `/demo/reset` | manager key | Clears all demo warnings and attendance |

Manager endpoints need the header `X-Manager-Key: <your key>`.

---

## 7. About the model

- **Type:** Random Forest Classifier (scikit-learn), in a pipeline with its encoder.
- **Classes:** NORMAL, WARNING, VIOLATION.
- **Inputs (13):** distance from station, allowed radius, distance outside the radius, minutes outside, previous warnings, previous violations, GPS accuracy, shift duration, attendance history, how often the employee was outside before, time of day, day of week, shift type.
- **Not used as inputs:** employee ID, pump ID, coordinates.
- **Training data:** 6,000 simulated records with GPS errors, authorised breaks, near-boundary exits and repeat offenders. About 3% of labels are deliberately noisy.
- **Fair testing:** the test set contains employees the model never saw during training.

**Results on simulated test data (44 unseen employees):**

| Class | Precision | Recall | F1 |
|---|---|---|---|
| NORMAL | 0.979 | 0.892 | 0.933 |
| WARNING | 0.513 | 0.760 | 0.613 |
| VIOLATION | 0.737 | 0.824 | 0.778 |

Accuracy 0.87, macro F1 0.775. For VIOLATION: 1.9% of non-violations were wrongly flagged, and 17.7% of real violations were missed.

**What matters most to the model:** time spent outside by a large margin, then distance outside, distance from the pump, previous warnings and attendance history.

**Limits:** WARNING is the weakest class. The data is simulated, so these numbers only show that the code works.

---

## 8. Settings you can change

In `src/warning_manager.py`, class `Policy`:

| Setting | Default | Meaning |
|---|---|---|
| `absent_policy` | `"auto"` | `"auto"` marks absent automatically after the warnings. `"manager_review"` sends it to a manager first |
| `warnings_before_absent` | 2 | Warnings given before absence |
| `max_gps_accuracy_m` | 50 | GPS readings worse than this are ignored |
| `min_confidence` | 0.6 | Predictions less sure than this need a human check |
| `min_outside_minutes` | 5 | Shorter exits are ignored |

---

## 9. Using AI coding tools safely

The file **`AGENTS.md`** (and `CLAUDE.md`, which points to it) tells any AI tool the project rules: ask before running commands, never touch GitHub, which files are protected, and a short project map so the tool does not have to read everything. Ask your AI tool to read `AGENTS.md` first.

---

## 10. Common problems

| Problem | Fix |
|---|---|
| `uvicorn is not recognized` | Use `python -m uvicorn api.main:app --reload` |
| `No module named 'src'` or `'api'` | Your terminal is in the wrong folder. Go into the inner folder that has `train_model.py` |
| `can't open file ... retrain.py` | The file is in the wrong folder, or not saved. Put it next to `train_model.py` and press Ctrl + S |
| Dashboard looks old | Press Ctrl + F5 |
| Model not found | Run `python train_model.py` |
| Nothing prints when you run a script | The file is empty or unsaved. Save it with Ctrl + S |

---

## 11. Moving to real use

1. Run the system in "shadow mode" for 1 to 2 months. Collect data, but do not punish anyone based on the model.
2. Have managers label each incident (normal, warning, violation).
3. Save the labelled data as a CSV with the same columns as the simulated one, with `data_source` set to `REAL`.
4. Run `python retrain.py --data data/your_real_file.csv` and compare the scores.
5. Replace the shared manager key with proper admin accounts and logins.
6. Replace the demo employee list with your real employees and pumps.
7. Check labour law and company policy on location tracking and automatic attendance decisions, and tell employees clearly what is tracked.

---

## 12. Not finished yet

- Admin accounts with separate logins (only one shared key now)
- Exploratory analysis notebook (`notebooks/exploratory_analysis.ipynb`)
- Selfie or photo verification for flagged employees (a browser webcam + simulated CCTV camera panel is now built in; real `rtsp://` CCTV stream integration is not connected yet)
- Real employee and pump registration (the demo uses 30 simulated employees)
