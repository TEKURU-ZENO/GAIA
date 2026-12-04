import json

import pytest

from evaluation.factuality.halueval import (
    DialoguePair,
    evaluate_dialogue_pairs,
    load_dialogue_pairs,
    load_halueval_pairs,
)


def test_halueval_pair_baseline_prefers_less_supported_response():
    pairs = [
        DialoguePair(
            context="The city library opened in 1901 and serves the community.",
            right_response="The library opened in 1901.",
            hallucinated_response="The library was founded in 1984 on Mars.",
            row_id="one",
        ),
        DialoguePair(
            context="Blue whales live in oceans.",
            right_response="Blue whales live in oceans.",
            hallucinated_response="Blue whales live in deserts and tundra.",
            row_id="two",
        ),
    ]
    result = evaluate_dialogue_pairs(pairs)
    assert result["n"] == 2
    assert result["pairwise_accuracy_with_ties_half_credit"] == 1.0
    assert result["random_pairwise_baseline"] == 0.5
    assert len(result["bootstrap_95pct_percentile_ci"]) == 2


def test_halueval_adapter_rejects_missing_fields(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps([{"knowledge": "context"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="missing context or a response"):
        load_dialogue_pairs(path)


@pytest.mark.parametrize(
    "task,row",
    [
        ("qa", {"knowledge": "Earth orbits the Sun", "question": "What orbits the Sun?", "right_answer": "Earth", "hallucinated_answer": "Venus and Mars"}),
        ("summarization", {"document": "The station opened in 1901.", "right_summary": "The station opened in 1901.", "hallucinated_summary": "The station opened in 1984."}),
    ],
)
def test_halueval_task_fields_are_mapped(task, row, tmp_path):
    path = tmp_path / f"{task}.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    pairs = load_halueval_pairs(path, task)
    assert len(pairs) == 1
    result = evaluate_dialogue_pairs(pairs, task=task)
    assert result["benchmark"].startswith(f"HaluEval-{task}-")


def test_halueval_seeded_subset_is_reproducible():
    pairs = [
        DialoguePair("alpha beta", "alpha beta", "different words", str(index))
        for index in range(20)
    ]
    assert evaluate_dialogue_pairs(pairs, limit=10, seed=9) == evaluate_dialogue_pairs(
        pairs, limit=10, seed=9
    )
