"""Database service for FuelFlux CNG Hydrotesting & Vehicle Compliance."""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from beanie import PydanticObjectId
import structlog

from src.db.models.hydrotesting import (
    CngAsset,
    CngVehicle,
    HydrotestRecord,
    HydrotestVerification,
)
from src.services.hydrotesting_domain import (
    asset_status,
    decision_for_assets,
    explanation_for_decision,
    ist_today_iso,
    normalize_plate,
    summarize_verification,
    validate_plate,
)

log = structlog.get_logger()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def serialize_vehicle(v: CngVehicle) -> Dict[str, Any]:
    return {
        "id": str(v.id),
        "pump_id": str(v.pump_id),
        "plateNumber": v.plate_number,
        "plateNumberNormalized": v.plate_number_normalized,
        "vehicleCategory": v.vehicle_category,
        "make": v.make,
        "model": v.model,
        "ownerName": v.owner_name,
        "driverPhone": v.driver_phone,
        "notes": v.notes,
        "recordSource": v.record_source,
        "active": v.active,
        "createdAt": v.created_at.isoformat() if v.created_at else None,
        "updatedAt": v.updated_at.isoformat() if v.updated_at else None,
    }


def serialize_asset(a: CngAsset, status_str: Optional[str] = None, latest_record: Optional[HydrotestRecord] = None) -> Dict[str, Any]:
    return {
        "id": str(a.id),
        "pump_id": str(a.pump_id),
        "vehicleId": str(a.vehicle_id),
        "assetCode": a.asset_code,
        "assetType": a.asset_type,
        "serialNumber": a.serial_number,
        "manufacturer": a.manufacturer,
        "installationDate": a.installation_date,
        "recordSource": a.record_source,
        "active": a.active,
        "computedStatus": status_str or "NO_RECORD",
        "latestTestDate": latest_record.test_date if latest_record else None,
        "latestNextDueDate": latest_record.next_due_date if latest_record else None,
        "latestResult": latest_record.result if latest_record else None,
        "createdAt": a.created_at.isoformat() if a.created_at else None,
        "updatedAt": a.updated_at.isoformat() if a.updated_at else None,
    }


def serialize_record(r: HydrotestRecord) -> Dict[str, Any]:
    return {
        "id": str(r.id),
        "pump_id": str(r.pump_id),
        "assetId": str(r.asset_id),
        "vehicleId": str(r.vehicle_id),
        "testDate": r.test_date,
        "nextDueDate": r.next_due_date,
        "performedBy": r.performed_by,
        "result": r.result,
        "certificateReference": r.certificate_reference,
        "notes": r.notes,
        "recordSource": r.record_source,
        "computedStatus": asset_status({"result": r.result, "next_due_date": r.next_due_date}),
        "createdAt": r.created_at.isoformat() if r.created_at else None,
        "updatedAt": r.updated_at.isoformat() if r.updated_at else None,
    }


async def find_registered_vehicle(pump_id: PydanticObjectId, normalized_plate: str) -> Optional[CngVehicle]:
    if not normalized_plate:
        return None
    v = await CngVehicle.find_one(
        CngVehicle.pump_id == pump_id,
        CngVehicle.plate_number_normalized == normalized_plate,
        CngVehicle.active == True,
    )
    if v:
        return v

    # Fallback partial / single-char OCR match for long plates (>=8)
    if len(normalized_plate) >= 7:
        candidates = await CngVehicle.find(CngVehicle.pump_id == pump_id, CngVehicle.active == True).to_list()
        for item in candidates:
            vn = item.plate_number_normalized or normalize_plate(item.plate_number)
            if vn == normalized_plate:
                return item
            if len(normalized_plate) >= 8 and (vn.startswith(normalized_plate) or normalized_plate.startswith(vn)):
                return item
            if len(vn) == len(normalized_plate) and vn[:2] == normalized_plate[:2]:
                diffs = sum(1 for a, b in zip(vn, normalized_plate) if a != b)
                if diffs <= 1:
                    return item
    return None


async def get_asset_evaluations(pump_id: PydanticObjectId, vehicle_id: PydanticObjectId) -> List[Dict[str, Any]]:
    assets = await CngAsset.find(
        CngAsset.pump_id == pump_id,
        CngAsset.vehicle_id == vehicle_id,
        CngAsset.active == True,
    ).to_list()

    evaluations: List[Dict[str, Any]] = []
    today = ist_today_iso()
    for asset in assets:
        recs = await HydrotestRecord.find(
            HydrotestRecord.asset_id == asset.id
        ).sort([("test_date", -1), ("created_at", -1)]).limit(1).to_list()
        latest = recs[0] if recs else None
        latest_dict = (
            {
                "id": str(latest.id),
                "testDate": latest.test_date,
                "next_due_date": latest.next_due_date,
                "nextDueDate": latest.next_due_date,
                "result": latest.result,
                "performedBy": latest.performed_by,
                "certificateReference": latest.certificate_reference,
                "notes": latest.notes,
            }
            if latest
            else None
        )
        evaluations.append(
            {
                "assetId": str(asset.id),
                "assetCode": asset.asset_code,
                "assetType": asset.asset_type,
                "serialNumber": asset.serial_number,
                "test": latest_dict,
                "status": asset_status(latest_dict, today=today, due_soon_days=30),
            }
        )
    return evaluations


async def verify_and_record_plate(
    pump_id: PydanticObjectId,
    plate: str,
    confidence: Optional[float] = 1.0,
    source: str = "MANUAL_LOOKUP",
    operator_confirmed: bool = False,
    review_reason: Optional[str] = None,
    original_filename: Optional[str] = None,
    ocr_threshold: float = 0.62,
) -> Dict[str, Any]:
    ok, normalized, msg = validate_plate(plate)
    relaxed_manual = operator_confirmed and bool(normalized) and len(normalized) >= 7
    syntax_accepted = ok or relaxed_manual
    plausible = bool(normalized) and len(normalized) >= 7
    low_conf = confidence is None or float(confidence) < ocr_threshold

    vehicle: Optional[CngVehicle] = None
    evaluations: List[Dict[str, Any]] = []

    if not plausible:
        decision = "HOLD_PLATE_UNREADABLE"
        reason_codes = ["PLATE_MISSING_OR_TOO_SHORT"]
        explanation = msg or "No plausible registration plate could be read."
    else:
        vehicle = await find_registered_vehicle(pump_id, normalized)
        if vehicle:
            evaluations = await get_asset_evaluations(pump_id, vehicle.id)

        if not syntax_accepted and not operator_confirmed:
            decision = "HOLD_PLATE_UNREADABLE"
            reason_codes = ["PLATE_FORMAT_UNSUPPORTED"]
            explanation = f"{msg or 'Unsupported plate format.'}"
        elif not vehicle:
            decision = "HOLD_LOW_OCR_CONFIDENCE" if (low_conf and not operator_confirmed) else "HOLD_VEHICLE_NOT_FOUND"
            reason_codes = ["LOW_OCR_CONFIDENCE_NO_TRUSTED_MATCH" if low_conf else "NO_ACTIVE_VEHICLE_MATCH"]
            explanation = (
                "OCR confidence is too low for automatic lookup."
                if decision == "HOLD_LOW_OCR_CONFIDENCE"
                else "No registered CNG vehicle matches this number plate at your station."
            )
        elif low_conf and not operator_confirmed:
            decision = "HOLD_LOW_OCR_CONFIDENCE"
            reason_codes = ["LOW_OCR_CONFIDENCE"]
            explanation = "Vehicle found, but OCR confidence is below threshold. Confirm plate manually."
        else:
            effective_conf = ocr_threshold if operator_confirmed else float(confidence or 0.0)
            decision, reason_codes = decision_for_assets(
                [ev["status"] for ev in evaluations],
                effective_conf,
                threshold=ocr_threshold,
            )
            if operator_confirmed:
                reason_codes = [*reason_codes, "PLATE_CONFIRMED_BY_OPERATOR"]
            explanation = explanation_for_decision(decision, evaluations)

    summary = summarize_verification(bool(vehicle), evaluations, decision)
    now = _utc_now()
    ver = HydrotestVerification(
        pump_id=pump_id,
        source=source,
        detected_plate=str(plate or ""),
        normalized_plate=normalized,
        confidence=float(confidence) if confidence is not None else None,
        vehicle_id=vehicle.id if vehicle else None,
        vehicle_plate=vehicle.plate_number if vehicle else None,
        decision=decision,
        hydrotest_status=summary["hydrotestStatus"],
        fueling_eligibility=summary["fuelingEligibility"],
        reason_codes=reason_codes,
        explanation=explanation,
        asset_evaluations=evaluations,
        operator_confirmed=operator_confirmed,
        review_reason=review_reason,
        manual_review_required=(decision != "DISPENSING_ALLOWED"),
        original_filename=original_filename,
        created_at=now,
        updated_at=now,
    )
    await ver.insert()

    hydrotests_flat = [ev["test"] for ev in evaluations if ev.get("test")]
    return {
        "id": str(ver.id),
        "found": bool(vehicle),
        "detected": bool(normalized),
        "plate": vehicle.plate_number if vehicle else normalized,
        "confidence": ver.confidence,
        "decision": decision,
        "reasonCodes": reason_codes,
        "explanation": explanation,
        **summary,
        "vehicle": serialize_vehicle(vehicle) if vehicle else None,
        "assets": evaluations,
        "hydrotests": hydrotests_flat,
        "createdAt": ver.created_at.isoformat(),
    }


def _day_offset(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).date().isoformat()


async def seed_hydrotesting_data_for_pump(pump_id: PydanticObjectId) -> None:
    """Seed representative CNG vehicles, cylinders & hydrotest statuses if none exist."""
    existing = await CngVehicle.find(CngVehicle.pump_id == pump_id).count()
    if existing > 0:
        return

    vehicles_seed = [
        ("RJ14CV0002", "CNG_CAR", "Kia", "Seltos HTX CNG", "Rajesh Sharma", "+919829000001"),
        ("HR26CE7674", "CNG_CAR", "Hyundai", "i20 Magna CNG", "Amit Verma", "+919811000002"),
        ("DL3CBD3885", "CNG_CAR", "Maruti Suzuki", "Wagon R LXi CNG", "Suresh Kumar", "+919810000003"),
        ("GJ06QA2032", "CNG_COMMERCIAL", "Bajaj Auto", "RE 4S CNG", "Ramesh Patel", "+919825000004"),
        ("GJ01AB1234", "CNG_CAR", "Hyundai", "Grand i10 Nios CNG", "Kishore Jani", "+919825000005"),
        ("DL01XY9999", "CNG_COMMERCIAL", "Mahindra", "Supro CNG Maxi", "Capital Deliveries", "+919811000006"),
        ("KA51MM8921", "CNG_COMMERCIAL", "Bajaj", "Compact RE CNG", "Vikram Singh", "+919845000007"),
        ("MH12PQ3049", "CNG_CAR", "Maruti Suzuki", "Ertiga VXi CNG", "GK Gas Logistics", "+919822000008"),
    ]

    v_map: Dict[str, CngVehicle] = {}
    for plate, cat, make, model, owner, phone in vehicles_seed:
        v = CngVehicle(
            pump_id=pump_id,
            plate_number=plate,
            plate_number_normalized=normalize_plate(plate),
            vehicle_category=cat,
            make=make,
            model=model,
            owner_name=owner,
            driver_phone=phone,
            record_source="DEMO",
        )
        await v.insert()
        v_map[plate] = v

    assets_seed = [
        ("CNG-CYL-RJ14-01", "RJ14CV0002", "CNG_CYLINDER", "EKC-2022-998214", "Everest Kanto Cylinder", "2022-04-10"),
        ("CNG-CYL-HR26-02", "HR26CE7674", "CNG_CYLINDER", "RAM-2021-445120", "Rama Cylinders Ltd", "2021-08-15"),
        ("CNG-CYL-DL3C-03", "DL3CBD3885", "CNG_CYLINDER", "EKC-2020-773190", "Everest Kanto Cylinder", "2020-03-20"),
        ("CNG-CYL-GJ06-04", "GJ06QA2032", "CNG_CYLINDER", "MAR-2021-112340", "Maruti Koatsu Cylinders", "2021-11-05"),
        ("CNG-CYL-GJ01-05", "GJ01AB1234", "CNG_CYLINDER", "EKC-2022-881230", "Everest Kanto Cylinder", "2022-02-18"),
        ("CNG-CYL-DL01-06", "DL01XY9999", "CNG_TANK", "EURO-2024-001", "Euro Gas Cylinders", "2024-01-10"),
        ("CNG-CYL-KA51-07", "KA51MM8921", "CNG_CYLINDER", "RAM-2022-551109", "Rama Cylinders Ltd", "2022-07-12"),
        ("CNG-CYL-MH12-08", "MH12PQ3049", "CNG_CYLINDER", "EKC-2021-334901", "Everest Kanto Cylinder", "2021-09-01"),
    ]

    a_map: Dict[str, CngAsset] = {}
    for code, plate, atype, serial, mfr, inst in assets_seed:
        a = CngAsset(
            pump_id=pump_id,
            vehicle_id=v_map[plate].id,
            asset_code=code,
            asset_type=atype,
            serial_number=serial,
            manufacturer=mfr,
            installation_date=inst,
            record_source="DEMO",
        )
        await a.insert()
        a_map[code] = a

    records_seed = [
        ("CNG-CYL-RJ14-01", "PASS", -180, 915, "PESO National Gas Testing Authority", "PESO-CERT-RJ14-001", "Hydrostatic stretch test passed at 300 bar."),
        ("CNG-CYL-HR26-02", "FAIL", -12, 10, "Apex Gas Inspection Lab", "PESO-CERT-HR26-002", "Failed wall-thickness ultrasonic check; cylinder decommissioned."),
        ("CNG-CYL-DL3C-03", "PASS", -1120, -25, "Delhi Metro Testing Center", "PESO-CERT-DL3C-003", "Validity expired 25 days ago; renewal required before dispensing."),
        ("CNG-CYL-GJ06-04", "PASS", -1075, 18, "Gujarat Safety Inspectorate", "PESO-CERT-GJ06-004", "Due for 3-year hydrotest within 18 days."),
        ("CNG-CYL-GJ01-05", "PENDING", -2, 14, "Ahmedabad PESO Lab", "PESO-CERT-GJ01-005", "Awaiting final ultrasonic test certificate sign-off."),
        ("CNG-CYL-KA51-07", "PASS", -90, 1005, "Karnataka Gas Compliance Lab", "PESO-CERT-KA51-007", "Passed hydrostatic hold at 250 bar."),
        ("CNG-CYL-MH12-08", "PASS", -1110, -15, "Pune CNG Testing Authority", "PESO-CERT-MH12-008", "Hydrotest expired 15 days ago."),
    ]
    for acode, res, d_test, d_due, lab, cert, notes in records_seed:
        asset = a_map[acode]
        await HydrotestRecord(
            pump_id=pump_id,
            asset_id=asset.id,
            vehicle_id=asset.vehicle_id,
            test_date=_day_offset(d_test),
            next_due_date=_day_offset(d_due),
            performed_by=lab,
            result=res,
            certificate_reference=cert,
            notes=notes,
            record_source="DEMO",
        ).insert()

    # Seed initial verification log rows so Recent Checks immediately shows real DB history
    await verify_and_record_plate(pump_id, "RJ14CV0002", confidence=0.96, source="LIVE_CAMERA")
    await verify_and_record_plate(pump_id, "HR26CE7674", confidence=0.91, source="LIVE_CAMERA")
    log.info("Seeded hydrotesting demo data for pump", pump_id=str(pump_id))
