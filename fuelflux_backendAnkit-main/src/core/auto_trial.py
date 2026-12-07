# Free trials have been discontinued. New stations remain locked until paid UPI verification.

from beanie import PydanticObjectId
import structlog

from src.db.models.subscription import PumpSubscription

log = structlog.get_logger()


async def auto_assign_default_trial(pump_id: PydanticObjectId, owner_id: PydanticObjectId) -> PumpSubscription | None:
    """No-op: automatic free trials are disabled; stations must complete paid UPI activation."""
    log.info("Skipping free trial auto-assignment; paid UPI subscription required.", pump_id=str(pump_id))
    return None
