from hashlib import sha256
import re
import numpy as np
from .config import COMPONENTS, NUMPY_VERSION


def derive_seed(split: str,N: int,spatial: str,replicate: int,attempt: int,component: str) -> tuple[int,str]:
    if any(type(x) is not int or x < 0 for x in (N,replicate,attempt)) or N == 0:
        raise ValueError("N positive; replicate and attempt nonnegative integers")
    if not isinstance(split,str) or not re.fullmatch(r"[A-Za-z0-9_-]+",split):
        raise ValueError("split must be an explicit ASCII identifier")
    if spatial not in ("UNIFORM","CLUSTERED","MULTI_CLUSTER","SPARSE"):
        raise ValueError("Unknown spatial pattern")
    if component not in COMPONENTS:
        raise ValueError("Unknown component stream")
    if attempt >= 100:
        raise ValueError("Frozen attempts are 0..99")
    text=f"QOSYU_FREEZE_v1|{split}|{N}|{spatial}|{replicate}|{attempt}|{component}"
    return int.from_bytes(sha256(text.encode("utf-8")).digest()[:16],"big"),text


def component_rng(split: str,N: int,spatial: str,replicate: int,attempt: int,component: str):
    if np.__version__ != NUMPY_VERSION:
        raise RuntimeError(f"Frozen RNG environment requires numpy=={NUMPY_VERSION}; found {np.__version__}")
    seed,_=derive_seed(split,N,spatial,replicate,attempt,component)
    return np.random.Generator(np.random.PCG64(seed))

