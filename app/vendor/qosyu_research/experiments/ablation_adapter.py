"""Expose frozen component switches through the unchanged shared Stage2 engine."""
from dataclasses import dataclass
from fractions import Fraction
from qosyu_research.algorithms import FrozenMethodConfig,EnumerationMode,run_method,Budget
from qosyu_research.algorithms.common import Context,CriticalAlgorithmError,S,T
from qosyu_research.algorithms.insertion import insertion_optimizer
from qosyu_research.experiments.locking import load_lock,enforce_split,LockError

SWITCHES={'A10':(True,False,True,True),'A01':(False,True,True,True),
          'Full-minus-relocate':(True,True,False,True),'Full-minus-swap':(True,True,True,False)}

@dataclass(frozen=True,slots=True)
class AblationConfig(FrozenMethodConfig):
    def validate(self):
        flags=(self.use_mass,self.use_time,self.relocate,self.swap)
        if self.methodology_version!='1.1' or self.method_id not in SWITCHES or flags!=SWITCHES[self.method_id]:
            raise ValueError('Only frozen ablation configurations allowed')
        if any(type(x) is not bool for x in flags): raise ValueError('Boolean switches required')
        if self.enumeration!=EnumerationMode.CACHED_ENUMERATION: raise ValueError('Measured ablation uses exact cache')
        if self.epsilon!=(Fraction(1,10) if self.use_time else None): raise ValueError('Wrong frozen ablation epsilon')


def ablation_config(label):
    if label=='A00': return FrozenMethodConfig.for_method('C')
    if label=='A11': return FrozenMethodConfig.for_method('P',epsilon=Fraction(1,10))
    if label not in SWITCHES: raise ValueError('Unknown frozen ablation label')
    m,t,r,s=SWITCHES[label]
    cfg=AblationConfig(label,m,t,Fraction(1,10) if t else None,r,s)
    cfg.validate();return cfg


def run_ablation(instance,label,seconds,lock_path):
    if instance.metadata.split!='ablation': raise LockError('Ablation adapter requires ablation split')
    locked=Fraction(load_lock(lock_path)['epsilon_star'])
    enforce_split('ablation',locked,lock_path=lock_path)
    if locked!=Fraction(1,10): raise LockError('Stage4 requires frozen epsilon=1/10')
    cfg=ablation_config(label)
    if label in ('A00','A11'):
        return run_method(instance,cfg,seconds,parameter_lock_path=lock_path)
    budget=Budget(seconds)
    ctx=Context(instance,cfg,budget)
    try: return insertion_optimizer(ctx)
    except (CriticalAlgorithmError,RuntimeError,ValueError,OverflowError) as error:
        ctx.diagnostics.update(critical_error=True,error=str(error))
        return ctx.finish(S.NO_SOLUTION,T.SOLVER_ERROR)
