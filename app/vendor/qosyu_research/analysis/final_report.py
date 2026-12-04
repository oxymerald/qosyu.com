"""Tables and figures from sealed final raw records, with per-artifact provenance."""
from pathlib import Path
from collections import defaultdict,Counter
from fractions import Fraction
import csv,io,json
import numpy as np
from qosyu_research.experiments.final_config import DESIGNS,ANALYSIS_CONFIG,METHODS
from qosyu_research.experiments.final_runner import verify_integrity,read_rows,verify_raw,verify_dataset
from qosyu_research.experiments.pilot import write_once,now
from qosyu_research.experiments.locking import hash_file
from qosyu_research.analysis.final_statistics import paired_records,counts,group_summary,aggregate,cluster_bootstrap,hypothesis_decision
from qosyu_research.io import load_instance


def average(values):
    values=[v for v in values if v is not None]
    return float(np.mean(values)) if values else None

def table(path,rows):
    fields=list(dict.fromkeys(k for row in rows for k in row))
    output=io.StringIO(newline='');writer=csv.DictWriter(output,fieldnames=fields)
    writer.writeheader();writer.writerows(rows)
    with Path(path).open('x',newline='') as f:f.write(output.getvalue())

def method_summary(rows,factors=()):
    groups=defaultdict(list)
    for r in rows:
        if r['counterfactual']:continue
        groups[tuple(r[f] for f in factors)+(r['configuration'],)].append(r)
    result=[]
    for key,rs in sorted(groups.items()):
        valid=[r for r in rs if r['success']]
        result.append({**dict(zip(factors,key[:-1])),'method':key[-1],'planned_runs':len(rs),'successes':len(valid),
           'failures':len(rs)-len(valid),'feasible_rate':len(valid)/len(rs),'timeout_count':sum(r['termination']=='TIME_LIMIT' for r in rs),
           'unknown_termination_count':sum(r['termination']=='UNKNOWN' for r in rs),'optimal_status_count':sum(r['status']=='OPTIMAL' for r in rs),
           'mean_distance_km_on_own_successes':average([r['total_distance_m']/1000 for r in valid]),
           'mean_route_count_on_own_successes':average([r['route_count'] for r in valid]),
           'mean_runtime_wall_s':average([r['runtime_wall_s'] for r in rs]),
           'median_runtime_wall_s':float(np.median([r['runtime_wall_s'] for r in rs])),
           'mean_runtime_cpu_s':average([r['runtime_cpu_s'] for r in rs]),
           'max_overshoot_s':max(r['timeout_overshoot_s'] for r in rs),
           'mean_utilization_used_vehicles':average([r['used_vehicle_utilization'] for r in valid]),
           'mean_distance_per_request_m':average([r['distance_per_request_m'] for r in valid]),
           'mean_kg_per_km':average([r['kg_per_km'] for r in valid]),'distance_summary_interpretation':'conditional on this method succeeding; not a paired ranking'})
    return result

def ablation_summary(rows):
    index={(r['instance_id'],r['configuration']):r for r in rows};ids=sorted({r['instance_id'] for r in rows})
    four=['A00','A10','A01','A11'];J=[i for i in ids if all(index[i,m]['success'] for m in four)]
    contrasts=[]
    for name,coeffs in [('A10-A00',{'A10':1,'A00':-1}),('A01-A00',{'A01':1,'A00':-1}),
                        ('A11-A10',{'A11':1,'A10':-1}),('interaction_D11-D10-D01+D00',{'A11':1,'A10':-1,'A01':-1,'A00':1})]:
        values=[sum(v*index[i,m]['total_distance_m'] for m,v in coeffs.items())/1000 for i in J]
        contrasts.append({'contrast':name,'common_count':len(J),'common_instance_ids':J,'mean_difference_km':average(values),'values_km':values,'set_rule':'all four factor configurations successful'})
    for label in ('Full-minus-relocate','Full-minus-swap'):
        common=[i for i in ids if index[i,'A11']['success'] and index[i,label]['success']]
        values=[(index[i,label]['total_distance_m']-index[i,'A11']['total_distance_m'])/1000 for i in common]
        contrasts.append({'contrast':label+' minus Full','common_count':len(common),'common_instance_ids':common,'mean_difference_km':average(values),'values_km':values,'set_rule':'common valid pair'})
    common=[i for i in ids if index[i,'A11']['success'] and index[i,'A11']['construction_distance_m'] is not None]
    values=[(index[i,'A11']['construction_distance_m']-index[i,'A11']['total_distance_m'])/1000 for i in common]
    contrasts.append({'contrast':'Full construction minus Full final','common_count':len(common),'common_instance_ids':common,'mean_difference_km':average(values),'values_km':values,'set_rule':'same saved full construction checkpoint'})
    return contrasts

def exact_gaps(rows):
    index={(r['instance_id'],r['configuration']):r for r in rows};output=[]
    for i in sorted({r['instance_id'] for r in rows}):
        ref=index[i,'EXACT'];proven=ref['status']=='OPTIMAL' and ref['success']
        for method in METHODS:
            r=index[i,method];gap=None
            if proven and r['success']:
                if r['total_distance_m']<ref['total_distance_m']:raise RuntimeError('CRITICAL: distance below certified optimum; STOP')
                if ref['total_distance_m']>0:gap=float(Fraction(100*(r['total_distance_m']-ref['total_distance_m']),ref['total_distance_m']))
            output.append({'instance_id':i,'N':r['N'],'spatial':r['spatial'],'profile':r['profile'],'method':method,
                          'method_success':r['success'],'exact_status':ref['status'],'exact_termination':ref['termination'],
                          'proven_optimum_m':ref['total_distance_m'] if proven else None,'distance_m':r['total_distance_m'],
                          'optimality_gap_pct':gap,'gap_defined':gap is not None})
    return output

def create_figures(root,out,main,paired,scenarios,ablation,performance,gaps):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    figures=[]
    plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False})
    def save(fig,name,title):
        fig.suptitle(title+'\nSYNTHETIC PLANAR — locked benchmark',fontsize=13)
        fig.tight_layout(rect=(0,0,1,.92))
        fig.savefig(out/(name+'.png'),dpi=180);fig.savefig(out/(name+'.pdf'));plt.close(fig)
        figures.extend([name+'.png',name+'.pdf'])
    eligible=[r['R_pct'] for r in paired if r['eligible']]
    fig,ax=plt.subplots(figsize=(8,5));ax.hist(eligible,bins=30,color='#2c6b83');ax.axvline(0,color='black',linestyle='--');ax.set(xlabel='100 (D_C - D_P) / D_C (%)',ylabel='Eligible instances')
    save(fig,'fig01_relative_effect','C vs P: conditional paired relative effects')
    for number,factor in ((2,'N'),(3,'spatial'),(4,'profile')):
        groups=sorted({r[factor] for r in paired});data=[[r['R_pct'] for r in paired if r[factor]==g and r['eligible']] for g in groups]
        fig,ax=plt.subplots(figsize=(10,5));ax.boxplot([v or [float('nan')] for v in data],positions=range(len(groups)))
        ax.set_xticks(range(len(groups)),[str(g).replace('CAPACITY_STRESS_','CAPACITY\n') for g in groups],rotation=15)
        ax.axhline(0,color='black',linestyle='--');ax.set_ylabel('Paired relative effect (%)')
        save(fig,f'fig{number:02d}_effect_by_{factor}',f'C vs P by {factor}: descriptive eligible pairs')
    fig,axes=plt.subplots(1,2,figsize=(10,4));w=Counter(r['win_tie_loss'] for r in paired)
    names=['P_WIN','TIE','P_LOSS'];axes[0].bar(names,[w[n] for n in names],color=['#286f64','#888888','#a7545a']);axes[0].set_ylabel('BOTH_SUCCESS instances')
    cov=counts(paired);axes[1].bar(list(cov),list(cov.values()),color='#687d99');axes[1].tick_params(axis='x',rotation=25);axes[1].set_ylabel('All planned instances')
    save(fig,'fig05_win_tie_loss','Distance wins/ties/losses and coverage')
    fig,axes=plt.subplots(1,2,figsize=(10,4))
    for ax,method in zip(axes,['C','P']):
        rs=[r for r in main if r['configuration']==method and r['success'] and r['construction_distance_m'] is not None]
        xs=[r['construction_distance_m']/1000 for r in rs];ys=[r['total_distance_m']/1000 for r in rs]
        ax.scatter(xs,ys,s=10,alpha=.55);v=max(xs+ys,default=1);ax.plot([0,v],[0,v],'k--');ax.set(title=method,xlabel='Construction km',ylabel='Final km')
    save(fig,'fig06_construction_final','Saved construction checkpoint vs final solution')
    fig,ax=plt.subplots(figsize=(11,5));values=[r['mean_difference_km'] if r['mean_difference_km'] is not None else float('nan') for r in ablation]
    ax.barh(range(len(ablation)),values,color='#607f91');ax.set_yticks(range(len(ablation)),[r['contrast'] for r in ablation]);ax.axvline(0,color='black');ax.set_xlabel('Mean signed contrast (km), common valid sets')
    save(fig,'fig07_ablation','Frozen ablation component and neighborhood contrasts')
    combined=main+[r for r in performance if r['configuration'] in METHODS]
    for number,metric,ylabel in ((8,'runtime','Mean wall runtime (s)'),(9,'success','Feasible solution rate')):
        fig,ax=plt.subplots(figsize=(8,5))
        for method in METHODS:
            ns=sorted({r['N'] for r in combined});values=[]
            for n in ns:
                rs=[r for r in combined if r['N']==n and r['configuration']==method]
                values.append(average([r['runtime_wall_s'] if metric=='runtime' else int(r['success']) for r in rs]))
            ax.plot(ns,values,'o-',label=method)
        ax.axvline(175,color='gray',linestyle=':',label='Main / performance designs');ax.set(xlabel='N',ylabel=ylabel);ax.legend()
        if metric=='success':ax.set_ylim(-.03,1.03)
        save(fig,f'fig{number:02d}_{metric}_vs_N','Main and separate performance split (different scenario mix)')
    fig,ax=plt.subplots(figsize=(8,5));data=[[r['optimality_gap_pct'] for r in gaps if r['method']==m and r['gap_defined']] for m in METHODS]
    ax.boxplot([v or [float('nan')] for v in data],positions=range(5));ax.set_xticks(range(5),METHODS);ax.set_ylabel('Gap to proven optimum (%)')
    save(fig,'fig10_exact_gaps','Exact-small: gaps only with completed OPTIMAL proof')
    candidates=sorted(r['instance_id'] for r in paired if r['N']==25 and r['profile']=='CENTER' and r['coverage']=='BOTH_SUCCESS')
    example=candidates[0] if candidates else None
    if example:
        x=load_instance(root/'datasets/final-main'/example/'instance.json');lookup={r.request_id:r for r in x.requests}
        fig,ax=plt.subplots(figsize=(6,6));ax.scatter([r.x_m/1000 for r in x.requests],[r.y_m/1000 for r in x.requests],s=[r.weight_g/500 for r in x.requests],alpha=.7)
        ax.scatter([x.depot.x_m/1000],[x.depot.y_m/1000],marker='*',s=200,color='black');ax.set(xlabel='Synthetic x (km)',ylabel='Synthetic y (km)',xlim=(0,10),ylim=(0,10));ax.set_aspect('equal')
        save(fig,'fig11_example_instance','Predeclared first eligible N=25 CENTER example')
        fig,axes=plt.subplots(1,2,figsize=(12,6))
        for ax,method in zip(axes,['C','P']):
            sol=json.loads((root/'runs/final-main'/example/method/'routes.json').read_text())
            for route in sol['routes']:
                if not route['request_ids']:continue
                points=[(x.depot.x_m/1000,x.depot.y_m/1000)]+[(lookup[i].x_m/1000,lookup[i].y_m/1000) for i in route['request_ids']]+[(x.depot.x_m/1000,x.depot.y_m/1000)]
                ax.plot([a for a,b in points],[b for a,b in points],'-o',markersize=3,label=route['vehicle_id'])
            ax.scatter([5],[5],marker='*',s=150,color='black');ax.set(title=f'{method}: {sol["total_distance_m"]/1000:.3f} km',xlabel='Synthetic x (km)',ylabel='Synthetic y (km)',xlim=(0,10),ylim=(0,10));ax.set_aspect('equal');ax.legend()
        save(fig,'fig12_example_routes','Same predeclared instance: saved C and P routes')
    else:
        for name in ('fig11_example_instance','fig12_example_routes'):
            fig,ax=plt.subplots(figsize=(8,4));ax.text(.5,.5,'No eligible N=25 CENTER pair; no substitute selected',ha='center',va='center');ax.set_axis_off();save(fig,name,'Example unavailable under predeclared rule')
    return figures,example

def analyze(root):
    root=Path(root);integrity=verify_integrity(root)
    raw_manifests={s:verify_raw(root,s) for s in DESIGNS}
    rows={s:read_rows(root,s) for s in DESIGNS}
    for s,cfg in DESIGNS.items():
        expected=cfg['runs']+cfg.get('B0_separate',0)+cfg.get('EXACT_separate',0)
        if len(rows[s])!=expected:raise RuntimeError('Incomplete raw block')
    out=root/'analysis/final';out.mkdir(parents=True,exist_ok=False)
    paired=paired_records(rows['final-main']);coverage=counts(paired)
    psi=aggregate(paired)
    dist,draws,ci,invalid=cluster_bootstrap(paired)
    with (out/'bootstrap_distribution.npy').open('xb') as f:np.save(f,dist,allow_pickle=False)
    with (out/'bootstrap_family_draws.npy').open('xb') as f:np.save(f,draws,allow_pickle=False)
    table(out/'bootstrap_distribution.csv',[{'replicate':k,'Psi':float(v) if np.isfinite(v) else None,'defined':bool(np.isfinite(v))} for k,v in enumerate(dist)])
    write_once(out/'invalid_bootstrap.json',{'indices':invalid,'count':len(invalid),'replicates_deleted_or_replaced':False})
    decision=hypothesis_decision(coverage,psi,ci,len(invalid))
    primary={'Psi_pct':float(psi) if psi is not None else None,'Psi_exact':str(psi) if psi is not None else None,
       'CI_95_pct':ci,'invalid_bootstrap_count':len(invalid),'bootstrap_seed':ANALYSIS_CONFIG['bootstrap_seed'],
       'coverage':coverage,'eligible_count':sum(r['eligible'] for r in paired),
       'zero_C_zero_P_count':sum(r['coverage']=='BOTH_SUCCESS' and r['D_C_m']==0 and r['D_P_m']==0 for r in paired),
       'zero_C_positive_P_count':sum(r['coverage']=='BOTH_SUCCESS' and r['D_C_m']==0 and r['D_P_m']>0 for r in paired),
       'decision':decision}
    write_once(out/'primary_result.json',primary);table(out/'paired_C_P.csv',paired)
    scenarios=group_summary(paired)+sum((group_summary(paired,f) for f in ('N','spatial','profile')),[])
    coverage_rows=[{k:r[k] for k in ('factor','group','count','BOTH_SUCCESS','P_ONLY','C_ONLY','BOTH_FAIL')} for r in scenarios]
    design_rows=[{'split':s,'N':str(c['N']),'spatial_count':len(c['spatial']),'profiles':str(c['profiles']),
                 'repetitions':len(c['replicates']),'instances':c['instances'],'measured_runs':c['runs'],
                 'separate_counterfactual_runs':c.get('B0_separate',0),'separate_exact_proofs':c.get('EXACT_separate',0)} for s,c in DESIGNS.items()]
    table(out/'table01_design.csv',design_rows);table(out/'table02_coverage.csv',coverage_rows)
    table(out/'table03_primary.csv',[{'Psi_pct':primary['Psi_pct'],'CI_lower_pct':ci[0] if ci else None,'CI_upper_pct':ci[1] if ci else None,
         **coverage,'eligible_count':primary['eligible_count'],'invalid_bootstrap_count':len(invalid),**decision}])
    table(out/'table04_scenarios.csv',scenarios);table(out/'table05_methods.csv',method_summary(rows['final-main']))
    ablation=ablation_summary(rows['ablation']);write_once(out/'ablation_common_sets.json',ablation)
    table(out/'table06_ablation.csv',[{k:v for k,v in r.items() if k not in ('common_instance_ids','values_km')} for r in ablation])
    table(out/'ablation_failures.csv',method_summary(rows['ablation']))
    performance=method_summary(rows['performance'],('N','spatial'));table(out/'table07_performance.csv',performance)
    gaps=exact_gaps(rows['exact-small']);table(out/'table08_exact_gaps.csv',gaps)
    b0={(r['instance_id']):r for r in rows['final-main'] if r['configuration']=='B0'}
    consolidation=[]
    for p in rows['final-main']:
        if p['configuration']!='P':continue
        ref=b0[p['instance_id']];d0=ref['counterfactual_values'].get('D0_m')
        consolidation.append({'instance_id':p['instance_id'],'N':p['N'],'spatial':p['spatial'],'profile':p['profile'],
          'counterfactual_status':ref['counterfactual_values'].get('counterfactual_status'),'D0_m':d0,'D_P_m':p['total_distance_m'],
          'P_success':p['success'],'joint_fleet_feasible':ref['counterfactual_values'].get('joint_fleet_feasible'),
          'required_single_trips':ref['counterfactual_values'].get('required_single_trips'),
          'consolidation_plus_routing_effect_pct':100*(d0-p['total_distance_m'])/d0 if d0 and p['success'] else None})
    table(out/'table09_consolidation.csv',consolidation)
    secondary=[]
    for method in ('B1','B2','B3'):
        records=paired_records(rows['final-main'],reference=method)
        table(out/f'paired_{method}_P.csv',records)
        eligible=[r for r in records if r['eligible']]
        secondary.append({'reference':method,**counts(records),'common_positive_reference_count':len(eligible),
          'mean_paired_relative_effect_pct':average([r['R_pct'] for r in eligible]),
          'mean_reference_difference_pct':average([-r['R_pct'] for r in eligible]),
          'mean_reference_minus_P_km':average([r['A_km'] for r in records]),
          'interpretation':'descriptive common-valid comparison; B3 strong reference solver, not presumed optimum'})
    table(out/'secondary_references.csv',secondary)
    checkpoints=[]
    for r in rows['final-main']:
        if r['configuration'] not in ('C','P') or not r['success'] or r['construction_distance_m'] is None:continue
        improvement=r['construction_distance_m']-r['total_distance_m']
        if improvement<0:raise RuntimeError('CRITICAL: local search increased distance')
        checkpoints.append({k:r[k] for k in ('instance_id','N','spatial','profile','configuration','construction_distance_m','total_distance_m')}|{'local_search_improvement_m':improvement})
    table(out/'construction_checkpoints.csv',checkpoints)
    figures,example=create_figures(root,out,rows['final-main'],paired,scenarios,ablation,rows['performance'],gaps)
    tables=sorted(p.name for p in out.glob('*.csv'))
    sources=[f'runs/{s}/{run}/metrics.json' for s,manifest in raw_manifests.items() for run in manifest['run_ids']]
    if example:sources += [f'datasets/final-main/{example}/instance.json',f'datasets/final-main/{example}/distance_matrix.csv',f'runs/final-main/{example}/C/routes.json',f'runs/final-main/{example}/P/routes.json']
    write_once(out/'source_files.json',{'source_raw_files':sources,'raw_manifest_hashes':{s:hash_file(root/'runs'/s/'raw_manifest.json') for s in DESIGNS}})
    artifacts=tables+figures+['bootstrap_distribution.npy','bootstrap_family_draws.npy','primary_result.json','paired_C_P.csv','ablation_common_sets.json','invalid_bootstrap.json']
    for name in dict.fromkeys(artifacts):
        write_once(out/'provenance'/(name+'.json'),{'artifact':name,'sha256':hash_file(out/name),'generated_at':now(),
           'methodology_version':'1.1','code_hash':integrity['code_hash'],'analysis_script':'src/qosyu_research/analysis/final_report.py',
           'analysis_script_hash':hash_file(root/'src/qosyu_research/analysis/final_report.py'),
           'analysis_config':'configs/final_analysis_v1_1.json','analysis_config_hash':hash_file(root/'configs/final_analysis_v1_1.json'),
           'source_raw_files_manifest':'analysis/final/source_files.json','source_manifest_hash':hash_file(out/'source_files.json')})
    results={'methodology_version':'1.1','created_at':now(),'raw_manifest_hashes':{s:hash_file(root/'runs'/s/'raw_manifest.json') for s in DESIGNS},
       'main_instance_ids':raw_manifests['final-main']['instance_ids'],'run_ids':{s:m['run_ids'] for s,m in raw_manifests.items()},
       'parameter_lock_hash':hash_file(root/'configs/parameter_lock.json'),'code_hash':integrity['code_hash'],
       'methodology_hash':integrity['methodology_hash'],'analysis_config_hash':hash_file(root/'configs/final_analysis_v1_1.json'),
       'bootstrap_seed':ANALYSIS_CONFIG['bootstrap_seed'],'table_hashes':{n:hash_file(out/n) for n in tables},
       'figure_hashes':{n:hash_file(out/n) for n in figures},'primary_result':primary,'hypothesis_decision':decision,
       'example_instance_id':example,'environmental_economic_translation':False,'external_atyrau':False,
       'interpretation_scope':'SYNTHETIC PLANAR benchmark only; Stage5 audit required before paper/publication'}
    write_once(out/'results_manifest.json',results)
    write_once(root/'environment/final_results_manifest_hash.json',{'sha256':hash_file(out/'results_manifest.json')})
    (out/'README.md').write_text('# Stage 4 — SYNTHETIC PLANAR locked benchmark\n\n'+decision['statement']+'\n\n'+
       f'Psi = {primary["Psi_pct"]}; 95% CI = {ci}; coverage = {coverage}.\n\n'+
       'Coverage failure means distance comparisons are conditional descriptive only. No H0 proof is claimed.\n'+
       'All tables/figures use sealed raw outputs. Source files and per-artifact provenance are saved.\n'+
       'Runtime curves combine distinct main/performance scenario mixes; own-success distance means are not paired rankings.\n'+
       'No CO2/fuel/KZT translation, external Atyrau validation, retuning or paper generation. Stage5 audit remains separate.\n')
    return primary
