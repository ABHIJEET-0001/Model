from collections import defaultdict
import calendar
import csv
import io
from datetime import date, datetime, timedelta, timezone
from typing import Any, List, Optional
from zoneinfo import ZoneInfo

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
import structlog

from src.core.dependencies import require_role, verify_pump_ownership
from src.core.feature_gate import enforce_pump_feature
from src.core.config import settings
from src.core.feature_availability import require_hydrotesting_launch
from src.db.models.attendance import AttendanceRecord
from src.db.models.attendant import Attendant
from src.db.models.compliance import ComplianceDocument
from src.db.models.hydrotesting import (
    CngAsset,
    CngVehicle,
    HydrotestRecord,
    HydrotestVerification,
)
from src.db.models.pump import Pump
from src.db.models.salary import SalarySlip
from src.db.models.sales import SaleLog
from src.db.models.tank import Tank
from src.db.models.transaction import Transaction
from src.db.models.udhaar import UdhaarCustomer, UdhaarTransaction, UdhaarVehicle
from src.db.models.user import User
from src.services.hydrotesting_domain import asset_status

log = structlog.get_logger()
router = APIRouter(prefix="/reports", tags=["reports"])

IST = ZoneInfo("Asia/Kolkata")


def _as_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


async def _get_owned_pump(pump_id: str, current_user: User) -> Pump:
    pump = await verify_pump_ownership(pump_id, current_user)
    await enforce_pump_feature(pump.id, "analytics", current_user)
    return pump


def get_date_range_bounds(
    date_range: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
) -> tuple[datetime, datetime]:
    """Compute UTC-naive query bounds aligned cleanly to IST (Asia/Kolkata) calendar days."""
    now_ist = datetime.now(IST)
    today_ist = datetime(now_ist.year, now_ist.month, now_ist.day, tzinfo=IST)

    if date_range == "today":
        start_ist = today_ist
        end_ist = today_ist + timedelta(days=1)
    elif date_range == "30days":
        start_ist = today_ist - timedelta(days=29)
        end_ist = today_ist + timedelta(days=1)
    elif date_range == "mtd":
        start_ist = datetime(now_ist.year, now_ist.month, 1, tzinfo=IST)
        end_ist = today_ist + timedelta(days=1)
    elif date_range == "custom" and from_date and to_date:
        try:
            d1 = datetime.strptime(from_date, "%Y-%m-%d").replace(tzinfo=IST)
            d2 = datetime.strptime(to_date, "%Y-%m-%d").replace(tzinfo=IST) + timedelta(days=1)
            start_ist, end_ist = d1, d2
        except ValueError:
            start_ist = today_ist - timedelta(days=6)
            end_ist = today_ist + timedelta(days=1)
    else:
        # Default: last 7 days
        start_ist = today_ist - timedelta(days=6)
        end_ist = today_ist + timedelta(days=1)

    return _as_utc_naive(start_ist), _as_utc_naive(end_ist)


async def _collect_sales_entries(
    pump_id: PydanticObjectId,
    start_utc: datetime,
    end_utc: datetime,
) -> List[dict[str, Any]]:
    """Aggregate normalized station sales across SaleLog and nozzle Transaction events."""
    sale_logs = await SaleLog.find(
        SaleLog.pump_id == pump_id,
        SaleLog.is_deleted == False,
        SaleLog.timestamp >= start_utc,
        SaleLog.timestamp < end_utc,
    ).to_list()

    txns = await Transaction.find(
        Transaction.pump_id == pump_id,
        Transaction.event_type == "nozzle_sale",
        Transaction.timestamp >= start_utc,
        Transaction.timestamp < end_utc,
    ).to_list()

    entries: List[dict[str, Any]] = []
    for s in sale_logs:
        mode = s.payment_mode.value if hasattr(s.payment_mode, "value") else str(s.payment_mode or "cash")
        entries.append(
            {
                "id": str(s.id),
                "timestamp": _as_utc_naive(s.timestamp) if s.timestamp else None,
                "payment_mode": mode.lower(),
                "vehicle_number": s.vehicle_number or "N/A",
                "quantity": float(s.quantity or 0.0),
                "amount": float(s.amount or 0.0),
                "item_name": s.item_name or "Fuel",
                "attendant_id": str(s.attendant_id) if s.attendant_id else None,
            }
        )

    for t in txns:
        entries.append(
            {
                "id": str(t.id),
                "timestamp": _as_utc_naive(t.timestamp) if t.timestamp else None,
                "payment_mode": str(t.payment_mode or "cash").lower(),
                "vehicle_number": t.vehicle_plate or "N/A",
                "quantity": float(t.volume or 0.0),
                "amount": float(t.amount or 0.0),
                "item_name": t.category or "Fuel",
                "attendant_id": str(t.attendant_id) if t.attendant_id else None,
            }
        )

    entries.sort(key=lambda x: x["timestamp"] or datetime.min, reverse=True)
    return entries


async def _get_hydrotesting_overview(pump_id: PydanticObjectId) -> dict[str, Any]:
    """Compute real hydrotesting fleet & compliance counts from MongoDB."""
    vehicles = await CngVehicle.find(CngVehicle.pump_id == pump_id, CngVehicle.active == True).to_list()
    assets = await CngAsset.find(CngAsset.pump_id == pump_id, CngAsset.active == True).to_list()
    records = await HydrotestRecord.find(HydrotestRecord.pump_id == pump_id).sort("-test_date").to_list()
    verifications = await HydrotestVerification.find(HydrotestVerification.pump_id == pump_id).to_list()

    latest_by_asset: dict[str, HydrotestRecord] = {}
    for rec in records:
        aid = str(rec.asset_id)
        if aid not in latest_by_asset:
            latest_by_asset[aid] = rec

    valid_count = 0
    due_soon_count = 0
    expired_or_failed = 0
    no_record = 0

    for ast in assets:
        rec = latest_by_asset.get(str(ast.id))
        if not rec:
            no_record += 1
            continue
        st = asset_status({"result": rec.result, "next_due_date": rec.next_due_date})
        if st == "VALID":
            valid_count += 1
        elif st == "DUE_SOON":
            due_soon_count += 1
        elif st in {"EXPIRED", "FAILED"}:
            expired_or_failed += 1
        else:
            no_record += 1

    allowed_vers = sum(1 for v in verifications if v.decision == "DISPENSING_ALLOWED")
    blocked_vers = len(verifications) - allowed_vers

    return {
        "total_vehicles": len(vehicles),
        "total_cylinders": len(assets),
        "compliant_cylinders": valid_count,
        "due_soon_cylinders": due_soon_count,
        "expired_or_failed": expired_or_failed,
        "pending_or_no_record": no_record,
        "total_verifications": len(verifications),
        "allowed_verifications": allowed_vers,
        "blocked_verifications": blocked_vers,
    }


@router.get("/daily")
async def daily_report(
    pump_id: str,
    date: Optional[str] = None,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    """Real Daily Sales Report filtered to a specific IST calendar day."""
    pump = await _get_owned_pump(pump_id, current_user)

    if date:
        try:
            day_ist = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=IST)
        except ValueError:
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    else:
        now_ist = datetime.now(IST)
        day_ist = datetime(now_ist.year, now_ist.month, now_ist.day, tzinfo=IST)

    start_utc = _as_utc_naive(day_ist)
    end_utc = _as_utc_naive(day_ist + timedelta(days=1))

    entries = await _collect_sales_entries(pump.id, start_utc, end_utc)

    attendants = await Attendant.find(Attendant.pump_id == pump.id).to_list()
    att_map = {str(a.id): a.name for a in attendants}
    att_stats = defaultdict(lambda: {"sold_liters": 0.0, "total_amount": 0.0, "sales_count": 0})
    hour_stats = defaultdict(lambda: {"sales": 0, "revenue": 0.0, "volume": 0.0})

    for item in entries:
        aid = item.get("attendant_id")
        if aid:
            att_stats[aid]["sold_liters"] += item["quantity"]
            att_stats[aid]["total_amount"] += item["amount"]
            att_stats[aid]["sales_count"] += 1
        ts = item.get("timestamp")
        if ts:
            ts_ist = ts.replace(tzinfo=timezone.utc).astimezone(IST)
            hr = ts_ist.hour
            hour_stats[hr]["sales"] += 1
            hour_stats[hr]["revenue"] += item["amount"]
            hour_stats[hr]["volume"] += item["quantity"]

    top_attendants = [
        {
            "attendant_id": k,
            "name": att_map.get(k, f"Attendant #{k[-6:]}"),
            "sales_count": v["sales_count"],
            "sold_liters": round(v["sold_liters"], 2),
            "total_amount": round(v["total_amount"], 2),
        }
        for k, v in sorted(att_stats.items(), key=lambda kv: -kv[1]["total_amount"])[:5]
    ]

    peak_hours = [
        {
            "hour": f"{hr:02d}:00-{(hr + 1) % 24:02d}:00 IST",
            "sales": v["sales"],
            "volume": round(v["volume"], 2),
            "revenue": round(v["revenue"], 2),
        }
        for hr, v in sorted(hour_stats.items(), key=lambda kv: (-kv[1]["sales"], -kv[1]["revenue"]))[:3]
    ]

    return {
        "pump_id": str(pump.id),
        "pump_name": pump.name,
        "date": day_ist.date().isoformat(),
        "total_sales": len(entries),
        "total_volume": round(sum(e["quantity"] for e in entries), 2),
        "total_amount": round(sum(e["amount"] for e in entries), 2),
        "top_attendants": top_attendants,
        "peak_hours": peak_hours,
    }


@router.get("/monthly")
async def monthly_report(
    pump_id: str,
    month: Optional[int] = None,
    year: Optional[int] = None,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    """Real Monthly Summary Report aggregated from MongoDB (with pump ownership enforcement)."""
    pump = await _get_owned_pump(pump_id, current_user)
    now_ist = datetime.now(IST)
    target_year = year or now_ist.year
    target_month = month or now_ist.month
    if not (1 <= target_month <= 12):
        raise HTTPException(status_code=400, detail="month must be between 1 and 12")

    days_in_month = calendar.monthrange(target_year, target_month)[1]
    start_ist = datetime(target_year, target_month, 1, tzinfo=IST)
    end_ist = start_ist + timedelta(days=days_in_month)

    entries = await _collect_sales_entries(pump.id, _as_utc_naive(start_ist), _as_utc_naive(end_ist))

    payment_breakdown = defaultdict(float)
    daily_totals = defaultdict(lambda: {"amount": 0.0, "volume": 0.0, "transactions": 0})
    for e in entries:
        payment_breakdown[e["payment_mode"]] += e["amount"]
        if e["timestamp"]:
            day_key = e["timestamp"].replace(tzinfo=timezone.utc).astimezone(IST).strftime("%Y-%m-%d")
            daily_totals[day_key]["amount"] += e["amount"]
            daily_totals[day_key]["volume"] += e["volume"] if "volume" in e else e["quantity"]
            daily_totals[day_key]["transactions"] += 1

    return {
        "pump_id": str(pump.id),
        "pump_name": pump.name,
        "month": target_month,
        "year": target_year,
        "total_transactions": len(entries),
        "total_amount": round(sum(e["amount"] for e in entries), 2),
        "total_volume": round(sum(e["quantity"] for e in entries), 2),
        "payment_breakdown": {k: round(v, 2) for k, v in payment_breakdown.items()},
        "daily_totals": [
            {
                "date": d,
                "amount": round(vals["amount"], 2),
                "volume": round(vals["volume"], 2),
                "transactions": vals["transactions"],
            }
            for d, vals in sorted(daily_totals.items())
        ],
    }


@router.get("/summary")
async def reports_summary(
    pump_id: str,
    date_range: str = "7days",
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    """Get live Report Hub summary statistics including sales, inventory, Udhaar & Hydrotesting."""
    pump = await _get_owned_pump(pump_id, current_user)
    start_utc, end_utc = get_date_range_bounds(date_range, from_date, to_date)

    entries = await _collect_sales_entries(pump.id, start_utc, end_utc)
    total_sales = sum(e["amount"] for e in entries)
    total_volume = sum(e["quantity"] for e in entries)

    payment_map = defaultdict(lambda: {"total_amount": 0.0, "transaction_count": 0})
    for e in entries:
        mode = e["payment_mode"]
        payment_map[mode]["total_amount"] += e["amount"]
        payment_map[mode]["transaction_count"] += 1

    payment_modes = [
        {
            "payment_mode": k,
            "total_amount": round(v["total_amount"], 2),
            "transaction_count": v["transaction_count"],
        }
        for k, v in payment_map.items()
    ]

    tanks = await Tank.find(Tank.pump_id == pump.id).to_list()
    inventory_status = [
        {
            "tank_number": tk.tank_number,
            "fuel_type": tk.fuel_type,
            "capacity_liters": tk.capacity_liters,
            "current_level_liters": tk.current_level_liters,
            "percentage": round((tk.current_level_liters / tk.capacity_liters * 100), 2) if tk.capacity_liters > 0 else 0,
        }
        for tk in tanks
    ]

    trend_map: dict[str, dict[str, float]] = {}
    start_ist = start_utc.replace(tzinfo=timezone.utc).astimezone(IST)
    end_ist = end_utc.replace(tzinfo=timezone.utc).astimezone(IST)
    curr = datetime(start_ist.year, start_ist.month, start_ist.day, tzinfo=IST)
    while curr < end_ist:
        trend_map[curr.strftime("%Y-%m-%d")] = {"revenue": 0.0, "volume": 0.0}
        curr += timedelta(days=1)

    for e in entries:
        if e["timestamp"]:
            day_str = e["timestamp"].replace(tzinfo=timezone.utc).astimezone(IST).strftime("%Y-%m-%d")
            if day_str in trend_map:
                trend_map[day_str]["revenue"] += e["amount"]
                trend_map[day_str]["volume"] += e["quantity"]

    sales_trend = [
        {
            "date": k,
            "revenue": round(v["revenue"], 2),
            "volume": round(v["volume"], 2),
        }
        for k, v in sorted(trend_map.items())
    ]

    att_map = defaultdict(lambda: {"sold_liters": 0.0, "total_amount": 0.0})
    for e in entries:
        if e["attendant_id"]:
            att_map[e["attendant_id"]]["sold_liters"] += e["quantity"]
            att_map[e["attendant_id"]]["total_amount"] += e["amount"]

    all_attendants = await Attendant.find(Attendant.pump_id == pump.id).to_list()
    att_name_map = {str(a.id): a.name for a in all_attendants}

    top_attendants = [
        {
            "name": att_name_map.get(k, f"Attendant #{k[-6:]}"),
            "sold_liters": round(v["sold_liters"], 2),
            "total_amount": round(v["total_amount"], 2),
        }
        for k, v in sorted(att_map.items(), key=lambda item: -item[1]["total_amount"])[:5]
    ]

    udhaar_txns = await UdhaarTransaction.find(
        UdhaarTransaction.pump_id == pump.id,
        UdhaarTransaction.created_at >= start_utc,
        UdhaarTransaction.created_at < end_utc,
    ).to_list()

    udhaar_cust_map = defaultdict(lambda: {"volume": 0.0, "amount": 0.0})
    for ut in udhaar_txns:
        if ut.customer_id:
            udhaar_cust_map[str(ut.customer_id)]["volume"] += ut.quantity
            udhaar_cust_map[str(ut.customer_id)]["amount"] += ut.amount

    cust_ids = [PydanticObjectId(cid) for cid in udhaar_cust_map.keys()]
    customers = await UdhaarCustomer.find({"_id": {"$in": cust_ids}}).to_list() if cust_ids else []
    cust_name_map = {str(c.id): c.name for c in customers}

    udhaar_summary = [
        {
            "customer_name": cust_name_map.get(k, f"Corporate #{k[-6:]}"),
            "volume_liters": round(v["volume"], 2),
            "amount": round(v["amount"], 2),
        }
        for k, v in sorted(udhaar_cust_map.items(), key=lambda item: -item[1]["amount"])[:5]
    ]

    hydro_summary = await _get_hydrotesting_overview(pump.id) if settings.HYDROTESTING_LAUNCHED else None

    return {
        "status": "ok",
        "total_sales": round(total_sales, 2),
        "total_volume": round(total_volume, 2),
        "payment_modes": payment_modes,
        "inventory_status": inventory_status,
        "sales_trend": sales_trend,
        "top_attendants": top_attendants,
        "udhaar_summary": udhaar_summary,
        "hydrotesting_summary": hydro_summary,
    }


async def get_report_data(pump: Pump, report_type: str, start_utc: datetime, end_utc: datetime):
    if report_type == "hydrotesting":
        await require_hydrotesting_launch()
    headers: List[str] = []
    rows: List[List[Any]] = []

    if report_type == "sales":
        headers = ["Transaction ID", "Timestamp (IST)", "Payment Mode", "Vehicle Plate", "Volume (L)", "Amount (INR)", "Product", "Attendant"]
        entries = await _collect_sales_entries(pump.id, start_utc, end_utc)
        att_ids = [PydanticObjectId(e["attendant_id"]) for e in entries if e["attendant_id"]]
        attendants = await Attendant.find({"_id": {"$in": att_ids}}).to_list() if att_ids else []
        att_name_map = {str(a.id): a.name for a in attendants}

        for e in entries:
            ts_str = (
                e["timestamp"].replace(tzinfo=timezone.utc).astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")
                if e["timestamp"]
                else ""
            )
            rows.append([
                e["id"],
                ts_str,
                e["payment_mode"].upper(),
                e["vehicle_number"],
                round(e["quantity"], 2),
                round(e["amount"], 2),
                e["item_name"],
                att_name_map.get(e["attendant_id"], "Unassigned") if e["attendant_id"] else "Unassigned",
            ])

    elif report_type == "inventory":
        headers = ["Tank Number", "Fuel Type", "Capacity (L)", "Current Level (L)", "Filled (%)", "Temperature (C)", "Last Updated"]
        tanks = await Tank.find(Tank.pump_id == pump.id).to_list()
        for tk in tanks:
            pct = round((tk.current_level_liters / tk.capacity_liters * 100), 2) if tk.capacity_liters > 0 else 0
            rows.append([
                tk.tank_number,
                tk.fuel_type,
                tk.capacity_liters,
                tk.current_level_liters,
                pct,
                tk.temperature if tk.temperature is not None else "N/A",
                tk.last_updated.strftime("%Y-%m-%d %H:%M:%S") if tk.last_updated else "",
            ])

    elif report_type == "employees":
        headers = ["Attendant ID", "Name", "Phone", "Role", "Active", "Days Present", "Volume Sold (L)", "Sales Amount (INR)", "Latest Salary (INR)", "Salary Status"]
        attendants = await Attendant.find(Attendant.pump_id == pump.id).to_list()
        entries = await _collect_sales_entries(pump.id, start_utc, end_utc)

        att_vol = defaultdict(float)
        att_amt = defaultdict(float)
        for e in entries:
            if e["attendant_id"]:
                att_vol[e["attendant_id"]] += e["quantity"]
                att_amt[e["attendant_id"]] += e["amount"]

        start_date = start_utc.replace(tzinfo=timezone.utc).astimezone(IST).date()
        end_date = end_utc.replace(tzinfo=timezone.utc).astimezone(IST).date()
        attendance = await AttendanceRecord.find(
            AttendanceRecord.pump_id == pump.id,
            AttendanceRecord.date >= start_date,
            AttendanceRecord.date <= end_date,
        ).to_list()
        present_days = defaultdict(int)
        for att in attendance:
            if att.status in {"Present", "Late"}:
                present_days[str(att.attendant_id)] += 1

        slips = await SalarySlip.find(SalarySlip.pump_id == pump.id).sort("-year", "-month").to_list()
        latest_slip: dict[str, SalarySlip] = {}
        for sl in slips:
            aid = str(sl.attendant_id)
            if aid not in latest_slip:
                latest_slip[aid] = sl

        for a in attendants:
            aid = str(a.id)
            slip = latest_slip.get(aid)
            rows.append([
                aid,
                a.name,
                a.phone or "N/A",
                a.role or "Attendant",
                "Yes" if a.is_active else "No",
                present_days[aid],
                round(att_vol[aid], 2),
                round(att_amt[aid], 2),
                round(slip.net_salary, 2) if slip else 0.0,
                slip.payment_status.upper() if slip else "N/A",
            ])

    elif report_type in {"compliance", "hydrotesting"}:
        headers = ["Record / Cert ID", "Source", "Subject / Plate", "Asset / Doc Type", "Status", "Test / Issue Date", "Next Due / Expiry", "Auditor / Authority", "Remarks"]
        # Retain the Hydrotesting export implementation for launch; station compliance stays active.
        if settings.HYDROTESTING_LAUNCHED:
            vehicles = await CngVehicle.find(CngVehicle.pump_id == pump.id).to_list()
            v_map = {str(v.id): v.plate_number for v in vehicles}
            assets = await CngAsset.find(CngAsset.pump_id == pump.id).to_list()
            a_map = {str(a.id): a.asset_code for a in assets}

            records = await HydrotestRecord.find(HydrotestRecord.pump_id == pump.id).sort("-test_date").to_list()
            for r in records:
                computed = asset_status({"result": r.result, "next_due_date": r.next_due_date})
                rows.append([
                    r.certificate_reference or f"HYD-{str(r.id)[-6:].upper()}",
                    "CNG Hydrotest",
                    v_map.get(str(r.vehicle_id), "Unknown Vehicle"),
                    a_map.get(str(r.asset_id), "CNG Cylinder"),
                    f"{r.result} ({computed})",
                    r.test_date,
                    r.next_due_date,
                    r.performed_by,
                    r.notes or "-",
                ])

        if report_type == "hydrotesting":
            vers = await HydrotestVerification.find(HydrotestVerification.pump_id == pump.id).sort("-created_at").limit(100).to_list()
            for v in vers:
                rows.append([
                    f"CHK-{str(v.id)[-6:].upper()}",
                    f"Gate Scan ({v.source})",
                    v.vehicle_plate or v.normalized_plate or v.detected_plate,
                    "ALPR / Lookup",
                    v.decision,
                    v.created_at.strftime("%Y-%m-%d %H:%M") if v.created_at else "-",
                    "-",
                    "Automated Interlock",
                    v.explanation,
                ])
        else:
            docs = await ComplianceDocument.find(ComplianceDocument.pump_id == pump.id).sort("-expiry_date").to_list()
            for d in docs:
                rows.append([
                    d.certificate_number,
                    "Station Compliance",
                    pump.name,
                    d.doc_type_name,
                    d.status.upper(),
                    d.issue_date.strftime("%Y-%m-%d") if d.issue_date else "-",
                    d.expiry_date.strftime("%Y-%m-%d") if d.expiry_date else "-",
                    d.issuing_authority or "PESO / Statutory",
                    "Verified" if d.is_verified else "Pending Verification",
                ])

    elif report_type == "udhaar":
        headers = ["Transaction ID", "Customer Name", "Vehicle Plate", "Fuel Type", "Quantity (L)", "Amount (INR)", "Slip Number", "Date (IST)"]
        udhaar_txns = await UdhaarTransaction.find(
            UdhaarTransaction.pump_id == pump.id,
            UdhaarTransaction.created_at >= start_utc,
            UdhaarTransaction.created_at < end_utc,
        ).to_list()

        cust_ids = list({ut.customer_id for ut in udhaar_txns if ut.customer_id})
        veh_ids = list({ut.vehicle_id for ut in udhaar_txns if ut.vehicle_id})
        customers = await UdhaarCustomer.find({"_id": {"$in": cust_ids}}).to_list() if cust_ids else []
        vehicles = await UdhaarVehicle.find({"_id": {"$in": veh_ids}}).to_list() if veh_ids else []
        cust_name_map = {c.id: c.name for c in customers}
        veh_plate_map = {v.id: v.number_plate for v in vehicles}

        for ut in udhaar_txns:
            rows.append([
                str(ut.id),
                cust_name_map.get(ut.customer_id, "N/A"),
                veh_plate_map.get(ut.vehicle_id, str(ut.vehicle_id) if ut.vehicle_id else "N/A"),
                ut.item_name or "Fuel",
                ut.quantity,
                ut.amount,
                ut.slip_number or "N/A",
                ut.created_at.replace(tzinfo=timezone.utc).astimezone(IST).strftime("%Y-%m-%d %H:%M:%S") if ut.created_at else "",
            ])
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported report_type '{report_type}'")

    return headers, rows


@router.get("/export")
async def export_report(
    pump_id: str,
    report_type: str,
    date_range: str = "7days",
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    format: str = "csv",
    current_user: User = Depends(require_role(["pump_owner"])),
):
    """Export tabular data report dynamically in CSV, Excel (.xlsx), or PDF (.pdf)."""
    pump = await _get_owned_pump(pump_id, current_user)
    start_utc, end_utc = get_date_range_bounds(date_range, from_date, to_date)
    headers, rows = await get_report_data(pump, report_type, start_utc, end_utc)

    safe_name = "".join(c if c.isalnum() else "_" for c in pump.name.lower()).strip("_") or "station"
    filename = f"{safe_name}_{report_type}_{date_range}.{format}"

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(headers)
        for r in rows:
            writer.writerow(r)
        response_stream = io.BytesIO(output.getvalue().encode("utf-8"))
        return StreamingResponse(
            response_stream,
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename={filename}",
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    if format == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = report_type.capitalize()[:31]
        ws.append([f"{pump.name} - {report_type.upper()} REPORT ({date_range.upper()})"])
        ws.append([f"Period (UTC): {start_utc.strftime('%Y-%m-%d')} to {end_utc.strftime('%Y-%m-%d')}"])
        ws.append([])
        ws.append(headers)
        if not rows:
            ws.append(["No records found for selected period."])
        else:
            for r in rows:
                ws.append(r)

        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        return StreamingResponse(
            out,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename={filename}",
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    if format == "pdf":
        pdf_buffer = io.BytesIO()
        page_size = landscape(A4)
        doc = SimpleDocTemplate(pdf_buffer, pagesize=page_size, leftMargin=20, rightMargin=20, topMargin=24, bottomMargin=24)
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "TitleStyle",
            parent=styles["Heading1"],
            fontSize=15,
            leading=19,
            textColor=colors.HexColor("#f97316"),
            spaceAfter=6,
        )
        cell_style = ParagraphStyle("CellStyle", parent=styles["Normal"], fontSize=7.5, leading=9.5, textColor=colors.HexColor("#1e293b"))
        hdr_style = ParagraphStyle("HdrStyle", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.white, fontName="Helvetica-Bold")

        story = [
            Paragraph(f"{pump.name} — {report_type.upper()} REPORT", title_style),
            Paragraph(f"Range: {date_range.upper()} ({start_utc.strftime('%Y-%m-%d')} to {end_utc.strftime('%Y-%m-%d')}) · Rows: {len(rows)}", styles["Normal"]),
            Spacer(1, 12),
        ]

        table_rows = [[Paragraph(str(h), hdr_style) for h in headers]]
        if not rows:
            empty_row = ["No records found for selected period."] + [""] * (len(headers) - 1)
            table_rows.append([Paragraph(str(c), cell_style) for c in empty_row])
        else:
            for r in rows[:200]:
                table_rows.append([Paragraph(str(c), cell_style) for c in r])

        avail_width = page_size[0] - 40
        col_w = [avail_width / max(len(headers), 1)] * len(headers)
        t = Table(table_rows, colWidths=col_w, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
            ("PADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(t)
        doc.build(story)
        pdf_buffer.seek(0)

        return StreamingResponse(
            pdf_buffer,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename={filename}",
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    raise HTTPException(status_code=400, detail="Unsupported output format")
