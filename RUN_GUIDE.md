# FuelFlux + Employee Monitoring — Complete Project & Run Guide (Windows PowerShell)

## 1. Project Architecture

This workspace combines three applications:

| Component | Folder | Port | Role |
|---|---|---|---|
| **Employee Monitoring Service** | `petrol-pump-employee-ml` | `8000` | FastAPI geofence/rules/ML engine (`USE_ML=0` default simple rules; `USE_ML=1` optional RandomForest model). Stateless per-request evaluation. |
| **FuelFlux Main Backend** | `fuelflux_backendAnkit-main` | `8001` | FastAPI + MongoDB (Beanie ODM). Single source of truth for pumps, attendants, warnings, incidents, breaks, attendance, audit logs, and JWT/role auth. Calls `:8000` with timeout + local rule fallback. |
| **FuelFlux Web Frontend** | `fuelflux_web-2-main` | `3000` | Next.js `14.2.35` (App Router, React 18, TypeScript, Tailwind CSS, Axios). Includes `/dashboard/monitoring` (`Employee Monitor`). |

> Note: Keep `fuelflux_backendAnkit-main/main.py` as the backend entrypoint (not the older nested `fuelflux_backendAnkit-main/backend/` folder).

---

## 2. Prerequisites & Requirements

- **Python** (`3.11+` / `3.14` installed at `C:\Python314`)
- **Node.js** (`18+` / `20+`) and `npm`
- **MongoDB** running locally on `mongodb://localhost:27017` (in `ENVIRONMENT=development`, `src/core/database.py` falls back to an in-memory mock DB if local MongoDB is stopped, though real persistence requires MongoDB)

### Package Requirements
- **`petrol-pump-employee-ml/requirements.txt`**: `pandas`, `numpy`, `scikit-learn`, `matplotlib`, `seaborn`, `joblib`, `fastapi`, `uvicorn`
- **`fuelflux_backendAnkit-main/requirements.txt`**: `fastapi>=0.115.0`, `uvicorn[standard]>=0.30.0`, `pydantic>=2.9.2`, `pydantic_settings`, `motor>=3.3.0`, `beanie==1.29.0`, `pymongo>=4.6.0`, `python-jose[cryptography]==3.3.0`, `passlib[bcrypt]==1.7.4`, `bcrypt`, `python-dotenv==1.0.1`, `structlog==24.4.0`, `slowapi==0.1.9`, `httpx==0.27.0`, `apscheduler`, `python-multipart`, `razorpay`, `twilio`, `openpyxl`, `reportlab`, `easyocr`
- **`fuelflux_web-2-main/package.json`**: Next.js `14.2.35`, React `18`, Axios `1.17.0`, Zustand `5.0.13`, Tailwind CSS `3.4.19`, Lucide icons, Recharts

---

## 3. First-Time Installation (Windows PowerShell)

### A. Monitoring Service (`petrol-pump-employee-ml`)
```powershell
cd c:\Users\Abhijeet\Downloads\FuelFlux_v2\petrol-pump-employee-ml
python -m pip install -r requirements.txt
```

### B. Main Backend (`fuelflux_backendAnkit-main`)
Option 1 — Full install (includes `easyocr` / PyTorch, large download):
```powershell
cd c:\Users\Abhijeet\Downloads\FuelFlux_v2\fuelflux_backendAnkit-main
.\backend\.venv\Scripts\pip.exe install -r requirements.txt
```

Option 2 — Fast install (everything except `easyocr`, plus test packages):
```powershell
cd c:\Users\Abhijeet\Downloads\FuelFlux_v2\fuelflux_backendAnkit-main
Get-Content requirements.txt | Where-Object { $_ -notmatch 'easyocr' } | ForEach-Object { if ($_ -and -not $_.StartsWith('#')) { .\backend\.venv\Scripts\pip.exe install $_ } }
.\backend\.venv\Scripts\pip.exe install pytest pytest-asyncio mongomock-motor
```

### C. Frontend (`fuelflux_web-2-main`)
```powershell
cd c:\Users\Abhijeet\Downloads\FuelFlux_v2\fuelflux_web-2-main
npm install
```

---

## 4. Environment Configuration

Copy each `.env.example` file before running:

1. **`petrol-pump-employee-ml\.env`** (copy from `.env.example`):
```env
USE_ML=0
```
*(Set `USE_ML=1` only if you want optional ML predictions instead of default simple rules.)*

2. **`fuelflux_backendAnkit-main\.env`** (copy from `.env.example`):
```env
ENVIRONMENT=development
ENABLE_DEV_SEED=true
MONGODB_URL=mongodb://localhost:27017
MONGODB_DB_NAME=fuelflux
SECRET_KEY=replace-with-a-random-32-plus-char-secret
MONITORING_SERVICE_URL=http://127.0.0.1:8000
MONITORING_TIMEOUT_SECONDS=3.0
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
```

3. **`fuelflux_web-2-main\.env.local`** (copy from `.env.example`):
```env
NEXT_PUBLIC_API_URL=http://127.0.0.1:8001/api/v1
NEXT_PUBLIC_BACKEND_URL=http://127.0.0.1:8001
```

---

## 5. Running the Full Project (3 PowerShell Terminals)

**Terminal 1 — Monitoring Service (Port 8000):**
```powershell
cd c:\Users\Abhijeet\Downloads\FuelFlux_v2\petrol-pump-employee-ml
python -m uvicorn api.main:app --port 8000 --reload
```

**Terminal 2 — FuelFlux Main Backend (Port 8001):**
```powershell
cd c:\Users\Abhijeet\Downloads\FuelFlux_v2\fuelflux_backendAnkit-main
.\backend\.venv\Scripts\python.exe -m uvicorn main:app --port 8001 --reload
```

**Terminal 3 — FuelFlux Frontend (Port 3000):**
```powershell
cd c:\Users\Abhijeet\Downloads\FuelFlux_v2\fuelflux_web-2-main
npm run dev
```

Open: `http://localhost:3000/dashboard/monitoring`

---

## 6. Monitoring Business Rules & Key Endpoints

- **5-minute rule:** Outside the pump's `allowed_geofence_radius` (default `50 m`) for `< 5` minutes -> `watching` (no warning); `5+` minutes -> `Warning`.
- **2 warnings -> ABSENT:** 1st continuous exit >= 5 min = Warning 1; 2nd exit = Warning 2; 3rd exit = `ABSENT`. One continuous exit never issues duplicate warnings.
- **Exclusions:** GPS accuracy `> 50 m` (`unreliable_ignored`), active authorised breaks, and approved manager exceptions are never counted.
- **Audit trail:** Manager exception approvals reverse warnings and `ABSENT` records (`REVERSED_BY_MANAGER`). Admins can mark `Present`/`Absent` for any date; older `AttendanceRecord` rows are marked `superseded=True` and preserved alongside `AuditLog` entries.

### Main Backend Endpoints (`/api/v1/monitoring`)
- `GET /monitoring/summary` — Live employee status, KPIs, pending reviews (`pump_owner` / `admin`)
- `POST /monitoring/location` — Process GPS/distance ping (`pump_owner` / `admin`)
- `POST /monitoring/my-location` — Attendant self GPS ping (`attendant` token)
- `GET /monitoring/employee/{attendant_id}/warnings` — Warnings & incident history
- `GET /monitoring/employee/{attendant_id}/attendance` — Attendance & superseded audit history
- `POST /monitoring/employee/{attendant_id}/review` — `approve_exception` or `uphold` (`pump_owner` / `admin`)
- `POST /monitoring/employee/{attendant_id}/break` — Grant authorised break (`pump_owner` / `admin`)
- `POST /monitoring/admin/attendance/{attendant_id}` — Mark `Present` / `Absent` for any date (`admin` / `superadmin` only)

---

## 7. Verification & Test Checklist

1. **Automated backend tests** (after backend requirements are installed):
```powershell
cd c:\Users\Abhijeet\Downloads\FuelFlux_v2\fuelflux_backendAnkit-main
.\backend\.venv\Scripts\python.exe -m pytest tests/test_monitoring.py -v
```
2. **Service health check**:
   Open `http://127.0.0.1:8000/health` -> should return `{"status": "healthy", "mode": "SIMPLE_RULES", ...}`.
3. **Backend health check**:
   Open `http://127.0.0.1:8001/health` -> should return `{"status": "healthy", ...}`.
4. **Frontend UI checks** (`http://localhost:3000/dashboard/monitoring`):
   - Verify status badge shows `ML Service Online (:8000)`.
   - Send ping with `gps_accuracy = 80` -> ignored (`GPS weak (> 50 m) - not counted`).
   - Send outside pings spanning `5+` minutes -> `Warning 1`, repeat inside same exit -> no duplicate warning.
   - Trigger Warning 2 then a 3rd `5+` min exit -> employee marked `ABSENT`.
   - Click `Approve Exception` in Review Queue -> warning reversed and attendance becomes `Present (Reversed)`.
   - Stop Terminal 1 (`:8000`) and send a location ping -> status switches to `Local Fallback Active` and app continues working.
   - Sign in as `admin` -> test Admin Attendance Override for a past date and verify superseded row appears in Attendance Audit Trail.
