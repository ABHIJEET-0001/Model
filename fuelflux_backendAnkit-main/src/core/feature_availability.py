from fastapi import HTTPException

from src.core.config import settings


async def require_hydrotesting_launch():
    """Fail closed before any scanner, database action or upload until launch."""
    if not settings.HYDROTESTING_LAUNCHED:
        raise HTTPException(status_code=503, detail={
            "code": "FEATURE_COMING_SOON",
            "feature": "hydrotesting",
            "message": "Hydrotesting & Safety — Coming Soon",
        })
