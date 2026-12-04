"""Synthetic inputs and PRIVATE feasibility witness; no experimental algorithms."""
from __future__ import annotations
from dataclasses import dataclass,replace,asdict
from pathlib import Path
import numpy as np
from qosyu_research.models import Depot,Request,Vehicle,Metadata,Instance,Route,RouteSchedule,Solution
from qosyu_research.validation import DirectValidator,validate_instance
from qosyu_research.io.storage import canonical_json,digest,write_new,save_solution
from .config import CONFIG,COMPONENTS,RHO_TARGETS,WINDOW_BUFFERS,PROFILES
from .seeds import derive_seed,component_rng
from .spatial import generate_coordinates,CoordinateGenerationError
from .matrices import planar_matrices


@dataclass(frozen=True)
class BaseFamily:
    base_instance: Instance
    private_witness: Solution
    rejections: tuple[dict,...]


class AttemptRejected(RuntimeError):
    pass


class GenerationFailed(RuntimeError):
    def __init__(self,base_family_id,rejections):
        self.base_family_id=base_family_id
        self.rejections=tuple(rejections)
        super().__init__(f"GENERATION_FAILED: {base_family_id}; {len(rejections)} rejected attempts")


def capacity_for(total_weight_g: int,m: int,level: str) -> int:
    target=RHO_TARGETS[level]
    numerator=total_weight_g*target.denominator
    denominator=m*target.numerator
    return (numerator+denominator-1)//denominator


def _seed_manifest(split,N,spatial,replicate,attempt):
    return {component:{"seed":seed,"derivation":text}
            for component in COMPONENTS
            for seed,text in [derive_seed(split,N,spatial,replicate,attempt,component)]}


def _try_base(split,N,spatial,replicate,attempt,base_id) -> tuple[Instance,Solution]:
    streams={component:component_rng(split,N,spatial,replicate,attempt,component) for component in COMPONENTS}
    try:
        coords=generate_coordinates(N,spatial,streams["geometry"],streams["cluster_assignment"])
    except CoordinateGenerationError as error:
        raise AttemptRejected("COORDINATES: "+str(error)) from error
    weights=streams["demand"].integers(CONFIG["weight_min_kg"],CONFIG["weight_max_kg"]+1,size=N)
    ages=streams["created"].integers(0,CONFIG["created_age_max_s"]+1,size=N)
    requests=tuple(Request(
        f"R{i+1:04d}",*coords[i],int(weights[i])*1000,-int(ages[i]),0,CONFIG["H_s"],
        CONFIG["service_base_s"]+CONFIG["service_per_kg_s"]*int(weights[i])
    ) for i in range(N))
    distance,time=planar_matrices((tuple(CONFIG["depot_xy_m"]),*coords))
    m=2 if split=="exact-small" else (N+CONFIG["requests_per_vehicle"]-1)//CONFIG["requests_per_vehicle"]
    W=sum(r.weight_g for r in requests)
    Q=capacity_for(W,m,"HIGH")
    groups=[[] for _ in range(m)]
    loads=[0]*m
    for i in sorted(range(N),key=lambda i:(-requests[i].weight_g,requests[i].request_id)):
        k=min(range(m),key=lambda k:(loads[k],k))
        groups[k].append(i)
        loads[k]+=requests[i].weight_g
    if max(loads)>Q:
        raise AttemptRejected("WITNESS_CAPACITY: LPT group exceeds Q_HIGH")
    vehicles=tuple(Vehicle(f"V{k+1:03d}",Q,CONFIG["H_s"],CONFIG["L_s"]) for k in range(m))
    routes=[]
    schedules=[]
    for k,group in enumerate(groups):
        order=[int(i) for i in streams["witness_order"].permutation(group)]
        routes.append(Route(vehicles[k].vehicle_id,tuple(requests[i].request_id for i in order)))
        if not order:
            schedules.append(RouteSchedule(vehicles[k].vehicle_id,0,(),0,0,0))
            continue
        clock=CONFIG["witness_departure_s"]
        previous=0
        starts=[]
        d=0
        for i in order:
            idx=i+1
            clock+=time[previous][idx]
            starts.append(clock)
            clock+=requests[i].service_time_s
            d+=distance[previous][idx]
            previous=idx
        clock+=time[previous][0]+CONFIG["unload_s"]
        d+=distance[previous][0]
        if clock-CONFIG["witness_departure_s"]>CONFIG["L_s"]:
            raise AttemptRejected("WITNESS_DURATION: pure duration exceeds L")
        if clock>CONFIG["H_s"]:
            raise AttemptRejected("WITNESS_HORIZON: finish exceeds H")
        schedules.append(RouteSchedule(vehicles[k].vehicle_id,CONFIG["witness_departure_s"],
                                       tuple(starts),clock,d,loads[k]))
    seeds=_seed_manifest(split,N,spatial,replicate,attempt)
    meta=Metadata(
        scenario_id=base_id+"__BASE",base_family_id=base_id,split=split,
        seed=seeds["geometry"]["seed"],attempt=attempt,N=N,m=m,capacity_g=Q,
        spatial_pattern=spatial,capacity_stress_level="HIGH",
        rho_target=float(RHO_TARGETS["HIGH"]),rho_actual=W/(m*Q),
        time_window_pattern="WIDE",H_s=CONFIG["H_s"],L_s=CONFIG["L_s"],unload_s=CONFIG["unload_s"],
        generator_version=CONFIG["generator_version"],profile_id="BASE",replicate=replicate,
        numpy_version=np.__version__,config_hash=digest(canonical_json(CONFIG)),seed_derivation=seeds,
    )
    instance=Instance(meta,Depot("DEPOT",*CONFIG["depot_xy_m"]),requests,vehicles,
                      ("DEPOT",*(r.request_id for r in requests)),distance,time)
    witness=Solution(tuple(routes),tuple(schedules),sum(s.distance_m for s in schedules),W)
    report=DirectValidator(instance).validate_solution(witness)
    if not report.valid:
        # A coding error, NOT an input rejection eligible for another attempt.
        raise AssertionError(f"Witness construction bug: {report.issues}")
    return instance,witness


def generate_base_family(split: str,N: int,spatial: str,replicate: int) -> BaseFamily:
    derive_seed(split,N,spatial,replicate,0,"geometry")  # Validate identifiers before any work.
    if split=="exact-small" and N not in (6,8):
        raise ValueError("Frozen exact-small sizes are 6 and 8")
    base_id=f"{split}__N{N}__{spatial}__rep{replicate}"
    rejections=[]
    for attempt in range(CONFIG["base_attempt_limit"]):
        try:
            instance,witness=_try_base(split,N,spatial,replicate,attempt,base_id)
            return BaseFamily(instance,witness,tuple(rejections))
        except AttemptRejected as error:
            rejections.append({"attempt":attempt,"reason":str(error),
                               "streams":_seed_manifest(split,N,spatial,replicate,attempt)})
    raise GenerationFailed(base_id,rejections)


def derive_instance(family: BaseFamily,capacity_stress_level: str,time_window_pattern: str) -> Instance:
    if capacity_stress_level not in RHO_TARGETS or time_window_pattern not in ("WIDE","MEDIUM","TIGHT"):
        raise ValueError("Unknown capacity-stress/window pattern")
    base=family.base_instance
    W=sum(r.weight_g for r in base.requests)
    Q=capacity_for(W,base.metadata.m,capacity_stress_level)
    starts={rid:start for route,schedule in zip(family.private_witness.routes,family.private_witness.schedules)
            for rid,start in zip(route.request_ids,schedule.service_starts_s)}
    requests=[]
    for r in base.requests:
        if time_window_pattern=="WIDE":
            a,b=0,base.metadata.H_s
        else:
            h=WINDOW_BUFFERS[time_window_pattern]
            a=max(0,starts[r.request_id]-h)
            b=min(base.metadata.H_s,starts[r.request_id]+r.service_time_s+h)
        requests.append(replace(r,ready_time=a,deadline=b))
    profile=PROFILES.get((capacity_stress_level,time_window_pattern),
                         f"CAPACITY_STRESS_{capacity_stress_level}__WINDOWS_{time_window_pattern}")
    meta=replace(base.metadata,scenario_id=base.metadata.base_family_id+"__"+profile,
                 profile_id=profile,capacity_g=Q,capacity_stress_level=capacity_stress_level,
                 rho_target=float(RHO_TARGETS[capacity_stress_level]),rho_actual=W/(base.metadata.m*Q),
                 time_window_pattern=time_window_pattern)
    instance=replace(base,metadata=meta,requests=tuple(requests),
                     vehicles=tuple(replace(v,capacity_g=Q) for v in base.vehicles))
    validate_instance(instance)
    report=DirectValidator(instance).validate_solution(family.private_witness)
    if not report.valid:
        raise AssertionError(f"Derived instance lost witness feasibility: {report.issues}")
    return instance


def save_generator_audit(family_or_failure: BaseFamily | GenerationFailed, root: str | Path) -> Path:
    """Save separately; load_instance never reads this directory."""
    if isinstance(family_or_failure,GenerationFailed):
        directory=Path(root)/family_or_failure.base_family_id
        payload={"status":"GENERATION_FAILED","rejections":family_or_failure.rejections}
        write_new(directory/"rejections.json",canonical_json(payload))
        return directory
    family=family_or_failure
    directory=Path(root)/family.base_instance.metadata.base_family_id
    save_solution(family.private_witness,directory/"witness.json")
    write_new(directory/"rejections.json",canonical_json({
        "status":"ACCEPTED","accepted_attempt":family.base_instance.metadata.attempt,
        "rejections":family.rejections,
    }))
    write_new(directory/"provenance.json",canonical_json({
        "purpose":"PRIVATE_GENERATOR_WITNESS_NOT_ALGORITHM_RESULT",
        "metadata":asdict(family.base_instance.metadata),
    }))
    return directory

