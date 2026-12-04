import pytest
from gaia_core.contracts import AgentIdentity, AgentRole, AgentStatus, AgentState, Subtask
from gaia_core.registry import AgentRegistry, initial_population
from gaia_core.lifecycle import transition
from gaia_core.planner import plan_task
from gaia_core.evaluation import evaluate_output

def test_initial_population_and_capability_assignment():
    r=AgentRegistry()
    for a in initial_population():r.register(a)
    task=plan_task("Design an AI research platform")
    assert len(r.list())==5
    assert r.assign(task[0]).role==AgentRole.RESEARCHER

def test_lifecycle_rejects_invalid_transition():
    state=AgentState(agent_id=initial_population()[0].id)
    with pytest.raises(ValueError):transition(state,AgentStatus.COMPLETED)

def test_deterministic_evaluation():
    result=evaluate_output("Build an architecture proposal", "Architecture proposal risk limitation uncertainty. "+"details "*30)
    assert result.accepted
    assert result.dimension_scores["task_coverage"] == 1
    assert result.rubric_version == "phase1-rubric-v1"
    assert result.score < 1  # Missing source references remain visible as a dimension.

def test_planner_has_required_roles():
    assert {tuple(x.required_capabilities) for x in plan_task("Research a platform")}=={("research",),("architecture",)}
