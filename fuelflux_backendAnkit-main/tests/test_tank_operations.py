from uuid import uuid4

import pytest
from beanie import PydanticObjectId
from fastapi import HTTPException

from src.api.v1.tank import (
    add_tank,
    list_tank_deliveries,
    list_tank_reconciliations,
    reconcile_tank_level,
    record_tank_delivery,
)
from src.db.models.pump import Pump
from src.db.models.tank import Tank
from src.db.models.tank_delivery import TankDelivery
from src.db.models.tank_reconciliation import TankReconciliation
from src.db.models.user import User
from src.db.schemas.tank import TankCreate, TankDeliveryCreate, TankReconciliationCreate


async def _admin_with_pump():
    user = User(
        email=f"tank-ops-{uuid4().hex}@fuelflux.com",
        hashed_password="unused",
        roles=["admin"],
    )
    await user.insert()
    pump = Pump(name="Tank Operations Test", address="Test", owner_id=user.id)
    await pump.insert()
    return user, pump


@pytest.mark.asyncio
async def test_tank_readings_and_deliveries_are_persisted_and_capacity_checked():
    user, pump = await _admin_with_pump()
    created = await add_tank(
        TankCreate(
            pump_id=str(pump.id),
            tank_number="Tank 1",
            fuel_type="Diesel",
            capacity_liters=2000,
            current_level_liters=1000,
        ),
        current_user=user,
    )
    tank_id = created["id"]

    initial = await TankReconciliation.find(
        TankReconciliation.tank_id == PydanticObjectId(tank_id)
    ).to_list()
    assert len(initial) == 1
    assert initial[0].measured_level_liters == 1000

    reading_result = await reconcile_tank_level(
        tank_id,
        TankReconciliationCreate(measured_level_liters=850, note="Dip reading"),
        current_user=user,
    )
    assert reading_result["tank"]["current_level_liters"] == 850
    assert reading_result["reconciliation"]["variance_liters"] == -150

    delivery_result = await record_tank_delivery(
        tank_id,
        TankDeliveryCreate(
            quantity_liters=500,
            supplier_name="Verified Supplier",
            delivery_reference="INV-2001",
        ),
        current_user=user,
    )
    assert delivery_result["tank"]["current_level_liters"] == 1350
    assert delivery_result["delivery"]["quantity_liters"] == 500
    assert await TankDelivery.count() == 1

    reconciliation_history = await list_tank_reconciliations(tank_id, current_user=user)
    assert len(reconciliation_history) == 2
    assert {record["measured_level_liters"] for record in reconciliation_history} == {850, 1000}
    delivery_history = await list_tank_deliveries(tank_id, current_user=user)
    assert len(delivery_history) == 1
    assert delivery_history[0]["delivery_reference"] == "INV-2001"

    with pytest.raises(HTTPException) as error:
        await record_tank_delivery(
            tank_id,
            TankDeliveryCreate(quantity_liters=1000, supplier_name="Supplier"),
            current_user=user,
        )
    assert error.value.status_code == 409
    assert (await Tank.get(PydanticObjectId(tank_id))).current_level_liters == 1350
    assert await TankDelivery.count() == 1


@pytest.mark.asyncio
async def test_tank_measurement_cannot_exceed_capacity():
    user, pump = await _admin_with_pump()
    tank = Tank(
        pump_id=pump.id,
        tank_number="Tank 2",
        fuel_type="Petrol",
        capacity_liters=1000,
        current_level_liters=500,
    )
    await tank.insert()

    with pytest.raises(HTTPException) as error:
        await reconcile_tank_level(
            str(tank.id),
            TankReconciliationCreate(measured_level_liters=1001),
            current_user=user,
        )

    assert error.value.status_code == 422
    assert (await Tank.get(tank.id)).current_level_liters == 500


@pytest.mark.asyncio
async def test_tank_history_rejects_users_without_pump_ownership():
    _, pump = await _admin_with_pump()
    tank = Tank(
        pump_id=pump.id,
        tank_number="Tank 3",
        fuel_type="Diesel",
        capacity_liters=1000,
        current_level_liters=500,
    )
    await tank.insert()
    unauthorized = User(
        email=f"tank-unauthorized-{uuid4().hex}@fuelflux.com",
        hashed_password="unused",
        roles=["pump_owner"],
    )
    await unauthorized.insert()

    with pytest.raises(HTTPException) as error:
        await list_tank_reconciliations(str(tank.id), current_user=unauthorized)

    assert error.value.status_code == 403
