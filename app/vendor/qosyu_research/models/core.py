from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class MethodStatus(StrEnum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    NO_SOLUTION = "NO_SOLUTION"


class TerminationReason(StrEnum):
    COMPLETED = "COMPLETED"
    LOCAL_OPTIMUM = "LOCAL_OPTIMUM"
    TIME_LIMIT = "TIME_LIMIT"
    CONSTRUCTION_STUCK = "CONSTRUCTION_STUCK"
    INVALID_INPUT = "INVALID_INPUT"
    SOLVER_ERROR = "SOLVER_ERROR"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class ValidationReport:
    issues: tuple[Issue, ...] = ()
    total_distance_m: int | None = None
    total_load_g: int | None = None

    @property
    def valid(self) -> bool:
        return not self.issues


@dataclass(frozen=True, slots=True)
class Depot:
    depot_id: str
    x_m: int
    y_m: int
    latitude: None = None
    longitude: None = None


@dataclass(frozen=True, slots=True)
class Request:
    request_id: str
    x_m: int
    y_m: int
    weight_g: int
    created_at: int
    ready_time: int
    deadline: int
    service_time_s: int
    material_type: str = "CARDBOARD"
    latitude: None = None
    longitude: None = None
    volume_m3: None = None

    @property
    def weight_kg(self) -> float:
        return self.weight_g / 1000

    @property
    def service_time_min(self) -> float:
        return self.service_time_s / 60


@dataclass(frozen=True, slots=True)
class Vehicle:
    vehicle_id: str
    capacity_g: int
    H_s: int
    L_s: int
    supported_materials: tuple[str, ...] = ("CARDBOARD",)

    @property
    def capacity_kg(self) -> float:
        return self.capacity_g / 1000


@dataclass(frozen=True, slots=True)
class Metadata:
    scenario_id: str
    base_family_id: str
    split: str
    seed: int
    attempt: int
    N: int
    m: int
    capacity_g: int
    spatial_pattern: str
    capacity_stress_level: str
    rho_target: float
    rho_actual: float
    time_window_pattern: str
    H_s: int
    L_s: int
    unload_s: int
    methodology_version: str = "1.1"
    generator_version: str = "manual-fixture-v1"
    coord_mode: str = "PLANAR"
    distance_model: str = "CEIL_EUCLIDEAN_M"
    speed_model: str = "SYNTHETIC_30_KMH_CEIL_SECONDS"
    source: str = "SYNTHETIC"
    time_origin: str = "simulation_t0"
    profile_id: str = "MANUAL"
    replicate: int = 0
    rng: str = "PCG64"
    numpy_version: str = ""
    config_hash: str = ""
    seed_derivation: dict[str, Any] = field(default_factory=dict)
    units: dict[str, str] = field(default_factory=lambda: {
        "distance": "m", "time": "s", "weight": "g", "coordinates": "m",
    })

    @property
    def capacity_kg(self) -> float:
        return self.capacity_g / 1000


@dataclass(frozen=True, slots=True)
class Instance:
    metadata: Metadata
    depot: Depot
    requests: tuple[Request, ...]
    vehicles: tuple[Vehicle, ...]
    row_order: tuple[str, ...]
    distance_matrix: tuple[tuple[int, ...], ...]
    time_matrix: tuple[tuple[int, ...], ...]


@dataclass(frozen=True, slots=True)
class Route:
    vehicle_id: str
    request_ids: tuple[str, ...]
    start_depot_id: str = "DEPOT"
    end_depot_id: str = "DEPOT"


@dataclass(frozen=True, slots=True)
class RouteSchedule:
    vehicle_id: str
    departure_s: int
    service_starts_s: tuple[int, ...]
    finish_s: int
    distance_m: int
    load_g: int


@dataclass(frozen=True, slots=True)
class ForwardResult:
    service_starts_s: tuple[int, ...]
    finish_s: int


@dataclass(frozen=True, slots=True)
class RouteEvaluation:
    feasible: bool
    issues: tuple[Issue, ...] = ()
    distance_m: int | None = None
    load_g: int | None = None
    pure_duration_s: int | None = None
    S_min: int | None = None
    S_max: int | None = None
    omega_s: int | None = None
    canonical_schedule: RouteSchedule | None = None
    omega_is_virtual: bool = False


@dataclass(frozen=True, slots=True)
class Solution:
    routes: tuple[Route, ...]
    schedules: tuple[RouteSchedule, ...]
    total_distance_m: int
    total_load_g: int


@dataclass(frozen=True, slots=True)
class RunResult:
    method_id: str
    scenario_id: str
    status: MethodStatus | None  # None only for the B0 counterfactual, outside solver rankings.
    termination_reason: TerminationReason
    runtime_s: float
    solution: Solution | None = None
    raw_solver_status: str | None = None
    proof_provenance: str | None = None
    methodology_version: str = "1.1"
    runtime_cpu_s: float = 0.0
    construction_runtime_s: float = 0.0
    local_search_runtime_s: float = 0.0
    timeout_overshoot_s: float = 0.0
    construction_solution: Solution | None = None
    construction_trace: tuple[dict[str, Any], ...] = ()
    local_search_improvements: tuple[dict[str, Any], ...] = ()
    diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def solution_status(self): return self.status
    @property
    def runtime_wall_s(self): return self.runtime_s
    @property
    def routes(self): return self.solution.routes if self.solution else ()
    @property
    def raw_schedule(self): return self.solution.schedules if self.solution else ()
    @property
    def total_distance_m(self): return self.solution.total_distance_m if self.solution else None
