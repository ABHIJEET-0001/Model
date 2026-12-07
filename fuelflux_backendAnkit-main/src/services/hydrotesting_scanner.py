"""Bridge to fuelflux-main/hydrotesting-service CV worker (YOLOv8-Plate + ALPR)."""
import asyncio
import json
import pathlib
import sys
import tempfile
from typing import Any, Dict
import httpx
import structlog

from src.core.config import settings

log = structlog.get_logger()

HYDROTEST_SERVICE_DIR = (
    pathlib.Path(__file__).resolve().parents[3] / "hydrotesting-service"
)
CV_WORKER_SCRIPT = HYDROTEST_SERVICE_DIR / "cv_worker" / "scan_media.py"
HYDROTEST_VENV_PYTHON = HYDROTEST_SERVICE_DIR / ".venv" / "Scripts" / "python.exe"


def _resolve_cv_python() -> str:
    if HYDROTEST_VENV_PYTHON.exists():
        return str(HYDROTEST_VENV_PYTHON)
    # Check sibling original venv if present
    alt = HYDROTEST_SERVICE_DIR.parents[1].parent / "fuelflux-cng-verification" / ".venv" / "Scripts" / "python.exe"
    if alt.exists():
        return str(alt)
    return sys.executable


async def scan_live_frame_b64(image_b64: str) -> Dict[str, Any]:
    """
    Send a base64 camera frame to the persistent CV live_server if running,
    otherwise try scan_media.py subprocess on a temporary file.
    """
    live_url = (settings.LIVE_SCAN_URL or "http://127.0.0.1:5050").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.post(f"{live_url}/scan-frame", json={"image": image_b64})
            if resp.status_code == 200:
                data = resp.json()
                data["engine"] = "live_cv_server"
                return data
    except Exception:
        pass

    # Fallback: decode image bytes to temp file and run cv_worker/scan_media.py
    import base64
    raw_b64 = image_b64.split(",", 1)[1] if "," in image_b64 else image_b64
    try:
        img_bytes = base64.b64decode(raw_b64)
    except Exception:
        return {"detected": False, "plate": None, "error": "Invalid base64 image payload", "engine": "error"}

    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        tmp.write(img_bytes)
        tmp_path = pathlib.Path(tmp.name)

    try:
        res = await scan_media_file(tmp_path)
        return res
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass


async def scan_media_file(media_path: pathlib.Path) -> Dict[str, Any]:
    """Invoke hydrotesting-service/cv_worker/scan_media.py safely in a subprocess."""
    if not CV_WORKER_SCRIPT.exists():
        return {
            "detected": False,
            "plate": None,
            "candidates": [],
            "scannerAvailable": False,
            "engine": "unavailable",
            "message": "CV worker script not found; use manual plate verification.",
        }

    py_exec = _resolve_cv_python()
    try:
        proc = await asyncio.create_subprocess_exec(
            py_exec,
            str(CV_WORKER_SCRIPT),
            str(media_path),
            cwd=str(HYDROTEST_SERVICE_DIR),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30.0)
        if proc.returncode != 0:
            err_msg = (stderr or b"").decode("utf-8", errors="ignore").strip()[:300]
            log.warning("hydrotest_cv_worker_error", code=proc.returncode, err=err_msg)
            return {
                "detected": False,
                "plate": None,
                "candidates": [],
                "scannerAvailable": False,
                "engine": "cv_fallback",
                "message": "ALPR runtime dependencies not active in Python environment; enter plate manually.",
            }

        out_text = (stdout or b"").decode("utf-8", errors="ignore").strip()
        # Parse last JSON line emitted by scan_media.py
        last_line = [ln for ln in out_text.splitlines() if ln.strip().startswith("{")][-1]
        parsed = json.loads(last_line)
        candidates = parsed.get("candidates") or []
        best = parsed.get("best") or (candidates[0] if candidates else None)
        plate = (best.get("plate") if isinstance(best, dict) else None) or parsed.get("plate")
        conf = (best.get("confidence") if isinstance(best, dict) else None) or parsed.get("confidence")
        return {
            "detected": bool(plate),
            "plate": plate,
            "confidence": conf,
            "candidates": candidates,
            "scannerAvailable": True,
            "engine": "yolov8_fast_alpr",
        }
    except Exception as exc:
        log.warning("hydrotest_cv_subprocess_failed", error=str(exc))
        return {
            "detected": False,
            "plate": None,
            "candidates": [],
            "scannerAvailable": False,
            "engine": "cv_fallback",
            "message": "Manual plate entry mode active.",
        }
