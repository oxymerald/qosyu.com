from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from dependencies import get_current_user, require_roles
from models import CollectionZone, RequestStatus, User, UserRole, WasteRequest, ZoneStatus
from schemas import WasteRequestCreate, WasteRequestOut
from security import rate_limit
from services import telegram_notify
from services.geo import refresh_zone_shape

router = APIRouter()


@router.post(
    "/create",
    response_model=WasteRequestOut,
    status_code=201,
    dependencies=[Depends(rate_limit("create-request", limit=30, window_seconds=3600))],
)
async def create_request(
    req: WasteRequestCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.SME)),
):
    new_req = WasteRequest(
        sme_id=current_user.id,
        waste_type=req.waste_type,
        weight_kg=req.weight_kg,
        latitude=req.latitude,
        longitude=req.longitude,
        address=req.address,
        pickup_note=req.pickup_note,
        pickup_from_min=req.pickup_window_min[0],
        pickup_to_min=req.pickup_window_min[1],
        location_geom=func.ST_SetSRID(func.ST_MakePoint(req.longitude, req.latitude), 4326),
        status=RequestStatus.PENDING,
    )
    company_name = current_user.company_name
    db.add(new_req)
    await db.commit()
    await db.refresh(new_req)
    # Operator alert after the response; it never fails or delays the request.
    background_tasks.add_task(telegram_notify.send_alert, telegram_notify.request_text(new_req, company_name))
    return new_req


@router.get("/my", response_model=list[WasteRequestOut])
async def my_requests(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(WasteRequest)
        .where(WasteRequest.sme_id == current_user.id)
        .order_by(WasteRequest.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all()


async def _open_zone_containing(db: AsyncSession, request_id: int) -> CollectionZone | None:
    zones = (
        await db.execute(
            select(CollectionZone)
            .where(CollectionZone.status == ZoneStatus.OPEN)
            .order_by(CollectionZone.id)
            .with_for_update()
        )
    ).scalars().all()
    return next((z for z in zones if request_id in (z.request_ids or [])), None)


@router.delete("/{request_id}", status_code=200)
async def cancel_request(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Отмена, пока заявку не взял переработчик: в ожидании или в ещё открытой зоне."""
    req = await db.get(WasteRequest, request_id)
    if not req or req.sme_id != current_user.id:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    # Порядок блокировок «зона, затем заявка» тот же, что при назначении зоны.
    zone = await _open_zone_containing(db, request_id) if req.status == RequestStatus.CLUSTERED else None
    req = (
        await db.execute(
            select(WasteRequest)
            .where(WasteRequest.id == request_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if req is None:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    if req.status == RequestStatus.CLUSTERED and zone is not None:
        remaining_ids = [rid for rid in zone.request_ids if rid != request_id]
        remaining = (
            await db.execute(select(WasteRequest).where(WasteRequest.id.in_(remaining_ids)))
        ).scalars().all() if remaining_ids else []
        by_id = {r.id: r for r in remaining}
        group = [by_id[rid] for rid in remaining_ids if rid in by_id]
        if group:
            refresh_zone_shape(zone, group)
        else:
            await db.delete(zone)
    elif req.status != RequestStatus.PENDING:
        raise HTTPException(
            status_code=409,
            detail="Заявку уже взял переработчик. Договоритесь об отмене с ним в чате.",
        )
    await db.delete(req)
    await db.commit()
    return {"message": "Заявка отменена"}


@router.post("/{request_id}/confirm")
async def confirm_pickup(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.SME)),
):
    """Бизнес подтверждает, что вторсырьё действительно забрали."""
    req = (
        await db.execute(select(WasteRequest).where(WasteRequest.id == request_id).with_for_update())
    ).scalar_one_or_none()
    if not req or req.sme_id != current_user.id:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    if req.status != RequestStatus.COLLECTED:
        raise HTTPException(status_code=409, detail="Подтвердить можно только вывезенную заявку")
    req.status = RequestStatus.VERIFIED
    req.verified_at = datetime.now(timezone.utc)
    await db.commit()
    return {"id": req.id, "status": req.status.value}
