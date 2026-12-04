"""ONE exact global insertion engine for C and P."""
from dataclasses import dataclass,replace
from fractions import Fraction
from qosyu_research.models import Route,RouteEvaluation
from .config import EnumerationMode,rational
from .common import Context,CriticalAlgorithmError,S,T


@dataclass(frozen=True,slots=True)
class Candidate:
    request_id: str
    vehicle_id: str
    position: int
    route: Route
    evaluation: RouteEvaluation
    delta_distance: int
    weight_g: int
    e: Fraction
    temporal_loss: Fraction
    old_omega: int
    new_omega: int
    load_before: int

    @property
    def key(self): return self.request_id,self.vehicle_id,self.position


def lower_median_distance(ctx: Context) -> int:
    d=ctx.instance.distance_matrix
    vals=sorted(d[0][ctx.evaluator.index[rid]]+d[ctx.evaluator.index[rid]][0]
                for rid in ctx.request_ids
                if d[0][ctx.evaluator.index[rid]]+d[ctx.evaluator.index[rid]][0]>0)
    if not vals: raise CriticalAlgorithmError("d_ref is undefined: no positive singleton distance")
    return vals[(len(vals)-1)//2]


def mass_score(delta: int,Q: int,d_ref: int,weight_g: int,use_mass: bool) -> Fraction:
    if any(type(v) is not int for v in (delta,Q,d_ref,weight_g)) or delta<0 or min(Q,d_ref,weight_g)<=0:
        raise CriticalAlgorithmError("Invalid integer score input / negative metric insertion cost")
    return Fraction(delta*Q,d_ref*weight_g) if use_mass else Fraction(delta,d_ref)


def temporal_loss(old_omega: int,new_omega: int,H: int) -> Fraction:
    loss=Fraction(old_omega-new_omega,H)
    if not 0<=loss<=1:
        raise CriticalAlgorithmError("Departure flexibility increased or invalid Omega; do not clip")
    return loss


def active_routes(routes):
    nonempty=[r for r in routes if r.request_ids]
    empty=[r for r in routes if not r.request_ids]
    return tuple(sorted(nonempty+([min(empty,key=lambda r:r.vehicle_id)] if empty else []),
                        key=lambda r:r.vehicle_id))


def insert_request(ctx: Context,rid: str,route: Route,position: int,d_ref: int,old=None):
    if not 0<=position<=len(route.request_ids):
        raise ValueError("Insertion position out of range")
    trial=replace(route,request_ids=route.request_ids[:position]+(rid,)+route.request_ids[position:])
    e=ctx.evaluator.check(trial)
    if not e.feasible: return None
    before=old if old is not None else ctx.evaluator.check(route)
    if not before.feasible: raise CriticalAlgorithmError("Infeasible source route")
    delta=e.distance_m-before.distance_m
    weight=ctx.evaluator.requests[rid].weight_g
    loss=temporal_loss(before.omega_s,e.omega_s,ctx.instance.metadata.H_s)
    return Candidate(rid,route.vehicle_id,position,trial,e,delta,weight,
                     mass_score(delta,ctx.instance.metadata.capacity_g,d_ref,weight,ctx.config.use_mass),
                     loss,before.omega_s,e.omega_s,before.load_g)


def calculate_score(candidate: Candidate,config,e_min: Fraction):
    if config.use_time:
        if candidate.e>(1+config.epsilon)*e_min: return None
        return (candidate.temporal_loss,candidate.e,candidate.delta_distance,*candidate.key)
    # For C the positive shared d_ref is irrelevant: exact raw-distance ordering.
    if not config.use_mass:
        return (candidate.delta_distance,*candidate.key)
    return (candidate.e,candidate.delta_distance,*candidate.key)


def select_candidate(candidates,config):
    if not candidates: raise ValueError("No feasible candidates")
    e_min=min(c.e for c in candidates)
    scored=[(calculate_score(c,config,e_min),c) for c in candidates]
    scored=[(key,c) for key,c in scored if key is not None]
    chosen=min(scored,key=lambda pair:pair[0])[1]
    return chosen,e_min,len(scored)


class CandidateCache:
    """Cache also records infeasible triples (None), and never returns a partial pool."""
    def __init__(self,mode: EnumerationMode):
        self.mode=mode
        self.entries={}
        self.signatures={}
        self.evaluations=0
        self.reused=0

    def refresh(self,ctx: Context,routes,unassigned,d_ref):
        active=active_routes(routes)
        current={r.vehicle_id:r.request_ids for r in active}
        if self.mode==EnumerationMode.FULL_ENUMERATION:
            self.entries.clear()
        else:
            self.entries={key:value for key,value in self.entries.items()
                          if key[0] in unassigned and key[1] in current
                          and self.signatures.get(key[1])==current[key[1]]}
        self.signatures=current
        before={}
        for route in active:
            if ctx.budget.expired: return None
            before[route.vehicle_id]=ctx.evaluator.check(route)
        for rid in sorted(unassigned):
            for route in active:
                for p in range(len(route.request_ids)+1):
                    if ctx.budget.expired: return None
                    key=(rid,route.vehicle_id,p)
                    if key not in self.entries:
                        self.entries[key]=insert_request(ctx,rid,route,p,d_ref,before[route.vehicle_id])
                        self.evaluations+=1
                    else:
                        self.reused+=1
        if ctx.budget.expired: return None
        return [self.entries[key] for key in sorted(self.entries) if self.entries[key] is not None]


def construct(ctx: Context):
    routes=list(ctx.empty_routes())
    if not ctx.request_ids:
        return tuple(routes),T.COMPLETED
    d_ref=lower_median_distance(ctx)
    cache=CandidateCache(ctx.config.enumeration)
    remaining=set(ctx.request_ids)
    indices={r.vehicle_id:k for k,r in enumerate(routes)}
    ctx.diagnostics["d_ref_m"]=d_ref
    while remaining:
        candidates=cache.refresh(ctx,routes,remaining,d_ref)
        ctx.diagnostics["cache"]={"evaluated":cache.evaluations,"reused":cache.reused}
        if candidates is None:
            ctx.diagnostics["partial_routes_not_a_solution"]=[{"vehicle_id":r.vehicle_id,"request_ids":r.request_ids} for r in routes]
            return None,T.TIME_LIMIT
        if not candidates:
            ctx.diagnostics["partial_routes_not_a_solution"]=[{"vehicle_id":r.vehicle_id,"request_ids":r.request_ids} for r in routes]
            return None,T.CONSTRUCTION_STUCK
        chosen,e_min,size=select_candidate(candidates,ctx.config)
        routes[indices[chosen.vehicle_id]]=chosen.route
        remaining.remove(chosen.request_id)
        ctx.trace.append({
            "step":len(ctx.trace)+1,"request_id":chosen.request_id,
            "vehicle_id":chosen.vehicle_id,"position":chosen.position,
            "delta_distance_m":chosen.delta_distance,"weight_g":chosen.weight_g,
            "e":rational(chosen.e),"e_min":rational(e_min),"epsilon":rational(ctx.config.epsilon),
            "shortlist_size":size,"temporal_loss":rational(chosen.temporal_loss),
            "old_omega_s":chosen.old_omega,"new_omega_s":chosen.new_omega,
            "route_load_before_g":chosen.load_before,"route_load_after_g":chosen.evaluation.load_g,
            "remaining_capacity_g":ctx.instance.metadata.capacity_g-chosen.evaluation.load_g,
        })
    return tuple(routes),T.TIME_LIMIT if ctx.budget.expired else T.COMPLETED


def insertion_optimizer(ctx: Context):
    if not ctx.request_ids: return ctx.empty_optimum()
    routes,reason=construct(ctx)
    ctx.construction_runtime_s=ctx.budget.elapsed
    if routes is None:
        return ctx.finish(S.NO_SOLUTION,reason)
    solution=ctx.solution(routes)
    ctx.construction_solution=solution
    ctx.construction_runtime_s=ctx.budget.elapsed
    if ctx.budget.expired:
        return ctx.finish(S.FEASIBLE,T.TIME_LIMIT,solution)
    from .local_search import local_search
    start=ctx.budget.elapsed
    final,termination,improvements=local_search(ctx,solution,ctx.config.relocate,ctx.config.swap)
    ctx.local_search_runtime_s=max(0.0,ctx.budget.elapsed-start)
    ctx.improvements.extend(improvements)
    return ctx.finish(S.FEASIBLE,termination,final)

