"""Focused tests for the WorldCover class mapping and spatial block grouping."""

from __future__ import annotations

import unittest

import numpy as np
from affine import Affine

from scripts.ml.landcover_common import reclassify_worldcover, spatial_block_ids


class LandCoverPreparationTests(unittest.TestCase):
    def test_worldcover_codes_map_to_the_five_project_classes(self) -> None:
        source = np.array(
            [50, 10, 20, 30, 90, 95, 100, 80, 60, 40, 0, 70],
            dtype=np.uint8,
        )
        actual = reclassify_worldcover(source)
        expected = np.array(
            [1, 2, 2, 2, 2, 2, 2, 3, 4, 5, 0, 0],
            dtype=np.uint8,
        )
        np.testing.assert_array_equal(actual, expected)

    def test_pixels_in_one_projected_block_share_a_group(self) -> None:
        transform = Affine(20, 0, 0, 0, -20, 100)
        rows = np.array([0, 0, 0])
        cols = np.array([0, 1, 2])
        groups = spatial_block_ids(transform, rows, cols, block_size_m=40)
        self.assertEqual(groups[0], groups[1])
        self.assertNotEqual(groups[1], groups[2])

    def test_spatial_block_size_must_be_positive(self) -> None:
        with self.assertRaises(ValueError):
            spatial_block_ids(
                Affine.identity(),
                np.array([0]),
                np.array([0]),
                block_size_m=0,
            )


if __name__ == "__main__":
    unittest.main()
