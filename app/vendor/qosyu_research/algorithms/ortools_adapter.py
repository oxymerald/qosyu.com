"""Pinned OR-Tools legacy-CP adapter with raw-schedule independent validation."""
from dataclasses import asdict
from hashlib import sha256
import math
from qosyu_research.models import Route,RouteSchedule,Solution
from .common import Context,S,T

ORTOOLS_VERSION="9.14.6206"


def frozen_search_parameters(time_limit_ms=10000):
    import ortools
    from ortools.constraint_solver import pywrapcp,routing_enums_pb2
    from ortools.util import optional_boolean_pb2
    if ortools.__version__!=ORTOOLS_VERSION:
        raise RuntimeError(f"Expected ortools=={ORTOOLS_VERSION}, found {ortools.__version__}")
    p=pywrapcp.DefaultRoutingSearchParameters()
    p.first_solution_strategy=routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    p.local_search_metaheuristic=routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    p.use_cp=optional_boolean_pb2.BOOL_TRUE
    p.use_cp_sat=optional_boolean_pb2.BOOL_FALSE
    p.use_generalized_cp_sat=optional_boolean_pb2.BOOL_FALSE
    p.fallback_to_cp_sat_size_threshold=0
    p.time_limit.FromMilliseconds(time_limit_ms)
    return p


def enum_names():
    from ortools.constraint_solver import routing_enums_pb2
    values=routing_enums_pb2.RoutingSearchStatus.DESCRIPTOR.enum_types_by_name["Value"].values
    return {v.number:v.name for v in values}


def extract_assignment(ctx,manager,routing,assignment,time_dimension):
    routes=[]
    schedules=[]
    for k,vehicle in enumerate(ctx.vehicle_ids):
        index=routing.Start(k)
        departure=assignment.Value(time_dimension.CumulVar(index))
        request_ids=[]
        starts=[]
        distance=0
        load=0
        while not routing.IsEnd(index):
            next_index=assignment.Value(routing.NextVar(index))
            a,b=manager.IndexToNode(index),manager.IndexToNode(next_index)
            distance+=ctx.instance.distance_matrix[a][b]
            index=next_index
            if not routing.IsEnd(index):
                rid=ctx.instance.row_order[b]
                request_ids.append(rid)
                starts.append(assignment.Value(time_dimension.CumulVar(index)))
                load+=ctx.evaluator.requests[rid].weight_g
        finish=assignment.Value(time_dimension.CumulVar(index))
        depot=ctx.instance.depot.depot_id
        routes.append(Route(vehicle,tuple(request_ids),depot,depot))
        schedules.append(RouteSchedule(vehicle,departure,tuple(starts),finish,distance,load))
    return Solution(tuple(routes),tuple(schedules),sum(s.distance_m for s in schedules),sum(s.load_g for s in schedules))


def ortools_reference(ctx: Context):
    from ortools.constraint_solver import pywrapcp
    from google.protobuf import text_format
    if not ctx.request_ids: return ctx.empty_optimum()
    if ctx.budget.expired: return ctx.failure(T.TIME_LIMIT)
    manager=pywrapcp.RoutingIndexManager(len(ctx.instance.row_order),len(ctx.vehicle_ids),0)
    routing=pywrapcp.RoutingModel(manager)
    requests=ctx.evaluator.requests
    ids=ctx.instance.row_order
    d=ctx.instance.distance_matrix
    travel=ctx.instance.time_matrix
    meta=ctx.instance.metadata

    def arc_distance(i,j):
        return d[manager.IndexToNode(i)][manager.IndexToNode(j)]

    def demand(i):
        node=manager.IndexToNode(i)
        return requests[ids[node]].weight_g if node else 0

    def transit(i,j):
        if routing.IsStart(i) and routing.IsEnd(j): return 0
        a,b=manager.IndexToNode(i),manager.IndexToNode(j)
        service=requests[ids[a]].service_time_s if a else 0
        return service+travel[a][b]+(meta.unload_s if routing.IsEnd(j) else 0)

    distance_cb=routing.RegisterTransitCallback(arc_distance)
    routing.SetArcCostEvaluatorOfAllVehicles(distance_cb)
    mass_cb=routing.RegisterUnaryTransitCallback(demand)
    routing.AddDimensionWithVehicleCapacity(mass_cb,0,[meta.capacity_g]*len(ctx.vehicle_ids),True,"Mass")
    time_cb=routing.RegisterTransitCallback(transit)
    routing.AddDimension(time_cb,meta.H_s,meta.H_s,False,"Time")
    dimension=routing.GetDimensionOrDie("Time")
    solver=routing.solver()
    for node in range(1,len(ids)):
        r=requests[ids[node]]
        var=dimension.CumulVar(manager.NodeToIndex(node))
        var.SetRange(r.ready_time,r.deadline-r.service_time_s)
        # Schedule finalizers instantiate time variables; they add no routing objective cost.
        routing.AddVariableMinimizedByFinalizer(var)
    for k in range(len(ctx.vehicle_ids)):
        start,end=routing.Start(k),routing.End(k)
        sv,ev=dimension.CumulVar(start),dimension.CumulVar(end)
        sv.SetRange(0,meta.H_s)
        ev.SetRange(0,meta.H_s)
        solver.Add(ev-sv<=meta.L_s)
        used=solver.IsDifferentCstVar(routing.NextVar(start),end)
        solver.Add(sv<=meta.H_s*used)
        solver.Add(ev<=meta.H_s*used)
        routing.AddVariableMinimizedByFinalizer(sv)
        routing.AddVariableMinimizedByFinalizer(ev)

    ctx.diagnostics["model_build_runtime_s"]=ctx.budget.elapsed
    remaining_ms=math.floor(ctx.budget.remaining*1000)
    if remaining_ms<=0:
        ctx.diagnostics["limit_before_solve"]=True
        return ctx.failure(T.TIME_LIMIT)
    params=frozen_search_parameters(remaining_ms)
    ctx.diagnostics.update({
        "ortools_version":ORTOOLS_VERSION,"random_seed":None,
        "search_time_limit_ms":remaining_ms,
        "routing_search_parameters_pbtxt":text_format.MessageToString(params),
        "routing_search_parameters_hex":params.SerializeToString(deterministic=True).hex(),
        "routing_search_parameters_sha256":sha256(params.SerializeToString(deterministic=True)).hexdigest(),
        "solver_status_enum_names":enum_names(),
    })
    hit={"outer_wall_limit":False}
    def external_stop():
        if ctx.budget.expired:
            hit["outer_wall_limit"]=True
            return True
        return False
    limit=solver.CustomLimit(external_stop)
    routing.AddSearchMonitor(limit)
    solution_times=[]
    def on_solution():
        solution_times.append(ctx.budget.elapsed)
    routing.AddAtSolutionCallback(on_solution)
    assignment=routing.SolveWithParameters(params)
    raw=enum_names().get(routing.status(),f"UNRECOGNIZED_{routing.status()}")
    # Actual unrounded outer timer or explicit solver event; never infer proof from success.
    outer_expired=ctx.budget.expired
    limit_observed=hit["outer_wall_limit"] or outer_expired or raw=="ROUTING_FAIL_TIMEOUT"
    ctx.diagnostics.update({"time_limit_observed":limit_observed,
                            "outer_wall_limit_callback":hit["outer_wall_limit"],
                            "solution_count":len(solution_times)})
    if solution_times:
        ctx.construction_runtime_s=solution_times[0]
        ctx.local_search_runtime_s=max(0.0,ctx.budget.elapsed-solution_times[0])
    if assignment is None:
        if raw=="ROUTING_INFEASIBLE":
            return ctx.finish(S.INFEASIBLE,T.COMPLETED,raw=raw,proof="OR_TOOLS_ROUTING_INFEASIBLE")
        if raw=="ROUTING_INVALID":
            ctx.diagnostics["critical_error"]=True
            return ctx.finish(S.NO_SOLUTION,T.SOLVER_ERROR,raw=raw)
        return ctx.finish(S.NO_SOLUTION,T.TIME_LIMIT if limit_observed else T.UNKNOWN,raw=raw)
    extracted=extract_assignment(ctx,manager,routing,assignment,dimension)
    if assignment.ObjectiveValue()!=extracted.total_distance_m:
        ctx.diagnostics["critical_error"]=True
        ctx.diagnostics["objective_distance_mismatch"]={
            "solver_objective":assignment.ObjectiveValue(),"recomputed_distance_m":extracted.total_distance_m}
        return ctx.finish(S.NO_SOLUTION,T.SOLVER_ERROR,raw=raw)
    proven=raw=="ROUTING_OPTIMAL"
    status=S.OPTIMAL if proven else S.FEASIBLE
    reason=T.COMPLETED if proven else T.TIME_LIMIT if limit_observed else T.UNKNOWN
    return ctx.finish(status,reason,extracted,raw=raw,proof="OR_TOOLS_ROUTING_OPTIMAL" if proven else None)
