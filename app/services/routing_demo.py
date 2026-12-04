"""Public demo of routing model P on two fixed, fictional Atyrau scenarios.

The scenarios are fixed literals (generated once from seeds 12 and 25, fixed
before any method was run). The same production mapping as zone generation is
used (straight line x 1.35, metric closure, 30 km/h, pickup windows). Lines on
the map are schematic straight segments: no 2GIS quota is spent.

Shown side by side: P (the model), B1 (greedy nearest-point trips) and B0
(every request its own trip, a counterfactual). Control C and the methodology
notes are returned in ``methodology`` for the collapsible "About the method" panel.
Results are computed once per process and kept in memory.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from config import settings
from schemas import minutes_to_clock
from services import routing_model as rm

DEMO_BUDGET_S = 10.0  # frozen research budget for N <= 100 (frozen_budget_s)
DEMO_LOCK_WAIT_S = 30.0
DEPOT = (47.1167, 51.8833)
CAPACITY_KG = 400

# (id, lat, lon, kg, pickup_from_min, pickup_to_min); None = default 09:00-18:00.
SCENARIOS = {
    "atyrau-12": (
        (1, 47.0998, 51.9082, 40, 600, 780), (2, 47.1060, 51.9596, 60, None, None),
        (3, 47.1204, 51.9006, 100, None, None), (4, 47.1157, 51.9227, 20, None, None),
        (5, 47.1052, 51.8874, 25, 600, 780), (6, 47.1167, 51.8720, 80, None, None),
        (7, 47.1225, 51.9378, 15, None, None), (8, 47.1355, 51.9402, 120, None, None),
        (9, 47.0973, 51.9588, 50, 840, 1020), (10, 47.0912, 51.8966, 20, 600, 780),
        (11, 47.1022, 51.9184, 20, 840, 1020), (12, 47.1155, 51.9058, 15, None, None),
    ),
    "atyrau-25": (
        (1, 47.1273, 51.9428, 10, 540, 720), (2, 47.1362, 51.8835, 60, None, None),
        (3, 47.1322, 51.9333, 10, None, None), (4, 47.1161, 51.8606, 15, None, None),
        (5, 47.1228, 51.9415, 80, 780, 960), (6, 47.1024, 51.9510, 80, 780, 960),
        (7, 47.1133, 51.9077, 120, None, None), (8, 47.1180, 51.8892, 40, None, None),
        (9, 47.1222, 51.9181, 15, None, None), (10, 47.1072, 51.8576, 120, None, None),
        (11, 47.1251, 51.9565, 80, None, None), (12, 47.0893, 51.9140, 50, None, None),
        (13, 47.1096, 51.9385, 100, 840, 1020), (14, 47.1210, 51.8987, 60, 840, 1020),
        (15, 47.0943, 51.9586, 50, None, None), (16, 47.0860, 51.9531, 50, 600, 780),
        (17, 47.1167, 51.9542, 20, 780, 960), (18, 47.0901, 51.9253, 120, None, None),
        (19, 47.0971, 51.8662, 40, None, None), (20, 47.0942, 51.9129, 100, None, None),
        (21, 47.1138, 51.8906, 40, 840, 1020), (22, 47.1123, 51.9013, 50, 600, 780),
        (23, 47.1057, 51.9052, 15, 600, 780), (24, 47.1079, 51.9386, 100, None, None),
        (25, 47.1352, 51.9129, 20, 780, 960),
    ),
}

NOTES_RU = {
    "control": "Контроль C — та же эвристика вставки и локальный поиск, но без учёта массы, "
               "временных потерь и ε-правила. В научной работе разница между P и C на синтетических "
               "данных статистически незначима, поэтому C показан для полноты, а не как преимущество модели.",
    "b0": "B0 — контрфактический сценарий: каждая заявка вывозится отдельным рейсом из депо. "
          "Экономия относительно B0 показывает эффект объединения заявок, а не качество алгоритма.",
    "b1": "B1 — жадный обход: машина каждый раз едет к ближайшей допустимой точке.",
    "distances": "Расстояния — по прямой × 1,35 как оценка дорожных, время — при 30 км/ч, плюс погрузка "
                 "и разгрузка. Линии на карте схематичны: прямые отрезки между точками, не дороги.",
    "scenario": "Точки и заявки условные: вымышленные адреса в Атырау, без реальных компаний.",
}

_cache: dict[str, dict] = {}
_locks: dict[str, asyncio.Lock] = {}


def scenario_requests(scenario_id: str) -> list:
    return [SimpleNamespace(id=i, latitude=lat, longitude=lon, weight_kg=float(kg),
                            pickup_from_min=start, pickup_to_min=end)
            for i, lat, lon, kg, start, end in SCENARIOS[scenario_id]]


def _saving(model: dict, baseline: dict | None) -> dict | None:
    if not baseline or baseline.get("distance_m") is None:
        return None
    result = {}
    for key in ("distance_m", "duration_s"):
        saved = baseline[key] - model[key]
        result[key] = {"model": model[key], "baseline": baseline[key], "saved": saved,
                       "saved_pct": round(100 * saved / baseline[key], 1) if baseline[key] else None}
    result["trips"] = {"model": len(model["trips"]), "baseline": len(baseline["trips"])}
    return result


def compute(scenario_id: str) -> dict:
    """Run P, B1, B0 and C on one scenario (blocking; call in a worker thread)."""
    requests = scenario_requests(scenario_id)
    weights = {f"Q{r.id}": r.weight_kg for r in requests}
    instance, _ = rm.build_instance(DEPOT, requests, rm.Fleet(capacity_kg=CAPACITY_KG))
    results = rm.run_methods(instance, {"P": DEMO_BUDGET_S, "B1": rm.BASELINE_BUDGET_S,
                                        "B0": rm.BASELINE_BUDGET_S, "C": DEMO_BUDGET_S},
                             lock_wait_s=DEMO_LOCK_WAIT_S)

    def public(method: str) -> dict | None:
        summary = rm.method_summary(instance, method, results[method][0])
        if summary is None or summary["trips"] is None:
            return None
        trips = [{"vehicle": k + 1, "stops": [int(rid[1:]) for rid in trip],
                  "distance_m": rm.trip_distance(instance, trip), "duration_s": rm.trip_seconds(instance, trip),
                  "load_kg": sum(weights[rid] for rid in trip)}
                 for k, trip in enumerate(summary["trips"])]
        return {**{k: summary[k] for k in ("method", "status", "termination", "runtime_ms",
                                           "distance_m", "duration_s")},
                "counterfactual": method == "B0", "trips": trips}

    p = public("P")
    if p is None:
        raise rm.ModelUnavailable("no_solution", str(results["P"][0].termination_reason))
    b1, b0, control = public("B1"), public("B0"), public("C")
    control_delta = None
    if control:
        control_delta = round(100 * (p["distance_m"] - control["distance_m"]) / control["distance_m"], 1)
    return {
        "scenario": {
            "id": scenario_id, "n_requests": len(requests), "vehicles": len(instance.vehicles),
            "capacity_kg": CAPACITY_KG, "total_weight_kg": sum(r.weight_kg for r in requests),
            "depot": {"lat": DEPOT[0], "lon": DEPOT[1]},
            "default_pickup_window": ["09:00", "18:00"],
        },
        "requests": [{"id": r.id, "lat": r.latitude, "lon": r.longitude, "weight_kg": r.weight_kg,
                      "pickup_from": minutes_to_clock(r.pickup_from_min),
                      "pickup_to": minutes_to_clock(r.pickup_to_min)} for r in requests],
        "methods": {"P": p, "B1": b1, "B0": b0},
        "comparison": {"vs_B1": _saving(p, b1), "vs_B0": _saving(p, b0)},
        "methodology": {
            **rm.model_identity(),
            "control": control and {**{k: control[k] for k in ("method", "status", "termination",
                                                               "distance_m", "duration_s")},
                                    "trips": len(control["trips"]),
                                    "p_minus_c_distance_pct": control_delta},
            "budget_s": {"P": DEMO_BUDGET_S, "C": DEMO_BUDGET_S, "B1": rm.BASELINE_BUDGET_S,
                         "B0": rm.BASELINE_BUDGET_S},
            "distance_model": rm.DISTANCE_MODEL, "detour_factor": settings.ROUTING_DETOUR_FACTOR, "speed_kmh": rm.SPEED_KMH,
            "geometry": "SCHEMATIC_STRAIGHT_SEGMENTS",
            "notes": NOTES_RU,
        },
        "computed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


async def demo_result(scenario_id: str) -> dict:
    """Cached result; concurrent first requests compute once."""
    if scenario_id in _cache:
        return {**_cache[scenario_id], "cached": True}
    lock = _locks.setdefault(scenario_id, asyncio.Lock())
    async with lock:
        if scenario_id not in _cache:
            _cache[scenario_id] = await asyncio.to_thread(compute, scenario_id)
            return {**_cache[scenario_id], "cached": False}
    return {**_cache[scenario_id], "cached": True}
