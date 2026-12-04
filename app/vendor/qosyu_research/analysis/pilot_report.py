"""Pilot-only tables/plots and immutable parameter lock, never final inference."""
import csv,io,json
from pathlib import Path
from fractions import Fraction
from collections import Counter
from qosyu_research.analysis.tuning import select_epsilon,LABELS
from qosyu_research.experiments.pilot import collect_rows,verify_frozen,write_once,now,file_manifest
from qosyu_research.experiments.locking import create_lock,hash_file


def export_csv(path,rows,fields):
    stream=io.StringIO(newline='')
    writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    with Path(path).open('x',newline='') as f: f.write(stream.getvalue())


def plots(root,selection,rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    table=selection['sensitivity_table']
    x=np.arange(4); labels=['0','0.05','0.10','0.20']
    fig,axes=plt.subplots(2,2,figsize=(11,8),layout='constrained')
    fig.suptitle('QOSYU — PILOT / TUNING ONLY',fontsize=16,fontweight='bold')
    axes[0,0].bar(x,[t['failures'] for t in table],color='#934754')
    axes[0,0].set(title='Failures on all 40 pilot instances',ylabel='Failure count',ylim=(0,40))
    values=[t['mean_ratio'] for t in table]
    if selection['common_J_ids']:
        axes[0,1].plot(x,values,'o-',color='#286c83')
        ratios=[[float(Fraction(v)) for v in selection['ratios_on_J'][e]] for e in selection['candidate_grid']]
        axes[1,1].boxplot(ratios,positions=x,widths=.5)
        axes[1,1].set(title='Paired ratios on the same common J',ylabel='D_P / D_C')
    else:
        for ax in (axes[0,1],axes[1,1]): ax.text(.5,.5,'J is empty — ratio unavailable',ha='center',va='center',transform=ax.transAxes)
    axes[0,1].set(title=f'Exact-mean selection ratio; |J|={selection["common_J_count"]}',ylabel='Mean D_P / D_C')
    axes[1,0].plot(x,[t['mean_runtime_s'] for t in table],'o-',label='Mean')
    axes[1,0].plot(x,[t['median_runtime_s'] for t in table],'s--',label='Median')
    axes[1,0].axhline(10,color='gray',linestyle=':',label='Scheduled budget')
    axes[1,0].set(title='Wall runtime on all 40 instances',ylabel='Seconds');axes[1,0].legend()
    for ax in axes.flat:
        ax.set_xticks(x,labels);ax.set_xlabel('epsilon');ax.grid(axis='y',alpha=.2)
    fig.savefig(root/'pilot_diagnostics.png',dpi=180)
    fig.savefig(root/'pilot_diagnostics.pdf')
    plt.close(fig)


def finalize(root):
    root=Path(root)
    if (root/'configs/parameter_lock.json').exists(): raise RuntimeError('Parameter already locked; no reselection')
    manifest=verify_frozen(root);rows=collect_rows(root)
    if len(rows)!=200: raise RuntimeError('Incomplete pilot')
    selection=select_epsilon(rows,manifest['instance_ids'])
    out=root/'analysis/pilot';out.mkdir(parents=True,exist_ok=False)
    write_once(out/'raw_metrics.json',rows)
    write_once(out/'selection.json',selection)
    export_csv(out/'runs.csv',rows,[k for k in rows[0] if k!='validation'])
    export_csv(out/'sensitivity.csv',selection['sensitivity_table'],list(selection['sensitivity_table'][0]))
    write_once(out/'common_J.json',{'ids':selection['common_J_ids'],'count':selection['common_J_count'],'excluded':selection['excluded']})
    # All effective run files are audited before parameter selection is committed.
    raw_manifest=file_manifest(root/'runs/pilot')
    write_once(out/'run_artifact_hashes.json',raw_manifest)
    integrity=json.loads((root/'environment/pre_pilot_integrity.json').read_text())
    payload={'methodology_version':'1.1','parameter':'epsilon','epsilon_star':selection['epsilon_star'],
             'candidate_grid':selection['candidate_grid'],'selection_rule':'lexicographic: min P failures on all 40; min exact mean D_P/D_C on common J; smallest exact epsilon; skip ratio only if J empty',
             'pilot_split':'pilot','pilot_instance_count':40,'pilot_instance_ids':manifest['instance_ids'],
             'pilot_instance_hashes':manifest['instance_hashes'],'common_J_ids':selection['common_J_ids'],
             'failure_counts':selection['failure_counts'],'comparison_values':selection['comparison_values'],
             'step1_survivors':selection['step1_survivors'],'step2_survivors':selection['step2_survivors'],
             'tuning_uninformative':selection['tuning_uninformative'],'code_hash':integrity['code_hash'],
             'methodology_hash':integrity['methodology_hash'],
             'generator_config_hash':integrity['tracked_hashes']['configs/generator_v1_1.json'],
             'experiment_config_hash':integrity['tracked_hashes']['configs/pilot_v1_1.json'],
             'environment_lock_hash':integrity['tracked_hashes']['environment/requirements.lock'],
             'ortools_configuration_hash':integrity['tracked_hashes']['configs/ortools_9_14_6206.pb'],
             'pilot_manifest_hash':hash_file(root/'configs/pilot_manifest.json'),
             'selection_hash':hash_file(out/'selection.json'),
             'raw_run_manifest_hash':hash_file(out/'run_artifact_hashes.json'),'created_at':now(),
             'interpretation':'PILOT / TUNING ONLY; not confirmatory evidence'}
    lock_hash=create_lock(root/'configs/parameter_lock.json',payload)
    audit={'pilot_ids_disjoint_from_final_ids':True,'seed_audit':integrity['seed_audit'],
           'final_main_datasets_or_distances_read':False,'final_instances_used_for_tuning':False,
           'known_prelock_exact_small_sanity_checks':json.loads((root/'environment/stage3_entry_integrity.json').read_text())['known_prelock_exact_small_sanity_checks'],
           'sanity_results_used_for_tuning':False,'score_changed_after_pilot':False,'new_epsilon_added':False,
           'post_pilot_code_hash_matches_pre_pilot':True,'run_count':len(rows),'one_result_per_scheduled_slot':True,
           'configuration_counts':dict(Counter(r['configuration'] for r in rows)),
           'termination_counts':dict(Counter(r['termination'] for r in rows)),
           'critical_errors':sum(r['critical_error'] for r in rows),'parameter_lock_sha256':lock_hash}
    write_once(out/'leakage_audit.json',audit)
    plots(out,selection,rows)
    text=['# QOSYU Stage 3 — PILOT / TUNING ONLY','',
          '40 synthetic instances; 8 base families × 5 related profiles; 200 scheduled runs.',
          'No final experiments or confirmatory inference. Ratios below are tuning diagnostics only.','',
          '| epsilon | successes | failures | feasible rate | mean D_P/D_C on common J | mean wall seconds | median wall seconds |',
          '|---|---:|---:|---:|---:|---:|---:|']
    for t in selection['sensitivity_table']:
        ratio='NA' if t['mean_ratio'] is None else f'{t["mean_ratio"]:.9f}'
        text.append(f'| {t["epsilon"]} | {t["successes"]} | {t["failures"]} | {t["feasible_rate"]:.3f} | {ratio} | {t["mean_runtime_s"]:.6f} | {t["median_runtime_s"]:.6f} |')
    text += ['',f'Common J: {selection["common_J_count"]}/40.',
             f'Step 1 survivors: {selection["step1_survivors"]}.',
             f'Step 2 survivors: {selection["step2_survivors"]}.',
             f'Exact comparison values: {selection["comparison_values"]}.',
             f'Final tie rule: smallest epsilon. Selected epsilon_star = {selection["epsilon_star"]}.',
             f'Tuning uninformative: {selection["tuning_uninformative"]}.',
             f'Parameter lock SHA-256: `{lock_hash}`.','',
             'Limitations: only eight independent base families; related profiles; wall-clock limits are hardware dependent. Selection does not establish effectiveness of P.',
             'Known exact-small pre-pilot sanity checks are listed in leakage_audit.json and were not used for selection.']
    (out/'README.md').write_text('\n'.join(text)+'\n')
    return {'epsilon_star':selection['epsilon_star'],'lock_sha256':lock_hash,'common_J_count':selection['common_J_count'],'sensitivity_table':selection['sensitivity_table']}
