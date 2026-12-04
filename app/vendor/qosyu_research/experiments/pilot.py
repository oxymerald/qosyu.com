"""Single frozen pilot batch, immutable run records, resume only completed slots."""
from dataclasses import asdict
from datetime import datetime,timezone
from pathlib import Path
import json,os,platform,sys,time
from hashlib import sha256
from qosyu_research.algorithms import FrozenMethodConfig,run_method,run_result_payload
from qosyu_research.validation import DirectValidator
from qosyu_research.io import load_instance,save_instance,instance_digest
from qosyu_research.io.storage import canonical_json
from qosyu_research.generator.synthetic import generate_base_family,derive_instance,save_generator_audit,GenerationFailed
from qosyu_research.generator.config import COMPONENTS
from qosyu_research.generator.seeds import derive_seed
from qosyu_research.experiments.locking import hash_file
from qosyu_research.analysis.tuning import LABELS

SPATIAL=('UNIFORM','CLUSTERED','MULTI_CLUSTER','SPARSE')
PROFILES=(('MEDIUM','MEDIUM'),('LOW','MEDIUM'),('HIGH','MEDIUM'),('MEDIUM','WIDE'),('MEDIUM','TIGHT'))
CONFIG={'methodology_version':'1.1','split':'pilot','N':50,'spatial':list(SPATIAL),
        'profiles':[list(x) for x in PROFILES],'replicates':[0,1],'instance_count':40,
        'configurations':LABELS,'run_count':200,'time_budget_s':10,
        'instance_order':'lexicographic scenario_id','method_rotation':'left rotate [C,P_e0,P_e005,P_e010,P_e020] by instance_index modulo 5',
        'execution':'sequential; no concurrent algorithm runs','selection_rule':'min failures on all 40; min exact arithmetic mean D_P/D_C on common J; min epsilon',
        'D_C_zero_policy':'STOP if encountered on J; do not remove or redefine ratios'}

class PilotError(RuntimeError): pass

def now(): return datetime.now(timezone.utc).isoformat()

def write_once(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as f: f.write(canonical_json(value))

def file_manifest(root):
    return {p.relative_to(root).as_posix():hash_file(p) for p in sorted(Path(root).rglob('*')) if p.is_file() and '__pycache__' not in p.parts}

def code_manifest(root):
    return {p.relative_to(root).as_posix():hash_file(p) for folder in ('src','scripts') for p in sorted((Path(root)/folder).rglob('*.py'))}

def manifest_hash(manifest): return sha256(canonical_json(manifest)).hexdigest()

def execution_order(ids):
    labels=list(LABELS)
    return [(i,label) for k,i in enumerate(sorted(ids)) for label in labels[k%5:]+labels[:k%5]]

def seed_audit():
    # Hash seed identifiers only. No final coordinates, demands, windows or distances generated.
    pilot={derive_seed('pilot',50,s,r,a,c)[0] for s in SPATIAL for r in range(2) for a in range(100) for c in COMPONENTS}
    domains={'final-main':[(n,s,r) for n in (25,50,100) for s in SPATIAL for r in range(8)],
             'ablation':[(50,s,r) for s in SPATIAL for r in range(5)],
             'performance':[(n,s,r) for n in (250,500) for s in ('UNIFORM','MULTI_CLUSTER') for r in range(3)],
             'exact-small':[(n,s,r) for n in (6,8) for s in ('UNIFORM','MULTI_CLUSTER') for r in range(2)]}
    for alias in ('final','main','final_main'):
        domains[alias]=domains['final-main']
    result={}
    for split,families in domains.items():
        values={derive_seed(split,n,s,r,a,c)[0] for n,s,r in families for a in range(100) for c in COMPONENTS}
        overlap=pilot&values
        if overlap: raise PilotError('Seed collision')
        result[split]={'family_count':len(families),'seed_count':len(values),'overlap_with_pilot':len(overlap)}
    return {'pilot_seed_count_all_attempts_components':len(pilot),'future_domains':result,'final_data_generated_or_read':False,'ID_disjointness':'split prefix included in base_family_id and scenario_id'}

def prepare(root):
    root=Path(root)
    if (root/'configs/parameter_lock.json').exists(): raise PilotError('Pilot preparation forbidden after final lock')
    if list((root/'datasets').glob('final*/**/instance.json')) or list((root/'runs').glob('final*/**/run.json')): raise PilotError('Final data already present; STOP integrity review')
    write_once(root/'configs/pilot_v1_1.json',CONFIG)
    sources=code_manifest(root)
    methodology={p.name:hash_file(p) for p in sorted((root/'methodology').glob('freeze*.md'))}
    tracked=['configs/generator_v1_1.json','configs/pilot_v1_1.json','environment/requirements.lock','environment/plot-requirements.lock','configs/ortools_lock.json','configs/ortools_9_14_6206.pb']
    env=json.loads((root/'environment/runtime.json').read_text())
    integrity={'created_at':now(),'code_hash':manifest_hash(sources),'source_files':sources,
               'methodology_hash':manifest_hash(methodology),'methodology_files':methodology,
               'tracked_hashes':{p:hash_file(root/p) for p in tracked},'hardware':env,
               'cpu_model':next((line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),'unknown'),
               'logical_cpus':os.cpu_count(),'affinity_cpus':sorted(os.sched_getaffinity(0)) if hasattr(os,'sched_getaffinity') else None,
               'python':sys.version,'platform':platform.platform(),'epsilon_star_absent':True,
               'final_main_not_opened':True,'seed_audit':seed_audit()}
    write_once(root/'environment/pre_pilot_integrity.json',integrity)
    ids=[]; hashes={}; families=[]
    for s in SPATIAL:
        for replicate in range(2):
            try: family=generate_base_family('pilot',50,s,replicate)
            except GenerationFailed as error:
                save_generator_audit(error,root/'generator_audit/pilot');raise
            save_generator_audit(family,root/'generator_audit/pilot')
            families.append({'base_family_id':family.base_instance.metadata.base_family_id,'attempt':family.base_instance.metadata.attempt,'rejection_count':len(family.rejections)})
            for level,window in PROFILES:
                instance=derive_instance(family,level,window)
                i=instance.metadata.scenario_id
                save_instance(instance,root/'datasets/pilot'/i)
                # Routing phase re-opens the stored matrix bundle, never a generator object.
                loaded=load_instance(root/'datasets/pilot'/i/'instance.json')
                ids.append(i);hashes[i]=instance_digest(loaded)
    if len(ids)!=40 or len(set(ids))!=40: raise PilotError('Wrong pilot design')
    manifest={'instance_ids':sorted(ids),'instance_hashes':hashes,'families':families,
              'dataset_files':file_manifest(root/'datasets/pilot'),
              'execution_order':[{'index':k,'instance_id':i,'configuration':label} for k,(i,label) in enumerate(execution_order(ids))]}
    write_once(root/'configs/pilot_manifest.json',manifest)
    write_once(root/'environment/pilot_manifest_hash.json',{'sha256':hash_file(root/'configs/pilot_manifest.json')})
    return manifest

def verify_frozen(root):
    root=Path(root)
    integrity=json.loads((root/'environment/pre_pilot_integrity.json').read_text())
    if code_manifest(root)!=integrity['source_files']: raise PilotError('Code changed after pre-pilot lock')
    for p,h in integrity['tracked_hashes'].items():
        if hash_file(root/p)!=h: raise PilotError('Config/environment changed: '+p)
    for p,h in integrity['methodology_files'].items():
        if hash_file(root/'methodology'/p)!=h: raise PilotError('Methodology changed')
    manifest=json.loads((root/'configs/pilot_manifest.json').read_text())
    expected_hash=json.loads((root/'environment/pilot_manifest_hash.json').read_text())['sha256']
    if hash_file(root/'configs/pilot_manifest.json')!=expected_hash: raise PilotError('Pilot manifest changed')
    if file_manifest(root/'datasets/pilot')!=manifest['dataset_files']: raise PilotError('Pilot dataset changed')
    expected=[{'index':k,'instance_id':i,'configuration':label} for k,(i,label) in enumerate(execution_order(manifest['instance_ids']))]
    if manifest['execution_order']!=expected: raise PilotError('Execution schedule changed')
    if len(manifest['instance_ids'])!=40 or len(expected)!=200: raise PilotError('Incomplete pilot manifest')
    return manifest

def classify(instance,result):
    has=result.solution is not None
    validation=DirectValidator(instance).validate_solution(result.solution) if has else None
    critical=bool(result.diagnostics.get('critical_error')) or result.termination_reason=='SOLVER_ERROR' or result.status=='INFEASIBLE'
    valid=validation.valid if validation is not None else None
    if has and (not valid or result.status not in ('FEASIBLE','OPTIMAL')): critical=True
    if result.status in ('FEASIBLE','OPTIMAL') and not has: critical=True
    success=has and valid is True and result.status in ('FEASIBLE','OPTIMAL') and not critical
    return {'has_solution':has,'valid':valid,'success':bool(success),'critical_error':critical,
            'validation':asdict(validation) if validation is not None else None}

def run_batch(root):
    root=Path(root)
    if (root/'configs/parameter_lock.json').exists(): raise PilotError('Pilot run forbidden after final lock')
    manifest=verify_frozen(root)
    for slot in manifest['execution_order']:
        i,label=slot['instance_id'],slot['configuration']
        directory=root/'runs/pilot'/i/label
        if directory.exists():
            completion=directory/'completed.json'
            if not completion.exists(): raise PilotError('Started slot lacks committed result; never rerun automatically: '+str(directory))
            stored=json.loads(completion.read_text())
            for name,h in stored['file_hashes'].items():
                if hash_file(directory/name)!=h: raise PilotError('Modified run artifact')
            row=json.loads((directory/'metrics.json').read_text())
            if row['critical_error']: raise PilotError('Previously committed critical run')
            continue
        directory.mkdir(parents=True,exist_ok=False)
        write_once(directory/'started.json',{**slot,'created_at':now(),'scheduled_budget_s':10})
        instance=load_instance(root/'datasets/pilot'/i/'instance.json')
        if instance_digest(instance)!=manifest['instance_hashes'][i]: raise PilotError('Instance digest mismatch')
        epsilon=LABELS[label]
        config=FrozenMethodConfig.for_method('C' if label=='C' else 'P',epsilon=epsilon)
        result=run_method(instance,config,10,execution_purpose='PILOT')
        classification=classify(instance,result)
        raw=run_result_payload(result)
        if classification['critical_error']:
            raw['termination_reason']='SOLVER_ERROR';raw['diagnostics']['critical_error']=True
        write_once(directory/'run.json',raw)
        write_once(directory/'routes.json',asdict(result.solution) if result.solution else None)
        trace=b''.join((json.dumps(t,sort_keys=True,separators=(',',':'))+'\n').encode() for t in result.construction_trace)
        with (directory/'trace.jsonl').open('xb') as f: f.write(trace)
        row={'execution_index':slot['index'],'instance_id':i,'base_family_id':instance.metadata.base_family_id,
             'spatial':instance.metadata.spatial_pattern,'profile':instance.metadata.profile_id,'epsilon':epsilon,
             'method':config.method_id,'configuration':label,'status':str(result.status),
             'termination':str(raw['termination_reason']),'total_distance_m':result.total_distance_m,
             'construction_distance_m':result.construction_solution.total_distance_m if result.construction_solution else None,
             'runtime_wall_s':result.runtime_wall_s,'runtime_cpu_s':result.runtime_cpu_s,
             'construction_runtime_s':result.construction_runtime_s,'local_search_runtime_s':result.local_search_runtime_s,
             'timeout_overshoot_s':result.timeout_overshoot_s,'route_count':sum(bool(r.request_ids) for r in result.routes) if result.solution else None,
             'trace_hash':hash_file(directory/'trace.jsonl'),'solution_hash':hash_file(directory/'routes.json'),
             'instance_hash':manifest['instance_hashes'][i],'method_config_hash':config.config_hash,**classification}
        write_once(directory/'metrics.json',row)
        write_once(directory/'completed.json',{'completed_at':now(),'file_hashes':file_manifest(directory)})
        print(json.dumps({'completed':slot['index']+1,'total':200,'configuration':label,'instance_id':i,
                          'status':row['status'],'termination':row['termination'],'success':row['success'],
                          'runtime_s':round(row['runtime_wall_s'],3)}),flush=True)
        if classification['critical_error']: raise PilotError('Critical raw result preserved; STOP')
    return collect_rows(root)

def collect_rows(root):
    root=Path(root);manifest=verify_frozen(root);rows=[]
    for slot in manifest['execution_order']:
        directory=root/'runs/pilot'/slot['instance_id']/slot['configuration']
        completion=json.loads((directory/'completed.json').read_text())
        for name,h in completion['file_hashes'].items():
            if hash_file(directory/name)!=h: raise PilotError('Modified raw run')
        row=json.loads((directory/'metrics.json').read_text())
        if row['execution_index']!=slot['index']: raise PilotError('Execution order mismatch')
        rows.append(row)
    return rows
