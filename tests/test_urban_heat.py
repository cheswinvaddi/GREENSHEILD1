"""Focused tests for scene-relative hotspot classification and persistence."""

from __future__ import annotations

import unittest

import numpy as np
from affine import Affine

from scripts.analysis.urban_heat_common import (
    CLASS_NODATA,
    classify_z_scores,
    pearson_correlation,
    persistence_from_masks,
    pixel_area_km2,
)


class UrbanHeatAnalysisTests(unittest.TestCase):
    def test_intensity_thresholds_are_inclusive_and_preserve_invalid_pixels(self) -> None:
        z_scores = np.array([[-0.2, 0.0, 0.999, 1.0, 1.5, 2.0, 3.0]])
        valid = np.array([[True, True, True, True, True, True, False]])

        actual = classify_z_scores(z_scores, valid)

        np.testing.assert_array_equal(
            actual,
            np.array([[1, 2, 2, 3, 4, 5, CLASS_NODATA]], dtype=np.uint8),
        )

    def test_persistence_requires_four_date_validity_and_three_hot_dates(self) -> None:
        hotspots = np.array(
            [
                [[True, True, True, False]],
                [[True, True, True, False]],
                [[True, True, False, True]],
                [[False, True, False, True]],
            ],
            dtype=bool,
        )
        valid = np.ones_like(hotspots)
        valid[3, 0, 2] = False

        frequency, persistent, common_valid = persistence_from_masks(
            hotspots,
            valid,
            minimum_dates=3,
        )

        np.testing.assert_array_equal(
            frequency,
            np.array([[3, 4, CLASS_NODATA, 2]], dtype=np.uint8),
        )
        np.testing.assert_array_equal(
            persistent,
            np.array([[1, 1, CLASS_NODATA, 0]], dtype=np.uint8),
        )
        np.testing.assert_array_equal(common_valid, np.array([[True, True, False, True]]))

    def test_projected_pixel_area_uses_affine_determinant(self) -> None:
        self.assertAlmostEqual(
            pixel_area_km2(Affine(30, 0, 0, 0, -30, 0)),
            0.0009,
        )

    def test_correlation_uses_only_valid_finite_pairs(self) -> None:
        coefficient, sample_count = pearson_correlation(
            np.array([1.0, 2.0, 3.0, np.nan]),
            np.array([2.0, 4.0, 6.0, 8.0]),
            np.array([True, True, True, True]),
        )
        self.assertAlmostEqual(coefficient, 1.0)
        self.assertEqual(sample_count, 3)

    def test_correlation_rejects_constant_inputs(self) -> None:
        with self.assertRaises(ValueError):
            pearson_correlation(
                np.array([1.0, 1.0]),
                np.array([2.0, 3.0]),
                np.array([True, True]),
            )


if __name__ == "__main__":
    unittest.main()
