"""Strict core input validation. No repairs and no feasibility inference."""
from __future__ import annotations

from math import isqrt
from qosyu_research.models import Instance, Issue, Metadata, Depot, Request, Vehicle

PATTERNS = {"UNIFORM", "CLUSTERED", "MULTI_CLUSTER", "SPARSE", "MANUAL"}
STRESS = {"LOW", "MEDIUM", "HIGH", "MANUAL"}
WINDOWS = {"WIDE", "MEDIUM", "TIGHT", "MANUAL"}


class SchemaError(ValueError):
    def __init__(self, issues: list[Issue] | tuple[Issue, ...]):
        self.issues = tuple(issues)
        super().__init__("; ".join(f"{i.code}: {i.message}" for i in issues))


def integer(value: object) -> bool:
    return type(value) is int  # bool and silently truncated floats are not integers.


def validate_instance(instance: Instance) -> None:
    errors: list[Issue] = []

    def require(condition: bool, code: str, message: str) -> None:
        if not condition:
            errors.append(Issue(code, message))

    if not isinstance(instance, Instance):
        raise SchemaError([Issue("TYPE", "Expected Instance")])
    if not isinstance(instance.metadata, Metadata) or not isinstance(instance.depot, Depot):
        raise SchemaError([Issue("TYPE", "Expected Metadata and Depot")])
    if not isinstance(instance.requests, tuple) or not all(isinstance(r, Request) for r in instance.requests):
        raise SchemaError([Issue("TYPE", "Expected tuple of Requests")])
    if not isinstance(instance.vehicles, tuple) or not all(isinstance(v, Vehicle) for v in instance.vehicles):
        raise SchemaError([Issue("TYPE", "Expected tuple of Vehicles")])
    meta = instance.metadata
    # Reject malformed types before arithmetic/membership operations can throw incidental errors.
    for name in ("scenario_id", "base_family_id", "split", "methodology_version", "generator_version",
                 "coord_mode", "source", "spatial_pattern", "capacity_stress_level", "time_window_pattern",
                 "distance_model", "speed_model", "time_origin", "profile_id", "rng", "numpy_version", "config_hash"):
        require(type(getattr(meta,name)) is str, "TYPE", f"metadata.{name} must be string")
    for name in ("N", "m", "capacity_g", "H_s", "L_s", "unload_s", "seed", "attempt", "replicate"):
        require(integer(getattr(meta,name)), "INTEGER", f"metadata.{name}")
    require(type(meta.units) is dict and type(meta.seed_derivation) is dict, "TYPE", "metadata mappings")
    for point in (instance.depot, *instance.requests):
        require(integer(point.x_m) and integer(point.y_m), "COORDINATES", "Integer coordinates required")
    require(type(instance.depot.depot_id) is str, "DEPOT_ID", "Depot ID must be string")
    for r in instance.requests:
        require(type(r.request_id) is str and type(r.material_type) is str, "ID", "String request ID/material required")
        for name in ("weight_g", "created_at", "ready_time", "deadline", "service_time_s"):
            require(integer(getattr(r,name)), "INTEGER", f"{r.request_id}.{name}")
    for v in instance.vehicles:
        require(type(v.vehicle_id) is str, "ID", "String vehicle ID required")
        require(type(v.supported_materials) is tuple and all(type(x) is str for x in v.supported_materials),
                "TYPE", "supported_materials must be tuple of strings")
        for name in ("capacity_g", "H_s", "L_s"):
            require(integer(getattr(v,name)), "INTEGER", f"{v.vehicle_id}.{name}")
    require(type(instance.row_order) is tuple and all(type(x) is str for x in instance.row_order),
            "ROW_ORDER", "Expected tuple of string IDs")
    if errors:
        raise SchemaError(errors)
    require(meta.methodology_version == "1.1", "VERSION", "methodology_version must be 1.1")
    require(meta.source == "SYNTHETIC", "SOURCE", "Stage 1 inputs must be labelled SYNTHETIC")
    require(meta.coord_mode == "PLANAR", "COORD_MODE", "Only PLANAR supported")
    require(meta.units == {"distance": "m", "time": "s", "weight": "g", "coordinates": "m"},
            "UNITS", "Authoritative units must be integer m/s/g")
    require(meta.distance_model == "CEIL_EUCLIDEAN_M", "DISTANCE_MODEL", "Wrong distance model")
    require(meta.speed_model == "SYNTHETIC_30_KMH_CEIL_SECONDS", "SPEED_MODEL", "Wrong time model")
    require(meta.time_origin == "simulation_t0", "TIME_ORIGIN", "Expected simulation_t0")
    require(meta.spatial_pattern in PATTERNS, "SPATIAL_PATTERN", "Unknown spatial pattern")
    require(meta.capacity_stress_level in STRESS, "CAPACITY_STRESS", "Unknown capacity stress")
    require(meta.time_window_pattern in WINDOWS, "WINDOW_PATTERN", "Unknown window pattern")
    for name in ("N", "m", "capacity_g", "H_s", "L_s", "unload_s", "seed", "attempt", "replicate"):
        value = getattr(meta, name)
        require(integer(value) and value >= 0, "INTEGER", f"metadata.{name}")
    for name in ("scenario_id", "base_family_id", "split"):
        require(type(getattr(meta, name)) is str and bool(getattr(meta, name)),
                "ID", f"metadata.{name}")
    require(integer(meta.H_s) and meta.H_s > 0, "HORIZON", "H must be positive")
    require(integer(meta.L_s) and integer(meta.H_s) and 0 < meta.L_s <= meta.H_s,
            "DURATION", "Require 0 < L <= H")
    require(integer(meta.capacity_g) and meta.capacity_g > 0, "CAPACITY", "Q must be positive")
    require(meta.N == len(instance.requests), "N", "N differs from request count")
    require(meta.m == len(instance.vehicles) and meta.m > 0, "M", "m differs from positive fleet size")

    request_ids = [r.request_id for r in instance.requests]
    vehicle_ids = [v.vehicle_id for v in instance.vehicles]
    for name, ids in (("request", request_ids), ("vehicle", vehicle_ids)):
        require(all(type(x) is str and x for x in ids), "ID", f"Invalid {name} ID")
        require(len(set(ids)) == len(ids), "DUPLICATE_ID", f"Duplicate {name} IDs")
    require(type(instance.depot.depot_id) is str and bool(instance.depot.depot_id),
            "DEPOT_ID", "Invalid depot ID")
    require(instance.depot.depot_id not in request_ids, "DEPOT_AS_REQUEST", "Depot cannot be a request")
    points = [instance.depot, *instance.requests]
    good_coords = True
    coords = []
    for point in points:
        ok = all(integer(v) and 0 <= v <= 10000 for v in (point.x_m, point.y_m))
        good_coords &= ok
        require(ok, "COORDINATES", "Integer coordinates must be within [0,10000]^2")
        require(point.latitude is None and point.longitude is None,
                "GEOGRAPHIC_COORDINATES", "PLANAR latitude/longitude must be null")
        if ok:
            coords.append((point.x_m, point.y_m))
    if good_coords:
        require(len(set(coords)) == len(coords), "DUPLICATE_COORDINATES", "Points/depot must be distinct")
    require((instance.depot.x_m, instance.depot.y_m) == (5000, 5000),
            "DEPOT_COORDINATES", "Frozen PLANAR depot is (5000,5000)")

    for r in instance.requests:
        for name in ("weight_g", "created_at", "ready_time", "deadline", "service_time_s"):
            require(integer(getattr(r, name)), "INTEGER", f"{r.request_id}.{name}")
        require(integer(r.weight_g) and r.weight_g > 0, "WEIGHT", f"{r.request_id}: positive grams")
        require(integer(r.service_time_s) and r.service_time_s >= 0, "SERVICE", r.request_id)
        require(integer(r.created_at) and r.created_at <= 0, "CREATED_AT", r.request_id)
        if all(integer(x) for x in (r.ready_time, r.deadline, r.service_time_s, meta.H_s)):
            require(0 <= r.ready_time <= r.deadline-r.service_time_s <= meta.H_s,
                    "TIME_WINDOW", f"{r.request_id}: deadline means service completion")
        require(r.material_type == "CARDBOARD", "MATERIAL", r.request_id)
        require(r.volume_m3 is None, "VOLUME", "Volume is disabled")

    for v in instance.vehicles:
        for name in ("capacity_g", "H_s", "L_s"):
            require(integer(getattr(v, name)), "INTEGER", f"{v.vehicle_id}.{name}")
        require((v.capacity_g, v.H_s, v.L_s) == (meta.capacity_g, meta.H_s, meta.L_s),
                "HOMOGENEOUS_FLEET", v.vehicle_id)
        require(v.supported_materials == ("CARDBOARD",), "MATERIAL", v.vehicle_id)

    if all(integer(r.weight_g) for r in instance.requests) and integer(meta.capacity_g) \
            and integer(meta.m) and meta.capacity_g > 0 and meta.m > 0:
        rho = sum(r.weight_g for r in instance.requests)/(meta.m*meta.capacity_g)
        require(type(meta.rho_actual) in (int, float) and meta.rho_actual == rho,
                "RHO", "rho_actual inconsistent with W/(mQ)")
    require(type(meta.rho_target) in (float, int) and 0 <= meta.rho_target <= 1,
            "RHO_TARGET", "rho_target must be in [0,1]")

    expected_order = (instance.depot.depot_id, *request_ids)
    require(instance.row_order == expected_order, "ROW_ORDER", "Expected depot followed by request order")
    n = len(points)
    matrices_ok = True
    for name, matrix in (("distance", instance.distance_matrix), ("time", instance.time_matrix)):
        shape_ok = isinstance(matrix, (tuple,list)) and len(matrix) == n and all(isinstance(row, (tuple, list)) and len(row) == n for row in matrix)
        require(shape_ok, "MATRIX_DIMENSIONS", name)
        entries_ok = shape_ok and all(integer(x) and x >= 0 for row in matrix for x in row)
        require(entries_ok, "MATRIX_ARC", f"{name}: every arc must be a nonnegative integer")
        matrices_ok &= entries_ok
        if entries_ok:
            require(all(matrix[i][i] == 0 for i in range(n)), "MATRIX_DIAGONAL", name)
            require(all(matrix[i][j] == matrix[j][i] for i in range(n) for j in range(i)),
                    "MATRIX_SYMMETRY", name)
    if matrices_ok and good_coords:
        for i in range(n):
            for j in range(i, n):
                square = (coords[i][0]-coords[j][0])**2 + (coords[i][1]-coords[j][1])**2
                floor = isqrt(square)
                d = floor + (floor*floor != square)
                t = (3*d + 24)//25
                require(instance.distance_matrix[i][j] == d, "PLANAR_DISTANCE", f"arc {i},{j}")
                require(instance.time_matrix[i][j] == t, "PLANAR_TIME", f"arc {i},{j}")
    if errors:
        raise SchemaError(errors)
