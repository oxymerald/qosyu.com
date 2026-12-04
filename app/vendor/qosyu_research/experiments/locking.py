"""Exact parameter lock and split policy. No final experiment orchestration."""
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
from qosyu_research.algorithms.config import EPSILON_GRID
from qosyu_research.io.storage import canonical_json

GRID=('0','1/20','1/10','1/5')
FINAL_SPLITS=frozenset(('final','main','final-main','final_main','ablation','performance','exact-small'))
TEST_SPLITS=frozenset(('unit','golden'))

class LockError(ValueError): pass

def exact_epsilon(value):
    if not isinstance(value,(str,Fraction)) and type(value) is not int:
        raise LockError('epsilon must be exact, not a float or bool')
    try: epsilon=Fraction(value)
    except (ValueError,ZeroDivisionError) as error: raise LockError('Invalid epsilon') from error
    if epsilon not in EPSILON_GRID: raise LockError('epsilon outside frozen grid')
    return epsilon

def hash_file(path): return sha256(Path(path).read_bytes()).hexdigest()

def create_lock(path,payload):
    path=Path(path)
    if path.exists() or path.with_suffix('.sha256').exists(): raise LockError('Lock already exists; never overwrite')
    if payload.get('methodology_version')!='1.1' or payload.get('candidate_grid')!=list(GRID): raise LockError('Wrong methodology/grid')
    epsilon=exact_epsilon(payload['epsilon_star'])
    if payload['epsilon_star']!=str(epsilon): raise LockError('Use canonical rational epsilon string')
    path.parent.mkdir(parents=True,exist_ok=True)
    raw=canonical_json(payload)
    with path.open('xb') as f: f.write(raw)
    checksum=sha256(raw).hexdigest()
    with path.with_suffix('.sha256').open('x') as f: f.write(checksum+'\n')
    return checksum

def load_lock(path):
    path=Path(path)
    try:
        raw=path.read_bytes(); expected=path.with_suffix('.sha256').read_text().strip()
    except OSError as error: raise LockError('Missing parameter lock or hash') from error
    if len(expected)!=64 or sha256(raw).hexdigest()!=expected: raise LockError('Parameter lock hash mismatch')
    try: payload=json.loads(raw)
    except (ValueError,UnicodeError) as error: raise LockError('Invalid parameter lock JSON') from error
    if payload.get('methodology_version')!='1.1' or payload.get('candidate_grid')!=list(GRID): raise LockError('Wrong lock methodology/grid')
    exact_epsilon(payload.get('epsilon_star'))
    return payload

def enforce_split(split,epsilon,*,purpose=None,lock_path=None):
    epsilon=exact_epsilon(epsilon)
    if split=='pilot':
        if purpose not in ('PILOT','TUNING'): raise LockError('Pilot requires explicit PILOT/TUNING purpose')
        return epsilon
    if split in TEST_SPLITS: return epsilon
    if split not in FINAL_SPLITS: raise LockError('Unknown research split; refusing unmarked tuning')
    if purpose in ('PILOT','TUNING'): raise LockError('Final split cannot be relabelled as tuning')
    path=lock_path or Path(__file__).resolve().parents[3]/'configs/parameter_lock.json'
    selected=exact_epsilon(load_lock(path)['epsilon_star'])
    if epsilon!=selected: raise LockError('Final split requires locked epsilon_star')
    return epsilon

def locked_p_config(split,*,lock_path,epsilon=None):
    """Default final P configuration uses epsilon_star; rejects an explicit override."""
    from qosyu_research.algorithms.config import FrozenMethodConfig
    if split not in FINAL_SPLITS: raise LockError('locked_p_config is for final splits only')
    selected=exact_epsilon(load_lock(lock_path)['epsilon_star'])
    supplied=selected if epsilon is None else exact_epsilon(epsilon)
    enforce_split(split,supplied,lock_path=lock_path)
    return FrozenMethodConfig.for_method('P',epsilon=supplied)
