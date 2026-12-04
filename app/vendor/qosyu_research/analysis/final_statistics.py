"""Frozen confirmatory statistic; preserve every failure and invalid replicate."""
from collections import Counter,defaultdict
from fractions import Fraction
import numpy as np
from qosyu_research.experiments.final_config import ANALYSIS_CONFIG,SPATIAL

CATEGORIES=('BOTH_SUCCESS','P_ONLY','C_ONLY','BOTH_FAIL')

def coverage_category(c,p):
    return 'BOTH_SUCCESS' if c and p else 'C_ONLY' if c else 'P_ONLY' if p else 'BOTH_FAIL'

def paired_records(rows,reference='C',proposed='P'):
    index={}
    for r in rows:
        key=(r['instance_id'],r['configuration'])
        if key in index: raise ValueError('Duplicate run in raw set')
        index[key]=r
    ids=sorted({i for i,m in index if m==reference})
    if set(ids)!={i for i,m in index if m==proposed}: raise ValueError('Missing planned pair')
    out=[]
    for i in ids:
        c,p=index[i,reference],index[i,proposed]
        category=coverage_category(c['success'],p['success'])
        both=category=='BOTH_SUCCESS'
        dc,dp=c['total_distance_m'],p['total_distance_m']
        if both and (type(dc) is not int or type(dp) is not int or min(dc,dp)<0): raise ValueError('Invalid valid-solution distance')
        out.append({k:c[k] for k in ('instance_id','base_family_id','N','spatial','profile')}|{
            'reference':reference,'proposed':proposed,'coverage':category,'D_C_m':dc,'D_P_m':dp,
            'eligible':both and dc>0,'R_pct':float(Fraction(100*(dc-dp),dc)) if both and dc>0 else None,
            'R_exact':str(Fraction(100*(dc-dp),dc)) if both and dc>0 else None,
            'A_km':(dc-dp)/1000 if both else None,
            'win_tie_loss':('P_WIN' if dp<dc else 'P_LOSS' if dp>dc else 'TIE') if both else None})
    return out

def counts(records):
    c=Counter(r['coverage'] for r in records)
    return {key:c[key] for key in CATEGORIES}

def group_summary(records,factor=None):
    groups=defaultdict(list)
    for r in records:groups[str(r[factor]) if factor else 'ALL'].append(r)
    result=[]
    for value,rs in sorted(groups.items()):
        eligible=[r['R_pct'] for r in rs if r['eligible']]
        absolute=[r['A_km'] for r in rs if r['A_km'] is not None]
        w=Counter(r['win_tie_loss'] for r in rs)
        result.append({'factor':factor or 'global','group':value,'count':len(rs),**counts(rs),
          'eligible_count':len(eligible),'mean_R_pct':float(np.mean(eligible)) if eligible else None,
          'median_R_pct':float(np.median(eligible)) if eligible else None,
          'mean_A_km':float(np.mean(absolute)) if absolute else None,
          'P_WIN':w['P_WIN'],'TIE':w['TIE'],'P_LOSS':w['P_LOSS']})
    return result

def aggregate(records,strata=None):
    strata=strata or [(n,s) for n in (25,50,100) for s in sorted(SPATIAL)]
    means=[]
    for n,s in strata:
        values=[Fraction(r['R_exact']) for r in records if r['N']==n and r['spatial']==s and r['eligible']]
        if not values:return None
        means.append(sum(values,Fraction())/len(values))
    return sum(means,Fraction())/len(means)

def cluster_bootstrap(records,*,repetitions=10000,seed=ANALYSIS_CONFIG['bootstrap_seed'],strata=None,
                      family_count=8,profile_count=5):
    strata=strata or [(n,s) for n in (25,50,100) for s in sorted(SPATIAL)]
    rng=np.random.Generator(np.random.PCG64(seed));distribution=np.zeros(repetitions)
    draws_saved=[]
    for n,s in strata:
        families=defaultdict(list)
        for r in records:
            if r['N']==n and r['spatial']==s:families[r['base_family_id']].append(r)
        names=sorted(families)
        if len(names)!=family_count or any(len(families[f])!=profile_count for f in names):
            raise ValueError('Bootstrap must retain every planned family and profile')
        sums=np.array([sum(r['R_pct'] for r in families[f] if r['eligible']) for f in names])
        sizes=np.array([sum(r['eligible'] for r in families[f]) for f in names])
        draws=rng.integers(0,family_count,size=(repetitions,family_count))
        numerator=sums[draws].sum(axis=1);denominator=sizes[draws].sum(axis=1)
        values=np.full(repetitions,np.nan)
        np.divide(numerator,denominator,out=values,where=denominator>0)
        distribution+=values/len(strata)
        draws_saved.append(draws)
    invalid=np.flatnonzero(~np.isfinite(distribution))
    ci=np.quantile(distribution,[.025,.975],method='linear').tolist() if len(invalid)==0 else None
    return distribution,np.stack(draws_saved),ci,invalid.tolist()

def hypothesis_decision(coverage,psi,ci,invalid_count):
    supported=coverage['C_ONLY']==0 and psi is not None and ci is not None and invalid_count==0 and ci[0]>0
    return {'supported':supported,'coverage_gate_passed':coverage['C_ONLY']==0,
      'statistic_defined':psi is not None,'ci_defined':ci is not None and invalid_count==0,
      'statement':('Основная направленная гипотеза получила подтверждение по заранее установленному протоколу.' if supported else
       'Основная направленная гипотеза не получила подтверждения по заранее установленному протоколу.'),
      'distance_interpretation':'confirmatory under coverage gate' if coverage['C_ONLY']==0 else 'conditional descriptive only',
      'H0_proven':False}
