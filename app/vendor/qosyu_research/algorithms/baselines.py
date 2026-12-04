"""B0, append-only B1 and endpoint-only parallel Clarke-Wright B2."""
from dataclasses import replace
from .common import Context,S,T


def individual_pickup(ctx: Context):
    ctx.diagnostics.update({"required_single_trips":len(ctx.request_ids),
                            "joint_fleet_feasible":False,"counterfactual_status":"UNDEFINED",
                            "D0_m":None,"eligible_for_algorithm_ranking":False})
    total=0
    base=ctx.empty_routes()[0]
    for rid in ctx.request_ids:
        if ctx.budget.expired:
            ctx.construction_runtime_s=ctx.budget.elapsed
            return ctx.finish(None,T.TIME_LIMIT)
        evaluation=ctx.evaluator.check(replace(base,request_ids=(rid,)))
        if not evaluation.feasible:
            ctx.diagnostics["infeasible_singleton"]=rid
            ctx.construction_runtime_s=ctx.budget.elapsed
            return ctx.finish(None,T.CONSTRUCTION_STUCK)
        total+=evaluation.distance_m
    ctx.diagnostics.update({"D0_m":total,"counterfactual_status":"DEFINED",
                            "joint_fleet_feasible":len(ctx.request_ids)<=len(ctx.vehicle_ids)})
    ctx.construction_runtime_s=ctx.budget.elapsed
    # B0 is not a solution-status entry in feasible-rate competition.
    return ctx.finish(None,T.TIME_LIMIT if ctx.budget.expired else T.COMPLETED)


def nearest_neighbor(ctx: Context):
    if not ctx.request_ids: return ctx.empty_optimum()
    routes=list(ctx.empty_routes())
    unassigned=set(ctx.request_ids)
    for k in range(len(routes)):
        while unassigned:
            candidates=[]
            tail=ctx.evaluator.index[routes[k].request_ids[-1]] if routes[k].request_ids else 0
            for rid in sorted(unassigned):
                if ctx.budget.expired:
                    return ctx.failure(T.TIME_LIMIT,routes)
                trial=replace(routes[k],request_ids=routes[k].request_ids+(rid,))
                e=ctx.evaluator.check(trial)
                if e.feasible:
                    d=ctx.instance.distance_matrix[tail][ctx.evaluator.index[rid]]
                    candidates.append((d,rid,trial))
            if ctx.budget.expired:
                return ctx.failure(T.TIME_LIMIT,routes)
            if not candidates: break
            _,rid,routes[k]=min(candidates,key=lambda c:(c[0],c[1]))
            unassigned.remove(rid)
        if not unassigned:
            return ctx.finish_routes(routes,T.COMPLETED)
    return ctx.failure(T.CONSTRUCTION_STUCK,routes)


def ordered_savings(ctx: Context):
    index=ctx.evaluator.index
    d=ctx.instance.distance_matrix
    pairs=[(d[index[i]][0]+d[0][index[j]]-d[index[i]][index[j]],i,j)
           for i in ctx.request_ids for j in ctx.request_ids if i!=j]
    return sorted(pairs,key=lambda x:(-x[0],x[1],x[2]))


def oriented_merge(a: tuple[str,...],b: tuple[str,...],i: str,j: str):
    if i not in (a[0],a[-1]) or j not in (b[0],b[-1]):
        return None
    aa=a if a[-1]==i else a[::-1]
    bb=b if b[0]==j else b[::-1]
    return aa+bb


def clarke_wright(ctx: Context):
    if not ctx.request_ids: return ctx.empty_optimum()
    template=ctx.empty_routes()[0]
    virtual={}
    distance={}
    owner={}
    for rid in ctx.request_ids:
        if ctx.budget.expired: return ctx.failure(T.TIME_LIMIT)
        e=ctx.evaluator.check(replace(template,request_ids=(rid,)))
        if not e.feasible:
            ctx.diagnostics["infeasible_singleton"]=rid
            return ctx.failure(T.CONSTRUCTION_STUCK)
        virtual[rid]=(rid,)
        distance[rid]=e.distance_m
        owner[rid]=rid

    def fleet_solution():
        seqs=sorted(virtual.values())
        slots=list(ctx.empty_routes())
        for k,seq in enumerate(seqs):
            slots[k]=replace(slots[k],request_ids=seq)
        return ctx.solution(slots)

    incumbent=fleet_solution() if len(virtual)<=len(ctx.vehicle_ids) else None
    ctx.diagnostics["merges"]=[]
    pairs=ordered_savings(ctx)
    for saving,i,j in pairs:
        if ctx.budget.expired:
            ctx.construction_runtime_s=ctx.budget.elapsed
            return ctx.finish(S.FEASIBLE if incumbent else S.NO_SOLUTION,T.TIME_LIMIT,incumbent)
        ka,kb=owner[i],owner[j]
        if ka==kb: continue
        a,b=virtual[ka],virtual[kb]
        merged=oriented_merge(a,b,i,j)
        if merged is None: continue
        e=ctx.evaluator.check(replace(template,request_ids=merged))
        actual_delta=e.distance_m-distance[ka]-distance[kb] if e.feasible else None
        if not e.feasible or actual_delta>0: continue
        del virtual[kb],distance[kb]
        virtual[ka]=merged
        distance[ka]=e.distance_m
        for rid in merged: owner[rid]=ka
        ctx.diagnostics["merges"].append({"i":i,"j":j,"saving_m":saving,
            "delta_distance_m":actual_delta,"before_a":a,"before_b":b,"merged":merged})
        if len(virtual)<=len(ctx.vehicle_ids):
            incumbent=fleet_solution()
    ctx.diagnostics["remaining_virtual_routes"]=len(virtual)
    ctx.construction_runtime_s=ctx.budget.elapsed
    return ctx.finish(S.FEASIBLE if incumbent else S.NO_SOLUTION,
                      T.TIME_LIMIT if ctx.budget.expired else T.COMPLETED if incumbent else T.CONSTRUCTION_STUCK,
                      incumbent)

