"""Independent raw-schedule checks. Does NOT import/call the route evaluator."""
from collections import Counter
from qosyu_research.models import (
    Instance, Route, RouteSchedule, Solution, Issue, ValidationReport,
)
from .schema import validate_instance, integer


class DirectValidator:
    def __init__(self, instance: Instance):
        validate_instance(instance)
        self.instance = instance
        self.requests = {r.request_id: r for r in instance.requests}
        self.vehicles = {v.vehicle_id: v for v in instance.vehicles}
        self.index = {rid: i for i, rid in enumerate(instance.row_order)}

    def validate_route(self, route: Route, schedule: RouteSchedule) -> ValidationReport:
        issues = []

        def bad(code: str, message: str) -> None:
            issues.append(Issue(code, message))

        if route.vehicle_id not in self.vehicles:
            bad("UNKNOWN_VEHICLE", route.vehicle_id)
        if schedule.vehicle_id != route.vehicle_id:
            bad("SCHEDULE_VEHICLE", "Schedule must belong to this route")
        if route.start_depot_id != self.instance.depot.depot_id or route.end_depot_id != self.instance.depot.depot_id:
            bad("DEPOT", "Wrong departure or return depot")
        if len(set(route.request_ids)) != len(route.request_ids):
            bad("DUPLICATE_REQUEST", "Repeated route request")
        if any(rid not in self.requests for rid in route.request_ids):
            bad("UNKNOWN_REQUEST", "Unknown ID or intermediate depot")
        if len(schedule.service_starts_s) != len(route.request_ids):
            bad("SCHEDULE_LENGTH", "One service start required per visit")
        values = (schedule.departure_s, schedule.finish_s, schedule.distance_m,
                  schedule.load_g, *schedule.service_starts_s)
        if any(not integer(t) or t < 0 for t in values):
            bad("SCHEDULE_INTEGER", "Schedule, distance and load must be nonnegative integers")
        if issues:
            return ValidationReport(tuple(issues))

        if not route.request_ids:
            if any((schedule.departure_s, schedule.finish_s, schedule.distance_m, schedule.load_g)):
                bad("UNUSED_VEHICLE", "Unused vehicle has zero times, distance and load")
            return ValidationReport(tuple(issues), 0, 0)

        v = self.vehicles[route.vehicle_id]
        meta = self.instance.metadata
        if not 0 <= schedule.departure_s <= schedule.finish_s <= v.H_s:
            bad("HORIZON", "Schedule outside shift")
        if schedule.finish_s-schedule.departure_s > v.L_s:
            bad("ROUTE_DURATION", "Elapsed duration exceeds L")

        previous_index = 0
        previous_completion = schedule.departure_s
        distance = 0
        load = 0
        for rid, start in zip(route.request_ids, schedule.service_starts_s):
            r = self.requests[rid]
            idx = self.index[rid]
            arrival = previous_completion + self.instance.time_matrix[previous_index][idx]
            if start < arrival:
                bad("TRAVEL_PROPAGATION", rid)
            if start < r.ready_time:
                bad("READY_TIME", rid)
            completion = start + r.service_time_s
            if completion > r.deadline:
                bad("DEADLINE", rid)
            load += r.weight_g
            if load > v.capacity_g:
                bad("CAPACITY", rid)
            if r.material_type not in v.supported_materials:
                bad("MATERIAL", rid)
            distance += self.instance.distance_matrix[previous_index][idx]
            previous_index = idx
            previous_completion = completion

        distance += self.instance.distance_matrix[previous_index][0]
        earliest_finish = previous_completion + self.instance.time_matrix[previous_index][0] + meta.unload_s
        # Extra waiting is permitted by the frozen time inequalities.
        if schedule.finish_s < earliest_finish:
            bad("RETURN_UNLOAD", "Finish precedes depot return plus unloading")
        if schedule.distance_m != distance:
            bad("DISTANCE", "Reported route distance is incorrect")
        if schedule.load_g != load:
            bad("LOAD", "Reported route load is incorrect")
        return ValidationReport(tuple(issues), distance, load)

    def validate_solution(self, solution: Solution) -> ValidationReport:
        issues = []
        vehicle_ids = [r.vehicle_id for r in solution.routes]
        if len(solution.routes) > self.instance.metadata.m:
            issues.append(Issue("ROUTE_SLOTS", "Too many route slots"))
        if len(vehicle_ids) != len(set(vehicle_ids)):
            issues.append(Issue("DUPLICATE_VEHICLE", "Multiple routes for one vehicle"))
        observed = Counter(rid for r in solution.routes for rid in r.request_ids)
        expected = Counter(r.request_id for r in self.instance.requests)
        if observed != expected:
            issues.append(Issue("COVERAGE", f"missing={dict(expected-observed)}, extra={dict(observed-expected)}"))
        schedule_ids = [s.vehicle_id for s in solution.schedules]
        if Counter(schedule_ids) != Counter(vehicle_ids):
            issues.append(Issue("SCHEDULE_COVERAGE", "Exactly one raw schedule per route required"))
            return ValidationReport(tuple(issues))
        schedules = {s.vehicle_id: s for s in solution.schedules}
        total_distance = 0
        total_load = 0
        for route in solution.routes:
            report = self.validate_route(route, schedules[route.vehicle_id])
            issues.extend(report.issues)
            total_distance += report.total_distance_m or 0
            total_load += report.total_load_g or 0
        if not integer(solution.total_distance_m) or solution.total_distance_m != total_distance:
            issues.append(Issue("TOTAL_DISTANCE", "Incorrect total distance"))
        if not integer(solution.total_load_g) or solution.total_load_g != total_load:
            issues.append(Issue("TOTAL_LOAD", "Incorrect total load"))
        return ValidationReport(tuple(issues), total_distance, total_load)


def validate_solution(instance: Instance, solution: Solution) -> ValidationReport:
    return DirectValidator(instance).validate_solution(solution)

