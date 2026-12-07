"""Domain validation & dispenser interlock logic ported from hydrotesting-service."""
from datetime import datetime, timedelta, timezone
import re
from typing import Any, Dict, List, Optional, Tuple

PLATE_PATTERN = re.compile(
    r"^(?:[A-Z]{2}[0-9]{1,2}[A-Z]{1,3}[0-9]{1,4}|[0-9]{2}BH[0-9]{4}[A-HJ-NP-Z]{1,2})$"
)
RESULTS = {"PASS", "FAIL", "PENDING"}
IST_TZ = timezone(timedelta(hours=5, minutes=30))


def ist_today_iso() -> str:
    return datetime.now(IST_TZ).date().isoformat()


def normalize_plate(value: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper().strip())


def validate_plate(value: Optional[str]) -> Tuple[bool, str, Optional[str]]:
    raw = str(value or "").strip()
    normalized = normalize_plate(raw)
    if not normalized:
        return False, normalized, "Registration number is required."
    if not re.match(r"^[A-Z0-9\s-]+$", raw, re.IGNORECASE):
        return False, normalized, "Use only letters, digits, spaces, or hyphens in a registration number."
    if len(normalized) < 7 or len(normalized) > 11:
        return False, normalized, "Enter a supported Indian registration format (7-11 alphanumeric chars)."
    if not PLATE_PATTERN.match(normalized):
        return False, normalized, "Registration format not recognized; operator manual review may be required."
    return True, normalized, None


def parse_date_only(value: str, field: str = "date") -> str:
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", value.strip()):
        raise ValueError(f"{field} must use YYYY-MM-DD format.")
    clean = value.strip()
    try:
        datetime.strptime(clean, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"{field} is not a valid calendar date.") from exc
    return clean


def asset_status(test_doc: Optional[Dict[str, Any]], today: Optional[str] = None, due_soon_days: int = 30) -> str:
    if not test_doc:
        return "NO_RECORD"
    result = str(test_doc.get("result") or "").strip().upper()
    if result not in RESULTS:
        return "REVIEW_REQUIRED"
    if result == "FAIL":
        return "FAILED"
    if result == "PENDING":
        return "PENDING"

    due_str = str(test_doc.get("next_due_date") or test_doc.get("nextDueDate") or "").strip()[:10]
    if not due_str:
        return "REVIEW_REQUIRED"
    try:
        due_dt = datetime.strptime(due_str, "%Y-%m-%d").date()
        ref_str = today or ist_today_iso()
        ref_dt = datetime.strptime(ref_str[:10], "%Y-%m-%d").date()
    except ValueError:
        return "REVIEW_REQUIRED"

    days = (due_dt - ref_dt).days
    if days < 0:
        return "OVERDUE"
    if days <= due_soon_days:
        return "DUE_SOON"
    return "VALID"


def decision_for_assets(
    statuses: List[str], identity_confidence: Optional[float], threshold: float = 0.62
) -> Tuple[str, List[str]]:
    if identity_confidence is None or identity_confidence < threshold:
        return "HOLD_LOW_OCR_CONFIDENCE", ["LOW_OCR_CONFIDENCE"]
    if not statuses:
        return "HOLD_ASSET_LINK_MISSING", ["NO_ACTIVE_CNG_ASSET"]
    if "NO_RECORD" in statuses:
        return "HOLD_NO_HYDROTEST_RECORD", ["HYDROTEST_RECORD_MISSING"]
    if "FAILED" in statuses:
        return "DO_NOT_DISPENSE_FAILED", ["LATEST_TEST_FAILED"]
    if "OVERDUE" in statuses:
        return "DO_NOT_DISPENSE_OVERDUE", ["HYDROTEST_OVERDUE"]
    if "PENDING" in statuses:
        return "HOLD_PENDING_TEST", ["TEST_PENDING"]
    if "REVIEW_REQUIRED" in statuses:
        return "REVIEW_REQUIRED", ["CONFLICTING_OR_INVALID_TEST_DATA"]
    if "DUE_SOON" in statuses:
        return "REVIEW_REQUIRED", ["TEST_DUE_SOON_REVIEW_POLICY"]
    if all(s == "VALID" for s in statuses):
        return "DISPENSING_ALLOWED", ["ALL_LINKED_ASSETS_HAVE_CURRENT_PASSING_TESTS"]
    return "REVIEW_REQUIRED", ["UNHANDLED_STATUS_COMBINATION"]


def overall_hydrotest_status(statuses: List[str]) -> str:
    if not statuses:
        return "NO_RECORD"
    priority = ["FAILED", "OVERDUE", "NO_RECORD", "PENDING", "REVIEW_REQUIRED", "DUE_SOON", "VALID"]
    for st in priority:
        if st in statuses:
            return st
    return "REVIEW_REQUIRED"


def summarize_verification(vehicle_found: bool, evaluations: List[Dict[str, Any]], decision: str) -> Dict[str, Any]:
    statuses = [ev.get("status", "NO_RECORD") for ev in evaluations]
    hydro_status = overall_hydrotest_status(statuses)
    all_valid = bool(statuses) and all(s == "VALID" for s in statuses)
    eligible = "ELIGIBLE" if (decision == "DISPENSING_ALLOWED" and vehicle_found and all_valid) else "NOT_ELIGIBLE"
    return {
        "vehicleRegistered": bool(vehicle_found),
        "linkedAssetCount": len(evaluations),
        "hydrotestStatus": hydro_status,
        "allRequiredAssetsValid": all_valid,
        "fuelingEligibility": eligible,
    }


def explanation_for_decision(decision: str, evaluations: List[Dict[str, Any]]) -> str:
    messages = {
        "DISPENSING_ALLOWED": "Plate verified and every linked CNG cylinder has a current passing hydrotest record.",
        "DO_NOT_DISPENSE_FAILED": "Dispensing blocked: at least one linked CNG asset has a FAILED hydrotest.",
        "DO_NOT_DISPENSE_OVERDUE": "Dispensing blocked: at least one linked CNG asset has an OVERDUE hydrotest.",
        "HOLD_NO_HYDROTEST_RECORD": "Held: at least one linked CNG asset has no hydrotest record.",
        "HOLD_PENDING_TEST": "Held: at least one linked CNG asset has a PENDING hydrotest.",
        "REVIEW_REQUIRED": "Operator review required: asset test is due soon or inspection data needs confirmation.",
        "HOLD_ASSET_LINK_MISSING": "Held: no active CNG cylinder/asset is linked to this vehicle.",
        "HOLD_VEHICLE_NOT_FOUND": "Held: no registered CNG vehicle matches the scanned plate.",
        "HOLD_LOW_OCR_CONFIDENCE": "Held: OCR confidence is below automatic authorization threshold.",
        "HOLD_PLATE_UNREADABLE": "Held: scanned number plate could not be validated.",
    }
    base = messages.get(decision, f"Decision: {decision}.")
    if evaluations:
        summary = "; ".join(f"{e.get('assetCode', 'Asset')}: {e.get('status')}" for e in evaluations)
        return f"{base} ({summary})"
    return base
