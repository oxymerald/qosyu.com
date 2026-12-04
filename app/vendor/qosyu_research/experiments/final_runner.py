"""Immutable, sequential Stage4 batches. Stop on critical outputs; no automatic reruns."""
from dataclasses import asdict
from pathlib import Path
import json,sys,os,platform,importlib.metadata as md
from fractions import Fraction
from qosyu_research.algorithms import run_method,run_result_payload,FrozenMethodConfig,frozen_budget_s
from qosyu_research.experiments.ablation_adapter import run_ablation,ablation_config
from qosyu_research.experiments.final_config import DESIGNS,EXPERIMENT_CONFIG,ANALYSIS_CONFIG,schedule
from qosyu_research.experiments.pilot import write_once,now,file_manifest,code_manifest,manifest_hash,classify,PilotError
from qosyu_research.experiments.locking import load_lock,hash_file,enforce_split
from qosyu_research.generator.config import COMPONENTS
from qosyu_research.generator.seeds import derive_seed
from qosyu_research.generator.synthetic import generate_base_family,derive_instance,save_generator_audit,GenerationFailed
from qosyu_research.io import load_instance,save_instance,instance_digest
from qosyu_research.io.storage import canonical_json

class FinalError(RuntimeError):pass

def all_seed_audit():
    domains={'pilot':[(50,s,r) for s in DESIGNS['final-main']['spatial'] for r in range(2)]}
    domains.update({split:[(n,s,r) for n in cfg['N'] for s in cfg['spatial'] for r in cfg['replicates']] for split,cfg in DESIGNS.items()})
    owner={};counts={}
    for split,families in domains.items():
        count=0
        for n,s,r in families:
            for a in range(100):
                for c in COMPONENTS:
                    seed,text=derive_seed(split,n,s,r,a,c)
                    if seed in owner:raise FinalError('Seed collision: '+text+' / '+owner[seed])
                    owner[seed]=text;count+=1
        counts[split]=count
    return {'all_pairwise_collisions':0,'seed_counts':counts,'attempts':100,'components':list(COMPONENTS),'future_instance_data_generated_for_audit':False}

def initialize(root):
    root=Path(root)
    lock=load_lock(root/'configs/parameter_lock.json')
    if lock['epsilon_star']!='1/10':raise FinalError('Wrong locked epsilon')
    pilot=json.loads((root/'environment/pre_pilot_integrity.json').read_text())
    for name,h in pilot['source_files'].items():
        if hash_file(root/name)!=h:raise FinalError('Locked pre-pilot source modified: '+name)
    for name,h in pilot['tracked_hashes'].items():
        if hash_file(root/name)!=h:raise FinalError('Locked input/config modified: '+name)
    for name,h in pilot['methodology_files'].items():
        if hash_file(root/'methodology'/name)!=h:raise FinalError('Methodology modified')
    for split in DESIGNS:
        if (root/'datasets'/split).exists() or (root/'runs'/split).exists():raise FinalError('Final split already opened before initialization')
        enforce_split(split,Fraction(1,10),lock_path=root/'configs/parameter_lock.json')
    report=json.loads((root/'environment/stage4_pre_final_tests.json').read_text())
    if report['failed'] or report['skipped']:raise FinalError('Pre-final tests not clean')
    versions={}
    for line in (root/'environment/requirements.lock').read_text().splitlines():
        if line and not line.startswith('#'):
            package,version=line.split('==')
            if md.version(package)!=version:raise FinalError('Dependency version drift')
            versions[package]=version
    write_once(root/'configs/final_experiment_v1_1.json',EXPERIMENT_CONFIG)
    write_once(root/'configs/final_analysis_v1_1.json',ANALYSIS_CONFIG)
    sources=code_manifest(root)
    tracked={name:hash_file(root/name) for name in ('configs/parameter_lock.json','configs/parameter_lock.sha256',
        'configs/generator_v1_1.json','configs/final_experiment_v1_1.json','configs/final_analysis_v1_1.json',
        'environment/requirements.lock','environment/plot-requirements.lock','configs/ortools_lock.json','configs/ortools_9_14_6206.pb')}
    integrity={'created_at':now(),'methodology_version':'1.1','code_hash':manifest_hash(sources),'source_files':sources,
      'pilot_code_hash':lock['code_hash'],'all_pre_pilot_source_files_byte_identical':True,
      'methodology_hash':lock['methodology_hash'],'methodology_files':pilot['methodology_files'],'tracked_hashes':tracked,
      'epsilon_star':'1/10','seed_audit':all_seed_audit(),'runtime_dependencies':versions,
      'hardware':{'platform':platform.platform(),'python':sys.version,'logical_cpus':os.cpu_count(),
       'affinity':sorted(os.sched_getaffinity(0)) if hasattr(os,'sched_getaffinity') else None,
       'cpuinfo':Path('/proc/cpuinfo').read_text(),'meminfo':Path('/proc/meminfo').read_text()},
      'pre_final_tests':report,'routing_methods_changed':False,'infrastructure_additions':'Stage4 adapters, orchestration, statistics and artifact generation only'}
    write_once(root/'environment/pre_final_integrity.json',integrity)
    return integrity

def verify_integrity(root):
    root=Path(root);integrity=json.loads((root/'environment/pre_final_integrity.json').read_text())
    if code_manifest(root)!=integrity['source_files']:raise FinalError('Source changed after pre-final freeze; STOP, do not repair silently')
    for name,h in integrity['tracked_hashes'].items():
        if hash_file(root/name)!=h:raise FinalError('Lock/config/environment changed: '+name)
    for name,h in integrity['methodology_files'].items():
        if hash_file(root/'methodology'/name)!=h:raise FinalError('Methodology changed')
    return integrity

def prepare_split(root,split):
    root=Path(root);verify_integrity(root)
    order=list(DESIGNS);idx=order.index(split)
    if idx and not (root/'runs'/order[idx-1]/'raw_manifest.json').exists():raise FinalError('Previous raw block not sealed')
    cfg=DESIGNS[split];manifest_path=root/'configs'/f'{split}_manifest.json'
    if manifest_path.exists():return verify_dataset(root,split)
    ids=[];hashes={};families=[]
    for n in cfg['N']:
        for s in cfg['spatial']:
            for r in cfg['replicates']:
                try:family=generate_base_family(split,n,s,r)
                except GenerationFailed as error:
                    save_generator_audit(error,root/'generator_audit'/split);raise
                save_generator_audit(family,root/'generator_audit'/split)
                families.append({'base_family_id':family.base_instance.metadata.base_family_id,
                                 'attempt':family.base_instance.metadata.attempt,'rejection_count':len(family.rejections)})
                for level,window in cfg['profiles']:
                    x=derive_instance(family,level,window);i=x.metadata.scenario_id
                    save_instance(x,root/'datasets'/split/i)
                    loaded=load_instance(root/'datasets'/split/i/'instance.json')
                    ids.append(i);hashes[i]=instance_digest(loaded)
    if len(ids)!=cfg['instances'] or len(set(ids))!=len(ids):raise FinalError('Wrong instance design')
    pairs=schedule(ids,cfg['methods'])
    if split=='final-main':pairs += [(i,'B0') for i in sorted(ids)]
    if split=='exact-small':pairs += [(i,'EXACT') for i in sorted(ids)]
    manifest={'split':split,'instance_ids':sorted(ids),'instance_hashes':hashes,'families':families,
              'dataset_files':file_manifest(root/'datasets'/split),
              'execution_order':[{'index':k,'instance_id':i,'configuration':m} for k,(i,m) in enumerate(pairs)]}
    write_once(manifest_path,manifest)
    write_once(root/'environment'/f'{split}_manifest_hash.json',{'sha256':hash_file(manifest_path)})
    return manifest

def verify_dataset(root,split):
    root=Path(root);path=root/'configs'/f'{split}_manifest.json'
    expected=json.loads((root/'environment'/f'{split}_manifest_hash.json').read_text())['sha256']
    if hash_file(path)!=expected:raise FinalError('Dataset manifest changed')
    manifest=json.loads(path.read_text())
    if file_manifest(root/'datasets'/split)!=manifest['dataset_files']:raise FinalError('Dataset files changed')
    return manifest

def verify_completed(directory):
    directory=Path(directory)
    if not (directory/'completed.json').exists():raise FinalError('Started slot without completed result; manual incident audit required, no auto-rerun: '+str(directory))
    committed=json.loads((directory/'completed.json').read_text())
    for name,h in committed['file_hashes'].items():
        if hash_file(directory/name)!=h:raise FinalError('Run file modified: '+str(directory/name))
    row=json.loads((directory/'metrics.json').read_text())
    if row['critical_error']:raise FinalError('Critical committed result; batch blocked')
    return row

def execute_split(root,split):
    root=Path(root);integrity=verify_integrity(root);manifest=verify_dataset(root,split)
    if (root/'runs'/split/'raw_manifest.json').exists():return verify_raw(root,split)
    for slot in manifest['execution_order']:
        i,label=slot['instance_id'],slot['configuration'];directory=root/'runs'/split/i/label
        if directory.exists():verify_completed(directory);continue
        directory.mkdir(parents=True,exist_ok=False)
        write_once(directory/'started.json',{**slot,'created_at':now(),'code_hash':integrity['code_hash']})
        x=load_instance(root/'datasets'/split/i/'instance.json')
        if instance_digest(x)!=manifest['instance_hashes'][i]:raise FinalError('Instance changed')
        budget=300 if label=='EXACT' else frozen_budget_s(x.metadata.N)
        if split=='ablation':
            cfg=ablation_config(label);result=run_ablation(x,label,budget,root/'configs/parameter_lock.json')
        else:
            cfg=FrozenMethodConfig.for_method(label,epsilon=Fraction(1,10) if label=='P' else None)
            result=run_method(x,cfg,budget,parameter_lock_path=root/'configs/parameter_lock.json')
        validation=classify(x,result)
        if result.termination_reason=='INVALID_INPUT':validation['critical_error']=True
        raw=run_result_payload(result)
        write_once(directory/'run.json',raw)
        write_once(directory/'routes.json',asdict(result.solution) if result.solution else None)
        trace=b''.join((json.dumps(t,sort_keys=True,separators=(',',':'))+'\n').encode() for t in result.construction_trace)
        with (directory/'trace.jsonl').open('xb') as f:f.write(trace)
        load=sum(r.weight_g for r in x.requests)
        route_count=sum(bool(r.request_ids) for r in result.routes) if result.solution else None
        row={'split':split,'execution_index':slot['index'],'instance_id':i,'base_family_id':x.metadata.base_family_id,
             'N':x.metadata.N,'spatial':x.metadata.spatial_pattern,'profile':x.metadata.profile_id,
             'method':cfg.method_id,'configuration':label,'epsilon':str(cfg.epsilon) if cfg.epsilon is not None else None,
             'status':str(result.status) if result.status is not None else None,'termination':str(result.termination_reason),
             'raw_solver_status':result.raw_solver_status,'total_distance_m':result.total_distance_m,
             'construction_distance_m':result.construction_solution.total_distance_m if result.construction_solution else None,
             'route_count':route_count,'runtime_wall_s':result.runtime_wall_s,'runtime_cpu_s':result.runtime_cpu_s,
             'construction_runtime_s':result.construction_runtime_s,'local_search_runtime_s':result.local_search_runtime_s,
             'timeout_overshoot_s':result.timeout_overshoot_s,'budget_s':budget,
             'total_load_g':load,'fleet_capacity_g':x.metadata.m*x.metadata.capacity_g,'capacity_g':x.metadata.capacity_g,
             'used_vehicle_utilization':load/(route_count*x.metadata.capacity_g) if route_count else None,
             'fleet_utilization':load/(x.metadata.m*x.metadata.capacity_g),
             'distance_per_request_m':result.total_distance_m/x.metadata.N if result.solution else None,
             'kg_per_km':load/result.total_distance_m if result.solution and result.total_distance_m>0 else None,
             'deadline_violations':0 if validation['valid'] else None,
             'trace_hash':hash_file(directory/'trace.jsonl'),'solution_hash':hash_file(directory/'routes.json'),
             'config_hash':cfg.config_hash,'code_hash':integrity['code_hash'],'instance_hash':manifest['instance_hashes'][i],
             'counterfactual':label=='B0','counterfactual_values':result.diagnostics if label=='B0' else None,**validation}
        if validation['critical_error']:
            row['termination']='SOLVER_ERROR'
            write_once(directory/'critical_incident.json',{'detected_at':now(),'raw_preserved':True,'action':'STOP; investigate before any code/data change','validation':validation,'raw_termination':str(result.termination_reason)})
        write_once(directory/'metrics.json',row)
        write_once(directory/'completed.json',{'completed_at':now(),'file_hashes':file_manifest(directory)})
        print(json.dumps({'split':split,'completed':slot['index']+1,'scheduled':len(manifest['execution_order']),
           'configuration':label,'instance_id':i,'status':row['status'],'termination':row['termination'],
           'success':row['success'],'runtime_s':round(row['runtime_wall_s'],3),'critical_error':row['critical_error']}),flush=True)
        if validation['critical_error']:raise FinalError('Critical output; STOP batch. Raw output saved.')
    verify_integrity(root)
    raw_files=file_manifest(root/'runs'/split)
    payload={'split':split,'sealed_at':now(),'code_hash':integrity['code_hash'],
             'parameter_lock_hash':hash_file(root/'configs/parameter_lock.json'),'instance_ids':manifest['instance_ids'],
             'run_ids':[s['instance_id']+'/'+s['configuration'] for s in manifest['execution_order']],
             'raw_files':raw_files,'dataset_manifest_hash':hash_file(root/'configs'/f'{split}_manifest.json')}
    write_once(root/'runs'/split/'raw_manifest.json',payload)
    write_once(root/'environment'/f'{split}_raw_manifest_hash.json',{'sha256':hash_file(root/'runs'/split/'raw_manifest.json')})
    print(json.dumps({'split':split,'raw_manifest_sealed':True}),flush=True)
    return payload

def verify_raw(root,split):
    root=Path(root);path=root/'runs'/split/'raw_manifest.json'
    expected=json.loads((root/'environment'/f'{split}_raw_manifest_hash.json').read_text())['sha256']
    if hash_file(path)!=expected:raise FinalError('Raw manifest changed')
    manifest=json.loads(path.read_text())
    for name,h in manifest['raw_files'].items():
        if hash_file(root/'runs'/split/name)!=h:raise FinalError('Raw file changed after seal')
    return manifest

def read_rows(root,split):
    root=Path(root);raw=verify_raw(root,split)
    return [verify_completed(root/'runs'/split/run_id) for run_id in raw['run_ids']]
