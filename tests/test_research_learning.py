import pytest

from evaluation.claim_verification import (
    DatasetProvenance,
    FactualityCase,
    FactualityLabel,
    FactualityPrediction,
    load_fever_jsonl,
    score_factuality,
    score_fever,
)
from learning.ipg import run_coordination_experiment


def test_ipg_training_beats_matched_random_baseline_on_heldout_seeds():
    result = run_coordination_experiment(
        training_seeds=(13, 29, 47),
        training_episodes=8_000,
        evaluation_episodes=512,
        heldout_seed_start=2_000_000,
    )
    assert result["training_and_evaluation_rngs_disjoint"] is True
    assert result["trained"]["mean"] > result["random_baseline"]["mean"] + 0.5
    assert result["paired_delta"]["ci95_low"] > 0.0
    assert all(run["trained"]["optimal_convention_rate"] > 0.95 for run in result["runs"])


def test_ipg_repeats_exactly_for_same_seeds():
    args = dict(training_seeds=(5, 9), training_episodes=2_000, evaluation_episodes=64, heldout_seed_start=9_000)
    assert run_coordination_experiment(**args) == run_coordination_experiment(**args)


def test_factuality_harness_requires_exact_prediction_coverage_and_reports_macro_metrics():
    digest = "a" * 64
    provenance = DatasetProvenance(
        dataset_id="external-fixture",
        dataset_version="v1",
        split="test",
        source_url="https://example.invalid/dataset",
        license_name="fixture-only",
        checksum_sha256=digest,
    )
    cases = [
        FactualityCase("a", "", "claim a", "evidence a", FactualityLabel.SUPPORTED, ("doc:1",)),
        FactualityCase("b", "", "claim b", "evidence b", FactualityLabel.REFUTED, ("doc:2",)),
        FactualityCase("c", "", "claim c", "", FactualityLabel.NOT_ENOUGH_INFO),
    ]
    predictions = [
        FactualityPrediction("a", FactualityLabel.SUPPORTED, ("doc:1",)),
        FactualityPrediction("b", FactualityLabel.SUPPORTED),
        FactualityPrediction("c", FactualityLabel.NOT_ENOUGH_INFO),
    ]
    scored = score_factuality(cases, predictions, provenance)
    assert scored["case_count"] == 3
    assert scored["label_accuracy"] == pytest.approx(2 / 3)
    assert scored["evidence_id_recall"] == pytest.approx(1 / 2)
    assert "not official" in scored["scoring_notice"]
    with pytest.raises(ValueError, match="cover each benchmark case"):
        score_factuality(cases, predictions[:-1], provenance)


def test_fever_adapter_preserves_alternative_evidence_sets_and_strict_score(tmp_path):
    source=tmp_path/'fever.jsonl'
    source.write_text(
        '{"id":7,"label":"SUPPORTS","claim":"A is true","evidence":[[[0,1,"Page_A",2]],[[1,2,"Page_B",4]]]}\n'
        '{"id":8,"label":"NOT ENOUGH INFO","claim":"B is unknown","evidence":[[[-1,-1,null,null]]]}\n',
        encoding='utf-8',
    )
    cases=load_fever_jsonl(source)
    assert cases[0].gold_evidence_sets==(("Page_A::2",),("Page_B::4",))
    provenance=DatasetProvenance("FEVER", "1.0", "development", "https://fever.ai/dataset/fever.html", "provided-by-user", "b"*64)
    predictions=[
        FactualityPrediction("7",FactualityLabel.SUPPORTED,("Page_B::4",)),
        FactualityPrediction("8",FactualityLabel.NOT_ENOUGH_INFO),
    ]
    result=score_fever(cases,predictions,provenance)
    assert result["fever_score"]==1.0
    assert result["complete_evidence_rate"]==1.0
