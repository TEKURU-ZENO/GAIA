"""Run a two-process PostgreSQL world-tick idempotency drill."""

from __future__ import annotations

import json
import multiprocessing
import os
from uuid import UUID

from security.tenant_storage import tenant_scope
from simulation.contracts import WorldDefinition
from simulation.engine import WorldEngine


def _tick_worker(database_url: str, world_id: str, queue) -> None:
    os.environ["GAIA_DATABASE_URL"] = database_url
    os.environ["GAIA_API_KEYS"] = ""
    try:
        state, _, _ = WorldEngine().tick(
            UUID(world_id), expected_tick=0, idempotency_key="pg-process-race-0"
        )
        queue.put({"outcome": "completed", "tick": state.tick})
    except ValueError as exc:
        queue.put({"outcome": "rejected_in_progress", "message": str(exc)})
    except Exception as exc:  # propagate child failures through the parent report
        queue.put({"outcome": "error", "message": f"{type(exc).__name__}: {exc}"})


def run_postgres_tick_race(database_url: str) -> dict:
    if not database_url:
        raise ValueError("A PostgreSQL connection URL is required")
    os.environ["GAIA_DATABASE_URL"] = database_url
    os.environ["GAIA_API_KEYS"] = ""
    with tenant_scope("research-pg-race"):
        engine = WorldEngine()
        definition, _ = engine.create(WorldDefinition(name="two-process-tick-race", population_size=8))
        engine.lifecycle(definition.id, "running")

    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    workers = [
        context.Process(target=_tick_worker, args=(database_url, str(definition.id), queue))
        for _ in range(2)
    ]
    for worker in workers:
        worker.start()
    outcomes = [queue.get(timeout=90) for _ in workers]
    for worker in workers:
        worker.join(timeout=90)
        if worker.is_alive():
            worker.terminate()
            worker.join()
        if worker.exitcode != 0:
            raise RuntimeError(f"PostgreSQL tick worker exited with status {worker.exitcode}")
    if any(item["outcome"] == "error" for item in outcomes):
        raise RuntimeError(f"PostgreSQL tick race failed: {outcomes}")

    # A contender may observe the active lease and return a conflict. Retrying
    # after both workers exit must replay the already committed result.
    with tenant_scope("research-pg-race"):
        state, _, _ = WorldEngine().tick(
            definition.id, expected_tick=0, idempotency_key="pg-process-race-0"
        )
        engine = WorldEngine()
        with engine.db() as db:
            completed = db.execute(
                "SELECT COUNT(*) FROM world_tick_resolutions WHERE world_id=? AND status=?",
                (str(definition.id), "completed"),
            ).fetchone()[0]
            advanced = db.execute("SELECT state FROM worlds WHERE id=?", (str(definition.id),)).fetchone()[0]
        if state.tick != 1 or completed != 1 or json.loads(advanced)["tick"] != 1:
            raise RuntimeError("Two PostgreSQL processes did not commit exactly one world tick")
        event_count = len([event for event in engine.events(definition.id) if event.kind == "tick.completed"])
    if event_count != 1:
        raise RuntimeError(f"Expected one tick.completed event, found {event_count}")
    return {
        "drill": "gaia-postgres-two-process-tick-race-v1",
        "workers": 2,
        "outcomes": outcomes,
        "world_tick_after_retry": state.tick,
        "completed_resolution_rows": completed,
        "tick_completed_events": event_count,
        "result": "passed",
    }


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("GAIA_DATABASE_URL"))
    args = parser.parse_args()
    print(json.dumps(run_postgres_tick_race(args.database_url), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
