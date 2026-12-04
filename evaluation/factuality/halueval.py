"""Reproducible lexical-support baseline for HaluEval's dialogue split.

The benchmark provides paired correct and hallucinated responses grounded in
the same context. This baseline identifies the lower content-word overlap as
the hallucinated response. It is an intentionally simple retrieval baseline,
not a trained fact checker or a factuality certificate.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
import re
from typing import Any, Iterable


HALUEVAL_REPOSITORY = "https://github.com/RUCAIBox/HaluEval"
HALUEVAL_COMMIT = "b7253db3cdaa0ab2c382f92b26b390109174f77e"
HALUEVAL_BLOBS = {
    "qa": "981d8944c2a74937a9556d50dd12ffb493d95c27",
    "dialogue": "271c2e99c1eee5f87d45cd7470ab8fc7393ea98f",
    "summarization": "15b0622c60d1991e2742bf1beac50c24f45c2717",
}
HALUEVAL_RAW_URLS = {
    task: f"https://raw.githubusercontent.com/RUCAIBox/HaluEval/{HALUEVAL_COMMIT}/data/{task}_data.json"
    for task in HALUEVAL_BLOBS
}
_TASK_FIELDS = {
    "qa": (("knowledge", "question"), "right_answer", "hallucinated_answer"),
    "dialogue": (("knowledge", "dialogue_history"), "right_response", "hallucinated_response"),
    "summarization": (("document",), "right_summary", "hallucinated_summary"),
}
_TOKEN = re.compile(r"[a-z0-9]+", re.IGNORECASE)
_STOP = frozenset(
    "a an and are as at be been being by can could did do does for from had has have "
    "he her hers him his how i if in into is it its may might of on or our she should "
    "that the their them then there these they this those to was we were what when "
    "where which who will with would you your".split()
)


@dataclass(frozen=True)
class DialoguePair:
    context: str
    right_response: str
    hallucinated_response: str
    row_id: str


def dataset_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_halueval_pairs(path: str | Path, task: str = "dialogue") -> list[DialoguePair]:
    """Load one official HaluEval task JSONL split without modifying it."""

    if task not in _TASK_FIELDS:
        raise ValueError(f"Unsupported HaluEval task: {task}")
    context_fields, right_field, hallucinated_field = _TASK_FIELDS[task]

    text = Path(path).read_text(encoding="utf-8")
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        # The upstream file is JSON Lines despite the .json suffix.
        raw = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise ValueError("HaluEval dataset must be a JSON object or array")
    pairs: list[DialoguePair] = []
    for index, row in enumerate(raw):
        if not isinstance(row, dict):
            raise ValueError(f"HaluEval row {index} must be an object")
        context = "\n".join(str(row.get(key) or "") for key in context_fields if row.get(key))
        right = str(row.get(right_field) or "").strip()
        hallucinated = str(row.get(hallucinated_field) or "").strip()
        if not context or not right or not hallucinated:
            raise ValueError(f"HaluEval row {index} is missing context or a response")
        pairs.append(DialoguePair(context, right, hallucinated, str(row.get("id", index))))
    return pairs


def load_dialogue_pairs(path: str | Path) -> list[DialoguePair]:
    """Backwards-compatible dialogue-specific adapter."""

    return load_halueval_pairs(path, "dialogue")


def _content_counts(text: str) -> Counter[str]:
    return Counter(token for token in _TOKEN.findall(text.lower()) if len(token) > 2 and token not in _STOP)


def lexical_support(response: str, context: str) -> float:
    """Return fraction of response content-token mass found in context."""

    candidate = _content_counts(response)
    if not candidate:
        return 0.0
    grounded = _content_counts(context)
    matched = sum(min(count, grounded[token]) for token, count in candidate.items())
    return matched / sum(candidate.values())


def _bootstrap_interval(values: list[float], seed: int, samples: int = 2000) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    rng = random.Random(seed)
    size = len(values)
    means = sorted(sum(values[rng.randrange(size)] for _ in range(size)) / size for _ in range(samples))
    return means[int(samples * 0.025)], means[min(samples - 1, int(samples * 0.975))]


def evaluate_dialogue_pairs(
    pairs: Iterable[DialoguePair], *, task: str = "dialogue", limit: int | None = None, seed: int = 2026
) -> dict[str, Any]:
    """Score the predeclared pairwise lower-context-overlap baseline.

    A tie receives half credit; it is also reported separately. If a limit is
    supplied, examples are sampled once with the declared seed before scoring.
    """

    rows = list(pairs)
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be positive")
        if limit < len(rows):
            rows = random.Random(seed).sample(rows, limit)
    if not rows:
        raise ValueError("HaluEval benchmark selection is empty")

    outcomes: list[float] = []
    right_support: list[float] = []
    hallucinated_support: list[float] = []
    ties = 0
    for row in rows:
        right = lexical_support(row.right_response, row.context)
        hallucinated = lexical_support(row.hallucinated_response, row.context)
        right_support.append(right)
        hallucinated_support.append(hallucinated)
        if right == hallucinated:
            ties += 1
            outcomes.append(0.5)
        else:
            outcomes.append(1.0 if hallucinated < right else 0.0)

    lower, upper = _bootstrap_interval(outcomes, seed)
    decisive = len(outcomes) - ties
    return {
        "benchmark": f"HaluEval-{task}-pairwise-context-support",
        "benchmark_version": "official-repository-commit:" + HALUEVAL_COMMIT,
        "task": "select the hallucinated response from one correct/hallucinated pair",
        "baseline": "lower content-token overlap with provided knowledge and dialogue context; no training",
        "n": len(rows),
        "seed": seed,
        "pairwise_accuracy_with_ties_half_credit": sum(outcomes) / len(outcomes),
        "bootstrap_95pct_percentile_ci": [lower, upper],
        "decisive_accuracy": (
            sum(value for value in outcomes if value != 0.5) / decisive if decisive else None
        ),
        "tie_count": ties,
        "mean_right_context_overlap": sum(right_support) / len(right_support),
        "mean_hallucinated_context_overlap": sum(hallucinated_support) / len(hallucinated_support),
        "random_pairwise_baseline": 0.5,
        "interpretation_limit": (
            "This evaluates a lexical-support baseline on one external recognition benchmark; "
            "it does not score GAIA-generated answers, verify world facts, or establish broad factuality."
        ),
    }
