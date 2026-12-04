"""One entry point; this is NOT an experiment runner."""
from dataclasses import asdict
from qosyu_research.models import RunResult,MethodStatus,TerminationReason
from qosyu_research.validation import SchemaError
from .budget import as_budget,Budget
from .common import Context,CriticalAlgorithmError,AlgorithmInputError
from .config import FrozenMethodConfig
from .baselines import individual_pickup,nearest_neighbor,clarke_wright
from .insertion import insertion_optimizer


def _input_error(instance,config,budget,error):
    wall,cpu,overshoot=budget.snapshot()
    return RunResult(getattr(config,"method_id","INVALID"),
        getattr(getattr(instance,"metadata",None),"scenario_id","INVALID"),
        MethodStatus.NO_SOLUTION,TerminationReason.INVALID_INPUT,wall,
        runtime_cpu_s=cpu,timeout_overshoot_s=overshoot,
        diagnostics={"input_error":str(error),"critical_error":False})


def run_method(instance,config: FrozenMethodConfig,time_budget_s,*,execution_purpose=None,parameter_lock_path=None):
    try:
        budget=as_budget(time_budget_s)
    except ValueError as error:
        return _input_error(instance,config,Budget(0),error)
    try:
        if not isinstance(config,FrozenMethodConfig):
            raise ValueError("Expected FrozenMethodConfig")
        ctx=Context(instance,config,budget)
        if config.method_id=="P":
            from qosyu_research.experiments.locking import enforce_split
            enforce_split(instance.metadata.split,config.epsilon,
                          purpose=execution_purpose,lock_path=parameter_lock_path)
    except (SchemaError,ValueError,OverflowError) as error:
        return _input_error(instance,config,budget,error)
    try:
        if config.method_id=="B0": return individual_pickup(ctx)
        if config.method_id=="B1": return nearest_neighbor(ctx)
        if config.method_id=="B2": return clarke_wright(ctx)
        if config.method_id in ("C","P"): return insertion_optimizer(ctx)
        if config.method_id=="B3":
            from .ortools_adapter import ortools_reference
            return ortools_reference(ctx)
        if config.method_id=="EXACT":
            from .exact import exact_small
            return exact_small(ctx)
        raise CriticalAlgorithmError("Validated method has no implementation")
    except AlgorithmInputError as error:
        return _input_error(instance,config,budget,error)
    except (CriticalAlgorithmError,ImportError,RuntimeError,ValueError,OverflowError) as error:
        ctx.diagnostics.update({"critical_error":True,"error":str(error)})
        return ctx.finish(MethodStatus.NO_SOLUTION,TerminationReason.SOLVER_ERROR)


def run_result_payload(result: RunResult):
    payload=asdict(result)
    payload["solution_status"]=payload.pop("status")
    payload["runtime_wall_s"]=payload.pop("runtime_s")
    return payload
