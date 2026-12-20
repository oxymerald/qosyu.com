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

import numpy as np

import vendor
from config import settings
from schemas import DEFAULT_PICKUP_WINDOW_MIN, PICKUP_DAY_END_MIN, PICKUP_DAY_START_MIN, minutes_to_clock
from services.geo import OSRM_TABLE_MAX_POINTS, cluster_requests, haversine_km, osrm_table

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
OSRM_DISTANCE_MODEL = "OSRM_TABLE_CEIL_M_METRIC_CLOSURE"
OSRM_SPEED_MODEL = "OSRM_TABLE_CEIL_S_METRIC_CLOSURE"
MATRIX_OSRM = "osrm_table"
MATRIX_ESTIMATE = "haversine_x_detour"
FAST_ALGORITHM = "P_fast + R&R + 2-opt"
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
    Floyd-Warshall with the lexicographic order (distance, time), vectorised over
    (i, j) for each k: with zero diagonals this equals the plain triple loop.
    """
    d = np.array(distance, dtype=np.int64)
    t = np.array(duration, dtype=np.int64)
    for k in range(len(d)):
        via_d = d[:, k, None] + d[None, k, :]
        via_t = t[:, k, None] + t[None, k, :]
        better = (via_d < d) | ((via_d == d) & (via_t < t))
        d = np.where(better, via_d, d)
        t = np.where(better, via_t, t)
    return tuple(map(tuple, d.tolist())), tuple(map(tuple, t.tolist()))


@dataclass(frozen=True)
class Matrices:
    """Directed integer matrices (depot first) and where they came from."""
    distance: tuple
    duration: tuple
    source: str  # MATRIX_OSRM | MATRIX_ESTIMATE

    @property
    def distance_model(self) -> str:
        return OSRM_DISTANCE_MODEL if self.source == MATRIX_OSRM else DISTANCE_MODEL

    @property
    def speed_model(self) -> str:
        return OSRM_SPEED_MODEL if self.source == MATRIX_OSRM else SPEED_MODEL


def estimate_matrices(points: list[tuple[float, float]]) -> Matrices:
    distance, duration = road_estimate_matrices(points, settings.ROUTING_DETOUR_FACTOR)
    return Matrices(distance, duration, MATRIX_ESTIMATE)


def osrm_matrices(table: dict | None) -> Matrices | None:
    """Directed road matrices from an OSRM Table answer, closed under shortest paths.

    OSRM gives asymmetric matrices (one-way streets, turns); they are used as they
    are. Only missing or broken entries make the whole answer unusable.
    """
    if not table:
        return None
    distance, duration = table.get("distances"), table.get("durations")
    n = len(distance or ())
    if n < 2 or not isinstance(duration, list) or len(duration) != n:
        return None
    rows_d, rows_t = [], []
    for row_d, row_t in zip(distance, duration):
        if not isinstance(row_d, list) or not isinstance(row_t, list) or len(row_d) != n or len(row_t) != n:
            return None
        if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in (*row_d, *row_t)):
            return None
        rows_d.append([math.ceil(v) for v in row_d])
        rows_t.append([math.ceil(v) for v in row_t])
    for i in range(n):
        rows_d[i][i] = rows_t[i][i] = 0
    closed_d, closed_t = metric_closure(rows_d, rows_t)
    return Matrices(closed_d, closed_t, MATRIX_OSRM)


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


def build_instance(depot: tuple[float, float], requests: list, fleet: Fleet, *,
                   matrices: Matrices | None = None, service_s: int | None = None):
    """Return (instance, shadow); the shadow passes the frozen Stage 4 schema.

    ``matrices`` default to the straight-line estimate; ``service_s`` replaces the
    research loading time (120 s + 6 s/kg) by a fixed time per stop.
    """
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
                                      service_s if service_s is not None else service_seconds(request.weight_kg)))
    if matrices is None:
        matrices = estimate_matrices([depot] + [(r.latitude, r.longitude) for r in requests])
    if len(matrices.distance) != len(requests) + 1:
        raise ModelUnavailable("invalid_input", "matrix size")
    distance, duration = matrices.distance, matrices.duration
    digest = sha256(json.dumps([ids, weights, [r.ready_time for r in model_requests],
                                [r.deadline for r in model_requests], distance, m, capacity]).encode()).hexdigest()
    rho = total / (m * capacity)
    meta = Metadata(f"production-{digest[:16]}", "qosyu-production", "production", 0, 0,
                    len(requests), m, capacity, "MANUAL", "MANUAL", min(1.0, rho), rho, "MANUAL",
                    HORIZON_S, MAX_ROUTE_S, UNLOAD_S, source="QOSYU_PRODUCTION",
                    distance_model=matrices.distance_model, speed_model=matrices.speed_model)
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


@dataclass
class FastResult:
    """A complete plan of the Stage 7 autonomous method, already checked by DirectValidator."""
    solution: object
    termination: str
    runtime_s: float
    construction_s: float
    local_search_s: float
    rr_events: list
    moves: int
    move_types: dict
    two_opt: bool

    @property
    def algorithm(self) -> str:
        return FAST_ALGORITHM if self.two_opt else "P_fast + R&R"

    def summary(self, *, timing: bool = True) -> dict:
        """What was run and what it did; timings vary between runs and are optional."""
        out = {"algorithm": self.algorithm, "termination": self.termination, "rr_events": len(self.rr_events),
               "local_search_moves": self.moves, "move_types": self.move_types,
               "validation": "VALID", "validator": "DirectValidator", "stage7_lib_sha256": vendor.stage7_digest()}
        if timing:
            out.update(runtime_ms=round(self.runtime_s * 1000), construction_ms=round(self.construction_s * 1000),
                       local_search_ms=round(self.local_search_s * 1000))
        return out


_MOVE_NAMES = {0: "relocate", 1: "swap", 2: "2-opt"}


def run_fast(instance, budget_s: float, *, two_opt: bool = True, lock_wait_s: float | None = None) -> FastResult:
    """Autonomous method P of Stage 7 (vendored ``stage7_lib``): pure Python + NumPy, no OR-Tools.

    ``P_constr_fast`` (exact replica of the P construction) with Ruin & Recreate when the
    construction is stuck, then best-improvement relocate/swap(/2-opt), all in one wall-clock
    budget as in Stage 7. Every accepted plan passes the frozen ``Context.solution`` and, before it
    is returned, the independent ``DirectValidator`` once more; each request must be visited once.
    Raises ModelUnavailable when there is no valid plan.
    """
    stage7 = vendor.load_stage7()
    from qosyu_research.algorithms.budget import Budget
    from qosyu_research.algorithms.common import Context, CriticalAlgorithmError, T
    from qosyu_research.validation.direct import DirectValidator

    if not _MODEL_LOCK.acquire(timeout=_LOCK_WAIT_S if lock_wait_s is None else lock_wait_s):
        raise ModelUnavailable("busy")
    try:
        with _real_matrices_allowed(instance):
            budget = Budget(budget_s)
            ctx = Context(instance, model_config(), budget)
            repair = stage7.RuinRecreate()
            try:
                routes, why, construction = stage7.construct_fast(ctx, repair=repair)
                if routes is None:
                    reason = "construction_stuck" if why == T.CONSTRUCTION_STUCK else "timeout"
                    raise ModelUnavailable(reason, str(why))
                solution = ctx.solution(routes)
                construction_s = budget.elapsed
                final, termination, moves = solution, why, []
                if not budget.expired:
                    final, termination, moves = stage7.local_search_fast(
                        ctx, construction.fd, solution, True, True, two_opt)
                report = DirectValidator(instance).validate_solution(final)
            except stage7.Fallback as error:
                raise ModelUnavailable("fast_path_unsupported", str(error)) from None
            except (CriticalAlgorithmError, ValueError, OverflowError) as error:
                raise ModelUnavailable("model_error", str(error)) from None
            runtime_s = budget.elapsed
    finally:
        _MODEL_LOCK.release()
    if not report.valid:
        raise ModelUnavailable("invalid_solution", "; ".join(str(issue) for issue in report.issues)[:300])
    visited = sorted(rid for route in final.routes for rid in route.request_ids)
    if visited != sorted(instance.row_order[1:]):
        raise ModelUnavailable("invalid_solution", "requests not visited exactly once")
    move_types: dict[str, int] = {}
    for move in moves:
        name = _MOVE_NAMES[move["move_key"][0]]
        move_types[name] = move_types.get(name, 0) + 1
    return FastResult(final, str(termination), runtime_s, construction_s, max(0.0, runtime_s - construction_s),
                      repair.events, len(moves), move_types, two_opt)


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


# ---------- recycler cabinet: visiting order inside one zone ----------

ZONE_SERVICE_S = 6 * 60  # loading at every stop, as shown in the cabinet
ZONE_MAX_STOPS = OSRM_TABLE_MAX_POINTS - 1


def _vehicle_counts(total_g: int, capacity_g: int, stops: int) -> list[int]:
    """As few trips as the mass needs; one more only if that plan is impossible."""
    needed = max(1, math.ceil(total_g / capacity_g))
    return [needed] + ([needed + 1] if needed + 1 <= stops else [])


def solve_zone_route(depot: tuple[float, float], requests: list, matrices: Matrices, budget_s: float, *,
                     capacity_kg: float | None = None) -> dict:
    """Blocking: order and trips of one zone by P_fast + R&R + 2-opt. Raises ModelUnavailable."""
    capacity_kg = capacity_kg or settings.ROUTING_VEHICLE_CAPACITY_KG
    capacity_g = round(capacity_kg * 1000)
    total_g = sum(round(r.weight_kg * 1000) for r in requests)
    started = time.perf_counter()
    failure, fast = ModelUnavailable("timeout"), None
    for vehicles in _vehicle_counts(total_g, capacity_g, len(requests)):
        remaining = budget_s - (time.perf_counter() - started)
        if remaining <= 0:
            break
        instance, _ = build_instance(depot, requests, Fleet(capacity_kg=capacity_kg, vehicles=vehicles),
                                     matrices=matrices, service_s=ZONE_SERVICE_S)
        try:
            fast = run_fast(instance, remaining)
            break
        except ModelUnavailable as error:
            if error.reason != "construction_stuck":  # one more trip may unstick a tight plan
                raise
            failure = error
    if fast is None:
        raise failure
    by_id = {f"Q{r.id}": r for r in requests}
    trips = []
    for route, schedule in zip(fast.solution.routes, fast.solution.schedules):
        if not route.request_ids:
            continue
        trips.append({
            "vehicle": len(trips) + 1,
            "request_ids": [by_id[rid].id for rid in route.request_ids],
            "distance_m": schedule.distance_m,
            "duration_s": trip_seconds(instance, route.request_ids),
            "load_kg": schedule.load_g / 1000,
            # Canonical model schedule: earliest feasible departure (section 1.3 of the work).
            "earliest_departure": _clock(schedule.departure_s),
            "service_starts": [_clock(s) for s in schedule.service_starts_s],
            "finish": _clock(schedule.finish_s),
        })
    return {
        "trips": trips,
        "distance_m": fast.solution.total_distance_m,
        "duration_s": sum(t["duration_s"] for t in trips),
        "model": {**model_identity(), **fast.summary(),
                  "matrix_source": matrices.source, "distance_model": matrices.distance_model,
                  "speed_model": matrices.speed_model,
                  "detour_factor": settings.ROUTING_DETOUR_FACTOR if matrices.source == MATRIX_ESTIMATE else None,
                  "capacity_kg": capacity_kg, "vehicles": len(instance.vehicles),
                  "service_s_per_stop": ZONE_SERVICE_S, "unload_s": UNLOAD_S,
                  "scenario_id": instance.metadata.scenario_id},
    }


async def zone_matrices(points: list[tuple[float, float]], osrm_url: str) -> Matrices:
    """OSRM road matrix when it answers; otherwise the straight-line estimate (marked as such)."""
    return osrm_matrices(await osrm_table(points, osrm_url)) or estimate_matrices(points)


async def plan_zone_route(depot: tuple[float, float], requests: list, osrm_url: str) -> tuple[dict | None, str | None]:
    """(plan, None) or (None, fallback reason); never raises, the caller keeps its old route."""
    if not requests:
        return None, "empty"
    if len(requests) > ZONE_MAX_STOPS:
        return None, "too_many_stops"
    budget = settings.ROUTING_TIMEOUT_S
    try:
        matrices = await zone_matrices([depot] + [(r.latitude, r.longitude) for r in requests], osrm_url)
        plan = await asyncio.wait_for(asyncio.to_thread(solve_zone_route, depot, requests, matrices, budget),
                                      timeout=budget + 2)
    except ModelUnavailable as error:
        logger.info("Zone route model fallback for %s requests: %s", len(requests), error)
        return None, error.reason
    except asyncio.TimeoutError:
        return None, "timeout"
    except Exception:  # noqa: BLE001 - the cabinet must still get a route
        logger.exception("Zone route model failed for %s requests", len(requests))
        return None, "adapter_error"
    return plan, None
