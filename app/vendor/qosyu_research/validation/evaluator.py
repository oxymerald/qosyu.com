"""Frozen forward/backward evaluator. Never repairs input or partial coverage."""
from qosyu_research.models import (
    Instance, Route, ForwardResult, RouteEvaluation, RouteSchedule, Issue,
)
from .schema import validate_instance, integer


class RouteEvaluator:
    def __init__(self, instance: Instance):
        validate_instance(instance)
        self.instance = instance
        self.requests = {r.request_id: r for r in instance.requests}
        self.vehicles = {v.vehicle_id: v for v in instance.vehicles}
        self.index = {rid: i for i, rid in enumerate(instance.row_order)}

    def _route_issues(self, route: Route) -> tuple[Issue, ...]:
        issues = []
        if route.vehicle_id not in self.vehicles:
            issues.append(Issue("UNKNOWN_VEHICLE", route.vehicle_id))
        if route.start_depot_id != self.instance.depot.depot_id or route.end_depot_id != self.instance.depot.depot_id:
            issues.append(Issue("DEPOT", "Both route endpoints must be the depot"))
        if len(set(route.request_ids)) != len(route.request_ids):
            issues.append(Issue("DUPLICATE_REQUEST", "Repeated request in route"))
        if any(rid not in self.requests for rid in route.request_ids):
            issues.append(Issue("UNKNOWN_REQUEST", "Unknown request or intermediate depot"))
        return tuple(issues)

    def forward(self, route: Route, departure_s: int) -> ForwardResult:
        issues = self._route_issues(route)
        if issues or not integer(departure_s) or departure_s < 0:
            raise ValueError(f"Invalid forward input: {issues}, departure={departure_s}")
        if not route.request_ids:
            if departure_s != 0:
                raise ValueError("Unused vehicle has departure=finish=0")
            return ForwardResult((), 0)
        time = departure_s
        previous = 0
        starts = []
        for rid in route.request_ids:
            r = self.requests[rid]
            idx = self.index[rid]
            time = max(r.ready_time, time + self.instance.time_matrix[previous][idx])
            starts.append(time)
            time += r.service_time_s
            previous = idx
        finish = time + self.instance.time_matrix[previous][0] + self.instance.metadata.unload_s
        return ForwardResult(tuple(starts), finish)

    def check(self, route: Route) -> RouteEvaluation:
        issues = self._route_issues(route)
        if issues:
            return RouteEvaluation(False, issues)
        meta = self.instance.metadata
        if not route.request_ids:
            # Omega is a virtual scoring convention, not S_max-S_min for an unused vehicle.
            return RouteEvaluation(True, distance_m=0, load_g=0, pure_duration_s=0,
                                   S_min=0, S_max=0, omega_s=meta.H_s,
                                   canonical_schedule=RouteSchedule(route.vehicle_id, 0, (), 0, 0, 0),
                                   omega_is_virtual=True)
        vehicle = self.vehicles[route.vehicle_id]
        reqs = [self.requests[rid] for rid in route.request_ids]
        load = sum(r.weight_g for r in reqs)
        if any(r.material_type not in vehicle.supported_materials for r in reqs):
            return RouteEvaluation(False, (Issue("MATERIAL", "Incompatible material"),))
        if load > vehicle.capacity_g:
            return RouteEvaluation(False, (Issue("CAPACITY", "Route exceeds Q"),), load_g=load)
        path = [0, *(self.index[rid] for rid in route.request_ids), 0]
        distance = sum(self.instance.distance_matrix[a][b] for a,b in zip(path, path[1:]))
        pure = sum(self.instance.time_matrix[a][b] for a,b in zip(path, path[1:])) \
            + sum(r.service_time_s for r in reqs) + meta.unload_s

        def fail(code: str, msg: str) -> RouteEvaluation:
            return RouteEvaluation(False, (Issue(code, msg),), distance, load, pure)

        if pure > vehicle.L_s:
            return fail("ROUTE_DURATION", "Pure duration exceeds L")
        first_pass = self.forward(route, 0)
        if any(t+r.service_time_s > r.deadline for t,r in zip(first_pass.service_starts_s, reqs)):
            return fail("DEADLINE", "Earliest service completion exceeds deadline")
        latest = [0]*len(reqs)
        last = reqs[-1]
        latest[-1] = min(last.deadline-last.service_time_s,
                         vehicle.H_s-meta.unload_s-self.instance.time_matrix[path[-2]][0]-last.service_time_s)
        for j in range(len(reqs)-2, -1, -1):
            r = reqs[j]
            latest[j] = min(r.deadline-r.service_time_s,
                            latest[j+1]-r.service_time_s-self.instance.time_matrix[path[j+1]][path[j+2]])
        if any(t < r.ready_time for t,r in zip(latest, reqs)):
            return fail("BACKWARD_WINDOW", "Latest service start precedes ready time")
        smax = latest[0]-self.instance.time_matrix[0][path[1]]
        smin = max(0, first_pass.finish_s-vehicle.L_s)
        if smin > smax:
            return fail("NO_FEASIBLE_DEPARTURE", "S_min exceeds S_max")
        canonical = self.forward(route, smin)
        if canonical.finish_s > vehicle.H_s or canonical.finish_s-smin > vehicle.L_s:
            return fail("TIME_BOUNDS", "Canonical route exceeds H or L")
        if any(t < r.ready_time or t+r.service_time_s > r.deadline
               for t,r in zip(canonical.service_starts_s, reqs)):
            return fail("TIME_WINDOW", "Canonical schedule violates service window")
        schedule = RouteSchedule(route.vehicle_id, smin, canonical.service_starts_s,
                                 canonical.finish_s, distance, load)
        return RouteEvaluation(True, (), distance, load, pure, smin, smax,
                               smax-smin, schedule)


def forward(instance: Instance, route: Route, departure_s: int) -> ForwardResult:
    return RouteEvaluator(instance).forward(route, departure_s)


def check_feasibility(instance: Instance, route: Route) -> RouteEvaluation:
    return RouteEvaluator(instance).check(route)

