from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest

from research import (
    ExperimentBudget,
    ExperimentEvent,
    ExperimentManifest,
    ExperimentRegistry,
    ExperimentResult,
)
from research.registry import (
    ExperimentConflict,
    ExperimentNotFound,
    manifest_digest,
)
from security.tenant_storage import tenant_scope


def make_manifest(**overrides):
    values = {
        "experiment_id": UUID("12345678-1234-5678-1234-567812345678"),
        "title": "Memory and cooperation ablation",
        "research_question": "Does persistent memory improve held-out group reward?",
        "component_versions": {
            "agent": "git:abc123",
            "provider": "local-policy-v1",
            "prompt": "none-v1",
            "memory": "on-v1",
            "environment": "resource-world-v1",
            "evolution": "fixed-v1",
            "dataset": "worlds-v1",
            "harness": "score-v1",
        },
        "dataset_revisions": {"worlds": "sha256:dataset-v1"},
        "seeds": (1, 2, 3),
        "held_out_seeds": (101, 102),
        "budget": ExperimentBudget(
            max_episodes=100,
            max_steps_per_episode=50,
            max_model_calls=0,
            wall_clock_seconds=600,
            compute_budget_usd=0,
        ),
        "parameters": {"population": 8, "memory_enabled": True},
        "metric_definitions": {"group_reward": "mean total reward per episode"},
        "comparison_groups": ("independent", "memory_social"),
        "preregistered_hypotheses": ("memory_social improves group_reward",),
        "created_at": datetime(2026, 12, 5, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return ExperimentManifest(**values)


def test_digest_is_stable_for_same_design_and_changes_with_scientific_config():
    original = make_manifest()
    another_registration = make_manifest(
        experiment_id=uuid4(),
        created_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    changed_agent = make_manifest(
        component_versions={**original.component_versions, "agent": "git:def456"}
    )

    assert manifest_digest(original) == manifest_digest(another_registration)
    assert manifest_digest(original) != manifest_digest(changed_agent)


def test_manifest_requires_disjoint_unique_seed_sets_and_pinned_versions():
    with pytest.raises(ValueError, match="must not overlap"):
        make_manifest(held_out_seeds=(3, 101))
    with pytest.raises(ValueError, match="Missing pinned component versions"):
        make_manifest(component_versions={"agent": "git:abc123"})
    with pytest.raises(ValueError, match="unique"):
        make_manifest(seeds=(1, 1))


def test_registration_is_immutable_idempotent_and_paginatable(tmp_path):
    registry = ExperimentRegistry(tmp_path / "registry.db")
    first = registry.create(make_manifest())
    same_id_same_manifest = registry.create(make_manifest())

    assert first.config_digest == same_id_same_manifest.config_digest
    assert registry.get(first.manifest.experiment_id) == first
    assert registry.list(limit=1) == [first]
    assert registry.list(limit=1, offset=1) == []
    with pytest.raises(ExperimentConflict, match="different manifest"):
        registry.create(make_manifest(title="Changed after preregistration"))
    with pytest.raises((TypeError, ValueError)):
        first.manifest.title = "Mutable"


def test_result_requires_preregistered_config_seed_group_split_and_metrics(tmp_path):
    registry = ExperimentRegistry(tmp_path / "registry.db")
    registered = registry.create(make_manifest())
    result = ExperimentResult(
        experiment_id=registered.manifest.experiment_id,
        config_digest=registered.config_digest,
        group="memory_social",
        seed=101,
        split="test",
        metrics={"group_reward": 1.25},
        sample_count=10,
    )

    assert registry.record_result(result) == result
    assert registry.results(registered.manifest.experiment_id) == [result]
    assert registry.record_result(result) == result
    with pytest.raises(ExperimentConflict, match="held-out seed"):
        registry.record_result(result.model_copy(update={"seed": 1}))
    with pytest.raises(ExperimentConflict, match="metric"):
        registry.record_result(result.model_copy(update={"metrics": {"invented": 2.0}}))
    with pytest.raises(ExperimentConflict, match="different data"):
        registry.record_result(result.model_copy(update={"metrics": {"group_reward": 2.0}}))


def test_events_are_append_only_and_digest_bound(tmp_path):
    registry = ExperimentRegistry(tmp_path / "registry.db")
    registered = registry.create(make_manifest())
    event_id = uuid4()
    started = ExperimentEvent(
        event_id=event_id,
        experiment_id=registered.manifest.experiment_id,
        config_digest=registered.config_digest,
        kind="started",
        detail={"worker": "worker-a"},
    )
    completed = ExperimentEvent(
        experiment_id=registered.manifest.experiment_id,
        config_digest=registered.config_digest,
        kind="completed",
        detail={"result_count": 2},
    )

    registry.append_event(started)
    registry.append_event(completed)
    assert registry.events(registered.manifest.experiment_id) == [started, completed]
    with pytest.raises(ExperimentConflict, match="different data"):
        registry.append_event(started.model_copy(update={"detail": {"worker": "worker-b"}}))
    with pytest.raises(ExperimentConflict, match="digest"):
        registry.append_event(completed.model_copy(update={"config_digest": "0" * 64}))


def test_default_storage_is_tenant_routed_and_records_are_not_cross_visible(tmp_path, monkeypatch):
    monkeypatch.setenv("GAIA_RESEARCH_DB_PATH", str(tmp_path / "research.db"))
    monkeypatch.setenv("GAIA_API_KEYS", "token-a:tenant-a,token-b:tenant-b")
    registry = ExperimentRegistry()
    manifest = make_manifest()
    with tenant_scope("tenant-a"):
        registered = registry.create(manifest)
        assert registry.get(manifest.experiment_id) == registered
    with tenant_scope("tenant-b"):
        assert registry.list() == []
        with pytest.raises(ExperimentNotFound):
            registry.get(manifest.experiment_id)

