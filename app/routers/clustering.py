from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from dependencies import require_roles
from models import CollectionZone, RequestStatus, UserRole, WasteRequest, ZoneStatus
from schemas import DEFAULT_PICKUP_WINDOW_MIN, CollectionZoneOut, GenerateZonesIn, minutes_to_clock
from security import rate_limit
from services.geo import compute_route_for_zone, create_collection_zones, create_planned_zones

router = APIRouter()


@router.get("/settings")
async def routing_settings(_=Depends(require_roles(UserRole.RECYCLER, UserRole.ADMIN))):
    """What the zone button will use, so the interface can offer the fleet override."""
    return {
        "routing_model": settings.ROUTING_MODEL,
        "capacity_kg": settings.ROUTING_VEHICLE_CAPACITY_KG,
        "vehicles": settings.ROUTING_VEHICLES or None,
        "max_stops": settings.ROUTING_MAX_STOPS,
        "default_pickup_window": [minutes_to_clock(m) for m in DEFAULT_PICKUP_WINDOW_MIN],
    }


@router.post(
    "/generate-zones",
    dependencies=[Depends(rate_limit("generate-zones", limit=10, window_seconds=600))],
)
async def generate_zones(
    background_tasks: BackgroundTasks,
    fleet_override: GenerateZonesIn | None = Body(None),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_roles(UserRole.RECYCLER, UserRole.ADMIN)),
):
    result = await db.execute(
        select(WasteRequest).where(WasteRequest.status == RequestStatus.PENDING)
        .order_by(WasteRequest.id).with_for_update(skip_locked=True)
    )
    pending = result.scalars().all()
    if len(pending) < 1:
        raise HTTPException(
            status_code=409, detail="Нет заявок в ожидании — сначала создайте заявку"
        )
    report = {"routing_model": settings.ROUTING_MODEL}
    if settings.ROUTING_MODEL == "qosyu_p":
        from services import routing_model

        override = fleet_override or GenerateZonesIn()
        fleet = routing_model.Fleet.from_settings(override.vehicles, override.capacity_kg)
        plans = await routing_model.plan_zones(pending, fleet)
        zones = await create_planned_zones(db, plans)
        from services.routing_runs import build_runs

        for run in build_runs(plans, zones, fleet):
            db.add(run)
        fallbacks = [plan.fallback_reason for plan in plans if plan.fallback_reason]
        runs = {plan.route["model"]["scenario_id"]: plan.route["model"] for plan in plans if plan.route}
        report.update({
            "model_zones": len(plans) - len(fallbacks),
            "fallback_zones": len(fallbacks),
            "fallback_reasons": sorted(set(fallbacks)),
            "fleet": {"vehicles": fleet.vehicles, "capacity_kg": fleet.capacity_kg},
            "model_runs": [{k: run[k] for k in ("scenario_id", "termination", "runtime_ms", "n_requests",
                                                "n_vehicles", "total_distance_m")} for run in runs.values()],
        })
    else:
        zones = await create_collection_zones(db, pending)
    clustered_ids = {rid for z in zones for rid in z.request_ids}
    now = datetime.now(timezone.utc)
    for req in pending:
        if req.id in clustered_ids:
            req.status = RequestStatus.CLUSTERED
            req.clustered_at = now
    await db.commit()
    for zone in zones:
        if (zone.optimized_route or {}).get("source") != "qosyu_p":
            background_tasks.add_task(compute_route_for_zone, zone.id)
    return {"message": f"Создано зон: {len(zones)}", "zone_ids": [z.id for z in zones], **report}


@router.get("/zones/open", response_model=list[CollectionZoneOut])
async def list_open_zones(
    db: AsyncSession = Depends(get_db),
    _=Depends(require_roles(UserRole.RECYCLER, UserRole.ADMIN)),
):
    result = await db.execute(
        select(CollectionZone).where(CollectionZone.status == ZoneStatus.OPEN)
    )
    zones = result.scalars().all()
    return [
        CollectionZoneOut(
            id=z.id,
            centroid_lat=z.centroid_lat,
            centroid_lon=z.centroid_lon,
            radius_km=z.radius_km,
            total_weight_kg=z.total_weight_kg,
            request_count=len(z.request_ids or []),
            status=z.status,
            optimized_route=z.optimized_route,
        )
        for z in zones
    ]
