import math
import time
from collections.abc import Callable


class Budget:
    """One shared wall clock. Fake clocks are injectable for deterministic timeout tests."""
    def __init__(self,seconds: float,*,clock: Callable[[],float]=time.perf_counter,
                 cpu_clock: Callable[[],float]=time.process_time):
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<0:
            raise ValueError("Time budget must be finite and nonnegative")
        self.seconds=float(seconds)
        self.clock=clock
        self.cpu_clock=cpu_clock
        self.start=clock()
        self.cpu_start=cpu_clock()

    @property
    def elapsed(self): return max(0.0,self.clock()-self.start)
    @property
    def remaining(self): return max(0.0,self.seconds-self.elapsed)
    @property
    def expired(self): return self.elapsed>=self.seconds

    def snapshot(self):
        wall=self.elapsed
        return wall,max(0.0,self.cpu_clock()-self.cpu_start),max(0.0,wall-self.seconds)


def as_budget(value):
    return value if isinstance(value,Budget) else Budget(value)

