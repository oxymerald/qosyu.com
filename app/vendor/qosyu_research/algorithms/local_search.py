"""Complete best-improvement relocate/swap; discard unfinished neighborhood passes."""
from dataclasses import dataclass,replace
from itertools import combinations
from qosyu_research.models import Route,Solution
from .common import Context,CriticalAlgorithmError,T
from .insertion import active_routes


@dataclass(frozen=True,slots=True)
class Move:
    routes: tuple[Route,...]
    delta: int
    key: tuple
    affected: tuple[int,...]


def _evaluate_move(ctx,routes,trial,key,affected,old_evaluations=None):
    if tuple(r.request_ids for r in trial)==tuple(r.request_ids for r in routes):
        return None
    new=[]
    old=[]
    for k in sorted(set(affected)):
        evaluation=ctx.evaluator.check(trial[k])
        if not evaluation.feasible: return None
        new.append(evaluation.distance_m)
        before=old_evaluations[k] if old_evaluations is not None else ctx.evaluator.check(routes[k])
        if not before.feasible: raise CriticalAlgorithmError("Local-search source infeasible")
        old.append(before.distance_m)
    return Move(tuple(trial),sum(new)-sum(old),key,tuple(sorted(set(affected))))


def relocate(ctx: Context,routes,source_vehicle: str,source_position: int,
             destination_vehicle: str,destination_position: int,old_evaluations=None):
    lookup={r.vehicle_id:k for k,r in enumerate(routes)}
    a,b=lookup[source_vehicle],lookup[destination_vehicle]
    trial=list(routes)
    seq=list(trial[a].request_ids)
    if not 0<=source_position<len(seq): raise ValueError("Source position out of range")
    node=seq.pop(source_position)
    trial[a]=replace(trial[a],request_ids=tuple(seq))
    target=list(trial[b].request_ids)  # AFTER removal, including same-route moves.
    if not 0<=destination_position<=len(target): raise ValueError("Destination after-removal position out of range")
    target.insert(destination_position,node)
    trial[b]=replace(trial[b],request_ids=tuple(target))
    key=(0,source_vehicle,source_position,destination_vehicle,destination_position)
    return _evaluate_move(ctx,routes,trial,key,(a,b),old_evaluations)


def swap(ctx: Context,routes,vehicle_a: str,position_a: int,vehicle_b: str,position_b: int,old_evaluations=None):
    left,right=sorted(((vehicle_a,position_a),(vehicle_b,position_b)))
    if left==right: return None
    lookup={r.vehicle_id:k for k,r in enumerate(routes)}
    a,b=lookup[left[0]],lookup[right[0]]
    seqs=[list(r.request_ids) for r in routes]
    if not 0<=left[1]<len(seqs[a]) or not 0<=right[1]<len(seqs[b]): raise ValueError("Swap position out of range")
    seqs[a][left[1]],seqs[b][right[1]]=seqs[b][right[1]],seqs[a][left[1]]
    trial=list(routes)
    for k in set((a,b)): trial[k]=replace(trial[k],request_ids=tuple(seqs[k]))
    key=(1,left[0],left[1],right[0],right[1])
    return _evaluate_move(ctx,routes,trial,key,(a,b),old_evaluations)


def relocate_keys(routes):
    destinations=active_routes(routes)
    for source in sorted(routes,key=lambda r:r.vehicle_id):
        for p in range(len(source.request_ids)):
            for destination in destinations:
                length=len(destination.request_ids)-(destination.vehicle_id==source.vehicle_id)
                for q in range(length+1):
                    yield source.vehicle_id,p,destination.vehicle_id,q


def swap_keys(routes):
    positions=[(r.vehicle_id,p) for r in sorted(routes,key=lambda r:r.vehicle_id)
               for p in range(len(r.request_ids))]
    for a,b in combinations(positions,2):
        yield a[0],a[1],b[0],b[1]


def local_search(ctx: Context,incumbent: Solution,enable_relocate=True,enable_swap=True):
    improvements=[]
    while True:
        best=None
        if ctx.budget.expired: return incumbent,T.TIME_LIMIT,improvements
        old=[ctx.evaluator.check(r) for r in incumbent.routes]
        for enabled,keys,operator in ((enable_relocate,relocate_keys,relocate),(enable_swap,swap_keys,swap)):
            if not enabled: continue
            for key in keys(incumbent.routes):
                if ctx.budget.expired: return incumbent,T.TIME_LIMIT,improvements
                move=operator(ctx,incumbent.routes,*key,old_evaluations=old)
                if move is not None and move.delta<0 and (best is None or (move.delta,move.key)<(best.delta,best.key)):
                    best=move
        if ctx.budget.expired: return incumbent,T.TIME_LIMIT,improvements
        if best is None: return incumbent,T.LOCAL_OPTIMUM,improvements
        previous=incumbent.total_distance_m
        updated=ctx.solution(best.routes)
        if updated.total_distance_m!=previous+best.delta or updated.total_distance_m>=previous:
            raise CriticalAlgorithmError("Accepted local-search move must strictly reduce exact distance")
        incumbent=updated
        improvements.append({"iteration":len(improvements)+1,"move_key":best.key,
                             "delta_distance_m":best.delta,"before_distance_m":previous,
                             "after_distance_m":updated.total_distance_m})

