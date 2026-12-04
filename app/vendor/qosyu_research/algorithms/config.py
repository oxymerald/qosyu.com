"""Frozen method settings; no pilot-selected epsilon exists in Stage 2."""
from dataclasses import dataclass,asdict
from enum import StrEnum
from fractions import Fraction
from hashlib import sha256
import json

EPSILON_GRID=(Fraction(0),Fraction(1,20),Fraction(1,10),Fraction(1,5))


class EnumerationMode(StrEnum):
    FULL_ENUMERATION="FULL_ENUMERATION"
    CACHED_ENUMERATION="CACHED_ENUMERATION"


@dataclass(frozen=True,slots=True)
class FrozenMethodConfig:
    method_id: str
    use_mass: bool=False
    use_time: bool=False
    epsilon: Fraction | None=None
    relocate: bool=False
    swap: bool=False
    enumeration: EnumerationMode=EnumerationMode.CACHED_ENUMERATION
    methodology_version: str="1.1"

    def validate(self):
        if self.method_id not in ("B0","B1","B2","B3","C","P","EXACT"):
            raise ValueError("Unknown method")
        if self.methodology_version!="1.1":
            raise ValueError("Methodology version must be 1.1")
        if any(type(v) is not bool for v in (self.use_mass,self.use_time,self.relocate,self.swap)):
            raise ValueError("Flags must be booleans")
        if not isinstance(self.enumeration,EnumerationMode):
            raise ValueError("Use an explicit EnumerationMode")
        if self.epsilon is not None and (not isinstance(self.epsilon,Fraction) or self.epsilon not in EPSILON_GRID):
            raise ValueError("epsilon must be an exact Fraction from the frozen grid")
        if self.method_id=="C" and (self.use_mass or self.use_time or not self.relocate or not self.swap or self.epsilon is not None):
            raise ValueError("C requires ordinary insertion and both neighborhoods; epsilon=None")
        if self.method_id=="P" and (not self.use_mass or not self.use_time or not self.relocate or not self.swap or self.epsilon is None):
            raise ValueError("P requires mass/time, both neighborhoods and an explicitly supplied epsilon")
        if self.method_id not in ("C","P") and any((self.use_mass,self.use_time,self.relocate,self.swap,self.epsilon is not None)):
            raise ValueError("Insertion/local-search flags do not apply to this method")

    @classmethod
    def for_method(cls,method_id: str,*,epsilon: Fraction | str | int | None=None,
                   enumeration=EnumerationMode.CACHED_ENUMERATION):
        if type(epsilon) is float:
            raise ValueError('Use Fraction(1,20) or "0.05", not a binary float')
        eps=None if epsilon is None else Fraction(epsilon)
        result=cls(method_id,method_id=="P",method_id=="P",eps,
                   method_id in ("C","P"),method_id in ("C","P"),enumeration)
        result.validate()
        return result

    def payload(self):
        value=asdict(self)
        value["epsilon"]=rational(self.epsilon)
        value["enumeration"]=str(self.enumeration)
        return value

    @property
    def config_hash(self):
        return sha256(json.dumps(self.payload(),sort_keys=True,separators=(",",":")).encode()).hexdigest()


def rational(value: Fraction | None):
    return None if value is None else {"numerator":value.numerator,"denominator":value.denominator}


def frozen_budget_s(N: int) -> float:
    if N<=100: return 10.0
    if N==250: return 30.0
    if N==500: return 60.0
    raise ValueError("Size outside frozen benchmark budgets; supply explicit unit-test budget")

