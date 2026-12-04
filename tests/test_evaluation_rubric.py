import json
from pathlib import Path

from gaia_core.evaluation import EvaluationRubric, evaluate_output


FIXTURE_PATH = Path(__file__).parents[1] / "evaluation" / "benchmarks" / "phase1_rubric_cases.json"


def test_phase1_rubric_benchmark_fixtures_are_scored_as_documented():
    suite = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    assert suite["suite_version"] == "1.0"
    assert "not a measure of factual truth" in suite["notice"]

    for case in suite["cases"]:
        result = evaluate_output(case["task"], case["output"])
        assert result.accepted is case["accepted"], case["id"]
        assert result.dimension_scores["task_coverage"] >= case["expected_coverage_min"], case["id"]
        if "expected_coverage_max" in case:
            assert result.dimension_scores["task_coverage"] <= case["expected_coverage_max"], case["id"]
        assert bool(result.evidence_references) is case["expected_evidence"], case["id"]
        assert bool(result.criteria["limitations_or_uncertainty_present"]) is case["expected_caveat"], case["id"]
        assert len(result.risk_flags) == case["expected_risk_flags"], case["id"]
        assert result.score == evaluate_output(case["task"], case["output"]).score


def test_rubric_is_extensible_without_changing_default_policy():
    stricter = EvaluationRubric(version="fixture-strict", minimum_task_coverage=0.9)
    result = evaluate_output("Design a memory architecture", "A memory system stores context.", rubric=stricter)
    assert result.rubric_version == "fixture-strict"
    assert result.criteria["task_coverage"] is False
    assert result.accepted is False


def test_reference_presence_is_not_reported_as_source_validation():
    result = evaluate_output("Explain system design and cite sources", "System design. Sources: https://example.invalid/ref")
    assert result.evidence_references
    assert "source validity and factual support are not verified" in result.feedback
