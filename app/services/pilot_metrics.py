"""Pilot metrics for the operator and the investor report.

Computed from the period's requests, completed trips (zones with a collection event)
and routing-model runs. Kilometres per trip come from the zone's stored route
(model P or the background route); the P vs B1/B0 comparison is the model's own
estimate on the same instance (straight line x detour factor), not a measured drive.
"""
import csv
import io
import statistics
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from config import settings
from models import CollectionEvent, CollectionZone, RequestStatus, RoutingRun, WasteRequest

DONE = (RequestStatus.COLLECTED, RequestStatus.VERIFIED)
CSV_COLUMNS = (
    "request_id", "business_id", "waste_type", "status", "declared_kg", "actual_kg", "zone_id",
    "zone_source", "created_at", "clustered_at", "assigned_at", "collected_at", "verified_at",
    "hours_to_assign", "hours_to_pickup",
)


def weight(request) -> float:
    return request.actual_weight_kg if request.actual_weight_kg is not None else request.weight_kg


def hours(start, end):
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() / 3600, 2)


def _stat(values) -> dict:
    values = [v for v in values if v is not None]
    if not values:
        return {"n": 0, "median": None, "mean": None}
    return {"n": len(values), "median": round(statistics.median(values), 2),
            "mean": round(statistics.fmean(values), 2)}


def _pct(part, whole):
    return round(100 * part / whole, 1) if whole else None


def _mean(values):
    values = [v for v in values if v is not None]
    return round(statistics.fmean(values), 2) if values else None


def _saving(model_m, baseline_m):
    return round(100 * (1 - model_m / baseline_m), 1) if baseline_m else None


def summarize(requests, trips, runs, days: int) -> dict:
    """requests: WasteRequest-like rows; trips: (zone, pickups) pairs; runs: RoutingRun-like rows."""
    done = [r for r in requests if r.status in DONE]
    verified = [r for r in requests if r.status == RequestStatus.VERIFIED]
    per_business = Counter(r.sme_id for r in requests)

    trip_rows = []
    for zone, pickups in trips:
        route = zone.optimized_route or {}
        metres = route.get("distance_meters")
        trip_rows.append({
            "stops": len(pickups),
            "kg": sum(weight(p) for p in pickups),
            "km": metres / 1000 if isinstance(metres, (int, float)) else None,
            "source": route.get("source") or "none",
        })
    with_km = [t for t in trip_rows if t["km"]]
    km_total = sum(t["km"] for t in with_km)

    model_runs = [r for r in runs if r.outcome == "model"]
    b1 = [r for r in model_runs if r.distance_m and r.b1_distance_m]
    b0 = [r for r in model_runs if r.distance_m and r.b0_distance_m]

    return {
        "period_days": days,
        "routing_model": settings.ROUTING_MODEL,
        "requests": {
            "created": len(requests),
            "collected": len(done),
            "verified": len(verified),
            "confirmation_rate_pct": _pct(len(verified), len(done)),
            "weighed_share_pct": _pct(sum(r.actual_weight_kg is not None for r in done), len(done)),
        },
        "kg_collected": round(sum(weight(r) for r in done), 1),
        "trips": {
            "count": len(trip_rows),
            "stops_mean": _mean([t["stops"] for t in trip_rows]),
            "kg_mean": _mean([t["kg"] for t in trip_rows]),
            "km_mean": _mean([t["km"] for t in with_km]),
            "kg_per_km": round(sum(t["kg"] for t in with_km) / km_total, 2) if km_total else None,
            "by_source": dict(Counter(t["source"] for t in trip_rows)),
        },
        "wait_hours": {
            "to_assign": _stat(hours(r.created_at, r.assigned_at) for r in requests),
            "to_pickup": _stat(hours(r.created_at, r.collected_at) for r in done),
            "assign_to_pickup": _stat(hours(r.assigned_at, r.collected_at) for r in done),
        },
        "businesses": {
            "active": len(per_business),
            "repeat": sum(1 for n in per_business.values() if n >= 2),
            "repeat_rate_pct": _pct(sum(1 for n in per_business.values() if n >= 2), len(per_business)),
        },
        "routing": {
            "runs": len(runs),
            "model_runs": len(model_runs),
            "fallback_runs": sum(r.outcome == "fallback" for r in runs),
            "saved_vs_b1_pct": _saving(sum(r.distance_m for r in b1), sum(r.b1_distance_m for r in b1)),
            "saved_vs_b0_pct": _saving(sum(r.distance_m for r in b0), sum(r.b0_distance_m for r in b0)),
            "compared_runs": len(b1),
            "distance_model": f"straight line x {settings.ROUTING_DETOUR_FACTOR}",
        },
    }


async def load(db, days: int):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    requests = (await db.execute(
        select(WasteRequest).where(WasteRequest.created_at >= since).order_by(WasteRequest.id)
    )).scalars().all()
    zones = (await db.execute(
        select(CollectionZone).join(CollectionEvent, CollectionEvent.zone_id == CollectionZone.id)
        .where(CollectionEvent.end_time >= since).order_by(CollectionZone.id)
    )).scalars().unique().all()
    ids = {rid for z in zones for rid in (z.request_ids or [])}
    pickups = {r.id: r for r in (await db.execute(
        select(WasteRequest).where(WasteRequest.id.in_(ids))
    )).scalars()} if ids else {}
    trips = [(z, [pickups[i] for i in (z.request_ids or []) if i in pickups]) for z in zones]
    runs = (await db.execute(select(RoutingRun).where(RoutingRun.created_at >= since))).scalars().all()
    return requests, trips, runs


def to_csv(requests, trips) -> str:
    zone_of = {p.id: z for z, pickups in trips for p in pickups}
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_COLUMNS)
    iso = lambda value: value.isoformat() if value else ""  # noqa: E731
    for r in requests:
        zone = zone_of.get(r.id)
        writer.writerow([
            r.id, r.sme_id, r.waste_type.value, r.status.value, r.weight_kg,
            "" if r.actual_weight_kg is None else r.actual_weight_kg,
            zone.id if zone else "", ((zone.optimized_route or {}).get("source") or "") if zone else "",
            iso(r.created_at), iso(r.clustered_at), iso(r.assigned_at), iso(r.collected_at), iso(r.verified_at),
            hours(r.created_at, r.assigned_at) or "", hours(r.created_at, r.collected_at) or "",
        ])
    return buffer.getvalue()


def telegram_text(m: dict) -> str:
    """Short summary for the bot's admin menu."""
    def show(value, suffix=""):
        return "—" if value is None else f"{value}{suffix}"

    req, trips, wait, biz, routing = m["requests"], m["trips"], m["wait_hours"], m["businesses"], m["routing"]
    return (
        f"📊 Пилот за {m['period_days']} дней\n\n"
        f"Заявок: {req['created']} · вывезено: {req['collected']} · подтверждено: {show(req['confirmation_rate_pct'], '%')}\n"
        f"Собрано: {m['kg_collected']} кг · взвешено: {show(req['weighed_share_pct'], '%')}\n"
        f"Рейсов: {trips['count']} · на рейс: {show(trips['kg_mean'], ' кг')}, {show(trips['km_mean'], ' км')}\n"
        f"Кг на км: {show(trips['kg_per_km'])}\n"
        f"Ожидание вывоза (медиана): {show(wait['to_pickup']['median'], ' ч')}\n"
        f"Бизнесов: {biz['active']} · повторных: {show(biz['repeat_rate_pct'], '%')}\n"
        f"Модель P: прогонов {routing['model_runs']}, откатов на DBSCAN {routing['fallback_runs']}\n"
        f"P короче B1 на {show(routing['saved_vs_b1_pct'], '%')}, B0 — на {show(routing['saved_vs_b0_pct'], '%')} "
        "(модельная оценка)\n"
        f"Режим зон: {m['routing_model']}"
    )
