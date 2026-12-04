"""External factuality benchmark ingestion and scoring primitives.

This module evaluates predictions against externally supplied, versioned gold
labels. It intentionally does not create facts, fetch evidence, or claim that
citations are valid. Dataset acquisition and model-specific prediction remain
separate so provenance and licensing can be checked before a run.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
import json
from pathlib import Path
import statistics
from typing import Iterable


class FactualityLabel(StrEnum):
    SUPPORTED = "supported"
    REFUTED = "refuted"
    NOT_ENOUGH_INFO = "not_enough_info"
    HALLUCINATED = "hallucinated"
    NOT_HALLUCINATED = "not_hallucinated"


@dataclass(frozen=True)
class DatasetProvenance:
    dataset_id: str
    dataset_version: str
    split: str
    source_url: str
    license_name: str
    checksum_sha256: str

    def __post_init__(self) -> None:
        if not all((self.dataset_id, self.dataset_version, self.split, self.source_url, self.license_name)):
            raise ValueError("Dataset provenance fields must be explicit")
        checksum = self.checksum_sha256.lower()
        if len(checksum) != 64 or any(char not in "0123456789abcdef" for char in checksum):
            raise ValueError("checksum_sha256 must be a 64-character SHA-256 digest")


@dataclass(frozen=True)
class FactualityCase:
    case_id: str
    prompt: str
    claim: str
    evidence: str
    gold_label: FactualityLabel
    evidence_ids: tuple[str, ...] = ()
    gold_evidence_sets: tuple[tuple[str, ...], ...] = ()

    def __post_init__(self) -> None:
        if not self.case_id or not self.claim.strip():
            raise ValueError("Each factuality case needs an id and claim")


@dataclass(frozen=True)
class FactualityPrediction:
    case_id: str
    predicted_label: FactualityLabel
    cited_evidence_ids: tuple[str, ...] = ()


def _f1(tp: int, fp: int, fn: int) -> float:
    denominator = 2 * tp + fp + fn
    return 2 * tp / denominator if denominator else 0.0


def score_factuality(
    cases: Iterable[FactualityCase],
    predictions: Iterable[FactualityPrediction],
    provenance: DatasetProvenance,
) -> dict:
    """Return label accuracy/macro-F1 and evidence-id precision/recall.

    FEVER-style official scoring adds evidence-set entailment rules; those must
    be selected by an explicit benchmark adapter. These generic metrics alone
    must not be reported as the official score for any dataset.
    """

    cases = tuple(cases)
    predictions = tuple(predictions)
    case_map = {case.case_id: case for case in cases}
    prediction_map = {prediction.case_id: prediction for prediction in predictions}
    if not case_map:
        raise ValueError("At least one benchmark case is required")
    if len(case_map) != len(cases):
        raise ValueError("Benchmark case ids must be unique")
    if len(prediction_map) != len(predictions):
        raise ValueError("Prediction ids must be unique")
    if set(case_map) != set(prediction_map):
        raise ValueError("Predictions must cover each benchmark case exactly once")

    labels = sorted({case.gold_label for case in case_map.values()}, key=lambda label: label.value)
    per_label = {}
    for label in labels:
        tp = sum(case.gold_label == label and prediction_map[case_id].predicted_label == label for case_id, case in case_map.items())
        fp = sum(case.gold_label != label and prediction_map[case_id].predicted_label == label for case_id, case in case_map.items())
        fn = sum(case.gold_label == label and prediction_map[case_id].predicted_label != label for case_id, case in case_map.items())
        per_label[label.value] = {"precision": tp / (tp + fp) if tp + fp else 0.0, "recall": tp / (tp + fn) if tp + fn else 0.0, "f1": _f1(tp, fp, fn), "support": tp + fn}
    accuracy = sum(case_map[key].gold_label == prediction_map[key].predicted_label for key in case_map) / len(case_map)
    macro_f1 = statistics.fmean(item["f1"] for item in per_label.values())
    evidence_tp = evidence_fp = evidence_fn = 0
    for case_id, case in case_map.items():
        gold = set(case.evidence_ids)
        cited = set(prediction_map[case_id].cited_evidence_ids)
        evidence_tp += len(gold & cited)
        evidence_fp += len(cited - gold)
        evidence_fn += len(gold - cited)
    evidence_precision = evidence_tp / (evidence_tp + evidence_fp) if evidence_tp + evidence_fp else 0.0
    evidence_recall = evidence_tp / (evidence_tp + evidence_fn) if evidence_tp + evidence_fn else 0.0
    return {
        "schema_version": "gaia-factuality-eval-1.0",
        "dataset": asdict(provenance),
        "case_count": len(case_map),
        "label_accuracy": accuracy,
        "macro_f1": macro_f1,
        "per_label": per_label,
        "evidence_id_precision": evidence_precision,
        "evidence_id_recall": evidence_recall,
        "evidence_id_f1": _f1(evidence_tp, evidence_fp, evidence_fn),
        "scoring_notice": "Generic normalized-label metrics, not official FEVER/HaluEval/FActScore scoring.",
    }


def load_normalized_jsonl(path: str | Path) -> list[FactualityCase]:
    """Load GAIA-normalized JSONL cases; no external dataset is bundled."""

    cases = []
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            cases.append(
                FactualityCase(
                    case_id=str(item["case_id"]),
                    prompt=str(item.get("prompt", "")),
                    claim=str(item["claim"]),
                    evidence=str(item.get("evidence", "")),
                    gold_label=FactualityLabel(item["gold_label"]),
                    evidence_ids=tuple(map(str, item.get("evidence_ids", []))),
                    gold_evidence_sets=tuple(tuple(map(str, group)) for group in item.get("gold_evidence_sets", [])),
                )
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid normalized factuality record at line {line_number}") from exc
    ids = [case.case_id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Normalized factuality cases must have unique case_id values")
    return cases


def load_fever_jsonl(path: str | Path) -> list[FactualityCase]:
    """Adapt labelled FEVER v1 JSONL into GAIA cases.

    Evidence identifiers are represented as ``<Wikipedia title>::<line>``.
    The dataset file and Wikipedia evidence corpus remain user-supplied; this
    loader never downloads either.
    """

    labels = {
        "SUPPORTS": FactualityLabel.SUPPORTED,
        "REFUTES": FactualityLabel.REFUTED,
        "NOT ENOUGH INFO": FactualityLabel.NOT_ENOUGH_INFO,
    }
    cases = []
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            label = labels[item["label"]]
            evidence_sets = []
            for group in item.get("evidence", []):
                identifiers = []
                for evidence in group:
                    if len(evidence) < 4:
                        raise ValueError("FEVER evidence tuple must have four fields")
                    page, sentence = evidence[2], evidence[3]
                    if page is not None and sentence is not None:
                        identifiers.append(f"{page}::{sentence}")
                if identifiers:
                    evidence_sets.append(tuple(sorted(set(identifiers))))
            if label != FactualityLabel.NOT_ENOUGH_INFO and not evidence_sets:
                raise ValueError("Supported/refuted FEVER records must have evidence")
            all_evidence = tuple(sorted({identifier for group in evidence_sets for identifier in group}))
            cases.append(
                FactualityCase(
                    case_id=str(item["id"]),
                    prompt="",
                    claim=str(item["claim"]),
                    evidence="",
                    gold_label=label,
                    evidence_ids=all_evidence,
                    gold_evidence_sets=tuple(evidence_sets),
                )
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid FEVER v1 record at line {line_number}") from exc
    ids = [case.case_id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("FEVER records must have unique ids")
    return cases


def score_fever(
    cases: Iterable[FactualityCase],
    predictions: Iterable[FactualityPrediction],
    provenance: DatasetProvenance,
) -> dict:
    """Score a labelled FEVER development/test split by label and full evidence.

    A prediction is strictly correct when the label is correct and, for a
    supported/refuted claim, at least one complete annotated evidence set is
    present. `NOT ENOUGH INFO` requires a correct label and no evidence set.
    ``cited_evidence_ids`` must use the title::line representation returned by
    ``load_fever_jsonl``.
    """

    cases = tuple(cases)
    predictions = tuple(predictions)
    if "fever" not in provenance.dataset_id.lower():
        raise ValueError("score_fever requires explicit FEVER dataset provenance")
    generic = score_factuality(cases, predictions, provenance)
    prediction_map = {prediction.case_id: prediction for prediction in predictions}
    strict = []
    evidence_complete = []
    for case in cases:
        predicted = prediction_map[case.case_id]
        label_correct = predicted.predicted_label == case.gold_label
        if case.gold_label == FactualityLabel.NOT_ENOUGH_INFO:
            complete = True
        else:
            evidence = set(predicted.cited_evidence_ids)
            complete = any(set(group).issubset(evidence) for group in case.gold_evidence_sets)
            evidence_complete.append(complete)
        strict.append(label_correct and complete)
    generic.update(
        {
            "fever_score": sum(strict) / len(strict),
            "complete_evidence_rate": (
                sum(evidence_complete) / len(evidence_complete) if evidence_complete else 1.0
            ),
            "scoring_notice": (
                "FEVER v1 evidence-set strict score plus diagnostic normalized-label and evidence-ID metrics; "
                "use the official scorer before leaderboard submission."
            ),
        }
    )
    return generic
