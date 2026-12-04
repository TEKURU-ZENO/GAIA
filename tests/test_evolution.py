from evolution.service import EvolutionService
from evolution.contracts import Experiment
from evolution.contracts import Candidate,Genome

def test_evolution_is_bounded_and_lineage_is_versioned(tmp_path):
    svc=EvolutionService(tmp_path/'e.db'); exp=svc.experiment(Experiment(seed=4,budget=8))
    result=svc.evolve(exp,generations=2,population=4)
    assert len(result['generations'])==2 and all(c.status=='evaluated' for c in result['final_candidates'])
    assert all(len(c.parents)<=2 for c in result['final_candidates'])

def test_candidate_mutable_parameters_are_whitelisted(tmp_path):
    svc=EvolutionService(tmp_path/'e.db')
    c=Candidate(name='bad',genome=Genome(parameters={'permissions':1}))
    try:svc.save_candidate(c)
    except ValueError:return
    assert False,'protected field mutation must fail'

def test_evaluation_is_reproducible_and_matched(tmp_path):
    svc=EvolutionService(tmp_path/'e.db'); exp=Experiment(seed=23)
    a=Candidate(name='a',genome=Genome(parameters={'need_threshold':.3,'cooperation':.7,'gather_bias':.2,'risk_tolerance':.1}))
    b=Candidate(name='b',genome=Genome(parameters={'need_threshold':.8,'cooperation':.2,'gather_bias':.9,'risk_tolerance':.4}))
    first=svc.evaluate(a,exp,'test',seed=444,scenario='scarcity')
    repeat=svc.evaluate(a,exp,'test',seed=444,scenario='scarcity')
    other=svc.evaluate(b,exp,'test',seed=444,scenario='scarcity')
    assert first.task_success==repeat.task_success
    assert first.seed==other.seed and first.scenario==other.scenario

def test_held_out_run_reports_paired_baseline_and_multi_seed_ci(tmp_path):
    svc=EvolutionService(tmp_path/'e.db'); exp=svc.experiment(Experiment(seed=4,budget=8,held_out_seed=19,held_out_seeds=[29,39,49]))
    result=svc.evolve(exp,generations=2,population=4)
    candidate=result['final_candidates'][0]
    report=result['held_out'][str(candidate.id)]
    paired=result['paired_vs_baseline'][str(candidate.id)]
    assert report['n']==8
    assert len(report['seeds'])==4
    assert paired['n_pairs']==8 and len(paired['ci95'])==2
    assert result['quality_diversity']['archive']

def test_generation_is_reproducible_across_fresh_stores(tmp_path):
    summaries=[]
    for name in ('one','two'):
        svc=EvolutionService(tmp_path/f'{name}.db'); exp=Experiment(seed=77,budget=8,held_out_seed=201,held_out_seeds=[202,203])
        result=svc.evolve(exp,generations=2,population=4)
        summaries.append(sorted((c.name,tuple(sorted(c.genome.parameters.items()))) for c in result['final_candidates']))
    assert summaries[0]==summaries[1]
