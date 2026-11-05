import numpy as np
import pandas as pd
import pytest

from agentguard_mcp.evaluation import paired_bootstrap_difference


@pytest.mark.parametrize("seed", [0, 17, 902])
@pytest.mark.parametrize("rows,draws", [(7, 17), (31, 257), (5001, 257)])
def test_bootstrap_preserves_seeded_draws_across_batches(seed, rows, draws, monkeypatch):
    rng = np.random.default_rng(2026)
    left_values = rng.normal(size=rows)
    right_values = rng.normal(size=rows)
    left = pd.DataFrame({"scenario_id": np.arange(rows), "metric": left_values})
    right = pd.DataFrame({"scenario_id": np.arange(rows), "metric": right_values})
    difference = left_values - right_values
    reference_rng = np.random.default_rng(seed)
    samples = np.array(
        [reference_rng.choice(difference, size=rows, replace=True).mean() for _ in range(draws)]
    )
    expected = {
        "mean_difference": float(difference.mean()),
        "ci_lower": float(np.quantile(samples, 0.025)),
        "ci_upper": float(np.quantile(samples, 0.975)),
    }
    quantile = np.quantile

    def verify_draws(values, probability):
        np.testing.assert_array_equal(values, samples)
        return quantile(values, probability)

    monkeypatch.setattr(np, "quantile", verify_draws)
    assert paired_bootstrap_difference(left.iloc[::-1], right, "metric", draws, seed) == expected
