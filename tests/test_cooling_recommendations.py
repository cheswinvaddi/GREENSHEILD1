"""Focused tests for cooling-candidate rules and priority handling."""

from __future__ import annotations

import unittest

import numpy as np

from scripts.analysis.cooling_recommendations import (
    COMPONENT_INDEX,
    COMPONENT_NAMES,
    build_candidate_masks,
    distance_to_sources,
    priority_codes,
    priority_for_mask,
)


class CoolingRecommendationTests(unittest.TestCase):
    def test_candidate_masks_require_heat_repeat_built_up_and_indicator_evidence(self) -> None:
        classes = np.array([[4, 4, 5, 4, 5]], dtype=np.uint8)
        frequency = np.array([[2, 1, 3, 3, 2]], dtype=np.uint8)
        land_cover = np.array([[1, 1, 1, 3, 4]], dtype=np.uint8)
        components = np.full((len(COMPONENT_NAMES), 1, 5), 0.5, dtype=np.float32)
        components[COMPONENT_INDEX["low_ndvi"], 0, [0, 1, 2, 3, 4]] = [
            0.7,
            0.7,
            0.8,
            0.7,
            0.9,
        ]
        components[COMPONENT_INDEX["ndbi"], 0, [0, 1, 2, 3, 4]] = [
            0.5,
            0.5,
            0.8,
            0.5,
            0.9,
        ]
        components[COMPONENT_INDEX["low_ndwi"], 0, [0, 1, 2, 3, 4]] = [
            0.5,
            0.5,
            0.8,
            0.2,
            0.9,
        ]
        valid = np.ones((1, 5), dtype=bool)
        near_vegetation = np.array([[False, False, True, False, False]])
        near_focus = np.array([[False, False, False, True, False]])

        masks, focus = build_candidate_masks(
            classes,
            frequency,
            components,
            land_cover,
            valid,
            near_vegetation,
            near_focus,
        )

        np.testing.assert_array_equal(focus, [[True, False, True, True, True]])
        np.testing.assert_array_equal(masks["tree_plantation"], [[True, False, True, False, False]])
        np.testing.assert_array_equal(masks["green_corridor"], [[False, False, True, False, False]])
        np.testing.assert_array_equal(masks["permeable_surfaces"], [[False, False, True, False, False]])
        np.testing.assert_array_equal(
            masks["waterbody_conservation"],
            [[False, False, False, True, False]],
        )
        self.assertFalse(masks["tree_plantation"][0, 4])
        self.assertFalse(masks["permeable_surfaces"][0, 4])

    def test_priority_codes_use_four_date_frequency_and_class_thresholds(self) -> None:
        classes = np.array([[4, 5, 4, 5, 5, 3]], dtype=np.uint8)
        frequency = np.array([[2, 2, 3, 3, 1, 4]], dtype=np.uint8)

        priorities = priority_codes(classes, frequency)

        np.testing.assert_array_equal(priorities, [[3, 2, 2, 1, 0, 0]])
        self.assertEqual(
            priority_for_mask(
                np.array([[True, True, False, False, False, False]]),
                classes,
                frequency,
            ),
            2,
        )

    def test_invalid_input_cells_never_become_recommendation_candidates(self) -> None:
        classes = np.array([[5]], dtype=np.uint8)
        frequency = np.array([[4]], dtype=np.uint8)
        land_cover = np.array([[1]], dtype=np.uint8)
        components = np.ones((len(COMPONENT_NAMES), 1, 1), dtype=np.float32)

        masks, focus = build_candidate_masks(
            classes,
            frequency,
            components,
            land_cover,
            np.array([[False]]),
            np.array([[True]]),
            np.array([[True]]),
        )

        self.assertFalse(focus[0, 0])
        self.assertFalse(masks["tree_plantation"][0, 0])
        self.assertFalse(masks["permeable_surfaces"][0, 0])

    def test_distance_transform_handles_source_cells_and_empty_sources(self) -> None:
        sources = np.zeros((3, 3), dtype=bool)
        sources[1, 1] = True
        distances, indices = distance_to_sources(sources, 30.0, 30.0)

        self.assertIsNotNone(indices)
        self.assertEqual(float(distances[1, 1]), 0.0)
        self.assertAlmostEqual(float(distances[0, 0]), np.sqrt(1800.0), places=5)
        empty_distances, empty_indices = distance_to_sources(
            np.zeros((2, 2), dtype=bool),
            30.0,
            30.0,
        )
        self.assertTrue(np.isinf(empty_distances).all())
        self.assertIsNone(empty_indices)


if __name__ == "__main__":
    unittest.main()
