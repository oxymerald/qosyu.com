"""Stage 4 predeclared designs; no changes to frozen scientific methods."""
from hashlib import sha256
from qosyu_research.experiments.pilot import SPATIAL,PROFILES

METHODS=['B1','B2','B3','C','P']
ABLATIONS=['A00','A10','A01','A11','Full-minus-relocate','Full-minus-swap']
BOOTSTRAP_TEXT='QOSYU_FREEZE_v1|analysis|final-main|cluster-bootstrap|10000'
BOOTSTRAP_SEED=int.from_bytes(sha256(BOOTSTRAP_TEXT.encode()).digest()[:16],'big')
DESIGNS={
 'final-main':{'N':[25,50,100],'spatial':list(SPATIAL),'replicates':list(range(8)),
               'profiles':[list(p) for p in PROFILES],'methods':METHODS,'instances':480,'runs':2400,'B0_separate':480},
 'ablation':{'N':[50],'spatial':list(SPATIAL),'replicates':list(range(5)),
             'profiles':[['MEDIUM','MEDIUM'],['HIGH','TIGHT']],'methods':ABLATIONS,'instances':40,'runs':240},
 'performance':{'N':[250,500],'spatial':['UNIFORM','MULTI_CLUSTER'],'replicates':[0,1,2],
                'profiles':[['MEDIUM','MEDIUM']],'methods':METHODS,'instances':12,'runs':60},
 'exact-small':{'N':[6,8],'spatial':['UNIFORM','MULTI_CLUSTER'],'replicates':[0,1],
                'profiles':[['HIGH','WIDE'],['HIGH','TIGHT']],'methods':METHODS,'instances':16,'runs':80,'EXACT_separate':16},
}
EXPERIMENT_CONFIG={'methodology_version':'1.1','epsilon_star':'1/10','designs':DESIGNS,
 'split_order':list(DESIGNS),'instance_order':'lexicographic scenario_id',
 'method_order':'cyclic left rotation of listed methods by instance_index modulo method_count',
 'separate_methods_order':'B0 after main measured runs; EXACT after exact-small measured methods',
 'budgets_s':{'N_le_100':10,'N_250':30,'N_500':60,'EXACT':300,'B0':10},
 'sequential_measured_methods':True,'rerun_policy':'no automatic retry of started slot; immutable completed records'}
ANALYSIS_CONFIG={'methodology_version':'1.1','epsilon_star':'1/10',
 'primary_effect':'100*(D_C-D_P)/D_C','physical_objective':'total_distance_m',
 'absolute_effect':'(D_C-D_P)/1000 in kilometres','eligible':'BOTH_SUCCESS and D_C>0',
 'coverage_gate':'C_ONLY == 0','strata':'N x spatial; 12 equal-weight strata',
 'bootstrap_repetitions':10000,'families_per_stratum':8,'profiles_per_family':5,
 'bootstrap_seed':BOOTSTRAP_SEED,'bootstrap_seed_derivation':BOOTSTRAP_TEXT,
 'bootstrap_rng':'NumPy 2.3.5 PCG64','bootstrap_stratum_order':'numeric N then lexicographic spatial',
 'bootstrap_family_order':'lexicographic base_family_id','ci_quantiles':[0.025,0.975],
 'ci_interpolation':'linear','invalid_bootstrap':'do not delete or replace; any invalid replicate makes primary CI undefined',
 'hypothesis_rule':'C_ONLY=0 AND Psi and all bootstrap replicates defined AND lower_CI>0',
 'coverage_failed_distance_interpretation':'conditional descriptive only',
 'subgroup_CI':'not computed; subgroup means/medians are descriptive',
 'example_map_rule':'lexicographically first N=25 CENTER main instance where C and P both succeed; no quality-based selection',
 'ablation_common_set':'all four factor configurations successful for component/interaction contrasts; each neighborhood contrast uses its own common pair',
 'secondary_inference':'descriptive only; no multiplicity-unadjusted hypothesis claims'}

def schedule(instance_ids,methods):
    return [(i,m) for k,i in enumerate(sorted(instance_ids)) for m in methods[k%len(methods):]+methods[:k%len(methods)]]
