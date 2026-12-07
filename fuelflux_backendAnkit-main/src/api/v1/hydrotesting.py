"""Hydrotesting & CNG Compliance FastAPI router integrated with hydrotesting-service."""
from datetime import datetime, timezone
import pathlib
import tempfile
from typing import Optional
from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from src.core.dependencies import require_role, verify_pump_ownership
from src.core.feature_gate import enforce_pump_feature
from src.core.feature_availability import require_hydrotesting_launch
from src.db.models.hydrotesting import (
    CngAsset,
    CngVehicle,
    HydrotestRecord,
    HydrotestVerification,
)
from src.db.models.pump import Pump
from src.db.models.user import User
from src.db.schemas.hydrotesting import (
    CngAssetCreate,
    CngAssetUpdate,
    CngVehicleCreate,
    HydroTestCreate,
    HydrotestRecordCreate,
    HydrotestRecordUpdate,
    LiveFrameScanRequest,
    PlateVerifyRequest,
)
from src.services.hydrotesting_domain import (
    RESULTS,
    asset_status,
    ist_today_iso,
    normalize_plate,
    parse_date_only,
    validate_plate,
)
from src.services.hydrotesting_scanner import scan_live_frame_b64, scan_media_file
from src.services.hydrotesting_service import (
    serialize_asset,
    serialize_record,
    serialize_vehicle,
    verify_and_record_plate,
)

# Original endpoints remain in this file for future activation.
# router = APIRouter(prefix="/hydrotesting", tags=["hydrotesting"])
router = APIRouter(prefix="/hydrotesting", tags=["hydrotesting"], dependencies=[Depends(require_hydrotesting_launch)])

ALLOWED_ASSET_TYPES = {"CNG_CYLINDER", "CNG_TANK", "CNG_EQUIPMENT"}
ALLOWED_VEHICLE_CATEGORIES = {"CNG_CAR", "CNG_VAN", "CNG_BUS", "CNG_COMMERCIAL", "OTHER_CNG"}


def _parse_oid(raw_id: str, label: str = "id") -> PydanticObjectId:
    try:
        return PydanticObjectId(raw_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid {label} format") from exc


async def _verify_pump_ownership(pump_id: str, current_user: User) -> Pump:
    pump = await verify_pump_ownership(pump_id, current_user)
    await enforce_pump_feature(pump.id, "hydrotesting", current_user)
    return pump


@router.get("/summary")
async def get_hydrotest_summary(
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    assets = await CngAsset.find(CngAsset.pump_id == pump.id, CngAsset.active == True).to_list()
    records = await HydrotestRecord.find(HydrotestRecord.pump_id == pump.id).to_list()
    vehicles_count = await CngVehicle.find(CngVehicle.pump_id == pump.id, CngVehicle.active == True).count()

    latest_by_asset: dict[str, HydrotestRecord] = {}
    for rec in records:
        key = str(rec.asset_id)
        prev = latest_by_asset.get(key)
        if not prev or (rec.test_date, rec.created_at) > (prev.test_date, prev.created_at):
            latest_by_asset[key] = rec

    today = ist_today_iso()
    states = [
        asset_status(
            {"result": r.result, "next_due_date": r.next_due_date} if (r := latest_by_asset.get(str(a.id))) else None,
            today=today,
            due_soon_days=30,
        )
        for a in assets
    ]
    valid = sum(1 for s in states if s == "VALID")
    due_soon = sum(1 for s in states if s == "DUE_SOON")
    overdue = sum(1 for s in states if s == "OVERDUE")
    failed = sum(1 for s in states if s == "FAILED")
    pending = sum(1 for s in states if s == "PENDING")
    no_record = sum(1 for s in states if s == "NO_RECORD")
    total_assets = len(assets)
    compliance_rate = round((valid / total_assets) * 100, 1) if total_assets else 100.0

    return {
        "pump_id": str(pump.id),
        "totalVehicles": vehicles_count,
        "totalAssets": total_assets,
        "valid": valid,
        "dueSoon": due_soon,
        "overdue": overdue,
        "failed": failed,
        "pending": pending,
        "noRecord": no_record,
        "complianceRate": compliance_rate,
    }


@router.get("/vehicles")
async def list_cng_vehicles(
    pump_id: str = Query(...),
    q: Optional[str] = Query(None),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    vehicles = await CngVehicle.find(CngVehicle.pump_id == pump.id, CngVehicle.active == True).sort("-created_at").to_list()
    if q:
        ql = q.strip().lower()
        qnorm = normalize_plate(q)
        vehicles = [
            v
            for v in vehicles
            if ql in (v.plate_number or "").lower()
            or (qnorm and qnorm in (v.plate_number_normalized or ""))
            or ql in (v.owner_name or "").lower()
            or ql in (v.make or "").lower()
            or ql in (v.model or "").lower()
        ]
    return {"items": [serialize_vehicle(v) for v in vehicles], "total": len(vehicles)}


@router.post("/vehicles", status_code=status.HTTP_201_CREATED)
async def create_cng_vehicle(
    payload: CngVehicleCreate,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(payload.pump_id, current_user)
    ok, normalized, msg = validate_plate(payload.plateNumber)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    cat = (payload.vehicleCategory or "CNG_CAR").strip().upper()
    if cat not in ALLOWED_VEHICLE_CATEGORIES:
        raise HTTPException(status_code=400, detail="Unsupported vehicleCategory")

    existing = await CngVehicle.find_one(
        CngVehicle.pump_id == pump.id,
        CngVehicle.plate_number_normalized == normalized,
        CngVehicle.active == True,
    )
    if existing:
        raise HTTPException(status_code=409, detail=f"Vehicle {normalized} already registered at this station")

    vehicle = CngVehicle(
        pump_id=pump.id,
        plate_number=normalized,
        plate_number_normalized=normalized,
        vehicle_category=cat,
        make=(payload.make or "").strip() or None,
        model=(payload.model or "").strip() or None,
        owner_name=(payload.ownerName or "").strip() or None,
        driver_phone=(payload.driverPhone or "").strip() or None,
        notes=(payload.notes or "").strip() or None,
        record_source="OPERATOR",
    )
    await vehicle.insert()
    return serialize_vehicle(vehicle)


@router.delete("/vehicles/{vehicle_id}")
async def delete_cng_vehicle(
    vehicle_id: str,
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    vid = _parse_oid(vehicle_id, "vehicle_id")
    vehicle = await CngVehicle.find_one(CngVehicle.id == vid, CngVehicle.pump_id == pump.id)
    if not vehicle:
        raise HTTPException(status_code=404, detail="CNG vehicle not found")
    await vehicle.delete()
    return {"success": True, "id": vehicle_id}


@router.get("/assets")
async def list_cng_assets(
    pump_id: str = Query(...),
    q: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    assets = await CngAsset.find(CngAsset.pump_id == pump.id, CngAsset.active == True).sort("-created_at").to_list()
    records = await HydrotestRecord.find(HydrotestRecord.pump_id == pump.id).to_list()
    vehicles = await CngVehicle.find(CngVehicle.pump_id == pump.id).to_list()
    v_by_id = {str(v.id): v for v in vehicles}

    latest_by_asset: dict[str, HydrotestRecord] = {}
    for rec in records:
        k = str(rec.asset_id)
        prev = latest_by_asset.get(k)
        if not prev or (rec.test_date, rec.created_at) > (prev.test_date, prev.created_at):
            latest_by_asset[k] = rec

    today = ist_today_iso()
    items = []
    for a in assets:
        latest = latest_by_asset.get(str(a.id))
        st = asset_status(
            {"result": latest.result, "next_due_date": latest.next_due_date} if latest else None,
            today=today,
            due_soon_days=30,
        )
        v = v_by_id.get(str(a.vehicle_id))
        row = serialize_asset(a, status_str=st, latest_record=latest)
        row["vehiclePlate"] = v.plate_number if v else None
        row["ownerName"] = v.owner_name if v else None
        items.append(row)

    if q:
        ql = q.strip().lower()
        items = [
            it
            for it in items
            if ql in (it["assetCode"] or "").lower()
            or ql in (it.get("serialNumber") or "").lower()
            or ql in (it.get("vehiclePlate") or "").lower()
            or ql in (it.get("ownerName") or "").lower()
        ]
    if status_filter:
        sf = status_filter.strip().upper()
        items = [it for it in items if it["computedStatus"] == sf]

    return {"items": items, "total": len(items)}


@router.post("/assets", status_code=status.HTTP_201_CREATED)
async def create_cng_asset(
    payload: CngAssetCreate,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(payload.pump_id, current_user)
    vid = _parse_oid(payload.vehicleId, "vehicleId")
    vehicle = await CngVehicle.find_one(CngVehicle.id == vid, CngVehicle.pump_id == pump.id, CngVehicle.active == True)
    if not vehicle:
        raise HTTPException(status_code=400, detail="Selected CNG vehicle was not found for this station")

    code = (payload.assetCode or "").strip().upper()
    if not code or len(code) > 80:
        raise HTTPException(status_code=400, detail="Valid assetCode is required (1-80 chars)")
    atype = (payload.assetType or "CNG_CYLINDER").strip().upper()
    if atype not in ALLOWED_ASSET_TYPES:
        raise HTTPException(status_code=400, detail="assetType must be CNG_CYLINDER, CNG_TANK, or CNG_EQUIPMENT")

    inst_date = None
    if payload.installationDate:
        try:
            inst_date = parse_date_only(payload.installationDate, "installationDate")
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err

    existing = await CngAsset.find_one(CngAsset.pump_id == pump.id, CngAsset.asset_code == code)
    if existing:
        raise HTTPException(status_code=409, detail=f"Asset code {code} already exists")

    asset = CngAsset(
        pump_id=pump.id,
        vehicle_id=vehicle.id,
        asset_code=code,
        asset_type=atype,
        serial_number=(payload.serialNumber or "").strip() or None,
        manufacturer=(payload.manufacturer or "").strip() or None,
        installation_date=inst_date,
        record_source="OPERATOR",
    )
    await asset.insert()
    row = serialize_asset(asset)
    row["vehiclePlate"] = vehicle.plate_number
    return row


@router.patch("/assets/{asset_id}")
async def update_cng_asset(
    asset_id: str,
    payload: CngAssetUpdate,
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    aid = _parse_oid(asset_id, "asset_id")
    asset = await CngAsset.find_one(CngAsset.id == aid, CngAsset.pump_id == pump.id)
    if not asset:
        raise HTTPException(status_code=404, detail="CNG asset not found")

    if payload.assetCode is not None:
        asset.asset_code = payload.assetCode.strip().upper()
    if payload.assetType is not None:
        at = payload.assetType.strip().upper()
        if at not in ALLOWED_ASSET_TYPES:
            raise HTTPException(status_code=400, detail="Invalid assetType")
        asset.asset_type = at
    if payload.serialNumber is not None:
        asset.serial_number = payload.serialNumber.strip() or None
    if payload.manufacturer is not None:
        asset.manufacturer = payload.manufacturer.strip() or None
    if payload.installationDate is not None:
        try:
            asset.installation_date = parse_date_only(payload.installationDate, "installationDate") if payload.installationDate else None
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
    if payload.active is not None:
        asset.active = payload.active
    asset.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    await asset.save()
    return serialize_asset(asset)


@router.delete("/assets/{asset_id}")
async def delete_cng_asset(
    asset_id: str,
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    aid = _parse_oid(asset_id, "asset_id")
    asset = await CngAsset.find_one(CngAsset.id == aid, CngAsset.pump_id == pump.id)
    if not asset:
        raise HTTPException(status_code=404, detail="CNG asset not found")
    await asset.delete()
    return {"success": True, "id": asset_id}


@router.get("/records")
async def list_hydrotest_records(
    pump_id: str = Query(...),
    q: Optional[str] = Query(None),
    result: Optional[str] = Query(None),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    records = await HydrotestRecord.find(HydrotestRecord.pump_id == pump.id).sort("-test_date").to_list()
    assets = await CngAsset.find(CngAsset.pump_id == pump.id).to_list()
    vehicles = await CngVehicle.find(CngVehicle.pump_id == pump.id).to_list()
    a_by_id = {str(a.id): a for a in assets}
    v_by_id = {str(v.id): v for v in vehicles}

    if result:
        rf = result.strip().upper()
        records = [r for r in records if r.result == rf]

    out = []
    for r in records:
        row = serialize_record(r)
        asset = a_by_id.get(str(r.asset_id))
        veh = v_by_id.get(str(r.vehicle_id))
        row["assetCode"] = asset.asset_code if asset else None
        row["vehiclePlate"] = veh.plate_number if veh else None
        row["ownerName"] = veh.owner_name if veh else None
        out.append(row)

    if q:
        ql = q.strip().lower()
        out = [
            it
            for it in out
            if ql in (it.get("certificateReference") or "").lower()
            or ql in (it.get("performedBy") or "").lower()
            or ql in (it.get("vehiclePlate") or "").lower()
            or ql in (it.get("assetCode") or "").lower()
        ]
    return {"items": out, "total": len(out)}


@router.post("/records", status_code=status.HTTP_201_CREATED)
async def create_hydrotest_record(
    payload: HydrotestRecordCreate,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(payload.pump_id, current_user)
    aid = _parse_oid(payload.assetId, "assetId")
    asset = await CngAsset.find_one(CngAsset.id == aid, CngAsset.pump_id == pump.id, CngAsset.active == True)
    if not asset:
        raise HTTPException(status_code=400, detail="Selected active CNG asset was not found")

    try:
        test_date = parse_date_only(payload.testDate, "testDate")
        next_due = parse_date_only(payload.nextDueDate, "nextDueDate")
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    if next_due < test_date:
        raise HTTPException(status_code=400, detail="nextDueDate cannot be earlier than testDate")

    res = (payload.result or "").strip().upper()
    if res not in RESULTS:
        raise HTTPException(status_code=400, detail="result must be PASS, FAIL, or PENDING")

    performed_by = (payload.performedBy or "").strip()
    if not performed_by:
        raise HTTPException(status_code=400, detail="performedBy (testing provider) is required")

    cert_ref = (payload.certificateReference or "").strip() or None
    if cert_ref:
        dup = await HydrotestRecord.find_one(
            HydrotestRecord.pump_id == pump.id,
            HydrotestRecord.certificate_reference == cert_ref,
        )
        if dup:
            raise HTTPException(status_code=409, detail=f"Certificate reference '{cert_ref}' already exists")

    rec = HydrotestRecord(
        pump_id=pump.id,
        asset_id=asset.id,
        vehicle_id=asset.vehicle_id,
        test_date=test_date,
        next_due_date=next_due,
        performed_by=performed_by,
        result=res,
        certificate_reference=cert_ref,
        notes=(payload.notes or "").strip() or None,
        record_source="OPERATOR",
    )
    await rec.insert()
    return serialize_record(rec)


@router.get("/records/{record_id}")
async def get_hydrotest_record(
    record_id: str,
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    rid = _parse_oid(record_id, "record_id")
    rec = await HydrotestRecord.find_one(HydrotestRecord.id == rid, HydrotestRecord.pump_id == pump.id)
    if not rec:
        raise HTTPException(status_code=404, detail="Hydrotest record not found")
    return serialize_record(rec)


@router.patch("/records/{record_id}")
async def update_hydrotest_record(
    record_id: str,
    payload: HydrotestRecordUpdate,
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    rid = _parse_oid(record_id, "record_id")
    rec = await HydrotestRecord.find_one(HydrotestRecord.id == rid, HydrotestRecord.pump_id == pump.id)
    if not rec:
        raise HTTPException(status_code=404, detail="Hydrotest record not found")

    test_date = rec.test_date
    next_due = rec.next_due_date
    try:
        if payload.testDate is not None:
            test_date = parse_date_only(payload.testDate, "testDate")
        if payload.nextDueDate is not None:
            next_due = parse_date_only(payload.nextDueDate, "nextDueDate")
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    if next_due < test_date:
        raise HTTPException(status_code=400, detail="nextDueDate cannot be earlier than testDate")

    if payload.result is not None:
        res = payload.result.strip().upper()
        if res not in RESULTS:
            raise HTTPException(status_code=400, detail="result must be PASS, FAIL, or PENDING")
        rec.result = res
    if payload.performedBy is not None:
        if not payload.performedBy.strip():
            raise HTTPException(status_code=400, detail="performedBy cannot be empty")
        rec.performed_by = payload.performedBy.strip()
    if payload.certificateReference is not None:
        cert = payload.certificateReference.strip() or None
        if cert:
            dup = await HydrotestRecord.find_one(
                HydrotestRecord.pump_id == pump.id,
                HydrotestRecord.certificate_reference == cert,
                HydrotestRecord.id != rec.id,
            )
            if dup:
                raise HTTPException(status_code=409, detail=f"Certificate reference '{cert}' already exists")
        rec.certificate_reference = cert
    if payload.notes is not None:
        rec.notes = payload.notes.strip() or None

    rec.test_date = test_date
    rec.next_due_date = next_due
    rec.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    await rec.save()
    return serialize_record(rec)


@router.delete("/records/{record_id}")
async def delete_hydrotest_record(
    record_id: str,
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    rid = _parse_oid(record_id, "record_id")
    rec = await HydrotestRecord.find_one(HydrotestRecord.id == rid, HydrotestRecord.pump_id == pump.id)
    if not rec:
        raise HTTPException(status_code=404, detail="Hydrotest record not found")
    await rec.delete()
    return {"success": True, "id": record_id}


@router.get("/lookup")
async def lookup_vehicle_hydrotest(
    plate: str = Query(...),
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    return await verify_and_record_plate(pump.id, plate=plate, confidence=1.0, source="MANUAL_LOOKUP")


@router.post("/verify-plate")
async def verify_plate_endpoint(
    payload: PlateVerifyRequest,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(payload.pump_id, current_user)
    if payload.operatorConfirmed and not (payload.reviewReason or "").strip():
        raise HTTPException(status_code=400, detail="reviewReason is required when confirming plate manually")
    return await verify_and_record_plate(
        pump.id,
        plate=payload.plate,
        confidence=payload.confidence,
        source=payload.source,
        operator_confirmed=payload.operatorConfirmed,
        review_reason=payload.reviewReason,
    )


@router.post("/scan/live-frame")
async def scan_live_camera_frame(
    payload: LiveFrameScanRequest,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(payload.pump_id, current_user)
    scan_res = await scan_live_frame_b64(payload.image)
    if not scan_res.get("detected") or not scan_res.get("plate"):
        return {
            "detected": False,
            "plate": None,
            "confidence": scan_res.get("confidence"),
            "engine": scan_res.get("engine"),
            "scannerAvailable": scan_res.get("scannerAvailable", False),
            "message": scan_res.get("message") or scan_res.get("error") or "No license plate detected in frame",
            "decision": None,
        }
    ver = await verify_and_record_plate(
        pump.id,
        plate=scan_res["plate"],
        confidence=scan_res.get("confidence", 0.0),
        source="LIVE_CAMERA",
    )
    return {
        **ver,
        "box": scan_res.get("box"),
        "boxNormalized": scan_res.get("boxNormalized"),
        "elapsedMs": scan_res.get("elapsedMs"),
        "engine": scan_res.get("engine"),
    }


@router.post("/scan/upload")
async def scan_uploaded_media(
    pump_id: str = Form(...),
    plate_hint: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    scan_res = {"detected": False, "plate": None, "confidence": None, "candidates": [], "engine": "manual"}
    filename = file.filename if file else None

    if file is not None:
        ext = pathlib.Path(file.filename or "upload.jpg").suffix.lower() or ".jpg"
        allowed_exts = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".mp4", ".avi", ".mov", ".mkv"}
        if ext not in allowed_exts:
            raise HTTPException(status_code=415, detail="Unsupported media file format")
        content = await file.read()
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(content)
            tmp_path = pathlib.Path(tmp.name)
        try:
            scan_res = await scan_media_file(tmp_path)
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass

    chosen_plate = scan_res.get("plate") or (plate_hint.strip() if plate_hint else None)
    if not chosen_plate:
        return {
            "detected": False,
            "plate": None,
            "candidates": scan_res.get("candidates", []),
            "scannerAvailable": scan_res.get("scannerAvailable", False),
            "engine": scan_res.get("engine"),
            "message": scan_res.get("message") or "No plate detected automatically. Enter plate manually to verify.",
        }

    conf = scan_res.get("confidence") if scan_res.get("plate") else 1.0
    ver = await verify_and_record_plate(
        pump.id,
        plate=chosen_plate,
        confidence=conf,
        source="MANUAL_UPLOAD",
        operator_confirmed=bool(not scan_res.get("plate") and plate_hint),
        review_reason="Operator entered plate during media scan" if (not scan_res.get("plate") and plate_hint) else None,
        original_filename=filename,
    )
    return {**ver, "candidates": scan_res.get("candidates", []), "engine": scan_res.get("engine")}


@router.post("/check")
async def hydrotesting_check(
    test_data: HydroTestCreate,
    current_user: User = Depends(require_role(["pump_owner"])),
):
    """ANPR & Interlock Hydrotesting Check (supports MongoDB ObjectId pump_id strings)."""
    pump = await _verify_pump_ownership(test_data.pump_id, current_user)
    ver = await verify_and_record_plate(
        pump.id,
        plate=test_data.vehicle_plate,
        confidence=test_data.confidence if test_data.confidence is not None else 1.0,
        source=test_data.source or "GATEWAY_CHECK",
        review_reason=test_data.remarks,
    )
    legacy_status = "passed" if ver["decision"] == "DISPENSING_ALLOWED" else "failed"
    return {
        **ver,
        "vehicle_plate": ver["plate"],
        "status": legacy_status,
        "anpr_confidence": round((ver["confidence"] or 0.0) * 100, 1),
        "message": ver["explanation"],
        "remarks": test_data.remarks,
    }


@router.get("/recent-checks/{pump_id}")
async def get_recent_hydrotests(
    pump_id: str,
    limit: int = Query(25, ge=1, le=100),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    logs = await HydrotestVerification.find(HydrotestVerification.pump_id == pump.id).sort("-created_at").limit(limit).to_list()
    return {
        "pump_id": str(pump.id),
        "recent_checks": [
            {
                "id": str(item.id),
                "vehicle_plate": item.vehicle_plate or item.normalized_plate or item.detected_plate,
                "status": "passed" if item.decision == "DISPENSING_ALLOWED" else "failed",
                "decision": item.decision,
                "hydrotestStatus": item.hydrotest_status,
                "fuelingEligibility": item.fueling_eligibility,
                "explanation": item.explanation,
                "source": item.source,
                "checked_at": item.created_at.isoformat() if item.created_at else None,
                "confidence": round((item.confidence or 0.0) * 100, 1) if item.confidence is not None else None,
            }
            for item in logs
        ],
    }


@router.post("/validate-vehicle")
async def validate_vehicle(
    vehicle_plate: str = Query(...),
    pump_id: str = Query(...),
    current_user: User = Depends(require_role(["pump_owner"])),
):
    pump = await _verify_pump_ownership(pump_id, current_user)
    ver = await verify_and_record_plate(pump.id, plate=vehicle_plate, confidence=1.0, source="MANUAL_LOOKUP")
    return {
        **ver,
        "vehicle_plate": ver["plate"],
        "owner_name": ver["vehicle"]["ownerName"] if ver.get("vehicle") else None,
        "hydrotest_status": ver["hydrotestStatus"],
    }
