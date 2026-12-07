import io
import re
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import numpy as np
from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from PIL.Image import DecompressionBombError
from pymongo.errors import DuplicateKeyError
import structlog

from src.core.database import mongo_transaction
from src.core.config import settings
from src.core.dependencies import require_role, verify_pump_ownership
from src.core.feature_gate import enforce_pump_feature
from src.db.models.inventory import AdjustmentReason, StockAdjustment, StockItem, StockPurchase, StockPurchaseLine
from src.db.models.sales import SaleLog, Shift, ShiftStatus
from src.db.models.stock_register import StockRegister, StockRegisterLine
from src.db.models.user import User
from src.db.schemas.stock_register import StockRegisterCreate

router = APIRouter(prefix="/inventory/shift-register", tags=["inventory shift register"])
log = structlog.get_logger()

MAX_PHOTO_BYTES = 8 * 1024 * 1024
ALLOWED_IMAGE_FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
SHIFT_ORDER = {"morning": 0, "evening": 1, "night": 2, "custom": 3}


def _private_photo_dir() -> Path:
    photo_dir = (
        Path(settings.PRIVATE_STOCK_REGISTER_DIR)
        if settings.PRIVATE_STOCK_REGISTER_DIR
        else Path(__file__).resolve().parents[3] / "data" / "private_stock_register"
    )
    photo_dir.mkdir(parents=True, exist_ok=True)
    return photo_dir


def _shift_key(record_date: date, shift_type: str) -> tuple[date, int]:
    return record_date, SHIFT_ORDER[shift_type]


def _previous_closing(
    records: list[StockRegister], item_id: str, register_date: date, shift_type: str
) -> Optional[float]:
    current_key = _shift_key(register_date, shift_type)
    candidates = []
    for record in records:
        if _shift_key(record.register_date, record.shift_type) >= current_key:
            continue
        line = next(
            (line for line in record.items if str(line.item_id) == str(item_id)),
            None,
        )
        if line:
            candidates.append((_shift_key(record.register_date, record.shift_type), line.closing_quantity))
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def _find_item_match(text: str, item_name: str):
    return re.search(
        r"(?<![\w])" + re.escape(item_name.strip()) + r"(?![\w])",
        text,
        re.IGNORECASE,
    )


def _extract_quantity_after_name(
    text_lines: list[str], item_name: str, all_item_names: list[str]
) -> Optional[float]:
    normalized_name = re.sub(r"\s+", " ", item_name).strip()
    quantity_pattern = re.compile(r"(?<![\w.])(\d+(?:,\d{3})*(?:\.\d+)?)(?![\w.])")

    for index, line in enumerate(text_lines):
        item_match = _find_item_match(line, normalized_name)
        if not item_match:
            continue

        overlapping_matches = [
            match
            for other_name in all_item_names
            if len(other_name) > len(normalized_name)
            and (match := _find_item_match(line, other_name))
        ]
        if overlapping_matches:
            continue

        quantity_match = quantity_pattern.search(line[item_match.end():])
        if quantity_match:
            return float(quantity_match.group(1).replace(",", ""))

        for candidate in text_lines[index + 1:index + 3]:
            if any(_find_item_match(candidate, name) for name in all_item_names):
                continue
            quantity_match = re.fullmatch(
                r"\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:l|ltr|litres?|kg|units?)?\s*",
                candidate,
                re.IGNORECASE,
            )
            if quantity_match:
                return float(quantity_match.group(1).replace(",", ""))
    return None


def _parse_stock_ocr(text_lines: list[str], items: list[StockItem]) -> list[dict]:
    item_names = [item.name for item in items]
    return [
        {
            "item_id": str(item.id),
            "item_name": item.name,
            "unit": item.unit,
            "ocr_quantity": _extract_quantity_after_name(text_lines, item.name, item_names),
        }
        for item in items
    ]


async def _inventory_ledger_quantity(item: StockItem) -> float:
    purchases = await StockPurchase.find(
        StockPurchase.pump_id == item.pump_id,
        StockPurchase.is_locked == True,
    ).to_list()
    locked_purchase_ids = {purchase.id for purchase in purchases}
    purchase_lines = await StockPurchaseLine.find(
        StockPurchaseLine.item_id == item.id
    ).to_list()
    purchase_quantity = sum(
        line.quantity for line in purchase_lines if line.purchase_id in locked_purchase_ids
    )
    adjustments = await StockAdjustment.find(
        StockAdjustment.item_id == item.id
    ).to_list()
    adjustment_quantity = sum(adjustment.quantity for adjustment in adjustments)
    sales = await SaleLog.find(
        SaleLog.pump_id == item.pump_id,
        SaleLog.is_deleted == False,
    ).to_list()
    sales_quantity = sum(
        sale.quantity for sale in sales
        if sale.item_name and sale.item_name.lower() == item.name.lower()
    )
    return max(0.0, purchase_quantity + adjustment_quantity - sales_quantity)


async def _read_photo(file: UploadFile) -> tuple[bytes, str, Image.Image]:
    content = await file.read(MAX_PHOTO_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded photo is empty")
    if len(content) > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="Photo must be 8 MB or smaller")

    try:
        image = Image.open(io.BytesIO(content))
        image_format = image.format
        if image_format not in ALLOWED_IMAGE_FORMATS:
            raise HTTPException(status_code=400, detail="Upload a JPEG, PNG, or WEBP photo")
        image.verify()
        image = Image.open(io.BytesIO(content))
        if image.width > 10000 or image.height > 10000 or image.width * image.height > 40_000_000:
            raise HTTPException(status_code=400, detail="Photo dimensions are too large")
        image = image.convert("RGB")
    except HTTPException:
        raise
    except (UnidentifiedImageError, DecompressionBombError, OSError, ValueError):
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid image")

    return content, ALLOWED_IMAGE_FORMATS[image_format], image


async def _owned_pump(pump_id: str, user: User):
    pump = await verify_pump_ownership(pump_id, user)
    await enforce_pump_feature(pump.id, "inventory", user)
    return pump


def _record_response(record: StockRegister) -> dict:
    return {
        "id": str(record.id),
        "pump_id": str(record.pump_id),
        "operator_name": record.operator_name,
        "shift_type": record.shift_type,
        "register_date": record.register_date.isoformat(),
        "sales_shift_id": str(record.sales_shift_id) if record.sales_shift_id else None,
        "photo_uploaded": bool(record.photo_filename),
        "items": [
            {
                "item_id": str(line.item_id),
                "item_name": line.item_name,
                "unit": line.unit,
                "opening_quantity": line.opening_quantity,
                "closing_quantity": line.closing_quantity,
                "ocr_quantity": line.ocr_quantity,
            }
            for line in record.items
        ],
        "created_at": record.created_at.isoformat(),
    }


@router.post("/ocr")
async def scan_stock_photo(
    pump_id: str = Query(...),
    file: UploadFile = File(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _owned_pump(pump_id, current_user)
    _, _, image = await _read_photo(file)
    items = await StockItem.find(
        StockItem.pump_id == pump.id,
        StockItem.is_active == True,
    ).sort(StockItem.name).to_list()

    raw_lines: list[str] = []
    error = None
    try:
        from src.api.v1.sales import _get_ocr_reader

        raw_lines = [
            text
            for _, text, confidence in _get_ocr_reader().readtext(np.array(image), detail=1)
            if confidence > 0.3
        ]
        if not raw_lines:
            error = "no_text_detected"
    except RuntimeError:
        error = "ocr_not_installed"
    except Exception as exc:
        error = "ocr_failed"
        log.error("Inventory photo OCR failed", error=str(exc))

    return {
        "raw_text_lines": raw_lines,
        "items": _parse_stock_ocr(raw_lines, items),
        "error": error,
    }


@router.post("", status_code=201)
async def create_stock_register(
    payload: str = Form(...),
    file: UploadFile = File(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    try:
        data = StockRegisterCreate.model_validate_json(payload)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid shift register data") from exc

    if data.register_date > date.today():
        raise HTTPException(status_code=422, detail="Register date cannot be in the future")
    pump = await _owned_pump(data.pump_id, current_user)

    try:
        item_ids = [str(PydanticObjectId(line.item_id)) for line in data.items]
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid stock item id") from exc
    if len(set(item_ids)) != len(item_ids):
        raise HTTPException(status_code=422, detail="Each stock item can only be listed once")

    existing = await StockRegister.find(
        StockRegister.pump_id == pump.id
    ).to_list()
    current_key = _shift_key(data.register_date, data.shift_type)
    if any(_shift_key(record.register_date, record.shift_type) == current_key for record in existing):
        raise HTTPException(status_code=409, detail="A register already exists for this pump, date, and shift")
    if any(_shift_key(record.register_date, record.shift_type) > current_key for record in existing):
        raise HTTPException(
            status_code=409,
            detail="Submit shift registers in date and shift order to preserve opening balances",
        )

    sales_shift_id = None
    if data.sales_shift_id:
        try:
            sales_shift_id = PydanticObjectId(data.sales_shift_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid sales_shift_id") from exc
        sales_shift = await Shift.find_one(Shift.id == sales_shift_id, Shift.pump_id == pump.id)
        if not sales_shift or sales_shift.status != ShiftStatus.active:
            raise HTTPException(status_code=404, detail="Active sales shift not found for this pump")
        if sales_shift.shift_type.value != data.shift_type:
            raise HTTPException(status_code=422, detail="Selected shift does not match the linked sales shift")

    items = await StockItem.find(
        StockItem.pump_id == pump.id,
        StockItem.is_active == True,
    ).to_list()
    items_by_id = {str(item.id): item for item in items}
    if set(item_ids) != set(items_by_id):
        raise HTTPException(
            status_code=422,
            detail="Include a verified closing quantity for every active stock item",
        )

    photo_bytes, extension, _ = await _read_photo(file)
    photo_filename = f"{uuid.uuid4().hex}{extension}"
    photo_dir = _private_photo_dir()
    photo_path = photo_dir / photo_filename

    submitted_by_id = dict(zip(item_ids, data.items))
    register_lines = []
    stock_count_adjustments = []
    for item_id, item in items_by_id.items():
        submitted_line = submitted_by_id[item_id]
        previous = _previous_closing(existing, item_id, data.register_date, data.shift_type)
        opening = item.current_quantity if previous is None else previous
        ledger_quantity = await _inventory_ledger_quantity(item)
        register_lines.append(StockRegisterLine(
            item_id=item.id,
            item_name=item.name,
            unit=item.unit,
            opening_quantity=opening,
            closing_quantity=submitted_line.closing_quantity,
            ocr_quantity=submitted_line.ocr_quantity,
        ))
        count_delta = submitted_line.closing_quantity - ledger_quantity
        if count_delta:
            stock_count_adjustments.append(StockAdjustment(
                pump_id=pump.id,
                item_id=item.id,
                reason=AdjustmentReason.other,
                quantity=count_delta,
                notes=f"Physical stock count: {data.register_date} {data.shift_type}",
                created_by=current_user.id,
            ))

    record = StockRegister(
        pump_id=pump.id,
        operator_name=data.operator_name,
        shift_type=data.shift_type,
        register_date=data.register_date,
        sales_shift_id=sales_shift_id,
        photo_filename=photo_filename,
        items=register_lines,
        created_by=current_user.id,
    )

    try:
        photo_path.write_bytes(photo_bytes)
        async with mongo_transaction() as session:
            await record.insert(session=session)
            for adjustment in stock_count_adjustments:
                await adjustment.insert(session=session)
            for line in record.items:
                item = items_by_id[str(line.item_id)]
                item.current_quantity = line.closing_quantity
                item.current_valuation = round(line.closing_quantity * item.average_rate, 2)
                item.updated_at = datetime.utcnow()
                await item.save(session=session)
    except DuplicateKeyError as exc:
        photo_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=409,
            detail="A register already exists for this pump, date, and shift",
        ) from exc
    except Exception:
        photo_path.unlink(missing_ok=True)
        raise

    return _record_response(record)


@router.get("")
async def list_stock_registers(
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _owned_pump(pump_id, current_user)
    records = await StockRegister.find(
        StockRegister.pump_id == pump.id
    ).sort(-StockRegister.register_date).to_list()
    return [_record_response(record) for record in records]


@router.get("/{register_id}/photo")
async def get_stock_register_photo(
    register_id: str,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    try:
        register_oid = PydanticObjectId(register_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid register id") from exc
    record = await StockRegister.get(register_oid)
    if not record:
        raise HTTPException(status_code=404, detail="Shift register not found")
    await _owned_pump(str(record.pump_id), current_user)

    extension = Path(record.photo_filename).suffix.lower()
    photo_path = _private_photo_dir() / record.photo_filename
    if extension not in {".jpg", ".png", ".webp"} or not photo_path.is_file():
        raise HTTPException(status_code=404, detail="Register photo not found")
    media_type = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}[extension]
    return FileResponse(photo_path, media_type=media_type, filename=record.photo_filename)
