"""Focused tests for normalization, weighted overlay, and category thresholds."""

from __future__ import annotations

import unittest

import numpy as np

from scripts.analysis.heat_susceptibility import (
    CLASS_NODATA,
    INDEX_WEIGHTS,
    classify_susceptibility,
    percentile_rank,
    robust_normalize,
    weighted_overlay,
)


class HeatSusceptibilityTests(unittest.TestCase):
    def test_percentile_ranks_preserve_ties_and_invalid_cells(self) -> None:
        values = np.array([[10.0, 10.0, 20.0, 30.0]])
        valid = np.array([[True, True, True, False]])

        ranks = percentile_rank(values, valid)

        np.testing.assert_allclose(ranks[0, :3], [2 / 3, 2 / 3, 1.0])
        self.assertTrue(np.isnan(ranks[0, 3]))

    def test_robust_normalization_clips_extremes_and_can_invert(self) -> None:
        values = np.array([[-100.0, 0.0, 50.0, 100.0, 200.0]])
        valid = np.ones_like(values, dtype=bool)

        normalized, limits = robust_normalize(
            values,
            valid,
            low_percentile=25,
            high_percentile=75,
        )
        inverted, _ = robust_normalize(
            values,
            valid,
            low_percentile=25,
            high_percentile=75,
            invert=True,
        )

        np.testing.assert_allclose(normalized, [[0.0, 0.0, 0.5, 1.0, 1.0]])
        np.testing.assert_allclose(inverted, 1.0 - normalized)
        self.assertEqual(limits["valid_pixels"], 5)

    def test_equal_width_categories_handle_exact_boundaries_and_nodata(self) -> None:
        score = np.array([[0.0, 0.199, 0.2, 0.4, 0.6, 0.8, 1.0, np.nan]])
        valid = np.array([[True, True, True, True, True, True, True, False]])

        classes = classify_susceptibility(score, valid)

        np.testing.assert_array_equal(
            classes,
            np.array([[1, 1, 2, 3, 4, 5, 5, CLASS_NODATA]], dtype=np.uint8),
        )

    def test_weighted_overlay_matches_named_indicator_weights(self) -> None:
        components = np.ones((len(INDEX_WEIGHTS), 2, 2), dtype=np.float32) * 0.5
        valid = np.array([[True, False], [True, True]])

        result = weighted_overlay(components, valid)

        np.testing.assert_allclose(result[valid], 0.5)
        self.assertTrue(np.isnan(result[0, 1]))

    def test_weighted_overlay_rejects_non_normalized_weights(self) -> None:
        components = np.zeros((2, 1, 1), dtype=np.float32)
        with self.assertRaises(ValueError):
            weighted_overlay(
                components,
                np.ones((1, 1), dtype=bool),
                {"a": 0.4, "b": 0.4},
            )


if __name__ == "__main__":
    unittest.main()
