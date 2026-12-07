from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel, EmailStr, Field

from src.core.config import settings
from src.core.dependencies import get_current_active_user
from src.db.models.support import SupportTicket
from src.db.models.user import User

router = APIRouter(prefix="/support", tags=["support"])
_optional_bearer = HTTPBearer(auto_error=False)


class PublicTicketCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    category: str = Field(default="General Inquiry", max_length=120)
    message: str = Field(..., min_length=5, max_length=4000)
    subject: Optional[str] = Field(default=None, max_length=200)
    priority: Optional[str] = Field(default="medium")


async def _try_resolve_user(creds: Optional[HTTPAuthorizationCredentials]) -> Optional[User]:
    if not creds or not creds.credentials:
        return None
    try:
        payload = jwt.decode(creds.credentials, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        email = (payload.get("sub") or "").strip().lower()
        if not email:
            return None
        return await User.find_one(User.email == email)
    except JWTError:
        return None


@router.post("/tickets", status_code=201)
async def create_support_ticket(
    payload: PublicTicketCreate,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_optional_bearer),
):
    """Create a persistent support or Company sales inquiry ticket (public or authenticated)."""
    user = await _try_resolve_user(creds)
    allowed_priorities = {"low", "medium", "high", "urgent"}
    prio = (payload.priority or "medium").lower()
    if prio not in allowed_priorities:
        prio = "medium"

    if any(label in f"{payload.category or ''} {payload.subject or ''}".lower() for label in ("company sales", "enterprise")):
        prio = "high"

    subj = (payload.subject or f"[{payload.category}] Support Request from {payload.name}").strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    ticket = SupportTicket(
        subject=subj,
        status="open",
        priority=prio,
        category=payload.category,
        user_id=user.id if user else None,
        reporter_name=payload.name.strip(),
        reporter_email=str(payload.email).strip().lower(),
        messages=[
            {
                "sender": "user",
                "senderName": payload.name.strip(),
                "message": payload.message.strip(),
                "timestamp": now_iso,
            }
        ],
    )
    await ticket.insert()
    ref_code = f"FF-TKT-{str(ticket.id)[-6:].upper()}"
    return {
        "success": True,
        "message": "Support ticket created successfully.",
        "data": {
            "id": str(ticket.id),
            "reference": ref_code,
            "status": ticket.status,
            "priority": ticket.priority,
            "category": ticket.category,
        },
    }


@router.get("/my-tickets")
async def list_my_support_tickets(current_user: User = Depends(get_current_active_user)):
    """Return support tickets opened by the authenticated user."""
    tickets = await SupportTicket.find(SupportTicket.user_id == current_user.id).sort("-created_at").to_list()
    return {
        "success": True,
        "data": {
            "tickets": [
                {
                    "id": str(t.id),
                    "reference": f"FF-TKT-{str(t.id)[-6:].upper()}",
                    "subject": t.subject,
                    "status": t.status,
                    "priority": t.priority,
                    "category": t.category,
                    "created_at": t.created_at.isoformat() if t.created_at else None,
                    "messages": t.messages,
                }
                for t in tickets
            ]
        },
    }
