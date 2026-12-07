import csv
import io
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import structlog
from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, HTTPException, Response

from src.core.dependencies import require_role
from src.db.models.compliance import ComplianceDocument
from src.db.models.hydrotesting import HydrotestVerification
from src.db.models.investor import InvestorPortfolio, InvestorReport
from src.db.models.pump import Pump
from src.db.models.sales import SaleLog
from src.db.models.udhaar import UdhaarCustomer, UdhaarInvoice, UdhaarTransaction, UdhaarVehicle
from src.db.models.user import User
from src.db.schemas.investor import InvestorPortfolioAssignment, InvestorReportCreate

log = structlog.get_logger()
router = APIRouter(prefix="/investor", tags=["investor"])
admin_router = APIRouter(prefix="/admin/investor-portfolios", tags=["investor administration"])


def _as_naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _month_key(value: datetime) -> str:
    return value.strftime("%Y-%m")


def _month_label(key: str) -> str:
    return datetime.strptime(key, "%Y-%m").strftime("%b %Y")


def _csv_text(value: str) -> str:
    if value.lstrip(" \t\r\n")[:1] in {"=", "+", "-", "@", "\t", "\r", "\n"}:
        return f"'{value}"
    return value


async def _get_scoped_pumps(investor: User) -> tuple[InvestorPortfolio | None, list[Pump]]:
    portfolio = await InvestorPortfolio.find_one(InvestorPortfolio.investor_id == investor.id)
    if not portfolio or not portfolio.pump_ids:
        return portfolio, []
    pumps = await Pump.find({"_id": {"$in": portfolio.pump_ids}}).to_list()
    pumps.sort(key=lambda pump: pump.name.casefold())
    return portfolio, pumps


async def _aggregate_investor_metrics(investor: User) -> dict:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    d30_start = now - timedelta(days=30)
    d60_start = now - timedelta(days=60)
    six_month_year = now.year
    six_month_month = now.month - 5
    while six_month_month <= 0:
        six_month_month += 12
        six_month_year -= 1
    six_month_start = now.replace(
        year=six_month_year,
        month=six_month_month,
        day=1,
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    portfolio, pumps = await _get_scoped_pumps(investor)
    pump_ids = [pump.id for pump in pumps]

    revenue_30_by_pump = defaultdict(float)
    volume_30_by_pump = defaultdict(float)
    revenue_prev_30_by_pump = defaultdict(float)
    revenue_by_month: dict[str, dict[str, float]] = defaultdict(
        lambda: {"revenue": 0.0, "volume": 0.0}
    )
    revenue_by_month_pump: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: {"revenue": 0.0, "volume": 0.0}
    )

    if pump_ids:
        sale_logs = await SaleLog.find(
            {
                "pump_id": {"$in": pump_ids},
                "is_deleted": False,
                "timestamp": {"$gte": six_month_start},
            }
        ).to_list()

        for sale in sale_logs:
            timestamp = _as_naive_utc(sale.timestamp)
            if timestamp is None:
                continue
            pump_id = str(sale.pump_id)
            amount = float(sale.amount or 0)
            volume = float(sale.quantity or 0)
            month = _month_key(timestamp)
            revenue_by_month[month]["revenue"] += amount
            revenue_by_month[month]["volume"] += volume
            revenue_by_month_pump[(month, pump_id)]["revenue"] += amount
            revenue_by_month_pump[(month, pump_id)]["volume"] += volume
            if timestamp >= d30_start:
                revenue_30_by_pump[pump_id] += amount
                volume_30_by_pump[pump_id] += volume
            elif timestamp >= d60_start:
                revenue_prev_30_by_pump[pump_id] += amount

    portfolio_customers = []
    active_vehicles = []
    unpaid_invoices = []
    recent_credit_sales = []
    if pump_ids:
        portfolio_customers = await UdhaarCustomer.find(
            {
                "pump_id": {"$in": pump_ids},
                "deleted_at": None,
            }
        ).to_list()
        active_customer_ids = [customer.id for customer in portfolio_customers if customer.is_active]
        if active_customer_ids:
            active_vehicles = await UdhaarVehicle.find(
                {
                    "pump_id": {"$in": pump_ids},
                    "customer_id": {"$in": active_customer_ids},
                    "is_active": True,
                    "deleted_at": None,
                }
            ).to_list()
        unpaid_invoices = await UdhaarInvoice.find(
            {
                "pump_id": {"$in": pump_ids},
                "status": {"$in": ["unpaid", "overdue"]},
            }
        ).to_list()
        recent_credit_sales = await UdhaarTransaction.find(
            {
                "pump_id": {"$in": pump_ids},
                "created_at": {"$gte": d30_start},
            }
        ).to_list()

    vehicles_by_pump = defaultdict(int)
    for vehicle in active_vehicles:
        vehicles_by_pump[str(vehicle.pump_id)] += 1
    outstanding_by_pump = defaultdict(float)
    for invoice in unpaid_invoices:
        outstanding_by_pump[str(invoice.pump_id)] += float(
            invoice.rounded_amount or invoice.total_amount or 0
        )
    credit_spend_by_pump = defaultdict(float)
    for sale in recent_credit_sales:
        credit_spend_by_pump[str(sale.pump_id)] += float(sale.amount or 0)

    active_accounts_by_pump = defaultdict(int)
    credit_limit_by_pump = defaultdict(float)
    for customer in portfolio_customers:
        if customer.is_active:
            pump_id = str(customer.pump_id)
            active_accounts_by_pump[pump_id] += 1
            credit_limit_by_pump[pump_id] += float(customer.credit_limit or 0)

    fleet_rows = []
    for pump in pumps:
        pump_id = str(pump.id)
        credit_limit = credit_limit_by_pump[pump_id]
        outstanding = round(outstanding_by_pump[pump_id], 2)
        fleet_rows.append(
            {
                "pump_id": pump_id,
                "pump_name": pump.name,
                "active_accounts": active_accounts_by_pump[pump_id],
                "active_vehicles": vehicles_by_pump[pump_id],
                "monthly_credit_sales": round(credit_spend_by_pump[pump_id], 2),
                "credit_limit": credit_limit,
                "outstanding_credit": outstanding,
                "credit_utilization": round(outstanding / credit_limit * 100, 1)
                if credit_limit > 0
                else None,
            }
        )

    pump_rows = []
    for pump in pumps:
        pump_id = str(pump.id)
        current_revenue = round(revenue_30_by_pump[pump_id], 2)
        previous_revenue = revenue_prev_30_by_pump[pump_id]
        pump_rows.append(
            {
                "id": pump_id,
                "name": pump.name,
                "location": ", ".join(part for part in (pump.city, pump.state) if part)
                or pump.address,
                "status": pump.status,
                "is_active": pump.is_active,
                "revenue_last_30_days": current_revenue,
                "fuel_sold_liters_last_30_days": round(volume_30_by_pump[pump_id], 2),
                "growth_percent": round(
                    (current_revenue - previous_revenue) / previous_revenue * 100, 1
                )
                if previous_revenue > 0
                else None,
                "active_fleet_accounts": active_accounts_by_pump[pump_id],
            }
        )
    pump_rows.sort(key=lambda row: -row["revenue_last_30_days"])

    revenue_last_30_days = round(sum(revenue_30_by_pump.values()), 2)
    previous_revenue_30_days = round(sum(revenue_prev_30_by_pump.values()), 2)
    growth_percent = (
        round((revenue_last_30_days - previous_revenue_30_days) / previous_revenue_30_days * 100, 1)
        if previous_revenue_30_days > 0
        else None
    )
    outstanding_credit = round(sum(outstanding_by_pump.values()), 2)

    month_keys = []
    year, month = now.year, now.month
    for _ in range(6):
        month_keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    month_keys.reverse()
    revenue_history = [
        {
            "month_key": key,
            "month": _month_label(key),
            "revenue": round(revenue_by_month[key]["revenue"], 2),
            "fuel_sold_liters": round(revenue_by_month[key]["volume"], 2),
        }
        for key in month_keys
    ]

    alerts = []
    pending_count = sum(1 for pump in pumps if pump.status == "pending")
    if pending_count:
        alerts.append(f"{pending_count} assigned station(s) are awaiting operational activation")
    if pump_ids:
        blocked_hydrotests = await HydrotestVerification.find(
            {
                "pump_id": {"$in": pump_ids},
                "decision": {"$ne": "DISPENSING_ALLOWED"},
            }
        ).count()
        expiring_documents = await ComplianceDocument.find(
            {
                "pump_id": {"$in": pump_ids},
                "status": {"$in": ["expiring_soon", "expired"]},
            }
        ).count()
        if blocked_hydrotests:
            alerts.append(f"{blocked_hydrotests} assigned station hydrotest gate hold(s) recorded")
        if expiring_documents:
            alerts.append(f"{expiring_documents} assigned station compliance document(s) need attention")

    return {
        "portfolio": {
            "id": str(portfolio.id) if portfolio else None,
            "name": portfolio.name if portfolio else "No investor portfolio assigned",
            "configured": portfolio is not None,
            "assigned_pumps": len(pumps),
            "active_pumps": sum(1 for pump in pumps if pump.is_active),
        },
        "summary": {
            "revenue_last_30_days": revenue_last_30_days,
            "previous_revenue_30_days": previous_revenue_30_days,
            "growth_percent": growth_percent,
            "fuel_sold_liters_last_30_days": round(sum(volume_30_by_pump.values()), 2),
            "active_fleet_accounts": sum(1 for customer in portfolio_customers if customer.is_active),
            "active_vehicles": len(active_vehicles),
            "outstanding_credit": outstanding_credit,
        },
        "pumps": pump_rows,
        "fleets": fleet_rows,
        "revenue_history": revenue_history,
        "revenue_by_month_pump": revenue_by_month_pump,
        "alerts": alerts,
        "as_of": now.replace(tzinfo=timezone.utc).isoformat(),
    }


def _serialize_report(report: InvestorReport) -> dict:
    return {
        "id": str(report.id),
        "name": report.name,
        "category": report.category,
        "created_date": report.created_at.isoformat(),
        "file_name": report.file_name,
        "file_size_bytes": len(report.content.encode("utf-8")),
        "status": "available",
    }


@router.get("/portfolio")
async def investor_portfolio(current_user: User = Depends(require_role(["investor"]))):
    """Return only data from pumps assigned to the authenticated investor."""
    metrics = await _aggregate_investor_metrics(current_user)
    metrics.pop("revenue_by_month_pump")
    return metrics


@router.get("/dashboard")
async def investor_dashboard(current_user: User = Depends(require_role(["investor"]))):
    metrics = await _aggregate_investor_metrics(current_user)
    summary = metrics["summary"]
    growth = summary["growth_percent"]
    return {
        "portfolio": metrics["portfolio"],
        "platform_stats": {
            "total_pumps": metrics["portfolio"]["assigned_pumps"],
            "total_active_pumps": metrics["portfolio"]["active_pumps"],
            "monthly_revenue": summary["revenue_last_30_days"],
            "active_fleets": summary["active_fleet_accounts"],
            "outstanding_credit": summary["outstanding_credit"],
            "growth_this_month": f"{growth:+.1f}%" if growth is not None else None,
        },
        "top_performing_pumps": [
            {
                "id": pump["id"],
                "name": pump["name"],
                "location": pump["location"],
                "sales": pump["revenue_last_30_days"],
                "volume": pump["fuel_sold_liters_last_30_days"],
            }
            for pump in metrics["pumps"][:5]
        ],
        "recent_alerts": metrics["alerts"],
        "as_of": metrics["as_of"],
    }


@router.get("/all-pumps")
async def get_all_pumps_summary(current_user: User = Depends(require_role(["investor"]))):
    metrics = await _aggregate_investor_metrics(current_user)
    pump_count = metrics["portfolio"]["active_pumps"]
    return {
        "total_pumps": metrics["portfolio"]["assigned_pumps"],
        "active_pumps": pump_count,
        "monthly_revenue": metrics["summary"]["revenue_last_30_days"],
        "average_daily_sales_per_pump": round(
            metrics["summary"]["revenue_last_30_days"] / (30 * pump_count), 2
        )
        if pump_count
        else 0,
        "pumps": metrics["pumps"],
    }


@admin_router.put("/{investor_id}")
async def assign_investor_portfolio(
    investor_id: str,
    data: InvestorPortfolioAssignment,
    current_user: User = Depends(require_role(["admin"])),
):
    try:
        investor_oid = PydanticObjectId(investor_id)
        pump_oids = [PydanticObjectId(pump_id) for pump_id in data.pump_ids]
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid investor or pump ID") from exc

    if len(set(pump_oids)) != len(pump_oids):
        raise HTTPException(status_code=422, detail="Pump IDs must be unique")

    investor = await User.get(investor_oid)
    if not investor or "investor" not in investor.roles:
        raise HTTPException(status_code=404, detail="Investor account not found")
    pumps = await Pump.find({"_id": {"$in": pump_oids}}).to_list() if pump_oids else []
    if len(pumps) != len(pump_oids):
        raise HTTPException(status_code=404, detail="One or more pump records were not found")

    portfolio = await InvestorPortfolio.find_one(InvestorPortfolio.investor_id == investor.id)
    now = datetime.utcnow()
    if portfolio:
        portfolio.name = data.name
        portfolio.pump_ids = pump_oids
        portfolio.updated_by = current_user.id
        portfolio.updated_at = now
        await portfolio.save()
    else:
        portfolio = InvestorPortfolio(
            investor_id=investor.id,
            name=data.name,
            pump_ids=pump_oids,
            updated_by=current_user.id,
        )
        await portfolio.insert()

    log.info(
        "Investor portfolio assignment updated",
        investor_id=str(investor.id),
        pump_count=len(pump_oids),
        updated_by=str(current_user.id),
    )
    return {
        "id": str(portfolio.id),
        "investor_id": str(portfolio.investor_id),
        "name": portfolio.name,
        "pump_ids": [str(pump_id) for pump_id in portfolio.pump_ids],
        "updated_at": portfolio.updated_at,
    }


@admin_router.get("/{investor_id}")
async def get_investor_portfolio_assignment(
    investor_id: str,
    _current_user: User = Depends(require_role(["admin"])),
):
    try:
        investor_oid = PydanticObjectId(investor_id)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid investor ID") from exc
    investor = await User.get(investor_oid)
    if not investor or "investor" not in investor.roles:
        raise HTTPException(status_code=404, detail="Investor account not found")
    portfolio = await InvestorPortfolio.find_one(InvestorPortfolio.investor_id == investor.id)
    if not portfolio:
        return {
            "investor_id": str(investor.id),
            "configured": False,
            "name": None,
            "pump_ids": [],
        }
    return {
        "id": str(portfolio.id),
        "investor_id": str(portfolio.investor_id),
        "configured": True,
        "name": portfolio.name,
        "pump_ids": [str(pump_id) for pump_id in portfolio.pump_ids],
        "updated_at": portfolio.updated_at,
    }


@router.get("/reports")
async def list_investor_reports(current_user: User = Depends(require_role(["investor"]))):
    portfolio, pumps = await _get_scoped_pumps(current_user)
    if not portfolio:
        return []
    authorized_pump_ids = {str(pump.id) for pump in pumps}
    reports = await InvestorReport.find(
        InvestorReport.investor_id == current_user.id,
        InvestorReport.portfolio_id == portfolio.id,
    ).sort(-InvestorReport.created_at).limit(100).to_list()
    return [
        _serialize_report(report)
        for report in reports
        if {str(pump_id) for pump_id in report.pump_ids}.issubset(authorized_pump_ids)
    ]


@router.post("/reports", status_code=201)
async def create_investor_report(
    data: InvestorReportCreate,
    current_user: User = Depends(require_role(["investor"])),
):
    metrics = await _aggregate_investor_metrics(current_user)
    portfolio_id = metrics["portfolio"]["id"]
    if not metrics["portfolio"]["configured"] or not metrics["pumps"]:
        raise HTTPException(
            status_code=409,
            detail="An administrator must assign at least one station to your portfolio before generating reports",
        )

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    if data.category == "revenue":
        writer.writerow(
            ["Month", "Pump", "Location", "Operational status", "Recorded sales (INR)", "Fuel sold (L)"]
        )
        for history in metrics["revenue_history"]:
            for pump in metrics["pumps"]:
                pump_totals = metrics["revenue_by_month_pump"].get(
                    (history["month_key"], pump["id"]), {}
                )
                writer.writerow(
                    [
                        history["month"],
                        _csv_text(pump["name"]),
                        _csv_text(pump["location"]),
                        _csv_text(pump["status"]),
                        round(pump_totals.get("revenue", 0), 2),
                        round(pump_totals.get("volume", 0), 2),
                    ]
                )
    else:
        writer.writerow(
            [
                "Pump",
                "Location",
                "Operational status",
                "Active",
                "Recorded sales, last 30 days (INR)",
                "Fuel sold, last 30 days (L)",
            ]
        )
        for pump in metrics["pumps"]:
            writer.writerow(
                [
                    _csv_text(pump["name"]),
                    _csv_text(pump["location"]),
                    _csv_text(pump["status"]),
                    pump["is_active"],
                    pump["revenue_last_30_days"],
                    pump["fuel_sold_liters_last_30_days"],
                ]
            )

    created_at = datetime.utcnow()
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", data.name).strip("-._") or "portfolio-report"
    file_name = f"{slug[:100]}-{created_at:%Y%m%d-%H%M%S}.csv"
    report = InvestorReport(
        investor_id=current_user.id,
        portfolio_id=PydanticObjectId(portfolio_id),
        pump_ids=[PydanticObjectId(pump["id"]) for pump in metrics["pumps"]],
        name=data.name,
        category=data.category,
        file_name=file_name,
        content=output.getvalue(),
        created_at=created_at,
    )
    await report.insert()
    return _serialize_report(report)


@router.get("/reports/{report_id}/download")
async def download_investor_report(
    report_id: str,
    current_user: User = Depends(require_role(["investor"])),
):
    try:
        report_oid = PydanticObjectId(report_id)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Report not found") from exc
    portfolio, pumps = await _get_scoped_pumps(current_user)
    if not portfolio:
        raise HTTPException(status_code=404, detail="Report not found")
    report = await InvestorReport.find_one(
        InvestorReport.id == report_oid,
        InvestorReport.investor_id == current_user.id,
        InvestorReport.portfolio_id == portfolio.id,
    )
    authorized_pump_ids = {str(pump.id) for pump in pumps}
    if not report or not {
        str(pump_id) for pump_id in report.pump_ids
    }.issubset(authorized_pump_ids):
        raise HTTPException(status_code=404, detail="Report not found")
    return Response(
        content=report.content,
        media_type=report.content_type,
        headers={"Content-Disposition": f'attachment; filename="{report.file_name}"'},
    )
