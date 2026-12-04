"""Measure the local GAIA world tick path at increasing population sizes.

This is a repeatable single-process SQLite benchmark, not a multi-node load
test. It reports setup time, tick latency, action throughput and Python heap
peak so the tested operating envelope is explicit.
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
import tracemalloc
from pathlib import Path

from simulation.contracts import WorldDefinition
from simulation.engine import WorldEngine


def run_scale_benchmark(populations: list[int], ticks: int = 3) -> dict:
    if not populations or any(size < 1 or size > 5000 for size in populations):
        raise ValueError("populations must be between 1 and 5000")
    if ticks < 1:
        raise ValueError("ticks must be positive")

    results = []
    for size in populations:
        with tempfile.TemporaryDirectory(prefix="gaia-scale-") as temp:
            engine = WorldEngine(Path(temp) / "world.db")
            definition = WorldDefinition(name=f"scale-{size}", population_size=size, seed=1729)
            tracemalloc.start()
            setup_started = time.perf_counter()
            definition, _ = engine.create(definition)
            engine.lifecycle(definition.id, "running")
            setup_seconds = time.perf_counter() - setup_started
            latencies = []
            for index in range(ticks):
                started = time.perf_counter()
                engine.tick(definition.id, expected_tick=index, idempotency_key=f"scale-{size}-{index}")
                latencies.append(time.perf_counter() - started)
            _, peak_bytes = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            total_actions = size * ticks
            results.append(
                {
                    "population": size,
                    "ticks": ticks,
                    "setup_seconds": setup_seconds,
                    "tick_latency_seconds": latencies,
                    "tick_latency_p50_seconds": statistics.median(latencies),
                    "tick_latency_p95_seconds": sorted(latencies)[min(len(latencies) - 1, int(len(latencies) * 0.95))],
                    "agent_actions_per_second": total_actions / sum(latencies),
                    "python_tracemalloc_peak_bytes": peak_bytes,
                    "event_count_after_run": len(engine.events(definition.id, 0)),
                }
            )
    return {
        "benchmark": "gaia-local-world-tick-scale-v1",
        "storage": "SQLite local file",
        "execution": "single process, one world per population size",
        "ticks_per_population": ticks,
        "results": results,
        "interpretation_limit": (
            "Not a multi-process, multi-node, PostgreSQL, cloud, or production load test. "
            "Python heap excludes native allocator and database page-cache memory."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--populations", type=int, nargs="+", default=[10, 100, 500, 1000])
    parser.add_argument("--ticks", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    result = run_scale_benchmark(args.populations, args.ticks)
    encoded = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
