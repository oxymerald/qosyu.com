"""routing_runs: one row per routing-model call, for the research statistics.

Rows hold aggregates only (counts, masses, distances, timings, hashes); no
coordinates, addresses or company data. B1 and B0 come from the same instance as
P and never influence the plan.
"""
import csv
import io
import statistics

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models import RoutingRun

CSV_COLUMNS = (
    "id", "created_at", "trigger", "outcome", "fallback_reason", "scenario_id", "method",
    "methodology_version", "epsilon", "config_hash", "vendor_manifest_sha256", "status", "termination",
    "runtime_ms", "construction_ms", "local_search_ms", "n_requests", "n_vehicles", "n_routes",
    "capacity_kg", "total_weight_kg", "distance_m", "duration_s", "b1_distance_m", "b1_duration_s",
    "b0_distance_m", "b0_duration_s", "distance_model", "detour_factor", "max_stops", "timeout_s", "zone_ids",
)
CSV_MAX_ROWS = 20_000
RUNTIME_SAMPLE = 1_000


def build_runs(plans, zones, fleet, *, trigger: str = "generate_zones") -> list[RoutingRun]:
    """Rows for one zone generation; ``zones`` are the zones created from ``plans``, in order."""
    from services.routing_model import model_identity

    identity = model_identity()
    common = {
        "trigger": trigger, "method": identity["method"], "methodology_version": identity["methodology_version"],
        "epsilon": identity["epsilon"], "config_hash": identity["config_hash"],
        "vendor_manifest_sha256": identity["vendor_manifest_sha256"], "capacity_kg": fleet.capacity_kg,
        "max_stops": settings.ROUTING_MAX_STOPS, "timeout_s": settings.ROUTING_TIMEOUT_S,
        "detour_factor": settings.ROUTING_DETOUR_FACTOR,
    }
    by_call: dict[str, RoutingRun] = {}
    rows: list[RoutingRun] = []
    for plan, zone in zip(plans, zones, strict=True):
        if plan.route is None:
            rows.append(RoutingRun(
                **common, outcome="fallback", fallback_reason=plan.fallback_reason,
                n_requests=len(plan.requests), total_weight_kg=sum(r.weight_kg for r in plan.requests),
                zone_ids=[zone.id],
            ))
            continue
        run = plan.route["model"]
        row = by_call.get(run["scenario_id"])
        if row is None:
            b1 = run.get("baselines", {}).get("B1") or {}
            b0 = run.get("baselines", {}).get("B0") or {}
            row = RoutingRun(
                **common, outcome="model", scenario_id=run["scenario_id"], status=run["status"],
                termination=run["termination"], runtime_ms=run["runtime_ms"],
                construction_ms=run["construction_ms"], local_search_ms=run["local_search_ms"],
                n_requests=run["n_requests"], n_vehicles=run["n_vehicles"], n_routes=run["n_routes"],
                total_weight_kg=run["total_weight_kg"], distance_m=run["total_distance_m"],
                duration_s=run["total_duration_s"], b1_distance_m=b1.get("distance_m"),
                b1_duration_s=b1.get("duration_s"), b0_distance_m=b0.get("distance_m"),
                b0_duration_s=b0.get("duration_s"), distance_model=run["distance_model"], zone_ids=[],
            )
            by_call[run["scenario_id"]] = row
            rows.append(row)
        row.zone_ids = [*row.zone_ids, zone.id]
    return rows


def _saving(model_total, baseline_total):
    if not model_total or not baseline_total:
        return None
    return {"model": model_total, "baseline": baseline_total,
            "saved": baseline_total - model_total,
            "saved_pct": round(100 * (baseline_total - model_total) / baseline_total, 2)}


async def routing_stats(db: AsyncSession, limit: int = 50) -> dict:
    outcomes = dict((await db.execute(
        select(RoutingRun.outcome, func.count(RoutingRun.id)).group_by(RoutingRun.outcome))).all())
    reasons = dict((await db.execute(
        select(RoutingRun.fallback_reason, func.count(RoutingRun.id))
        .where(RoutingRun.outcome == "fallback").group_by(RoutingRun.fallback_reason))).all())
    requests = dict((await db.execute(
        select(RoutingRun.outcome, func.coalesce(func.sum(RoutingRun.n_requests), 0))
        .group_by(RoutingRun.outcome))).all())
    comparisons = {}
    for name, distance, duration in (("B1", RoutingRun.b1_distance_m, RoutingRun.b1_duration_s),
                                     ("B0", RoutingRun.b0_distance_m, RoutingRun.b0_duration_s)):
        # Pooled over runs where both P and the baseline have a result.
        sums = (await db.execute(
            select(func.count(RoutingRun.id), func.sum(RoutingRun.distance_m), func.sum(distance),
                   func.sum(RoutingRun.duration_s), func.sum(duration))
            .where(RoutingRun.outcome == "model", RoutingRun.distance_m.is_not(None), distance.is_not(None),
                   RoutingRun.duration_s.is_not(None), duration.is_not(None)))).one()
        comparisons[name] = {"runs": sums[0], "distance_m": _saving(sums[1], sums[2]),
                             "duration_s": _saving(sums[3], sums[4])}
    runtimes = (await db.execute(
        select(RoutingRun.runtime_ms).where(RoutingRun.outcome == "model", RoutingRun.runtime_ms.is_not(None))
        .order_by(RoutingRun.id.desc()).limit(RUNTIME_SAMPLE))).scalars().all()
    latest = (await db.execute(
        select(RoutingRun).order_by(RoutingRun.id.desc()).limit(limit))).scalars().all()
    total = sum(outcomes.values())
    return {
        "runs": total,
        "model_runs": outcomes.get("model", 0),
        "fallback_runs": outcomes.get("fallback", 0),
        "fallback_rate_pct": round(100 * outcomes.get("fallback", 0) / total, 1) if total else None,
        "fallback_reasons": {str(k): v for k, v in reasons.items()},
        "requests_planned_by_model": int(requests.get("model", 0)),
        "requests_in_fallback": int(requests.get("fallback", 0)),
        "runtime_ms": {"median": statistics.median(runtimes), "max": max(runtimes), "sample": len(runtimes)}
        if runtimes else None,
        "savings_vs": comparisons,
        "notes": {
            "B0": "Контрфактический сценарий: каждая заявка — отдельный рейс из депо.",
            "distances": "Расстояния модели: по прямой × коэффициент объезда, не дорожные.",
        },
        "latest": [run_row(r) for r in latest],
    }


def run_row(run: RoutingRun) -> dict:
    row = {column: getattr(run, column) for column in CSV_COLUMNS}
    row["created_at"] = run.created_at.isoformat() if run.created_at else None
    return row


async def routing_runs_csv(db: AsyncSession) -> str:
    runs = (await db.execute(
        select(RoutingRun).order_by(RoutingRun.id).limit(CSV_MAX_ROWS))).scalars().all()
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for run in runs:
        row = run_row(run)
        row["zone_ids"] = " ".join(str(z) for z in row["zone_ids"] or [])
        writer.writerow("" if row[c] is None else row[c] for c in CSV_COLUMNS)
    return out.getvalue()
