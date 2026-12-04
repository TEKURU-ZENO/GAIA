"""Measure the local GAIA world tick path at increasing population sizes.

This is a repeatable single-process SQLite benchmark, not a multi-node load
test. It reports repeated tick latency and throughput. Allocation tracing is
opt-in because it materially changes timings.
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


def run_scale_benchmark(populations: list[int], ticks: int = 3, repeats: int = 3,
                        trace_allocations: bool = False) -> dict:
    if not populations or any(size < 1 or size > 5000 for size in populations):
        raise ValueError("populations must be between 1 and 5000")
    if ticks < 1:
        raise ValueError("ticks must be positive")
    if repeats < 1 or repeats > 100:
        raise ValueError("repeats must be between 1 and 100")

    results = []
    for size in populations:
        all_latencies = []
        setup_times = []
        peaks = []
        event_counts = []
        for repetition in range(repeats):
            with tempfile.TemporaryDirectory(prefix="gaia-scale-") as temp:
                engine = WorldEngine(Path(temp) / "world.db")
                definition = WorldDefinition(name=f"scale-{size}-{repetition}", population_size=size, seed=1729)
                if trace_allocations:
                    tracemalloc.start()
                setup_started = time.perf_counter()
                definition, _ = engine.create(definition)
                engine.lifecycle(definition.id, "running")
                setup_times.append(time.perf_counter() - setup_started)
                for index in range(ticks):
                    started = time.perf_counter()
                    engine.tick(definition.id, expected_tick=index,
                                idempotency_key=f"scale-{size}-{repetition}-{index}")
                    all_latencies.append(time.perf_counter() - started)
                if trace_allocations:
                    _, peak_bytes = tracemalloc.get_traced_memory()
                    peaks.append(peak_bytes)
                    tracemalloc.stop()
                event_counts.append(len(engine.events(definition.id, 0)))
        sorted_latencies = sorted(all_latencies)
        total_actions = size * ticks * repeats
        results.append(
            {
                "population": size,
                "repeats": repeats,
                "ticks_per_repeat": ticks,
                "setup_seconds_per_repeat": setup_times,
                "tick_latency_seconds": all_latencies,
                "tick_latency_p50_seconds": statistics.median(all_latencies),
                "tick_latency_p95_seconds": sorted_latencies[min(len(sorted_latencies) - 1, int(len(sorted_latencies) * 0.95))],
                "agent_actions_per_second": total_actions / sum(all_latencies),
                "python_tracemalloc_peak_bytes_max": max(peaks) if peaks else None,
                "event_count_after_each_repeat": event_counts,
            }
        )
    return {
        "benchmark": "gaia-local-world-tick-scale-v1",
        "storage": "SQLite local file",
        "execution": "single process, fresh SQLite world per repeat, serial execution",
        "ticks_per_population": ticks,
        "repeats_per_population": repeats,
        "allocation_tracing_enabled": trace_allocations,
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
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--trace-allocations", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    result = run_scale_benchmark(args.populations, args.ticks, args.repeats, args.trace_allocations)
    encoded = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
