import pytest

pytest.importorskip("torch")
pytest.importorskip("mpe2")

from experiments.gaia_marl_01.run_study import GROUPS, _bootstrap_comparisons, build_manifest


def test_preregistered_manifest_freezes_disjoint_splits_and_primary_outcome():
    manifest = build_manifest("test-revision", episodes=135, output=__import__("pathlib").Path("results.json"))
    assert len(manifest.seeds) == 5
    assert len(manifest.validation_seeds) == 10
    assert len(manifest.held_out_seeds) == 20
    assert not set(manifest.seeds) & set(manifest.validation_seeds)
    assert "primary_outcome" in manifest.parameters
    assert len(manifest.environment_identities) == 4


def test_analysis_pairs_every_group_on_same_seed_population_and_holm_corrects_n4():
    rows = []
    for train_seed in (11, 23, 37, 41, 53):
        for environment_seed in (100000, 100001):
            for agent_count in (3, 4):
                for index, group in enumerate(GROUPS.values()):
                    rows.append({
                        "group": group,
                        "training_seed": train_seed,
                        "environment_seed": environment_seed,
                        "agent_count": agent_count,
                        "status": "completed",
                        "metrics": {"mean_team_return": float(index)},
                    })
    report = _bootstrap_comparisons(rows, resamples=200)
    assert "N4:F-E" in report["comparisons"]
    assert report["comparisons"]["N4:F-E"]["n_paired_episodes"] == 10
    assert len(report["holm_adjusted_p_values"]) == 6
