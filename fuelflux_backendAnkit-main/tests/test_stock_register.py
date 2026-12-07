import asyncio
from datetime import date
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest
from fastapi import HTTPException, UploadFile
from PIL import Image
from beanie import PydanticObjectId

from src.api.v1 import stock_register as stock_register_api
from src.api.v1.stock_register import (
    _parse_stock_ocr,
    _previous_closing,
    _read_photo,
)
from src.db.models.inventory import StockAdjustment, StockItem
from src.db.models.pump import Pump
from src.db.models.stock_register import StockRegister
from src.db.models.user import User
from src.db.schemas.stock_register import StockRegisterCreate


def test_ocr_extracts_explicit_quantities_and_leaves_missing_values_unset():
    items = [
        SimpleNamespace(id="item-a", name="Diesel", unit="Litres"),
        SimpleNamespace(id="item-b", name="Petrol", unit="Litres"),
    ]

    parsed = _parse_stock_ocr(["Diesel", "1,250.5 L", "Petrol"], items)

    assert parsed == [
        {"item_id": "item-a", "item_name": "Diesel", "unit": "Litres", "ocr_quantity": 1250.5},
        {"item_id": "item-b", "item_name": "Petrol", "unit": "Litres", "ocr_quantity": None},
    ]


def test_ocr_does_not_assign_overlapping_item_name_quantity_to_shorter_name():
    items = [
        SimpleNamespace(id="item-a", name="Diesel", unit="Litres"),
        SimpleNamespace(id="item-b", name="Premium Diesel", unit="Litres"),
    ]

    parsed = _parse_stock_ocr(["Premium Diesel 875"], items)

    assert parsed[0]["ocr_quantity"] is None
    assert parsed[1]["ocr_quantity"] == 875.0


def test_previous_shift_closing_carries_into_next_opening():
    prior = SimpleNamespace(
        register_date=date(2026, 12, 5),
        shift_type="morning",
        items=[SimpleNamespace(item_id="item-a", closing_quantity=875.5)],
    )
    earlier = SimpleNamespace(
        register_date=date(2026, 12, 4),
        shift_type="night",
        items=[SimpleNamespace(item_id="item-a", closing_quantity=500.0)],
    )

    assert _previous_closing(
        [earlier, prior], "item-a", date(2026, 12, 5), "evening"
    ) == 875.5


def test_previous_closing_skips_future_shift_and_other_items():
    morning = SimpleNamespace(
        register_date=date(2026, 12, 5),
        shift_type="morning",
        items=[SimpleNamespace(item_id="item-b", closing_quantity=100.0)],
    )
    evening = SimpleNamespace(
        register_date=date(2026, 12, 5),
        shift_type="evening",
        items=[SimpleNamespace(item_id="item-a", closing_quantity=900.0)],
    )

    assert _previous_closing(
        [morning, evening], "item-a", date(2026, 12, 5), "morning"
    ) is None


def test_operator_name_is_normalized_and_whitespace_only_is_rejected():
    data = StockRegisterCreate(
        pump_id="pump",
        operator_name="  Alex   Kumar  ",
        shift_type="morning",
        register_date=date(2026, 12, 5),
        items=[{"item_id": "item", "closing_quantity": 1}],
    )

    assert data.operator_name == "Alex Kumar"
    with pytest.raises(ValueError):
        StockRegisterCreate(
            pump_id="pump",
            operator_name="  ",
            shift_type="morning",
            register_date=date(2026, 12, 5),
            items=[{"item_id": "item", "closing_quantity": 1}],
        )


def test_photo_validation_accepts_real_png_and_rejects_non_images():
    image_buffer = BytesIO()
    Image.new("RGB", (4, 4), color="white").save(image_buffer, format="PNG")

    content, extension, image = asyncio.run(
        _read_photo(UploadFile(filename="stock.png", file=BytesIO(image_buffer.getvalue())))
    )
    assert content
    assert extension == ".png"
    assert image.size == (4, 4)

    with pytest.raises(HTTPException) as error:
        asyncio.run(_read_photo(UploadFile(filename="stock.png", file=BytesIO(b"not an image"))))
    assert error.value.status_code == 400


@pytest.mark.asyncio
async def test_register_updates_stock_and_carries_closing_into_next_shift():
    user = User(
        email=f"stock-register-{uuid.uuid4().hex}@fuelflux.com",
        hashed_password="unused",
        roles=["admin"],
    )
    await user.insert()
    pump = Pump(name="Register Test Pump", address="Test", owner_id=user.id)
    await pump.insert()
    item = StockItem(
        pump_id=pump.id,
        name="Diesel",
        unit="Litres",
        current_quantity=5,
        average_rate=10,
    )
    await item.insert()

    image_buffer = BytesIO()
    Image.new("RGB", (4, 4), color="white").save(image_buffer, format="PNG")
    image_bytes = image_buffer.getvalue()
    target_date = date.today()
    photo_dir = Path(stock_register_api.__file__).resolve().parents[3] / "data" / "private_stock_register"
    saved_photo_names = []

    async def submit(shift: str, closing: float):
        payload = StockRegisterCreate(
            pump_id=str(pump.id),
            operator_name="  Alex   Kumar ",
            shift_type=shift,
            register_date=target_date,
            items=[{"item_id": str(item.id), "closing_quantity": closing}],
        )
        result = await stock_register_api.create_stock_register(
            payload=payload.model_dump_json(),
            file=UploadFile(filename="stock.png", file=BytesIO(image_bytes)),
            current_user=user,
        )
        record = await StockRegister.get(PydanticObjectId(result["id"]))
        saved_photo_names.append(record.photo_filename)
        return result

    try:
        morning = await submit("morning", 120)
        evening = await submit("evening", 100)

        assert morning["items"][0]["opening_quantity"] == 5
        assert morning["items"][0]["closing_quantity"] == 120
        assert evening["items"][0]["opening_quantity"] == 120
        assert evening["items"][0]["closing_quantity"] == 100

        updated_item = await StockItem.get(item.id)
        assert updated_item.current_quantity == 100
        adjustments = await StockAdjustment.find(StockAdjustment.item_id == item.id).to_list()
        assert sum(adjustment.quantity for adjustment in adjustments) == 100
    finally:
        for photo_name in saved_photo_names:
            (photo_dir / photo_name).unlink(missing_ok=True)
