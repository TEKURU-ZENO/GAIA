# External factuality benchmark: HaluEval

This adapter evaluates an intentionally simple, untrained baseline on the official HaluEval QA, dialogue, and summarization splits. It scores each response by content-token overlap with the provided knowledge/document and task context, then selects the lower-overlap response as the hallucinated one. Ties receive half credit. A seeded bootstrap interval describes sampling variability for the selected dataset rows.

The adapter pins upstream repository commit `b7253db3cdaa0ab2c382f92b26b390109174f77e`; task blob IDs are declared in `halueval.py`. Download each desired split from its pinned raw URL below; do not commit the datasets. Store them under ignored `.gaia/research_data/`. The upstream project describes this release under the MIT license. The source repository and benchmark paper are linked below.

```powershell
New-Item -ItemType Directory -Force .gaia/research_data | Out-Null
Invoke-WebRequest -Uri https://raw.githubusercontent.com/RUCAIBox/HaluEval/b7253db3cdaa0ab2c382f92b26b390109174f77e/data/qa_data.json -OutFile .gaia/research_data/halueval_qa.json
Invoke-WebRequest -Uri https://raw.githubusercontent.com/RUCAIBox/HaluEval/b7253db3cdaa0ab2c382f92b26b390109174f77e/data/dialogue_data.json -OutFile .gaia/research_data/halueval_dialogue.json
Invoke-WebRequest -Uri https://raw.githubusercontent.com/RUCAIBox/HaluEval/b7253db3cdaa0ab2c382f92b26b390109174f77e/data/summarization_data.json -OutFile .gaia/research_data/halueval_summarization.json
python -m evaluation.factuality.run_halueval --task qa --data .gaia/research_data/halueval_qa.json --seed 2026 --output .gaia/research_results/halueval_qa.json
python -m evaluation.factuality.run_halueval --task dialogue --data .gaia/research_data/halueval_dialogue.json --seed 2026 --output .gaia/research_results/halueval_dialogue.json
python -m evaluation.factuality.run_halueval --task summarization --data .gaia/research_data/halueval_summarization.json --seed 2026 --output .gaia/research_results/halueval_summarization.json
```

The output includes task, source commit, upstream Git blob, downloaded-file SHA-256, example count, score, tie count, and a 95% percentile bootstrap interval. Preserve it with the registry manifest/result. These tasks evaluate hallucination recognition in published, paired responses. They do not run GAIA's generator, establish the truth of arbitrary facts, or justify a general factuality claim. The upstream dataset fields and sizes are described in the [official HaluEval repository](https://github.com/RUCAIBox/HaluEval) and [EMNLP 2023 paper](https://aclanthology.org/2023.emnlp-main.397/).
