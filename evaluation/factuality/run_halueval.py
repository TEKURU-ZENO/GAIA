"""Run the pinned HaluEval dialogue baseline on a locally obtained dataset."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from .halueval import (
    HALUEVAL_COMMIT,
    HALUEVAL_BLOBS,
    HALUEVAL_RAW_URLS,
    dataset_sha256,
    evaluate_dialogue_pairs,
    load_halueval_pairs,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--task", choices=sorted(HALUEVAL_BLOBS), default="dialogue")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    pairs = load_halueval_pairs(args.data, args.task)
    result = evaluate_dialogue_pairs(pairs, task=args.task, limit=args.limit, seed=args.seed)
    result.update(
        {
            "dataset_name": f"HaluEval {args.task}_data.json",
            "dataset_revision": HALUEVAL_COMMIT,
            "dataset_git_blob": HALUEVAL_BLOBS[args.task],
            "dataset_source": HALUEVAL_RAW_URLS[args.task],
            "dataset_sha256": dataset_sha256(args.data),
            "dataset_license_as_published_by_upstream": "MIT",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
