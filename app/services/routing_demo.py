"""Public demo of routing model P on two fixed, fictional Atyrau scenarios.

The scenarios are fixed literals (generated once from seeds 12 and 25, fixed
before any method was run). The same production mapping as zone generation is
used (straight line x 1.35, metric closure, 30 km/h, pickup windows). No 2GIS
quota is spent.

Shown side by side: P (the model), B1 (greedy nearest-point trips) and B0
(every request its own trip, a counterfactual). Control C and the methodology
notes are returned in ``methodology`` for the collapsible "About the method" panel.

P runs as the autonomous Stage 7 method ``P_fast + R&R + 2-opt`` (vendored
``stage7_lib``, pure Python + NumPy): the exact fast replica of the P construction,
Ruin & Recreate if it is stuck, then relocate/swap/2-opt. The answer names the
mode, and every plan was checked by the independent DirectValidator.

Production serves ``static/data/routing_demo_cache.json``, written once by
``scripts/precompute_demo.py``: the same ``compute()`` output plus road geometry
for drawing (OSRM, OpenStreetMap data). It is used only while it was made with
the vendored model this process runs (manifest digest) and the same scenario
points; otherwise the demo is computed live, with schematic straight lines, once
per process and kept in memory. The model module is imported only for that
live path, so a cold start answers from the file without loading it.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import vendor
from config import settings
from schemas import minutes_to_clock

logger = logging.getLogger("qosyu.routing_demo")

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
    "mode": "Режим P: P_fast + R&R + 2-opt (Stage 7). P_fast — точная быстрая реализация правила вставки P: "
            "на 588 задачах научной работы её маршруты совпали с исходной реализацией. Если построение заходит "
            "в тупик, часть заявок снимается и вставляется заново (ruin and recreate), затем маршрут улучшается "
            "перестановками relocate, swap и 2-opt. Чистый Python и NumPy, без OR-Tools; каждое решение проверено "
            "независимым валидатором. Этот режим не входит в замороженную методику v1.1 основной серии.",
}
# Replaces "distances" in the precomputed file, whose lines follow the streets.
NOTE_DISTANCES_ROADS_RU = (
    "Оптимизация выполнена на матрице модели: расстояния — по прямой × 1,35 как оценка дорожных, время — "
    "при 30 км/ч, плюс погрузка и разгрузка. Линии на карте — дорожная геометрия улиц Атырау (OSRM, данные "
    "OpenStreetMap), предрасчитанная заранее только для отрисовки: на состав и порядок рейсов она не влияет. "
    "Отрезки, для которых OSRM не ответил, показаны прямыми."
)

CACHE_PATH = Path(__file__).resolve().parents[1] / "static" / "data" / "routing_demo_cache.json"
CACHE_FORMAT = 2  # 2: P is the Stage 7 autonomous method

_cache: dict[str, dict] = {}
_locks: dict[str, asyncio.Lock] = {}


def scenario_requests(scenario_id: str) -> list:
    return [SimpleNamespace(id=i, latitude=lat, longitude=lon, weight_kg=float(kg),
                            pickup_from_min=start, pickup_to_min=end)
            for i, lat, lon, kg, start, end in SCENARIOS[scenario_id]]


def public_requests(scenario_id: str) -> list[dict]:
    return [{"id": r.id, "lat": r.latitude, "lon": r.longitude, "weight_kg": r.weight_kg,
             "pickup_from": minutes_to_clock(r.pickup_from_min), "pickup_to": minutes_to_clock(r.pickup_to_min)}
            for r in scenario_requests(scenario_id)]


def load_precomputed(path: Path = CACHE_PATH) -> dict[str, dict]:
    """Scenarios from the precomputed file that match this model version and these points."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Routing demo: no readable precomputed file at %s, computing live", path)
        return {}
    if (not isinstance(payload, dict) or payload.get("format") != CACHE_FORMAT
            or payload.get("vendor_manifest_sha256") != vendor.manifest_digest()
            or payload.get("stage7_lib_sha256") != vendor.stage7_digest()
            or payload.get("detour_factor") != settings.ROUTING_DETOUR_FACTOR):
        logger.warning("Routing demo: precomputed file is for another model version or detour factor, "
                       "computing live")
        return {}
    scenarios = {}
    for scenario_id, data in (payload.get("scenarios") or {}).items():
        if scenario_id in SCENARIOS and isinstance(data, dict) and data.get("requests") == public_requests(scenario_id):
            scenarios[scenario_id] = data
        else:
            logger.warning("Routing demo: precomputed scenario %s does not match the literals", scenario_id)
    return scenarios


PRECOMPUTED: dict[str, dict] = load_precomputed()


def precomputed(scenario_id: str) -> dict | None:
    """Ready answer from the precomputed file: no model run, no network."""
    data = PRECOMPUTED.get(scenario_id)
    return None if data is None else {**data, "cached": True}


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
    from services import routing_model as rm

    requests = scenario_requests(scenario_id)
    weights = {f"Q{r.id}": r.weight_kg for r in requests}
    instance, _ = rm.build_instance(DEPOT, requests, rm.Fleet(capacity_kg=CAPACITY_KG))
    fast = rm.run_fast(instance, DEMO_BUDGET_S, lock_wait_s=DEMO_LOCK_WAIT_S)
    results = rm.run_methods(instance, {"B1": rm.BASELINE_BUDGET_S, "B0": rm.BASELINE_BUDGET_S, "C": DEMO_BUDGET_S},
                             lock_wait_s=DEMO_LOCK_WAIT_S)

    def public(method: str) -> dict | None:
        if method == "P":
            trips = [r.request_ids for r in fast.solution.routes if r.request_ids]
            summary = {"method": "P", "status": "FEASIBLE", "termination": fast.termination,
                       "runtime_ms": round(fast.runtime_s * 1000), "trips": trips,
                       "distance_m": fast.solution.total_distance_m,
                       "duration_s": sum(rm.trip_seconds(instance, t) for t in trips)}
        else:
            summary = rm.method_summary(instance, method, results[method][0])
        if summary is None or summary["trips"] is None:
            return None
        trips = [{"vehicle": k + 1, "stops": [int(rid[1:]) for rid in trip],
                  "distance_m": rm.trip_distance(instance, trip), "duration_s": rm.trip_seconds(instance, trip),
                  "load_kg": sum(weights[rid] for rid in trip)}
                 for k, trip in enumerate(summary["trips"])]
        extra = {"algorithm": fast.algorithm} if method == "P" else {}
        return {**{k: summary[k] for k in ("method", "status", "termination", "runtime_ms",
                                           "distance_m", "duration_s")},
                **extra, "counterfactual": method == "B0", "trips": trips}

    p = public("P")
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
        "requests": public_requests(scenario_id),
        "methods": {"P": p, "B1": b1, "B0": b0},
        "comparison": {"vs_B1": _saving(p, b1), "vs_B0": _saving(p, b0)},
        "methodology": {
            **rm.model_identity(),
            "algorithm": fast.summary(timing=False),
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
    """Precomputed result if valid, else computed live once; concurrent first requests compute once."""
    ready = precomputed(scenario_id)
    if ready is not None:
        return ready
    if scenario_id in _cache:
        return {**_cache[scenario_id], "cached": True}
    lock = _locks.setdefault(scenario_id, asyncio.Lock())
    async with lock:
        if scenario_id not in _cache:
            _cache[scenario_id] = await asyncio.to_thread(compute, scenario_id)
            return {**_cache[scenario_id], "cached": False}
    return {**_cache[scenario_id], "cached": True}
