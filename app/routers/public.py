"""Public endpoints: pilot intake and the routing-model demo. No registration."""
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import PilotApplication
from security import rate_limit
from services import telegram_notify

router = APIRouter(prefix="/public", tags=["public"])


class PilotIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    company_name: str = Field(min_length=2, max_length=120)
    contact: str = Field(min_length=3, max_length=160)
    comment: str = Field(default="", max_length=2000)
    language: Literal["ru", "en", "kk"] = "ru"
    consent: Literal[True]

    @field_validator("company_name", "contact")
    @classmethod
    def reject_control_characters(cls, value: str) -> str:
        if any(ord(char) < 32 for char in value):
            raise ValueError("Control characters are not allowed")
        return value


@router.post(
    "/pilot",
    status_code=201,
    dependencies=[Depends(rate_limit("pilot", limit=5, window_seconds=3600))],
)
async def submit_pilot(data: PilotIn, background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    application = PilotApplication(
        **data.model_dump(exclude={"consent"}), consent_at=datetime.now(timezone.utc)
    )
    db.add(application)
    await db.flush()
    alert = telegram_notify.pilot_text(application)
    await db.commit()
    # Acknowledge only after the database has accepted the application. The
    # operator alert runs after the response and never fails the request.
    background_tasks.add_task(telegram_notify.send_alert, alert)
    return {"accepted": True}


class RoutingDemoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["atyrau-12", "atyrau-25"] = "atyrau-12"


@router.post(
    "/routing-demo",
    dependencies=[Depends(rate_limit("routing-demo", limit=30, window_seconds=600))],
)
async def routing_demo(data: RoutingDemoIn | None = None):
    """Model P vs B1 and B0 on a fixed fictional Atyrau scenario.

    Served from the precomputed file (no model run, no network); computed live
    and cached in memory only when that file does not match the running model."""
    from services import routing_demo as demo

    scenario = (data or RoutingDemoIn()).scenario
    ready = demo.precomputed(scenario)
    if ready is not None:
        return ready
    from services.routing_model import ModelUnavailable

    try:
        return await demo.demo_result(scenario)
    except ModelUnavailable:
        raise HTTPException(status_code=503, detail="Модель занята, попробуйте через минуту",
                            headers={"Retry-After": "60"}) from None
