# Phase 1 deterministic output evaluation

`gaia_core.evaluation.evaluate_output` runs offline and is deterministic for the same task, output and rubric version. The default rubric (`phase1-rubric-v1`) reports four weighted dimensions:

| Dimension | Weight | Signal |
| --- | ---: | --- |
| Task coverage | 0.50 | Fraction of salient task tokens also present in the output, after a fixed stop-word filter. |
| Evidence reference | 0.20 | Presence of a URL, DOI, labeled source/reference/citation, or `[source:…]` reference. |
| Limitations / uncertainty | 0.15 | Presence of a configured uncertainty or caveat cue. |
| Claim safety | 0.15 | Penalty for a small, explicit set of risky absolute-claim patterns. |

Acceptance also requires nonempty output and at least 0.35 task-token coverage. Evidence is mandatory when a task requests sources/citations/references or contains a configured high-impact topic. A caveat is mandatory for high-impact topics or when requested. A flagged risky absolute claim rejects the output. These lexical signals are intentionally inspectable and may produce false positives or miss paraphrases; they are not semantic verification.

The rubric version, per-dimension scores, individual criteria, recognized references and risk flags are included in `EvaluationResult` and therefore in the persisted task evaluation. `EvaluationRubric` permits explicit configuration of thresholds, weights and phrase lists.

## Interpretation boundary

Recognizing a reference only means the output contains a reference-shaped string. GAIA does not fetch or validate it and does not determine whether it supports the associated statement. The evaluator does not establish factual accuracy, reasoning quality, safety, or domain correctness. Its score is a deterministic process signal for acceptance and regression checks, not a truth probability or scientific benchmark score.

## Fixture suite

`evaluation/benchmarks/phase1_rubric_cases.json` is a small synthetic behavior suite covering task relevance, evidence presence, high-impact policy, caveats, and risky absolute claims. Its `.invalid` URLs are deliberately non-resolving examples. The fixture suite documents expected rubric behavior; it is not an external benchmark or evidence of general intelligence. Tests are in `tests/test_evaluation_rubric.py`.
