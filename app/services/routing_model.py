"""Production adapter for routing model P from the research work.

The model itself lives unchanged in ``vendor/qosyu_research`` (Stage 4 archive,
methodology 1.1, locked epsilon* = 1/10). This module only maps platform
requests to the model's input, runs it within hard limits and maps the result
back. Any failure falls back to the previous DBSCAN grouping, so zone creation
never fails because of the model.

Input mapping (decisions of 2026-12-04):

* distances: great-circle distance x ``ROUTING_DETOUR_FACTOR`` (1.35), rounded up
  to metres, then the metric closure (as in Stage 5) so that no insertion has a
  negative cost; travel time at 30 km/h as in the research instances;
* one collection day 08:00-20:00 (horizon H = 12 h), at most 8 h per trip (L),
  unloading 600 s, service 120 s + 6 s per kg as in the research instances;
* pickup window per request, default 09:00-18:00;
* mixed materials: the model's single commodity, limited by total mass <= Q;
* homogeneous fleet of m vehicles with capacity Q; one vehicle route = one zone.

The Stage 4 schema validator accepts only synthetic planar instances. As in
Stage 5 (``stage5_addon.py``, section 2.6.1 of the work), every structural
contract is validated on a planar shadow of the instance, and the unchanged
route evaluator and independent validator then run on the real directed
matrices.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import threading
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256

import vendor
from config import settings
from schemas import DEFAULT_PICKUP_WINDOW_MIN, PICKUP_DAY_END_MIN, PICKUP_DAY_START_MIN, minutes_to_clock
from services.geo import cluster_requests, haversine_km

vendor.enable_qosyu_research()

logger = logging.getLogger("qosyu.routing_model")

MODEL_ID = "qosyu_p"
SPEED_KMH = 30
HORIZON_S = (PICKUP_DAY_END_MIN - PICKUP_DAY_START_MIN) * 60
MAX_ROUTE_S = 8 * 3600
UNLOAD_S = 600
SERVICE_BASE_S = 120
SERVICE_PER_KG_S = 6
DISTANCE_MODEL = "HAVERSINE_X_DETOUR_CEIL_M_METRIC_CLOSURE"
SPEED_MODEL = "CONSTANT_30_KMH_CEIL_S"
TOTAL_TIMEOUT_FACTOR = 4  # all model calls of one zone generation together
_LOCK_WAIT_S = 0.5

_MODEL_LOCK = threading.Lock()


class ModelUnavailable(RuntimeError):
    """The model produced no usable plan; the caller falls back to DBSCAN."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


@dataclass(frozen=True)
class Fleet:
    capacity_kg: float
    vehicles: int | None = None  # None: as many as the total mass needs, plus one

    @classmethod
    def from_settings(cls, vehicles: int | None = None, capacity_kg: float | None = None) -> "Fleet":
        configured = settings.ROUTING_VEHICLES or None
        return cls(capacity_kg=capacity_kg or settings.ROUTING_VEHICLE_CAPACITY_KG,
                   vehicles=vehicles or configured)

    def vehicle_count(self, total_weight_g: int, stops: int) -> int:
        if self.vehicles:
            return self.vehicles
        needed = math.ceil(total_weight_g / self.capacity_g)
        return max(1, min(stops, needed + 1))

    @property
    def capacity_g(self) -> int:
        return round(self.capacity_kg * 1000)


@dataclass
class ZonePlan:
    """Requests of one future zone, in visiting order when the model planned it."""
    requests: list
    route: dict | None = None
    fallback_reason: str | None = None


# ---------- matrices ----------

def road_estimate_matrices(points: list[tuple[float, float]], detour: float):
    """Directed integer matrices (m, s) for the model: depot first."""
    n = len(points)
    distance = [[0 if i == j else math.ceil(haversine_km(points[i], points[j]) * 1000 * detour)
                 for j in range(n)] for i in range(n)]
    duration = [[math.ceil(d * 3.6 / SPEED_KMH) for d in row] for row in distance]
    return metric_closure(distance, duration)


def metric_closure(distance, duration):
    """Shortest (distance, time) paths; each changed arc is a chain of real arcs.

    Same procedure as ``metric_closure`` in the Stage 5 addon: it guarantees the
    triangle inequality the insertion rule assumes (no negative insertion cost).
    """
    d = [list(row) for row in distance]
    t = [list(row) for row in duration]
    n = len(d)
    for k in range(n):
        for i in range(n):
            for j in range(n):
                via = (d[i][k] + d[k][j], t[i][k] + t[k][j])
                if via < (d[i][j], t[i][j]):
                    d[i][j], t[i][j] = via
    return tuple(tuple(row) for row in d), tuple(tuple(row) for row in t)


# ---------- instance ----------

def _window_s(request) -> tuple[int, int]:
    start = getattr(request, "pickup_from_min", None)
    end = getattr(request, "pickup_to_min", None)
    if start is None or end is None:
        start, end = DEFAULT_PICKUP_WINDOW_MIN
    start, end = (min(max(value, PICKUP_DAY_START_MIN), PICKUP_DAY_END_MIN) for value in (start, end))
    return (start - PICKUP_DAY_START_MIN) * 60, (end - PICKUP_DAY_START_MIN) * 60


def _clock(seconds_after_day_start: int) -> str:
    return minutes_to_clock(PICKUP_DAY_START_MIN + seconds_after_day_start // 60)


def service_seconds(weight_kg: float) -> int:
    return SERVICE_BASE_S + math.ceil(SERVICE_PER_KG_S * weight_kg)


def build_instance(depot: tuple[float, float], requests: list, fleet: Fleet):
    """Return (instance, shadow); the shadow passes the frozen Stage 4 schema."""
    from qosyu_research.models import Depot, Instance, Metadata, Request, Vehicle
    from qosyu_research.validation import SchemaError, schema

    if not requests:
        raise ModelUnavailable("empty")
    ids = tuple(f"Q{r.id}" for r in requests)
    weights = [round(r.weight_kg * 1000) for r in requests]
    if any(w <= 0 for w in weights):
        raise ModelUnavailable("invalid_weight")
    total = sum(weights)
    m = fleet.vehicle_count(total, len(requests))
    capacity = fleet.capacity_g
    if max(weights) > capacity or total > m * capacity:
        raise ModelUnavailable("over_capacity")
    model_requests = []
    for i, (rid, request, weight) in enumerate(zip(ids, requests, weights)):
        ready, deadline = _window_s(request)
        # Shadow planar coordinates; real distances come only from the matrices.
        model_requests.append(Request(rid, 5010 + 10 * i, 5000, weight, 0, ready, deadline,
                                      service_seconds(request.weight_kg)))
    distance, duration = road_estimate_matrices(
        [depot] + [(r.latitude, r.longitude) for r in requests], settings.ROUTING_DETOUR_FACTOR)
    digest = sha256(json.dumps([ids, weights, [r.ready_time for r in model_requests],
                                [r.deadline for r in model_requests], distance, m, capacity]).encode()).hexdigest()
    rho = total / (m * capacity)
    meta = Metadata(f"production-{digest[:16]}", "qosyu-production", "production", 0, 0,
                    len(requests), m, capacity, "MANUAL", "MANUAL", min(1.0, rho), rho, "MANUAL",
                    HORIZON_S, MAX_ROUTE_S, UNLOAD_S, source="QOSYU_PRODUCTION",
                    distance_model=DISTANCE_MODEL, speed_model=SPEED_MODEL)
    instance = Instance(meta, Depot("DEPOT", 5000, 5000), tuple(model_requests),
                        tuple(Vehicle(f"V{k + 1:03d}", capacity, HORIZON_S, MAX_ROUTE_S) for k in range(m)),
                        ("DEPOT", *ids), distance, duration)
    n = len(ids) + 1
    planar = tuple(tuple(abs(i - j) * 10 for j in range(n)) for i in range(n))
    shadow = replace(instance,
                     metadata=replace(meta, source="SYNTHETIC", distance_model="CEIL_EUCLIDEAN_M",
                                      speed_model="SYNTHETIC_30_KMH_CEIL_SECONDS"),
                     distance_matrix=planar,
                     time_matrix=tuple(tuple((3 * d + 24) // 25 for d in row) for row in planar))
    try:
        schema.validate_instance(shadow)
    except SchemaError as error:
        raise ModelUnavailable("invalid_input", str(error)) from None
    return instance, shadow


@contextlib.contextmanager
def _real_matrices_allowed(instance):
    """Skip only the planar-geometry entry check for this one validated instance."""
    from qosyu_research.validation import direct, evaluator, schema

    original = schema.validate_instance

    def checked(candidate):
        if candidate is not instance:
            original(candidate)

    evaluator.validate_instance = direct.validate_instance = checked
    try:
        yield
    finally:
        evaluator.validate_instance = direct.validate_instance = original


@lru_cache(maxsize=1)
def model_config():
    """Method P with epsilon* read from the hash-checked parameter lock."""
    from qosyu_research.algorithms.config import FrozenMethodConfig
    from qosyu_research.experiments.locking import exact_epsilon, load_lock

    epsilon = exact_epsilon(load_lock(vendor.PARAMETER_LOCK)["epsilon_star"])
    return FrozenMethodConfig.for_method("P", epsilon=epsilon)


@lru_cache(maxsize=1)
def model_identity() -> dict:
    config = model_config()
    return {"method": "P", "methodology_version": config.methodology_version,
            "epsilon": f"{config.epsilon.numerator}/{config.epsilon.denominator}",
            "config_hash": config.config_hash, "vendor_manifest_sha256": vendor.manifest_digest()}


# ---------- solving ----------

BASELINE_BUDGET_S = 1.0  # B0/B1 are single greedy passes; milliseconds for N <= 20


def method_config(method: str):
    """Frozen configuration of a method; P always takes epsilon* from the lock."""
    if method == "P":
        return model_config()
    from qosyu_research.algorithms.config import FrozenMethodConfig

    return FrozenMethodConfig.for_method(method)


def run_methods(instance, budgets: dict[str, float], *, lock_wait_s: float | None = None) -> dict:
    """Run research methods on one validated instance: {method: (RunResult | None, wall_s)}.

    Only P, C, B0 and B1 (stdlib only). Each result was checked by the model's own
    independent validator in ``Context.finish``. A failing baseline gives None;
    a failing P raises ModelUnavailable.
    """
    from qosyu_research.algorithms.baselines import individual_pickup, nearest_neighbor
    from qosyu_research.algorithms.budget import Budget
    from qosyu_research.algorithms.common import Context
    from qosyu_research.algorithms.insertion import insertion_optimizer

    algorithms = {"P": insertion_optimizer, "C": insertion_optimizer,
                  "B1": nearest_neighbor, "B0": individual_pickup}
    if not _MODEL_LOCK.acquire(timeout=_LOCK_WAIT_S if lock_wait_s is None else lock_wait_s):
        raise ModelUnavailable("busy")
    results = {}
    try:
        with _real_matrices_allowed(instance):
            for method, budget_s in budgets.items():
                started = time.perf_counter()
                try:
                    result = algorithms[method](Context(instance, method_config(method), Budget(budget_s)))
                except (RuntimeError, ValueError, OverflowError) as error:
                    if method == "P":
                        raise ModelUnavailable("model_error", str(error)) from None
                    logger.warning("Baseline %s failed: %s", method, error)
                    result = None
                results[method] = (result, time.perf_counter() - started)
    finally:
        _MODEL_LOCK.release()
    return results


def trip_seconds(instance, request_ids) -> int:
    """Driving + loading + unloading of one trip.

    The model's canonical schedule departs as early as possible and may wait for a
    window to open; waiting is not counted as trip time.
    """
    index = {rid: i for i, rid in enumerate(instance.row_order)}
    service = {r.request_id: r.service_time_s for r in instance.requests}
    path = [0, *(index[rid] for rid in request_ids), 0]
    return (sum(instance.time_matrix[a][b] for a, b in zip(path, path[1:]))
            + sum(service[rid] for rid in request_ids) + UNLOAD_S)


def trip_distance(instance, request_ids) -> int:
    index = {rid: i for i, rid in enumerate(instance.row_order)}
    path = [0, *(index[rid] for rid in request_ids), 0]
    return sum(instance.distance_matrix[a][b] for a, b in zip(path, path[1:]))


def method_summary(instance, method: str, result) -> dict | None:
    """Comparable totals of one method on one instance (same matrices for all methods)."""
    if result is None:
        return None
    summary = {"method": method, "status": str(result.status), "termination": str(result.termination_reason),
               "runtime_ms": round(result.runtime_s * 1000)}
    if method == "B0":
        # Counterfactual: every request is its own trip from the depot (section 1.4 of the work).
        trips = [(rid,) for rid in instance.row_order[1:]]
        distance = result.diagnostics.get("D0_m")
        if distance is None:
            return None
        return {**summary, "counterfactual": True, "trips": [list(t) for t in trips], "distance_m": distance,
                "duration_s": sum(trip_seconds(instance, t) for t in trips)}
    if result.solution is None:
        return {**summary, "trips": None, "distance_m": None, "duration_s": None}
    trips = [route.request_ids for route in result.solution.routes if route.request_ids]
    return {**summary, "trips": [list(t) for t in trips], "distance_m": result.solution.total_distance_m,
            "duration_s": sum(trip_seconds(instance, t) for t in trips)}


def solve(depot: tuple[float, float], requests: list, fleet: Fleet, budget_s: float) -> list[ZonePlan]:
    """Run P synchronously (call it in a worker thread). Raises ModelUnavailable.

    B1 and B0 run on the same instance for the routing_runs statistics only;
    they never influence the plan.
    """
    instance, _ = build_instance(depot, requests, fleet)
    results = run_methods(instance, {"P": budget_s, "B1": BASELINE_BUDGET_S, "B0": BASELINE_BUDGET_S})
    result, wall_s = results["P"]
    if result.solution is None:
        raise ModelUnavailable("no_solution", str(result.termination_reason))

    by_id = {f"Q{r.id}": r for r in requests}
    p_summary = method_summary(instance, "P", result)
    baselines = {}
    for method in ("B1", "B0"):
        summary = method_summary(instance, method, results[method][0])
        if summary:
            baselines[method] = {k: summary[k] for k in ("status", "termination", "distance_m", "duration_s")}
    run = {**model_identity(), "scenario_id": instance.metadata.scenario_id,
           "status": str(result.status), "termination": str(result.termination_reason),
           "runtime_ms": round(wall_s * 1000), "construction_ms": round(result.construction_runtime_s * 1000),
           "local_search_ms": round(result.local_search_runtime_s * 1000),
           "n_requests": len(requests), "n_vehicles": len(instance.vehicles),
           "n_routes": len(p_summary["trips"]), "capacity_kg": fleet.capacity_kg,
           "total_weight_kg": sum(r.weight_kg for r in requests),
           "total_distance_m": result.solution.total_distance_m, "total_duration_s": p_summary["duration_s"],
           "baselines": baselines,
           "distance_model": DISTANCE_MODEL, "detour_factor": settings.ROUTING_DETOUR_FACTOR,
           "speed_kmh": SPEED_KMH}
    plans = []
    for route, schedule in zip(result.solution.routes, result.solution.schedules):
        if not route.request_ids:
            continue
        ordered = [by_id[rid] for rid in route.request_ids]
        plans.append(ZonePlan(ordered, {
            "source": MODEL_ID,
            "approximate": True,
            "request_order": [r.id for r in ordered],
            "waypoint_order": list(range(len(ordered))),
            "distance_meters": schedule.distance_m,
            "duration_seconds": trip_seconds(instance, route.request_ids),
            "load_kg": schedule.load_g / 1000,
            # Canonical model schedule: earliest feasible departure (section 1.3 of the work).
            "schedule": {"earliest_departure": _clock(schedule.departure_s),
                         "service_starts": [_clock(s) for s in schedule.service_starts_s],
                         "finish": _clock(schedule.finish_s)},
            "geometry": [list(depot)] + [[r.latitude, r.longitude] for r in ordered] + [list(depot)],
            "model": {**run, "vehicle_id": route.vehicle_id},
        }))
    return plans


def split_for_model(requests: list, depot: tuple[float, float], max_stops: int) -> list[list]:
    """DBSCAN groups first; groups above the cap are cut into angular sectors (sweep)."""
    chunks = []
    for group in cluster_requests(requests):
        if len(group) <= max_stops:
            chunks.append(group)
            continue
        ordered = sorted(group, key=lambda r: (math.atan2(r.latitude - depot[0], r.longitude - depot[1]), r.id))
        parts = math.ceil(len(ordered) / max_stops)
        size = math.ceil(len(ordered) / parts)
        chunks.extend(ordered[i:i + size] for i in range(0, len(ordered), size))
    return chunks


async def plan_zones(requests: list, fleet: Fleet, depot: tuple[float, float] | None = None) -> list[ZonePlan]:
    """Zones planned by P; each group the model cannot plan stays a DBSCAN zone."""
    depot = depot or (settings.DEPOT_LAT, settings.DEPOT_LON)
    capacity_g = fleet.capacity_g
    plans: list[ZonePlan] = []
    eligible = []
    for request in requests:
        if round(request.weight_kg * 1000) > capacity_g:
            plans.append(ZonePlan([request], fallback_reason="over_capacity"))
        else:
            eligible.append(request)
    budget = settings.ROUTING_TIMEOUT_S
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget * TOTAL_TIMEOUT_FACTOR
    for group in split_for_model(eligible, depot, settings.ROUTING_MAX_STOPS):
        if loop.time() >= deadline:
            plans.append(ZonePlan(group, fallback_reason="total_timeout"))
            continue
        try:
            planned = await asyncio.wait_for(asyncio.to_thread(solve, depot, group, fleet, budget),
                                             timeout=budget + 2)
        except ModelUnavailable as error:
            logger.info("Routing model fallback for %s requests: %s", len(group), error)
            plans.append(ZonePlan(group, fallback_reason=error.reason))
            continue
        except asyncio.TimeoutError:
            plans.append(ZonePlan(group, fallback_reason="timeout"))
            continue
        except Exception:  # noqa: BLE001 - zone creation must never fail because of the model
            logger.exception("Routing model failed for %s requests", len(group))
            plans.append(ZonePlan(group, fallback_reason="adapter_error"))
            continue
        covered = sorted(r.id for plan in planned for r in plan.requests)
        if covered != sorted(r.id for r in group):
            plans.append(ZonePlan(group, fallback_reason="incomplete"))
            continue
        plans.extend(planned)
    return plans
