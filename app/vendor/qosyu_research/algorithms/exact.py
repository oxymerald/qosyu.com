"""Exhaustive subset-route minima + set-partition DP; no heuristic optimum claims."""
from dataclasses import replace
from itertools import combinations,permutations
from .common import Context,CriticalAlgorithmError,AlgorithmInputError,S,T


def exact_small(ctx: Context,incumbent=None):
    n=len(ctx.request_ids)
    if n==0: return ctx.empty_optimum()
    if n>8: raise AlgorithmInputError("Exact-small is restricted to N<=8")
    if ctx.instance.metadata.split not in ("unit","golden") and (n not in (6,8) or len(ctx.vehicle_ids)!=2):
        raise AlgorithmInputError("Frozen exact benchmark requires N in {6,8}, m=2; tiny unit/golden fixtures exempt")
    if ctx.budget.seconds>300:
        raise AlgorithmInputError("Exact-small budget cannot exceed frozen 300 seconds")
    if incumbent is not None and not ctx.direct.validate_solution(incumbent).valid:
        raise AlgorithmInputError("Exact reference incumbent must be independently valid")
    counts={"route_permutations_checked":0,"subsets_completed":0,"dp_states_completed":0,
            "all_route_minima_completed":False,"all_dp_completed":False}
    ctx.diagnostics["exact"]=counts

    def stop():
        return ctx.finish(S.FEASIBLE if incumbent else S.NO_SOLUTION,T.TIME_LIMIT,incumbent,
                          raw="EXHAUSTIVE_INTERRUPTED")

    ids=ctx.request_ids
    masks=[]
    members={}
    for size in range(1,n+1):
        for positions in combinations(range(n),size):
            mask=sum(1<<i for i in positions)
            masks.append(mask)
            members[mask]=tuple(ids[i] for i in positions)
    full=(1<<n)-1
    costs={0:0}
    route_min={}
    template=ctx.empty_routes()[0]

    def solution_for(seqs):
        routes=list(ctx.empty_routes())
        for k,seq in enumerate(sorted(seqs)):
            routes[k]=replace(routes[k],request_ids=seq)
        return ctx.solution(routes)

    for mask in masks:
        if ctx.budget.expired: return stop()
        costs[mask]=None
        if sum(ctx.evaluator.requests[rid].weight_g for rid in members[mask])>ctx.instance.metadata.capacity_g:
            counts["subsets_completed"]+=1
            continue
        for seq in permutations(members[mask]):
            if ctx.budget.expired: return stop()
            e=ctx.evaluator.check(replace(template,request_ids=seq))
            counts["route_permutations_checked"]+=1
            if e.feasible and (costs[mask] is None or e.distance_m<costs[mask]):
                costs[mask]=e.distance_m
                route_min[mask]=seq
                if mask==full and (incumbent is None or e.distance_m<incumbent.total_distance_m):
                    incumbent=solution_for((seq,))
        counts["subsets_completed"]+=1
    counts["all_route_minima_completed"]=True

    dp={(0,k):(0,()) for k in range(len(ctx.vehicle_ids)+1)}
    for mask in masks: dp[mask,0]=None
    for k in range(1,len(ctx.vehicle_ids)+1):
        for mask in masks:
            if ctx.budget.expired: return stop()
            best=None
            anchor=mask & -mask
            sub=mask
            while sub:
                if ctx.budget.expired: return stop()
                if sub & anchor and costs[sub] is not None:
                    remainder=dp[mask^sub,k-1]
                    if remainder is not None:
                        value=costs[sub]+remainder[0]
                        seqs=tuple(sorted((route_min[sub],*remainder[1])))
                        candidate=(value,seqs)
                        if best is None or candidate<best: best=candidate
                sub=(sub-1)&mask
            dp[mask,k]=best
            counts["dp_states_completed"]+=1
            if mask==full and best is not None and (incumbent is None or best[0]<incumbent.total_distance_m):
                incumbent=solution_for(best[1])
    counts["all_dp_completed"]=True
    final=dp[full,len(ctx.vehicle_ids)]
    proof="EXHAUSTIVE_SUBSET_PERMUTATIONS_PLUS_AT_MOST_M_SET_PARTITION_DP"
    if final is None:
        if incumbent is not None: raise CriticalAlgorithmError("Exact infeasibility conflicts with valid incumbent")
        return ctx.finish(S.INFEASIBLE,T.COMPLETED,raw="EXHAUSTIVE_INFEASIBLE",proof=proof)
    solution=solution_for(final[1])
    if solution.total_distance_m!=final[0]:
        raise CriticalAlgorithmError("DP distance/reconstruction mismatch")
    ctx.diagnostics["certified_distance_m"]=final[0]
    return ctx.finish(S.OPTIMAL,T.COMPLETED,solution,raw="EXHAUSTIVE_OPTIMAL",proof=proof)
