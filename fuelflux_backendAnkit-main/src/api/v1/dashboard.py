from fastapi import APIRouter, Depends, HTTPException, Query
from beanie import PydanticObjectId
from datetime import datetime, date, timedelta
from collections import defaultdict
from src.core.dependencies import require_role
from src.db.models.user import User
from src.db.models.transaction import Transaction
from src.db.models.attendant import Attendant
from src.db.models.pump import Pump
import structlog

log = structlog.get_logger()
router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/overview")
async def get_dashboard_overview(
    pump_id: str | None = Query(None, description="Selected pump ID (must belong to current user)"),
    current_user: User = Depends(require_role(["pump_owner"]))
):
    """
    Returns real-time dashboard KPI stats strictly for the logged-in user's pump(s).
    Never falls back to another owner's pumps or platform-wide pumps.
    """
    all_pumps = await Pump.find(
        Pump.owner_id == current_user.id,
        Pump.is_active == True
    ).to_list()

    pump = None
    if pump_id:
        try:
            pump_oid = PydanticObjectId(pump_id)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid pump_id")
        pump = next((p for p in all_pumps if p.id == pump_oid), None)
        if not pump:
            raise HTTPException(status_code=404, detail="Pump not found for current user")
    elif all_pumps:
        pump = next((p for p in all_pumps if p.status == "approved"), all_pumps[0])

    if not pump:
        return {
            "status": "no_pump",
            "message": "No pump found. Please register a pump first.",
            "pump": None,
            "stats": {
                "total_sales_count": 0,
                "today_sales_count": 0,
                "today_vehicles_count": 0,
                "today_revenue": 0.0,
                "active_attendants": 0,
            },
            "pumps_count": 0,
            "weekly_trend": [],
            "top_attendants": [],
            "forecourt_activities": [],
        }

    today_start = datetime.combine(date.today(), datetime.min.time())
    today_end = today_start + timedelta(days=1)

    all_txns = await Transaction.find(Transaction.pump_id == pump.id).to_list()

    def _txn_dt(t: Transaction) -> datetime | None:
        return t.timestamp or t.created_at

    sale_txns = [t for t in all_txns if t.event_type == "nozzle_sale"]
    total_sales_count = len(sale_txns)

    today_txns = [
        t for t in sale_txns
        if (dt := _txn_dt(t)) is not None and today_start <= dt < today_end
    ]
    today_sales_count = len(today_txns)
    today_vehicles_count = today_sales_count
    today_revenue = round(sum(float(t.amount or 0) for t in today_txns), 2)

    active_attendants = await Attendant.find(
        Attendant.pump_id == pump.id,
        Attendant.is_active == True
    ).count()

    # ── Weekly Trend: last 7 chronological days ──────────────────────────────
    week_start = today_start - timedelta(days=6)
    weekly_txns = [
        t for t in sale_txns
        if (dt := _txn_dt(t)) is not None and week_start <= dt < today_end
    ]

    day_revenue: dict = defaultdict(float)
    day_count: dict = defaultdict(int)
    for t in weekly_txns:
        dt = _txn_dt(t)
        if dt:
            day_key = dt.date().isoformat()
            day_revenue[day_key] += float(t.amount or 0)
            day_count[day_key] += 1

    weekly_trend = []
    for offset in range(7):
        d = (week_start + timedelta(days=offset)).date()
        d_key = d.isoformat()
        weekly_trend.append({
            "day": d.strftime("%a"),
            "revenue": round(day_revenue.get(d_key, 0.0), 2),
            "count": day_count.get(d_key, 0),
        })

    # ── Top Attendants ────────────────────────────────────────────────────────
    att_revenue: dict = defaultdict(float)
    att_volume: dict = defaultdict(float)
    for t in weekly_txns:
        if t.attendant_id:
            att_revenue[str(t.attendant_id)] += float(t.amount or 0)
            att_volume[str(t.attendant_id)] += float(t.volume or 0)

    all_attendants = await Attendant.find(Attendant.pump_id == pump.id).to_list()
    all_attendants_map = {str(a.id): a.name for a in all_attendants}

    top_attendants_list = []
    for att_id, revenue in sorted(att_revenue.items(), key=lambda x: -x[1])[:5]:
        name = all_attendants_map.get(att_id, f"Attendant #{att_id[:6]}")
        vol = att_volume.get(att_id, 0.0)
        top_attendants_list.append({
            "id": att_id,
            "name": name,
            "sold_liters": round(vol, 2),
            "total_amount": round(revenue, 2),
        })

    # ── Forecourt Activities: last 10 real transactions ──────────────────────
    recent_txns = sorted(
        sale_txns,
        key=lambda t: _txn_dt(t) or datetime.min,
        reverse=True,
    )[:10]

    forecourt_activities_list = [
        {
            "id": str(t.id),
            "nozzle_id": t.nozzle_id or 0,
            "vehicle_plate": t.vehicle_plate,
            "volume": round(float(t.volume or 0), 2),
            "amount": round(float(t.amount or 0), 2),
            "payment_mode": t.payment_mode or "Cash",
            "timestamp": dt.isoformat() if (dt := _txn_dt(t)) else None,
        }
        for t in recent_txns
    ]

    return {
        "status": "ok",
        "pump": {
            "id": str(pump.id),
            "name": pump.name,
            "address": pump.address,
            "contact_number": pump.contact_number,
            "opening_time": pump.opening_time,
            "closing_time": pump.closing_time,
            "status": pump.status,
            "city": pump.city,
            "state": pump.state,
            "pincode": pump.pincode,
            "gst": pump.gst,
            "license": pump.license,
            "fuel_types": pump.fuel_types,
            "tanks_count": pump.tanks_count,
            "nozzles_count": pump.nozzles_count,
            "daily_capacity": pump.daily_capacity,
            "latitude": pump.latitude,
            "longitude": pump.longitude,
            "created_at": pump.created_at.isoformat() if pump.created_at else None,
        },
        "stats": {
            "total_sales_count": total_sales_count,
            "today_sales_count": today_sales_count,
            "today_vehicles_count": today_vehicles_count,
            "today_revenue": today_revenue,
            "active_attendants": active_attendants,
        },
        "weekly_trend": weekly_trend,
        "top_attendants": top_attendants_list,
        "forecourt_activities": forecourt_activities_list,
        "pumps_count": len(all_pumps),
        "message": "Dashboard data loaded successfully"
    }


@router.get("/pumps")
async def get_owner_pumps(
    current_user: User = Depends(require_role(["pump_owner"]))
):
    """
    Returns strictly the pumps belonging to the current logged-in user.
    Used by the frontend pump switcher in TopNavbar.
    """
    pumps = await Pump.find(
        Pump.owner_id == current_user.id,
        Pump.is_active == True
    ).to_list()

    return {
        "status": "ok",
        "pumps": [
            {
                "id": str(pump.id),
                "name": pump.name,
                "address": pump.address,
                "contact_number": pump.contact_number,
                "opening_time": pump.opening_time,
                "closing_time": pump.closing_time,
                "status": pump.status,
                "city": pump.city,
                "state": pump.state,
                "pincode": pump.pincode,
                "gst": pump.gst,
                "license": pump.license,
                "fuel_types": pump.fuel_types,
                "tanks_count": pump.tanks_count,
                "nozzles_count": pump.nozzles_count,
                "daily_capacity": pump.daily_capacity,
                "latitude": pump.latitude,
                "longitude": pump.longitude,
                "created_at": pump.created_at.isoformat() if pump.created_at else None,
            }
            for pump in pumps
        ]
    }