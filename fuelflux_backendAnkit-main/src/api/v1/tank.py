from datetime import datetime

import structlog
from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, HTTPException

from src.core.database import mongo_transaction
from src.core.dependencies import require_role, verify_pump_ownership
from src.core.feature_gate import enforce_pump_feature
from src.db.models.pump import Pump
from src.db.models.tank import Tank
from src.db.models.tank_delivery import TankDelivery
from src.db.models.tank_reconciliation import TankReconciliation
from src.db.models.user import User
from src.db.schemas.tank import TankCreate, TankDeliveryCreate, TankReconciliationCreate

log = structlog.get_logger()
router = APIRouter(prefix="/tank", tags=["inventory"])


def _tank_response(tank: Tank) -> dict:
    return {
        "id": str(tank.id),
        "pump_id": str(tank.pump_id),
        "tank_number": tank.tank_number,
        "fuel_type": tank.fuel_type,
        "capacity_liters": tank.capacity_liters,
        "current_level_liters": tank.current_level_liters,
        "temperature": tank.temperature,
        "last_updated": tank.last_updated,
        "last_reading_source": tank.last_reading_source,
    }


async def _owned_tank(tank_id: str, current_user: User) -> tuple[Tank, Pump]:
    try:
        tank_oid = PydanticObjectId(tank_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid tank_id") from exc

    tank = await Tank.get(tank_oid)
    if not tank:
        raise HTTPException(status_code=404, detail="Tank not found")
    pump = await verify_pump_ownership(str(tank.pump_id), current_user)
    await enforce_pump_feature(pump.id, "inventory", current_user)
    return tank, pump


@router.post("/")
async def add_tank(
    tank_data: TankCreate,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await verify_pump_ownership(str(tank_data.pump_id), current_user)
    await enforce_pump_feature(pump.id, "inventory", current_user)

    tank = Tank(
        **tank_data.model_dump(exclude={"pump_id"}),
        pump_id=pump.id,
        last_reading_source="manual",
    )
    async with mongo_transaction() as session:
        await tank.insert(session=session)
        initial_reading = TankReconciliation(
            pump_id=pump.id,
            tank_id=tank.id,
            previous_level_liters=0,
            measured_level_liters=tank.current_level_liters,
            variance_liters=tank.current_level_liters,
            note="Initial tank setup reading",
            recorded_by=current_user.id,
        )
        await initial_reading.insert(session=session)
    log.info("Tank created", pump_id=str(pump.id), tank_id=str(tank.id))
    return _tank_response(tank)


@router.get("/list/{pump_id}")
async def get_tanks(
    pump_id: str,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await verify_pump_ownership(pump_id, current_user)
    await enforce_pump_feature(pump.id, "inventory", current_user)
    tanks = await Tank.find(Tank.pump_id == pump.id).sort(Tank.tank_number).to_list()
    return [_tank_response(tank) for tank in tanks]


@router.get("/level/{tank_id}")
async def get_tank_level(
    tank_id: str,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    tank, _ = await _owned_tank(tank_id, current_user)
    return _tank_response(tank)


@router.post("/{tank_id}/reconcile")
async def reconcile_tank_level(
    tank_id: str,
    data: TankReconciliationCreate,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    tank, pump = await _owned_tank(tank_id, current_user)
    if data.measured_level_liters > tank.capacity_liters:
        raise HTTPException(status_code=422, detail="Measured level cannot exceed tank capacity")

    previous_level = tank.current_level_liters
    reconciliation = TankReconciliation(
        pump_id=pump.id,
        tank_id=tank.id,
        previous_level_liters=previous_level,
        measured_level_liters=data.measured_level_liters,
        variance_liters=data.measured_level_liters - previous_level,
        note=data.note.strip() if data.note and data.note.strip() else None,
        recorded_by=current_user.id,
    )
    tank.current_level_liters = data.measured_level_liters
    tank.last_updated = datetime.utcnow()
    tank.last_reading_source = "manual"

    async with mongo_transaction() as session:
        await reconciliation.insert(session=session)
        await tank.save(session=session)

    log.info(
        "Manual tank level reconciled",
        pump_id=str(pump.id),
        tank_id=str(tank.id),
        variance_liters=reconciliation.variance_liters,
    )
    return {
        "tank": _tank_response(tank),
        "reconciliation": {
            "id": str(reconciliation.id),
            "previous_level_liters": reconciliation.previous_level_liters,
            "measured_level_liters": reconciliation.measured_level_liters,
            "variance_liters": reconciliation.variance_liters,
            "note": reconciliation.note,
            "reading_source": reconciliation.reading_source,
            "created_at": reconciliation.created_at,
        },
    }


@router.get("/{tank_id}/reconciliations")
async def list_tank_reconciliations(
    tank_id: str,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    tank, pump = await _owned_tank(tank_id, current_user)
    records = await TankReconciliation.find(
        TankReconciliation.pump_id == pump.id,
        TankReconciliation.tank_id == tank.id,
    ).sort(-TankReconciliation.created_at).limit(50).to_list()
    return [
        {
            "id": str(record.id),
            "tank_id": str(record.tank_id),
            "previous_level_liters": record.previous_level_liters,
            "measured_level_liters": record.measured_level_liters,
            "variance_liters": record.variance_liters,
            "note": record.note,
            "reading_source": record.reading_source,
            "created_at": record.created_at,
        }
        for record in records
    ]


@router.post("/{tank_id}/deliveries")
async def record_tank_delivery(
    tank_id: str,
    data: TankDeliveryCreate,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    tank, pump = await _owned_tank(tank_id, current_user)
    updated_level = tank.current_level_liters + data.quantity_liters
    if updated_level > tank.capacity_liters:
        raise HTTPException(
            status_code=409,
            detail="Delivery would exceed tank capacity; reconcile the current level first",
        )

    delivery = TankDelivery(
        pump_id=pump.id,
        tank_id=tank.id,
        quantity_liters=data.quantity_liters,
        supplier_name=data.supplier_name.strip(),
        delivery_reference=data.delivery_reference.strip() if data.delivery_reference else None,
        vehicle_number=data.vehicle_number.strip() if data.vehicle_number else None,
        notes=data.notes.strip() if data.notes and data.notes.strip() else None,
        received_by=current_user.id,
    )
    tank.current_level_liters = updated_level
    tank.last_updated = datetime.utcnow()
    tank.last_reading_source = "delivery"

    async with mongo_transaction() as session:
        await delivery.insert(session=session)
        await tank.save(session=session)

    log.info(
        "Tank delivery recorded",
        pump_id=str(pump.id),
        tank_id=str(tank.id),
        quantity_liters=delivery.quantity_liters,
    )
    return {
        "tank": _tank_response(tank),
        "delivery": {
            "id": str(delivery.id),
            "quantity_liters": delivery.quantity_liters,
            "supplier_name": delivery.supplier_name,
            "delivery_reference": delivery.delivery_reference,
            "vehicle_number": delivery.vehicle_number,
            "notes": delivery.notes,
            "created_at": delivery.created_at,
        },
    }


@router.get("/{tank_id}/deliveries")
async def list_tank_deliveries(
    tank_id: str,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    tank, pump = await _owned_tank(tank_id, current_user)
    records = await TankDelivery.find(
        TankDelivery.pump_id == pump.id,
        TankDelivery.tank_id == tank.id,
    ).sort(-TankDelivery.created_at).limit(50).to_list()
    return [
        {
            "id": str(record.id),
            "tank_id": str(record.tank_id),
            "quantity_liters": record.quantity_liters,
            "supplier_name": record.supplier_name,
            "delivery_reference": record.delivery_reference,
            "vehicle_number": record.vehicle_number,
            "notes": record.notes,
            "created_at": record.created_at,
        }
        for record in records
    ]
