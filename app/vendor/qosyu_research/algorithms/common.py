from dataclasses import asdict
import time
from qosyu_research.models import (
    Instance,Route,Solution,RunResult,MethodStatus,TerminationReason,
)
from qosyu_research.validation import RouteEvaluator,DirectValidator
from .budget import Budget

S=MethodStatus
T=TerminationReason


class CriticalAlgorithmError(RuntimeError):
    pass


class AlgorithmInputError(ValueError):
    pass


class Context:
    def __init__(self,instance: Instance,config,budget: Budget):
        self.instance=instance
        self.config=config
        self.budget=budget
        config.validate()
        self.evaluator=RouteEvaluator(instance)
        self.direct=DirectValidator(instance)
        self.vehicle_ids=tuple(sorted(v.vehicle_id for v in instance.vehicles))
        self.request_ids=tuple(sorted(r.request_id for r in instance.requests))
        self.construction_solution=None
        self.construction_runtime_s=0.0
        self.local_search_runtime_s=0.0
        self.trace=[]
        self.improvements=[]
        self.diagnostics={"method_config":config.payload(),"method_config_hash":config.config_hash,
                          "time_budget_s":budget.seconds,"counterfactual":config.method_id=="B0"}

    def empty_routes(self):
        depot=self.instance.depot.depot_id
        return tuple(Route(k,(),depot,depot) for k in self.vehicle_ids)

    def solution(self,routes,evaluations=None):
        evaluations=evaluations or [self.evaluator.check(r) for r in routes]
        if any(not e.feasible for e in evaluations):
            raise CriticalAlgorithmError("Attempt to retain an infeasible incumbent")
        solution=Solution(tuple(routes),tuple(e.canonical_schedule for e in evaluations),
                          sum(e.distance_m for e in evaluations),sum(e.load_g for e in evaluations))
        report=self.direct.validate_solution(solution)
        if not report.valid:
            raise CriticalAlgorithmError(f"Invalid complete incumbent/checkpoint: {report.issues}")
        return solution

    def finish(self,status,reason,solution=None,*,raw=None,proof=None):
        wall,cpu,overshoot=self.budget.snapshot()
        validation_started=time.perf_counter()
        if solution is not None:
            report=self.direct.validate_solution(solution)
            if not report.valid:
                self.diagnostics["invalid_output"]=asdict(solution)
                self.diagnostics["validation_errors"]=[asdict(x) for x in report.issues]
                self.diagnostics["critical_error"]=True
                status,reason,solution=S.NO_SOLUTION,T.SOLVER_ERROR,None
            else:
                self.diagnostics["independent_validation"]="VALID"
        self.diagnostics["final_validation_runtime_s"]=time.perf_counter()-validation_started
        return RunResult(
            method_id=self.config.method_id,scenario_id=self.instance.metadata.scenario_id,
            status=status,termination_reason=reason,runtime_s=wall,solution=solution,
            raw_solver_status=raw,proof_provenance=proof,
            runtime_cpu_s=cpu,construction_runtime_s=self.construction_runtime_s,
            local_search_runtime_s=self.local_search_runtime_s,timeout_overshoot_s=overshoot,
            construction_solution=self.construction_solution,
            construction_trace=tuple(self.trace),local_search_improvements=tuple(self.improvements),
            diagnostics=self.diagnostics,
        )

    def finish_routes(self,routes,reason):
        solution=self.solution(routes)
        self.construction_runtime_s=self.budget.elapsed
        return self.finish(S.FEASIBLE,T.TIME_LIMIT if self.budget.expired else reason,solution)

    def failure(self,reason,partial=None):
        self.construction_runtime_s=self.budget.elapsed
        if partial is not None:
            self.diagnostics["partial_routes_not_a_solution"]=[asdict(r) for r in partial]
        return self.finish(S.NO_SOLUTION,reason)

    def empty_optimum(self):
        return self.finish(S.OPTIMAL,T.TIME_LIMIT if self.budget.expired else T.COMPLETED,
                           self.solution(self.empty_routes()),proof="No requests; nonnegative distances imply optimum zero")
