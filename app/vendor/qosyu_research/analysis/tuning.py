"""Frozen pilot selection only. Exact mean of distance ratios; no bootstrap."""
from fractions import Fraction
from statistics import mean,median
from qosyu_research.experiments.locking import GRID

LABELS={'C':None,'P_e0':'0','P_e005':'1/20','P_e010':'1/10','P_e020':'1/5'}

class TuningError(ValueError): pass

def select_epsilon(rows,instance_ids):
    ids=tuple(instance_ids)
    if len(set(ids))!=len(ids) or not ids: raise TuningError('Distinct nonempty instance IDs required')
    index={}
    for row in rows:
        key=(row['instance_id'],row['configuration'])
        if key in index or key[0] not in ids or key[1] not in LABELS: raise TuningError('Unexpected/duplicate run')
        if row['epsilon']!=LABELS[key[1]]: raise TuningError('Configuration/epsilon mismatch')
        if row.get('critical_error') or row['status']=='INFEASIBLE': raise TuningError('Critical result blocks selection')
        success=row['status'] in ('FEASIBLE','OPTIMAL') and row['valid'] is True and row['has_solution'] is True
        if row['success'] is not success: raise TuningError('Inconsistent success classification')
        if success and (type(row['total_distance_m']) is not int or row['total_distance_m']<0): raise TuningError('Invalid distance')
        index[key]=row
    if len(index)!=len(ids)*5: raise TuningError('Incomplete scheduled run set')
    J=[i for i in ids if all(index[i,label]['success'] for label in LABELS)]
    excluded={i:[label+':'+index[i,label]['status']+'/'+index[i,label]['termination'] for label in LABELS if not index[i,label]['success']] for i in ids if i not in J}
    if any(index[i,'C']['total_distance_m']==0 for i in J):
        # Frozen planar pilot excludes depot-coincident points. No silently altered J.
        raise TuningError('D_C=0 on J: frozen tuning ratio undefined; STOP')
    failures={e:sum(not index[i,label]['success'] for i in ids) for label,e in LABELS.items() if e is not None}
    ratios={e:[Fraction(index[i,label]['total_distance_m'],index[i,'C']['total_distance_m']) for i in J] for label,e in LABELS.items() if e is not None}
    values={e:(sum(rs,Fraction())/len(rs) if rs else None) for e,rs in ratios.items()}
    step1=[e for e in GRID if failures[e]==min(failures.values())]
    step2=[e for e in step1 if values[e]==min(values[x] for x in step1)] if J else step1[:]
    selected=min(step2,key=Fraction)
    table=[]
    for label,e in LABELS.items():
        if e is None: continue
        runtimes=[index[i,label]['runtime_wall_s'] for i in ids]
        table.append({'epsilon':e,'successes':len(ids)-failures[e],'failures':failures[e],
                      'feasible_rate':(len(ids)-failures[e])/len(ids),
                      'mean_ratio_exact':str(values[e]) if values[e] is not None else None,
                      'mean_ratio':float(values[e]) if values[e] is not None else None,
                      'mean_runtime_s':mean(runtimes),'median_runtime_s':median(runtimes)})
    return {'candidate_grid':list(GRID),'failure_counts':failures,'F_min':min(failures.values()),
            'step1_survivors':step1,'common_J_ids':J,'common_J_count':len(J),'excluded':excluded,
            'comparison_values':{e:str(v) if v is not None else None for e,v in values.items()},
            'ratios_on_J':{e:[str(v) for v in r] for e,r in ratios.items()},'step2_survivors':step2,
            'tie_rule':'smallest exact epsilon','epsilon_star':selected,'tuning_uninformative':not J,
            'sensitivity_table':table,'interpretation':'PILOT / TUNING ONLY'}
