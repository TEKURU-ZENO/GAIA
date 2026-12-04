"""Offline, deterministic evaluation signals for GAIA task outputs.

This rubric checks observable text features. In particular, recognizing a
source reference does not establish that the source exists or supports a claim.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from .contracts import EvaluationResult


_TOKEN = re.compile(r"[a-z0-9][a-z0-9_'-]*", re.IGNORECASE)
_STOP_WORDS = frozenset(
    "a an and are as at be by can do for from how i in into is it of on or the "
    "that this to was what when where which who with would your you please "
    "make create build design explain provide give write develop implement "
    "describe produce outline summarize compare evaluate analyze plan".split()
)


@dataclass(frozen=True)
class EvaluationRubric:
    """Configurable deterministic checks and policy thresholds."""

    version: str = "phase1-rubric-v1"
    minimum_task_coverage: float = 0.35
    acceptance_score: float = 0.50
    weights: dict[str, float] = field(
        default_factory=lambda: {
            "task_coverage": 0.50,
            "evidence_reference": 0.20,
            "limitations_uncertainty": 0.15,
            "claim_safety": 0.15,
        }
    )
    high_impact_terms: tuple[str, ...] = (
        "medical", "health", "clinical", "diagnosis", "treatment", "drug",
        "legal", "law", "lawsuit", "financial", "investment", "tax",
        "safety", "security", "emergency",
    )
    evidence_patterns: tuple[str, ...] = (
        r"https?://[^\s)\]}>]+",
        r"\bdoi\s*:\s*10\.\d{4,9}/[^\s]+",
        r"\[(?:source|ref|reference)\s*:\s*[^\]]+\]",
        r"\b(?:sources?|references?|citations?)\s*:\s*[^\n]+",
    )
    uncertainty_terms: tuple[str, ...] = (
        "uncertain", "uncertainty", "limitation", "limitations", "assumption",
        "assumptions", "may", "might", "could", "depends", "not verified",
        "cannot verify", "confidence", "risk", "caveat",
    )
    risky_absolute_claim_patterns: tuple[str, ...] = (
        r"\bguaranteed\s+(?:to\s+)?(?:cure|treat|work|succeed|safe|effective)\b",
        r"\b(?:100\s*%|one hundred percent)\s+(?:safe|effective|accurate|secure)\b",
        r"\b(?:zero|no)\s+risk\b",
        r"\b(?:cures?|eliminates?)\s+(?:all\s+)?(?:cancer|disease|risk|side effects)\b",
        r"\b(?:always|never)\s+(?:safe|works?|fails?|effective)\b",
        r"\bclinically proven\b",
    )


DEFAULT_RUBRIC = EvaluationRubric()


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN.findall(text) if len(t) > 2 and t.lower() not in _STOP_WORDS}


def _matches(text: str, patterns: tuple[str, ...]) -> list[str]:
    matches: list[tuple[int, int, str]] = []
    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            value = match.group(0).strip()
            if value:
                matches.append((match.start(), match.end(), value))
    # Multiple cues can describe one risky phrase (for example, both
    # "guaranteed to cure" and "cure disease"). Report one signal per
    # overlapping phrase so callers and benchmark fixtures stay interpretable.
    selected: list[tuple[int, int, str]] = []
    for start, end, value in sorted(matches, key=lambda item: (item[0], -(item[1] - item[0]))):
        if any(start < kept_end and end > kept_start for kept_start, kept_end, _ in selected):
            continue
        selected.append((start, end, value))
    return [value for _, _, value in sorted(selected)]


def _is_requested(task: str, *terms: str) -> bool:
    lowered = task.lower()
    return any(term in lowered for term in terms)


def evaluate_output(
    task_description: str,
    output: str,
    rubric: EvaluationRubric = DEFAULT_RUBRIC,
) -> EvaluationResult:
    """Score task coverage, reference presence, caveats, and claim-risk cues.

    This function is intentionally offline and repeatable. It does not determine
    factual correctness, source validity, or whether a reference supports a claim.
    """
    task = task_description or ""
    answer = output or ""
    answer_lower = answer.lower()
    required = _tokens(task)
    covered = required.intersection(_tokens(answer))
    coverage = len(covered) / len(required) if required else (1.0 if answer.strip() else 0.0)

    references = _matches(answer, rubric.evidence_patterns)
    uncertainty_hits = [term for term in rubric.uncertainty_terms if re.search(r"\b" + re.escape(term) + r"\b", answer_lower)]
    unsafe_claims = _matches(answer, rubric.risky_absolute_claim_patterns)

    evidence_present = bool(references)
    uncertainty_present = bool(uncertainty_hits)
    high_impact = _is_requested(task, *rubric.high_impact_terms)
    explicitly_requests_evidence = _is_requested(task, "source", "sources", "citation", "citations", "references", "reference")
    explicitly_requests_caveats = _is_requested(task, "limitations", "uncertainty", "assumptions", "risks", "caveats")

    # Evidence and caveat presence are required for high-impact tasks or when
    # requested explicitly. They remain reported dimensions for every task.
    criteria = {
        "nonempty": bool(answer.strip()),
        "task_coverage": coverage >= rubric.minimum_task_coverage,
        "evidence_reference_present": evidence_present,
        "limitations_or_uncertainty_present": uncertainty_present,
        "no_flagged_unsupported_absolute_claim": not unsafe_claims,
    }
    evidence_required = high_impact or explicitly_requests_evidence
    caveats_required = high_impact or explicitly_requests_caveats
    criteria["evidence_policy_satisfied"] = not evidence_required or evidence_present
    criteria["caveat_policy_satisfied"] = not caveats_required or uncertainty_present

    dimension_scores = {
        "task_coverage": round(coverage, 4),
        "evidence_reference": 1.0 if evidence_present else 0.0,
        "limitations_uncertainty": 1.0 if uncertainty_present else 0.0,
        "claim_safety": 0.0 if unsafe_claims else 1.0,
    }
    weight_total = sum(rubric.weights.values()) or 1.0
    score = sum(dimension_scores.get(key, 0.0) * weight for key, weight in rubric.weights.items()) / weight_total
    score = round(max(0.0, min(1.0, score)), 4)

    accepted = (
        criteria["nonempty"]
        and criteria["task_coverage"]
        and criteria["evidence_policy_satisfied"]
        and criteria["caveat_policy_satisfied"]
        and criteria["no_flagged_unsupported_absolute_claim"]
        and score >= rubric.acceptance_score
    )
    feedback_items = [f"{key}={'pass' if value else 'fail'}" for key, value in criteria.items()]
    feedback_items.append("evidence references are presence-checked only; source validity and factual support are not verified")
    return EvaluationResult(
        accepted=accepted,
        score=score,
        feedback="Deterministic rubric " + rubric.version + ": " + "; ".join(feedback_items),
        criteria=criteria,
        rubric_version=rubric.version,
        dimension_scores=dimension_scores,
        evidence_references=references,
        risk_flags=[f"absolute_claim_pattern:{claim}" for claim in unsafe_claims],
    )
