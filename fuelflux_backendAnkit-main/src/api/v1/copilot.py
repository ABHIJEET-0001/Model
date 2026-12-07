"""
FuelFlux AI Copilot FastAPI Router (/api/v1/copilot).
Strictly authenticated (pump_owner or admin), ownership-verified, rate-limited,
and read-only by default.
"""
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from src.core.dependencies import require_role
from src.db.models.user import User
from src.services.copilot_service import (
    CopilotRateLimitError,
    check_copilot_rate_limit,
    get_copilot_context_summary,
    process_copilot_chat,
)

router = APIRouter(prefix="/copilot", tags=["copilot"])


class CopilotHistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=1500)
    topic: Optional[str] = Field(default=None, max_length=40)


class CopilotChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1500)
    pump_id: Optional[str] = Field(default=None, max_length=64)
    history: List[CopilotHistoryTurn] = Field(default_factory=list, max_length=10)

    @field_validator("message")
    @classmethod
    def validate_non_empty_message(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Message cannot be blank")
        return cleaned


@router.get("/context")
async def get_copilot_context(
    pump_id: Optional[str] = Query(default=None),
    current_user: User = Depends(require_role(["pump_owner"])),
) -> Dict[str, Any]:
    """Return authenticated owner's pump context, AI provider status, and suggested queries."""
    return await get_copilot_context_summary(current_user, requested_pump_id=pump_id)


@router.post("/chat")
async def copilot_chat(
    payload: CopilotChatRequest,
    current_user: User = Depends(require_role(["pump_owner"])),
) -> Dict[str, Any]:
    """Answer FuelFlux platform or authenticated live station telemetry questions."""
    try:
        check_copilot_rate_limit(str(current_user.id))
    except CopilotRateLimitError as rl:
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(rl.retry_after)},
            content={"detail": rl.message},
        )

    history_dicts = [t.model_dump() for t in payload.history]
    return await process_copilot_chat(
        user=current_user,
        message=payload.message,
        pump_id=payload.pump_id,
        history=history_dicts,
    )
