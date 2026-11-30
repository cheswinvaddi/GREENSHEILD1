"""Screen evidence-backed urban cooling recommendations for GHMC."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import BoundaryNorm, ListedColormap
from mpl_toolkits.axes_grid1.anchored_artists import AnchoredSizeBar
from rasterio.enums import Resampling
from rasterio.features import geometry_mask, rasterize, shapes
from rasterio.warp import reproject
from scipy.ndimage import distance_transform_edt
from shapely.geometry import shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.analysis.urban_heat_common import (  # noqa: E402
    BOUNDARY_PATH,
    CLASS_NODATA,
    EXPECTED_CRS,
    FLOAT_NODATA,
    LAND_COVER_NAMES,
    load_projected_boundary,
    pixel_area_km2,
    write_csv,
    write_json,
    write_raster,
    write_text,
)

SUSCEPTIBILITY_DIR = ROOT / "data/processed/heat_susceptibility"
URBAN_HEAT_DIR = ROOT / "data/processed/urban_heat"
LAND_COVER_PATH = ROOT / "data/processed/land_cover/land_cover_2025-05-07.tif"
WARD_BOUNDARY_PATH = ROOT / "data/raw/boundaries/ghmc-wards.geojson"
OUTPUT_DIR = ROOT / "data/processed/cooling_recommendations"
VISUALIZATION_PATH = ROOT / "data/processed/visualizations/intervention_priority_map.png"
REPORT_PATH = ROOT / "docs/COOLING_RECOMMENDATIONS.md"

SCORE_PATH = SUSCEPTIBILITY_DIR / "susceptibility_score.tif"
CLASS_PATH = SUSCEPTIBILITY_DIR / "susceptibility_class.tif"
COMPONENTS_PATH = SUSCEPTIBILITY_DIR / "susceptibility_components.tif"
FREQUENCY_PATH = URBAN_HEAT_DIR / "hotspot_persistence_frequency.tif"

COMPONENT_NAMES = (
    "lst_percentile",
    "low_ndvi",
    "ndbi",
    "low_ndwi",
    "land_cover",
    "hotspot_frequency",
)
COMPONENT_INDEX = {name: index for index, name in enumerate(COMPONENT_NAMES)}

HIGH_CLASSES = (4, 5)
MIN_HOTSPOT_FREQUENCY = 2
PROXIMITY_METERS = 300.0
LOW_VEGETATION_RISK_THRESHOLD = 0.65
BUILT_SURFACE_RISK_THRESHOLD = 0.65
LOW_MOISTURE_RISK_THRESHOLD = 0.65
WATER_NDWI_RISK_MAX = 0.35

PRIORITY_LABELS = {
    1: "P1 — highest screening priority",
    2: "P2 — elevated screening priority",
    3: "P3 — further assessment",
}
PRIORITY_COLORS = ("#c62828", "#f28e2b", "#f6d55c")
INTERVENTION_LABELS = {
    "tree_plantation": "Tree plantation",
    "green_corridor": "Green corridors",
    "permeable_surfaces": "Permeable surfaces",
    "waterbody_conservation": "Waterbody conservation",
    "urban_parks": "Urban parks",
    "green_roofs": "Green roofs",
    "cool_roofs": "Cool roofs",
}
RASTER_INTERVENTIONS = (
    "tree_plantation",
    "green_corridor",
    "permeable_surfaces",
    "waterbody_conservation",
)


def build_candidate_masks(
    classes: np.ndarray,
    frequency: np.ndarray,
    components: np.ndarray,
    land_cover: np.ndarray,
    valid: np.ndarray,
    near_vegetation: np.ndarray,
    near_heat_focus: np.ndarray,
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Apply the documented screening rules without treating pixels as available land."""
    if classes.shape != valid.shape or frequency.shape != valid.shape:
        raise ValueError("Class, frequency, and validity arrays must have matching shapes.")
    if land_cover.shape != valid.shape or near_vegetation.shape != valid.shape:
        raise ValueError("Land-cover and vegetation-proximity arrays must match validity.")
    if near_heat_focus.shape != valid.shape:
        raise ValueError("Heat-focus proximity array must match validity.")
    if components.shape != (len(COMPONENT_NAMES), *valid.shape):
        raise ValueError("Component stack must have the expected six bands and raster shape.")

    low_ndvi = components[COMPONENT_INDEX["low_ndvi"]]
    ndbi = components[COMPONENT_INDEX["ndbi"]]
    low_ndwi = components[COMPONENT_INDEX["low_ndwi"]]
    focus = valid & np.isin(classes, HIGH_CLASSES) & (
        frequency >= MIN_HOTSPOT_FREQUENCY
    )
    built_up = valid & (land_cover == 1)
    low_vegetation_built_up = (
        focus
        & built_up
        & (low_ndvi >= LOW_VEGETATION_RISK_THRESHOLD)
    )
    roof_screen = (
        low_vegetation_built_up
        & (ndbi >= BUILT_SURFACE_RISK_THRESHOLD)
    )
    masks = {
        "tree_plantation": low_vegetation_built_up,
        "green_corridor": low_vegetation_built_up & near_vegetation,
        "permeable_surfaces": (
            focus
            & built_up
            & (ndbi >= BUILT_SURFACE_RISK_THRESHOLD)
            & (low_ndwi >= LOW_MOISTURE_RISK_THRESHOLD)
        ),
        "waterbody_conservation": (
            valid
            & (land_cover == 3)
            & (low_ndwi <= WATER_NDWI_RISK_MAX)
            & near_heat_focus
        ),
        "urban_parks": low_vegetation_built_up,
        "green_roofs": roof_screen,
        "cool_roofs": roof_screen,
        "high_susceptibility": valid & np.isin(classes, HIGH_CLASSES),
        "persistent_heat_focus": focus,
        "built_up": built_up,
        "vegetation": valid & (land_cover == 2),
        "low_vegetation": valid
        & (low_ndvi >= LOW_VEGETATION_RISK_THRESHOLD),
        "valid": valid,
    }
    return masks, focus


def priority_codes(classes: np.ndarray, frequency: np.ndarray) -> np.ndarray:
    """Return per-cell P1/P2/P3 codes for already-screened pixels."""
    if classes.shape != frequency.shape:
        raise ValueError("Class and hotspot-frequency arrays must have matching shapes.")
    result = np.zeros(classes.shape, dtype=np.uint8)
    selected = np.isin(classes, HIGH_CLASSES) & (
        frequency >= MIN_HOTSPOT_FREQUENCY
    )
    highest = selected & (classes == 5) & (frequency >= 3)
    elevated = selected & ~highest & ((classes == 5) | (frequency >= 3))
    result[selected & ~highest & ~elevated] = 3
    result[elevated] = 2
    result[highest] = 1
    return result


def priority_for_mask(mask: np.ndarray, classes: np.ndarray, frequency: np.ndarray) -> int:
    """Rank a location by the majority share of very-high and repeated-hotspot cells."""
    if mask.shape != classes.shape or mask.shape != frequency.shape:
        raise ValueError("Priority inputs must have matching shapes.")
    count = int(np.count_nonzero(mask))
    if count == 0:
        raise ValueError("Cannot assign priority to an empty evidence mask.")
    very_high_share = float(np.count_nonzero(mask & (classes == 5)) / count)
    three_or_more_share = float(np.count_nonzero(mask & (frequency >= 3)) / count)
    if very_high_share >= 0.5 and three_or_more_share >= 0.5:
        return 1
    if very_high_share >= 0.5 or three_or_more_share >= 0.5:
        return 2
    return 3


def distance_to_sources(
    sources: np.ndarray,
    pixel_size_y: float,
    pixel_size_x: float,
) -> tuple[np.ndarray, np.ndarray | None]:
    """Measure pixel-centre distance to a source mask, preserving empty-source behavior."""
    if sources.ndim != 2 or pixel_size_x <= 0 or pixel_size_y <= 0:
        raise ValueError("Distance input must be 2D and pixel sizes must be positive.")
    if not sources.any():
        return np.full(sources.shape, np.inf, dtype=np.float32), None
    distance, indices = distance_transform_edt(
        ~sources,
        sampling=(pixel_size_y, pixel_size_x),
        return_indices=True,
    )
    return distance.astype(np.float32), indices


def _valid_values(values: np.ndarray, nodata: int | float | None) -> np.ndarray:
    valid = np.isfinite(values)
    if nodata is not None:
        valid &= values != nodata
    return valid


def _load_inputs() -> dict[str, Any]:
    required = (
        SCORE_PATH,
        CLASS_PATH,
        COMPONENTS_PATH,
        FREQUENCY_PATH,
        LAND_COVER_PATH,
        BOUNDARY_PATH,
        WARD_BOUNDARY_PATH,
    )
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("Required Phase 5–7 input(s) missing: " + ", ".join(missing))

    with rasterio.open(SCORE_PATH) as score_ds, rasterio.open(CLASS_PATH) as class_ds, rasterio.open(
        COMPONENTS_PATH
    ) as components_ds:
        grid = (
            score_ds.crs,
            score_ds.transform,
            score_ds.shape,
            score_ds.res,
        )
        if (
            score_ds.crs != EXPECTED_CRS
            or score_ds.res != (30.0, 30.0)
            or score_ds.nodata != FLOAT_NODATA
        ):
            raise ValueError("Phase 7 score must be EPSG:32644, 30 m, with NoData -9999.")
        if (
            class_ds.count != 1
            or class_ds.nodata != CLASS_NODATA
            or (class_ds.crs, class_ds.transform, class_ds.shape, class_ds.res) != grid
        ):
            raise ValueError("Phase 7 class raster is not aligned with its score raster.")
        if (
            components_ds.count != len(COMPONENT_NAMES)
            or components_ds.nodata != FLOAT_NODATA
            or (components_ds.crs, components_ds.transform, components_ds.shape, components_ds.res)
            != grid
            or components_ds.descriptions != COMPONENT_NAMES
        ):
            raise ValueError("Phase 7 component raster has an unexpected grid or band schema.")
        score = score_ds.read(1)
        classes = class_ds.read(1)
        components = components_ds.read()
        transform = score_ds.transform
        crs = score_ds.crs

    with rasterio.open(FREQUENCY_PATH) as frequency_ds:
        if (
            frequency_ds.count != 1
            or frequency_ds.nodata != CLASS_NODATA
            or (
                frequency_ds.crs,
                frequency_ds.transform,
                frequency_ds.shape,
                frequency_ds.res,
            )
            != grid
        ):
            raise ValueError("Phase 6 hotspot-frequency raster is not aligned to Phase 7.")
        frequency = frequency_ds.read(1)

    if not np.all(np.isin(classes[classes != CLASS_NODATA], (1, 2, 3, 4, 5))):
        raise ValueError("Phase 7 classes must use codes 1–5 or NoData 255.")
    score_valid = _valid_values(score, FLOAT_NODATA)
    class_valid = classes != CLASS_NODATA
    component_valid = np.all(_valid_values(components, FLOAT_NODATA), axis=0)
    if not np.array_equal(score_valid, class_valid) or not np.array_equal(
        score_valid, component_valid
    ):
        raise ValueError("Phase 7 score, class, and component NoData masks do not match.")
    if np.any(score_valid & ((score < 0.0) | (score > 1.0))):
        raise ValueError("Phase 7 susceptibility scores must be in [0, 1].")
    if np.any(component_valid[None, :, :] & ((components < 0.0) | (components > 1.0))):
        raise ValueError("Phase 7 normalized components must be in [0, 1].")
    expected_classes = np.minimum(np.floor(score[score_valid] * 5).astype(np.uint8) + 1, 5)
    if not np.array_equal(classes[score_valid], expected_classes):
        raise ValueError("Phase 7 class codes do not reproduce from the susceptibility score.")

    with rasterio.open(LAND_COVER_PATH) as land_cover_ds:
        if (
            land_cover_ds.count != 1
            or land_cover_ds.crs != EXPECTED_CRS
            or land_cover_ds.res != (20.0, 20.0)
            or land_cover_ds.nodata != 0
        ):
            raise ValueError("Phase 5 land cover must be 20 m EPSG:32644 with NoData 0.")
        land_cover = np.zeros(score.shape, dtype=np.uint8)
        reproject(
            source=rasterio.band(land_cover_ds, 1),
            destination=land_cover,
            src_transform=land_cover_ds.transform,
            src_crs=land_cover_ds.crs,
            src_nodata=land_cover_ds.nodata,
            dst_transform=transform,
            dst_crs=crs,
            dst_nodata=0,
            resampling=Resampling.nearest,
            init_dest_nodata=True,
        )

    ghmc = load_projected_boundary(crs)
    inside = geometry_mask(
        [ghmc],
        out_shape=score.shape,
        transform=transform,
        invert=True,
        all_touched=False,
    )
    frequency_valid = _valid_values(frequency, CLASS_NODATA)
    if np.any(frequency_valid & ((frequency < 0) | (frequency > 4))):
        raise ValueError("Hotspot frequency must be an integer from 0 to 4.")
    valid = (
        score_valid
        & component_valid
        & frequency_valid
        & np.isin(land_cover, tuple(LAND_COVER_NAMES))
        & inside
    )
    if not valid.any():
        raise ValueError("No complete Phase 5–7 input pixels remain within GHMC.")
    if np.any(score_valid & ~inside):
        raise ValueError("Phase 7 susceptibility output contains valid pixels outside GHMC.")

    wards = gpd.read_file(WARD_BOUNDARY_PATH)
    if (
        wards.empty
        or wards.crs is None
        or wards.geometry.isna().any()
        or "id" not in wards
        or "name" not in wards
        or wards["id"].astype(str).duplicated().any()
        or wards["name"].astype(str).duplicated().any()
    ):
        raise ValueError("Ward boundaries must have a CRS and unique non-empty id/name values.")
    wards = wards.to_crs(crs).copy()
    if wards.geometry.is_empty.any() or (~wards.geometry.is_valid).any():
        raise ValueError("Ward boundaries contain empty or invalid geometries.")
    wards["geometry"] = wards.geometry.intersection(ghmc)
    wards = wards[~wards.geometry.is_empty].copy().reset_index(drop=True)
    if wards.empty:
        raise ValueError("No ward polygon intersects the GHMC boundary.")
    ward_union = wards.geometry.union_all()
    if float(wards.geometry.area.sum() - ward_union.area) > 1.0:
        raise ValueError("Clipped ward polygons overlap by more than one square metre.")

    ward_shapes = [
        (geometry, index)
        for index, geometry in enumerate(wards.geometry, start=1)
    ]
    ward_index = rasterize(
        ward_shapes,
        out_shape=score.shape,
        transform=transform,
        fill=0,
        all_touched=False,
        dtype="uint16",
    )
    ward_records = [
        {
            "code": index,
            "id": str(row["id"]),
            "name": str(row["name"]),
            "geometry": row.geometry,
        }
        for index, (_, row) in enumerate(wards.iterrows(), start=1)
    ]
    return {
        "score": score.astype(np.float32, copy=False),
        "classes": classes,
        "components": components.astype(np.float32, copy=False),
        "frequency": frequency,
        "land_cover": land_cover,
        "valid": valid,
        "inside": inside,
        "ghmc": ghmc,
        "wards": wards,
        "ward_records": ward_records,
        "ward_index": ward_index,
        "crs": crs,
        "transform": transform,
        "shape": score.shape,
        "pixel_area_km2": pixel_area_km2(transform),
        "ghmc_area_km2": float(ghmc.area / 1_000_000.0),
        "valid_pixels": int(np.count_nonzero(valid)),
        "ghmc_pixel_centers": int(np.count_nonzero(inside)),
        "ward_coverage_km2": float(ward_union.area / 1_000_000.0),
    }


def _mask_area(mask: np.ndarray, pixel_area: float) -> float:
    return float(np.count_nonzero(mask) * pixel_area)


def _category_label(classes: np.ndarray, mask: np.ndarray) -> str:
    selected = classes[mask]
    if selected.size == 0:
        return "No assessed cells"
    counts = np.bincount(selected.astype(np.uint8), minlength=6)
    labels = {1: "Very Low", 2: "Low", 3: "Moderate", 4: "High", 5: "Very High"}
    return labels[int(np.argmax(counts[1:6]) + 1)]


def _priority_for_raster_mask(mask: np.ndarray, classes: np.ndarray, frequency: np.ndarray) -> int:
    return priority_for_mask(mask, classes, frequency)


def _build_priority_map(
    masks: dict[str, np.ndarray],
    classes: np.ndarray,
    frequency: np.ndarray,
    valid: np.ndarray,
    nearest_classes: np.ndarray | None,
    nearest_frequency: np.ndarray | None,
) -> np.ndarray:
    priority = np.full(classes.shape, CLASS_NODATA, dtype=np.uint8)
    priority[valid] = 0
    for intervention in RASTER_INTERVENTIONS:
        mask = masks[intervention]
        if intervention == "waterbody_conservation":
            if nearest_classes is None or nearest_frequency is None:
                continue
            cell_priority = priority_codes(nearest_classes, nearest_frequency)
        else:
            cell_priority = priority_codes(classes, frequency)
        occupied = mask & (cell_priority > 0)
        replace = occupied & ((priority == 0) | (cell_priority < priority))
        priority[replace] = cell_priority[replace]
    return priority


def _mask_support(
    mask: np.ndarray,
    inputs: dict[str, Any],
    *,
    nearby: bool = False,
    nearest_classes: np.ndarray | None = None,
    nearest_frequency: np.ndarray | None = None,
    nearest_score: np.ndarray | None = None,
) -> dict[str, Any]:
    if not mask.any():
        raise ValueError("Cannot summarize an empty recommendation evidence mask.")
    classes = inputs["classes"]
    frequency = inputs["frequency"]
    score = inputs["score"]
    components = inputs["components"]
    if nearby:
        if nearest_classes is None or nearest_frequency is None or nearest_score is None:
            raise ValueError("Nearby heat-focus summaries require nearest-cell evidence.")
        support_classes = nearest_classes
        support_frequency = nearest_frequency
        support_score = nearest_score
    else:
        support_classes = classes
        support_frequency = frequency
        support_score = score
    count = int(np.count_nonzero(mask))
    susceptibility_class = _category_label(support_classes, mask)
    return {
        "screened_pixel_count": count,
        "screened_area_km2": _mask_area(mask, inputs["pixel_area_km2"]),
        "susceptibility_category": susceptibility_class,
        "mean_susceptibility_score": float(np.mean(support_score[mask])),
        "very_high_susceptibility_share_percent": float(
            100.0 * np.count_nonzero(mask & (support_classes == 5)) / count
        ),
        "mean_hotspot_frequency_out_of_4": float(np.mean(support_frequency[mask])),
        "low_ndvi_risk_score_mean": float(
            np.mean(components[COMPONENT_INDEX["low_ndvi"]][mask])
        ),
        "ndbi_risk_score_mean": float(
            np.mean(components[COMPONENT_INDEX["ndbi"]][mask])
        ),
        "low_ndwi_risk_score_mean": float(
            np.mean(components[COMPONENT_INDEX["low_ndwi"]][mask])
        ),
    }


def _priority_from_support(
    mask: np.ndarray,
    classes: np.ndarray,
    frequency: np.ndarray,
) -> int:
    return _priority_for_raster_mask(mask, classes, frequency)


def _feature(
    properties: dict[str, Any],
    geometry: Any,
) -> dict[str, Any]:
    if geometry.is_empty:
        raise ValueError("Recommendation geometry is empty.")
    return {"properties": properties, "geometry": geometry}


def _raster_recommendation_features(
    intervention: str,
    mask: np.ndarray,
    inputs: dict[str, Any],
    *,
    nearest_classes: np.ndarray | None,
    nearest_frequency: np.ndarray | None,
    nearest_score: np.ndarray | None,
) -> list[dict[str, Any]]:
    if not mask.any():
        return []
    labels = inputs["ward_index"]
    geometries: dict[int, list[Any]] = {}
    for geometry_mapping, ward_code in shapes(
        labels,
        mask=mask,
        transform=inputs["transform"],
        connectivity=8,
    ):
        code = int(ward_code)
        geometries.setdefault(code, []).append(shape(geometry_mapping))

    features: list[dict[str, Any]] = []
    for ward_code, parts in geometries.items():
        ward_mask = mask & (labels == ward_code)
        if ward_code == 0:
            ward_id = "GHMC_UNASSIGNED"
            ward_name = "GHMC area without a ward polygon"
        else:
            ward = inputs["ward_records"][ward_code - 1]
            ward_id = ward["id"]
            ward_name = ward["name"]
        if intervention == "waterbody_conservation":
            support = _mask_support(
                ward_mask,
                inputs,
                nearby=True,
                nearest_classes=nearest_classes,
                nearest_frequency=nearest_frequency,
                nearest_score=nearest_score,
            )
            priority_classes = nearest_classes
            priority_frequency = nearest_frequency
            existing_category = "Water (predicted; not field verified)"
            explanation = (
                "Predicted water-class pixels with a relatively water-like Sentinel NDWI "
                "response lie within 300 m of a high/very-high susceptibility cell that was "
                "a hotspot on at least 2 of 4 Landsat dates. This flags conservation review, "
                "not a verified waterbody boundary or restoration site."
            )
        else:
            support = _mask_support(ward_mask, inputs)
            priority_classes = inputs["classes"]
            priority_frequency = inputs["frequency"]
            if intervention == "green_corridor":
                existing_category = "Built-up screening cells near predicted vegetation"
                explanation = (
                    "High/very-high susceptibility, repeated hotspot, built-up and low-NDVI "
                    "screening cells are within 300 m of predicted vegetation. This is a "
                    "corridor-planning signal, not a confirmed right-of-way."
                )
            elif intervention == "permeable_surfaces":
                existing_category = "Built-up (predicted)"
                explanation = (
                    "Built-up screening cells show high susceptibility, repeated hotspots, "
                    "high normalized NDBI and low-NDWI risk scores. This supports evaluating "
                    "permeable-surface retrofits; it does not confirm surface ownership or "
                    "engineering suitability."
                )
            else:
                existing_category = "Built-up (predicted)"
                explanation = (
                    "Built-up screening cells show high/very-high susceptibility, hotspots "
                    "on at least 2 of 4 Landsat dates and low normalized NDVI. Confirm ground "
                    "conditions, utilities, access and land availability before considering "
                    "tree planting."
                )
        priority = _priority_from_support(
            ward_mask,
            priority_classes,
            priority_frequency,
        )
        geometry = unary_union(parts).intersection(inputs["ghmc"])
        if geometry.is_empty:
            continue
        properties = {
            "recommendation_id": f"{intervention}-{ward_id}",
            "location_identifier": f"{ward_id} — {ward_name}",
            "ward_id": ward_id,
            "ward_name": ward_name,
            "intervention": INTERVENTION_LABELS[intervention],
            "intervention_type": intervention,
            "geometry_scope": "Raster-derived screening footprint; not confirmed available land",
            "existing_land_cover_category": existing_category,
            "heat_susceptibility_category": support["susceptibility_category"],
            "supporting_indicators": support,
            "priority_level": PRIORITY_LABELS[priority],
            "explanation": explanation,
            "screened_area_km2": support["screened_area_km2"],
            "estimated_intervention_area_km2": None,
            "site_availability_confirmed": False,
        }
        features.append(_feature(properties, geometry))
    return features


def _ward_level_feature(
    intervention: str,
    ward: dict[str, Any],
    evidence_mask: np.ndarray,
    ward_mask: np.ndarray,
    inputs: dict[str, Any],
) -> dict[str, Any]:
    support_mask = evidence_mask & ward_mask
    support = _mask_support(support_mask, inputs)
    priority = _priority_from_support(
        support_mask,
        inputs["classes"],
        inputs["frequency"],
    )
    descriptions = {
        "urban_parks": (
            "Built-up, low-NDVI cells with high/very-high susceptibility and repeated "
            "hotspots occur in this ward. The evidence supports a park-feasibility study "
            "only; no vacant parcel or available land is identified."
        ),
        "green_roofs": (
            "Built-up, low-NDVI screening cells also have high normalized NDBI, high/very-high "
            "susceptibility and repeated hotspots. Building footprints, roof condition, "
            "ownership and structural capacity are unavailable, so this is a ward-level "
            "green-roof assessment priority, not a roof location."
        ),
        "cool_roofs": (
            "Built-up, low-NDVI screening cells also have high normalized NDBI, high/very-high "
            "susceptibility and repeated hotspots. Building footprints, roof materials, "
            "ownership and structural capacity are unavailable, so this is a ward-level "
            "cool-roof assessment priority, not a roof location."
        ),
    }
    return _feature(
        {
            "recommendation_id": f"{intervention}-{ward['id']}",
            "location_identifier": f"{ward['id']} — {ward['name']}",
            "ward_id": ward["id"],
            "ward_name": ward["name"],
            "intervention": INTERVENTION_LABELS[intervention],
            "intervention_type": intervention,
            "geometry_scope": "Whole ward extent for a ward-level feasibility strategy",
            "existing_land_cover_category": "Built-up (predicted screening evidence)",
            "heat_susceptibility_category": support["susceptibility_category"],
            "supporting_indicators": support,
            "priority_level": PRIORITY_LABELS[priority],
            "explanation": descriptions[intervention],
            "screened_area_km2": support["screened_area_km2"],
            "estimated_intervention_area_km2": None,
            "site_availability_confirmed": False,
        },
        ward["geometry"],
    )


def _priority_label(priority: int | None) -> str:
    return PRIORITY_LABELS[priority] if priority is not None else "No rule-triggered candidate"


def _summarize_wards(
    inputs: dict[str, Any],
    masks: dict[str, np.ndarray],
    nearest_classes: np.ndarray | None,
    nearest_frequency: np.ndarray | None,
) -> tuple[list[dict[str, Any]], list[list[object]]]:
    headers = [
        "ward_id",
        "ward_name",
        "ward_boundary_area_km2",
        "assessed_area_km2",
        "high_or_very_high_area_km2",
        "persistent_heat_focus_area_km2",
        "built_up_area_km2",
        "vegetation_area_km2",
        "low_vegetation_area_km2",
        "built_up_low_vegetation_focus_area_km2",
        "high_ndbi_low_moisture_focus_area_km2",
        "waterbody_near_focus_area_km2",
        "tree_plantation_screened_area_km2",
        "green_corridor_screened_area_km2",
        "permeable_surface_screened_area_km2",
        "recommended_interventions",
        "priority_level",
        "estimated_intervention_area_km2",
        "area_qualification",
    ]
    rows: list[dict[str, Any]] = []
    csv_rows: list[list[object]] = []
    for ward in inputs["ward_records"]:
        ward_mask = (inputs["ward_index"] == ward["code"]) & inputs["valid"]
        metrics = {
            name: _mask_area(mask & ward_mask, inputs["pixel_area_km2"])
            for name, mask in masks.items()
        }
        interventions: list[str] = []
        priority_records: list[int] = []
        if metrics["tree_plantation"] > 0:
            interventions.append(INTERVENTION_LABELS["tree_plantation"])
            priority_records.append(
                _priority_for_raster_mask(
                    masks["tree_plantation"] & ward_mask,
                    inputs["classes"],
                    inputs["frequency"],
                )
            )
        if metrics["urban_parks"] > 0:
            interventions.append(INTERVENTION_LABELS["urban_parks"])
            priority_records.append(
                _priority_for_raster_mask(
                    masks["urban_parks"] & ward_mask,
                    inputs["classes"],
                    inputs["frequency"],
                )
            )
        if metrics["green_corridor"] > 0:
            interventions.append(INTERVENTION_LABELS["green_corridor"])
            priority_records.append(
                _priority_for_raster_mask(
                    masks["green_corridor"] & ward_mask,
                    inputs["classes"],
                    inputs["frequency"],
                )
            )
        if metrics["green_roofs"] > 0:
            interventions.append(INTERVENTION_LABELS["green_roofs"])
            priority_records.append(
                _priority_for_raster_mask(
                    masks["green_roofs"] & ward_mask,
                    inputs["classes"],
                    inputs["frequency"],
                )
            )
            interventions.append(INTERVENTION_LABELS["cool_roofs"])
        if metrics["waterbody_conservation"] > 0:
            interventions.append(INTERVENTION_LABELS["waterbody_conservation"])
            if nearest_classes is not None and nearest_frequency is not None:
                priority_records.append(
                    _priority_for_raster_mask(
                        masks["waterbody_conservation"] & ward_mask,
                        nearest_classes,
                        nearest_frequency,
                    )
                )
        if metrics["permeable_surfaces"] > 0:
            interventions.append(INTERVENTION_LABELS["permeable_surfaces"])
            priority_records.append(
                _priority_for_raster_mask(
                    masks["permeable_surfaces"] & ward_mask,
                    inputs["classes"],
                    inputs["frequency"],
                )
            )
        highest_priority = min(priority_records) if priority_records else None
        row = {
            "ward_id": ward["id"],
            "ward_name": ward["name"],
            "ward_boundary_area_km2": float(ward["geometry"].area / 1_000_000.0),
            "assessed_area_km2": metrics["valid"],
            "high_or_very_high_area_km2": metrics["high_susceptibility"],
            "persistent_heat_focus_area_km2": metrics["persistent_heat_focus"],
            "built_up_area_km2": metrics["built_up"],
            "vegetation_area_km2": metrics["vegetation"],
            "low_vegetation_area_km2": metrics["low_vegetation"],
            "built_up_low_vegetation_focus_area_km2": metrics["tree_plantation"],
            "high_ndbi_low_moisture_focus_area_km2": metrics["permeable_surfaces"],
            "waterbody_near_focus_area_km2": metrics["waterbody_conservation"],
            "tree_plantation_screened_area_km2": metrics["tree_plantation"],
            "green_corridor_screened_area_km2": metrics["green_corridor"],
            "permeable_surface_screened_area_km2": metrics["permeable_surfaces"],
            "recommended_interventions": interventions,
            "priority_level": _priority_label(highest_priority),
            "estimated_intervention_area_km2": None,
            "area_qualification": (
                "Screened raster footprint only; intervention area and site availability "
                "are not estimated."
            ),
        }
        rows.append(row)
        csv_rows.append(
            [
                row["ward_id"],
                row["ward_name"],
                f'{row["ward_boundary_area_km2"]:.6f}',
                f'{row["assessed_area_km2"]:.6f}',
                f'{row["high_or_very_high_area_km2"]:.6f}',
                f'{row["persistent_heat_focus_area_km2"]:.6f}',
                f'{row["built_up_area_km2"]:.6f}',
                f'{row["vegetation_area_km2"]:.6f}',
                f'{row["low_vegetation_area_km2"]:.6f}',
                f'{row["built_up_low_vegetation_focus_area_km2"]:.6f}',
                f'{row["high_ndbi_low_moisture_focus_area_km2"]:.6f}',
                f'{row["waterbody_near_focus_area_km2"]:.6f}',
                f'{row["tree_plantation_screened_area_km2"]:.6f}',
                f'{row["green_corridor_screened_area_km2"]:.6f}',
                f'{row["permeable_surface_screened_area_km2"]:.6f}',
                "; ".join(interventions),
                row["priority_level"],
                "",
                row["area_qualification"],
            ]
        )
    return rows, [headers, *csv_rows]


def _render_map(
    priority: np.ndarray,
    inputs: dict[str, Any],
    *,
    overwrite: bool,
) -> None:
    if VISUALIZATION_PATH.is_symlink():
        raise OSError(f"Refusing to write through symlink: {VISUALIZATION_PATH}")
    if VISUALIZATION_PATH.exists() and not overwrite:
        raise FileExistsError(
            f"Output already exists: {VISUALIZATION_PATH}; use --overwrite to replace it."
        )
    VISUALIZATION_PATH.parent.mkdir(parents=True, exist_ok=True)
    displayed = np.ma.masked_where(
        (priority == CLASS_NODATA) | (priority == 0),
        priority,
    )
    fig, ax = plt.subplots(figsize=(12, 10), constrained_layout=True)
    cmap = ListedColormap(PRIORITY_COLORS)
    norm = BoundaryNorm((0.5, 1.5, 2.5, 3.5), cmap.N)
    image = ax.imshow(
        displayed,
        extent=(
            inputs["transform"].c,
            inputs["transform"].c + inputs["shape"][1] * inputs["transform"].a,
            inputs["transform"].f + inputs["shape"][0] * inputs["transform"].e,
            inputs["transform"].f,
        ),
        cmap=cmap,
        norm=norm,
        interpolation="nearest",
    )
    wards = inputs["wards"]
    wards.boundary.plot(ax=ax, color="#607d8b", linewidth=0.25, alpha=0.45, zorder=2)
    gpd.GeoSeries([inputs["ghmc"]], crs=inputs["crs"]).boundary.plot(
        ax=ax,
        color="#17324d",
        linewidth=1.2,
        zorder=3,
    )
    colorbar = fig.colorbar(
        image,
        ax=ax,
        boundaries=(0.5, 1.5, 2.5, 3.5),
        ticks=(1, 2, 3),
        shrink=0.68,
        pad=0.02,
    )
    colorbar.ax.set_yticklabels(("P1 — highest", "P2 — elevated", "P3 — assess"))
    colorbar.set_label("Rule-based screening priority", labelpad=12)
    ax.add_artist(
        AnchoredSizeBar(
            ax.transData,
            5_000,
            "5 km",
            "lower right",
            pad=0.35,
            color="#17324d",
            frameon=True,
            size_vertical=100,
        )
    )
    ax.text(
        0.97,
        0.96,
        "N\n↑",
        transform=ax.transAxes,
        ha="center",
        va="top",
        fontsize=13,
        color="#17324d",
        fontweight="bold",
    )
    ax.set_title(
        "GREEN SHIELD — GHMC Cooling Intervention Screening\n"
        "Candidate evidence zones only; not confirmed available sites",
        fontsize=15,
        fontweight="bold",
        color="#17324d",
    )
    ax.set_xlabel("UTM Zone 44N easting (m)")
    ax.set_ylabel("UTM Zone 44N northing (m)")
    ax.set_aspect("equal")
    ax.grid(color="#b0bec5", linewidth=0.25, alpha=0.35)
    fig.text(
        0.5,
        0.005,
        "EPSG:32644 · native Landsat grid 30 m · High/Very High susceptibility and "
        "hotspots on ≥2 of 4 dates · unassessed pixels remain NoData",
        ha="center",
        fontsize=8,
        color="#455a64",
    )
    temporary_path = VISUALIZATION_PATH.with_name(f".{VISUALIZATION_PATH.stem}.tmp.png")
    try:
        fig.savefig(temporary_path, dpi=180, format="png")
        temporary_path.replace(VISUALIZATION_PATH)
    finally:
        plt.close(fig)
        temporary_path.unlink(missing_ok=True)


def _report_text(summary: dict[str, Any]) -> str:
    intervention_rows = "\n".join(
        f'| {item["intervention"]} | {item["screened_area_km2"]:.3f} | '
        f'{item["feature_count"]} | {item["ward_count"]} |'
        for item in summary["interventions"]
    )
    priority_rows = "\n".join(
        f'| {label} | {item["pixel_count"]} | {item["area_km2"]:.3f} | '
        f'{item["percent_of_valid_assessed_area"]:.2f}% |'
        for label, item in summary["priority_area"].items()
    )
    return f"""# Phase 8 — Urban cooling recommendation screening

## Purpose and interpretation

This phase produces a transparent, rule-based **screening of potential cooling interventions** for GHMC, Hyderabad. Recommendations are evidence flags for planning and field review; they do not identify confirmed available land, engineering designs, parcel selections, or proof of intervention effectiveness. No temperature reduction is predicted or guaranteed.

The Phase 7 output is an exploratory environmental surface heat-susceptibility index. It is not ground-truth validated and is not a human heat-risk model. Landsat measures land-surface temperature (LST), not atmospheric air temperature. The hotspot-frequency input represents four Landsat observations between 2025-04-14 and 2025-05-08, a 24-day period; it does not establish a climatology or long-term trend.

## Input data and alignment

- Susceptibility score, category and normalized component stack: Phase 7, EPSG:32644, native 30 m Landsat grid.
- Hotspot frequency: Phase 6, 0–4 observations, aligned to the 30 m grid.
- Land cover: Phase 5 prediction from Sentinel-2 on 2025-05-07, source 20 m EPSG:32644, transferred by nearest-neighbour sampling to the 30 m analysis grid. No continuous raster is resampled by this phase.
- NDVI, NDBI and NDWI: the normalized Phase 7 component stack, derived from Sentinel-2 on 2025-05-07. Lower-NDVI, NDBI and lower-NDWI risk components are on [0, 1].
- Ward boundaries: {summary["ward_count"]} source polygons, EPSG:4326, clipped to GHMC before raster summaries. Ward footprints cover {summary["ward_boundary_coverage_percent"]:.2f}% of the GHMC polygon; unassigned areas remain explicitly unassigned.

The common assessed mask contains {summary["valid_pixels"]:,} pixels ({summary["valid_area_km2"]:.2f} km²; {summary["valid_percent_of_ghmc_pixel_centers"]:.2f}% of GHMC raster pixel centres). NoData and pixels outside GHMC are excluded, not treated as zero.

## Rule-based screening criteria

The candidate mask for site-oriented surface screening requires all of:

1. Phase 7 category **High** or **Very High** (classes 4 or 5).
2. Phase 6 hotspot frequency of at least **2 of 4 dates**.
3. Predicted Phase 5 built-up cover for tree, corridor, and permeable-surface evidence.

Normalized Phase 7 component thresholds are design rules, not calibrated ecological limits:

| Indicator rule | Screening interpretation |
|---|---|
| `low_ndvi ≥ {LOW_VEGETATION_RISK_THRESHOLD:.2f}` | Relatively low vegetation greenness in the Phase 7 robust-normalized scale; used with built-up and heat evidence. |
| `ndbi ≥ {BUILT_SURFACE_RISK_THRESHOLD:.2f}` | Relatively high normalized built-surface response; required for roof and permeable-surface ward evidence. |
| `low_ndwi ≥ {LOW_MOISTURE_RISK_THRESHOLD:.2f}` | Relatively low green–NIR moisture/water response; combined with built-up and heat evidence for permeable surfaces. |
| `low_ndwi ≤ {WATER_NDWI_RISK_MAX:.2f}` | Relatively water-like response; combined with predicted water class before flagging conservation review. |
| Distance ≤ {PROXIMITY_METERS:.0f} m | Pixel-centre distance on the 30 m EPSG:32644 grid. Vegetation proximity screens corridors; high/repeated hotspot proximity screens existing predicted water for conservation review. |

### Intervention rules and location precision

- **Tree plantation:** built-up, low-NDVI cells meeting the high/very-high and ≥2/4 hotspot rule. The footprint is only a remotely sensed surface screen; it does not prove plantable land, utilities clearance, access or ownership.
- **Green corridors:** tree-screen cells within {PROXIMITY_METERS:.0f} m of Phase 5 predicted vegetation. It does not identify a continuous right-of-way or street alignment.
- **Permeable surfaces:** built-up cells meeting the heat rule with normalized NDBI and low-NDWI risk scores each ≥{BUILT_SURFACE_RISK_THRESHOLD:.2f}. Field/site engineering is required.
- **Waterbody conservation:** predicted water-class cells with `low_ndwi ≤ {WATER_NDWI_RISK_MAX:.2f}` within {PROXIMITY_METERS:.0f} m of qualifying heat-focus cells. These are not verified waterbody boundaries.
- **Urban parks:** a ward-level feasibility recommendation where built-up, low-NDVI, qualifying heat-focus evidence exists. No park parcel or park area is selected.
- **Green roofs and cool roofs:** ward-level strategy flags where qualifying built-up, low-NDVI, high-NDBI heat-focus evidence exists. Building footprints, roof materials, roof condition, structural capacity and ownership are not available; no individual roof is selected.

Bare-land and agricultural labels do **not** trigger recommendations. Their Phase 5 spatial-holdout precision was only 0.0659 and 0.2134, respectively. Built-up, vegetation and water are also predicted classes, not contemporary field verification.

### Priority levels

Priority is a screening rank within evidence footprints, not a benefit or cost estimate. **P1** requires at least half of supporting pixels to be Very High and at least half to have hotspot frequency ≥3/4. **P2** requires either of those shares to be at least half. Other qualifying evidence is **P3**. The rule is deterministic and is not calibrated against intervention outcomes.

## Area accounting and results

Areas are planar pixel areas from the 30 m EPSG:32644 grid ({summary["grid"]["pixel_area_km2"]:.6f} km² per cell). A **screened area** is the area of pixels meeting a rule, not the area that could actually be treated. It may overlap between interventions and must not be summed as a unique intervention footprint. `estimated_intervention_area_km2` is null throughout because parcel availability and treatable area are not supported by the available data.

| Screening priority | Pixels | Area (km²) | % of valid assessed area |
|---|---:|---:|---:|
{priority_rows}

| Intervention | Screened evidence area (km²) | GeoJSON features | Wards with evidence |
|---|---:|---:|---:|
{intervention_rows}

High/Very High susceptibility covers {summary["high_or_very_high_area_km2"]:.2f} km² ({summary["high_or_very_high_percent"]:.2f}% of the valid assessed area). Qualifying ≥2/4 heat-focus cells cover {summary["persistent_heat_focus_area_km2"]:.2f} km². Predicted built-up area is {summary["built_up_area_km2"]:.2f} km²; predicted vegetation area is {summary["vegetation_area_km2"]:.2f} km²; low-NDVI screen area is {summary["low_vegetation_area_km2"]:.2f} km². These are raster classification/indicator summaries and inherit their source limitations.

Ward-level metrics are in `data/processed/cooling_recommendations/ward_recommendations.csv`. The CSV includes all {summary["ward_count"]} available ward polygons, including wards with no rule-triggered evidence; area fields refer to assessed 30 m pixel centres. The {summary["ghmc_area_without_ward_polygon_km2"]:.2f} km² GHMC portion without an available ward polygon is not assigned to a ward.

## Map and machine-readable outputs

- `data/processed/cooling_recommendations/cooling_recommendations.geojson`: evidence footprints and ward-level strategy extents. Raster footprints are clipped to GHMC; ward strategy geometries are whole clipped wards and are explicitly marked as non-site-specific.
- `data/processed/cooling_recommendations/ward_recommendations.csv`: ward summaries and rule-triggered interventions.
- `data/processed/cooling_recommendations/cooling_dashboard.json`: compact summary, intervention counts/areas, ward rows and caveats for a future interface.
- `data/processed/cooling_recommendations/intervention_priority.tif`: P1/P2/P3 screening codes 1/2/3, 0 for assessed non-candidate cells, and NoData 255 outside or unassessed; EPSG:32644, native 30 m grid.
- `data/processed/visualizations/intervention_priority_map.png`: GHMC-wide priority map of raster-derived tree, corridor, permeable-surface and waterbody screening footprints, with ward outlines, legend, units and scale. Ward-level park/roof strategies are represented in GeoJSON/CSV, not as pixel-level sites on this map.

## Limitations and required follow-up

- Phase 5 bare-land and agricultural precision is weak; those labels are excluded from intervention triggers. Built-up and vegetation labels still have model error and are not field-verified.
- Phase 7 is an exploratory weighted overlay, not ground-truth validated. Its susceptibility classes are index bins, not calibrated health or engineering thresholds.
- Four Landsat dates over 24 days are short-term observations; neither hotspot recurrence nor recommendation priority is a long-term heat-risk estimate.
- Sentinel indices and land cover are from one 2025-05-07 acquisition. Conditions may differ at implementation time.
- No parcel boundaries, land ownership, vacancy, public access, building footprints, roof condition, street-tree inventory, utility constraints, or engineering survey were provided. No available land, roof, or intervention area is asserted.
- An existing OpenMapTiles MBTiles extract has a 2020-02-10 source timestamp and generic park/building/transportation/water layers. It was not used to confirm current site availability or intervention footprints.
- Ward boundaries are incomplete and carry 2017–2018-era source timestamps. Uncovered GHMC pixels are not assigned to wards.
- Correlation or co-location among remote-sensing indicators is not evidence of causation. No temperature reduction, health benefit, cost, feasibility or implementation success is predicted.

Before any intervention, verify candidate conditions with current high-resolution imagery, cadastral/ownership and asset data, field inspection, utility/engineering constraints, community consultation, and an independent evaluation design. The map is a prioritization aid for that investigation only.

## Validation status

The workflow checks source CRS, resolution, band schema, grid alignment, score/category consistency, NoData masks, candidate-rule constraints, feature geometry validity and GHMC clipping, ward row counts, area arithmetic, priority raster codes, and PNG integrity. These are processing/output checks, not scientific ground-truth validation.
"""


def _write_geojson(features: list[dict[str, Any]], *, overwrite: bool) -> None:
    path = OUTPUT_DIR / "cooling_recommendations.geojson"
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {path}; use --overwrite to replace it.")
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    if not features:
        write_text(
            path,
            json.dumps({"type": "FeatureCollection", "features": []}, indent=2) + "\n",
            overwrite=overwrite,
        )
        return
    geodataframe = gpd.GeoDataFrame(
        [feature["properties"] for feature in features],
        geometry=[feature["geometry"] for feature in features],
        crs=EXPECTED_CRS,
    ).to_crs("EPSG:4326")
    geojson = geodataframe.to_json(na="null", drop_id=True, to_wgs84=True)
    payload = json.loads(geojson)
    write_text(
        path,
        json.dumps(payload, indent=2, allow_nan=False) + "\n",
        overwrite=overwrite,
    )


def validate_outputs(summary: dict[str, Any]) -> dict[str, int | float]:
    priority_path = OUTPUT_DIR / "intervention_priority.tif"
    geojson_path = OUTPUT_DIR / "cooling_recommendations.geojson"
    csv_path = OUTPUT_DIR / "ward_recommendations.csv"
    dashboard_path = OUTPUT_DIR / "cooling_dashboard.json"
    with rasterio.open(SCORE_PATH) as reference, rasterio.open(priority_path) as output:
        expected_grid = (
            reference.crs,
            reference.transform,
            reference.shape,
            reference.res,
        )
        actual_grid = (output.crs, output.transform, output.shape, output.res)
        if actual_grid != expected_grid or output.nodata != CLASS_NODATA:
            raise ValueError("Priority raster grid or NoData differs from Phase 7.")
        priority = output.read(1)
        tags = output.tags()
        if output.descriptions != ("intervention_screening_priority",):
            raise ValueError("Priority raster band description is unexpected.")
        if tags.get("intervention_area_is_estimated") != "false":
            raise ValueError("Priority raster must label intervention area as not estimated.")
    if not np.all(np.isin(priority, (0, 1, 2, 3, CLASS_NODATA))):
        raise ValueError("Priority raster contains unknown priority codes.")
    with rasterio.open(SCORE_PATH) as score_ds:
        valid = _valid_values(score_ds.read(1), score_ds.nodata)
    if not np.array_equal(priority == CLASS_NODATA, ~valid):
        raise ValueError("Priority raster NoData mask differs from Phase 7 assessed coverage.")

    with geojson_path.open(encoding="utf-8") as source:
        collection = json.load(source)
    if collection.get("type") != "FeatureCollection":
        raise ValueError("Recommendation GeoJSON must be a FeatureCollection.")
    features = collection.get("features", [])
    allowed_interventions = set(INTERVENTION_LABELS.values())
    geometries = []
    for feature in features:
        properties = feature.get("properties", {})
        geometry = shape(feature["geometry"])
        if geometry.is_empty or not geometry.is_valid:
            raise ValueError("Recommendation GeoJSON contains an empty or invalid geometry.")
        if properties.get("intervention") not in allowed_interventions:
            raise ValueError("Recommendation GeoJSON contains an unknown intervention.")
        if properties.get("site_availability_confirmed") is not False:
            raise ValueError("A recommendation incorrectly claims confirmed site availability.")
        if properties.get("estimated_intervention_area_km2") is not None:
            raise ValueError("Unverified intervention area must remain null.")
        if "supporting_indicators" not in properties or "priority_level" not in properties:
            raise ValueError("Recommendation feature is missing required evidence properties.")
        geometries.append(geometry)
    if geometries:
        projected = gpd.GeoSeries(geometries, crs="EPSG:4326").to_crs(EXPECTED_CRS)
        for geometry in projected:
            if geometry.difference(summary["_ghmc"]).area > 1.0:
                raise ValueError("Recommendation GeoJSON geometry extends outside GHMC.")

    with csv_path.open(newline="", encoding="utf-8") as source:
        ward_rows = list(csv.DictReader(source))
    if len(ward_rows) != summary["ward_count"]:
        raise ValueError("Ward recommendation CSV does not include every available ward.")
    if len({row["ward_id"] for row in ward_rows}) != len(ward_rows):
        raise ValueError("Ward recommendation CSV contains duplicate ward IDs.")
    for row in ward_rows:
        if row["estimated_intervention_area_km2"]:
            raise ValueError("Ward CSV must not claim unsupported intervention area.")

    with dashboard_path.open(encoding="utf-8") as source:
        dashboard = json.load(source)
    if dashboard.get("summary", {}).get("valid_pixels") != summary["valid_pixels"]:
        raise ValueError("Dashboard summary does not match the assessed raster.")
    if len(dashboard.get("wards", [])) != summary["ward_count"]:
        raise ValueError("Dashboard data does not contain every available ward.")
    report = REPORT_PATH.read_text(encoding="utf-8").lower()
    for required in (
        "do not identify confirmed available land",
        "not a human heat-risk model",
        "land-surface temperature",
        "weak",
        "2020-02-10",
        "estimated_intervention_area_km2",
    ):
        if required not in report:
            raise ValueError(f"Cooling report omits required limitation: {required}")

    from PIL import Image

    with Image.open(VISUALIZATION_PATH) as image:
        if image.format != "PNG" or image.width < 1000 or image.height < 700:
            raise ValueError("Intervention priority visualization is invalid or too small.")
        image.verify()
    return {
        "valid_pixels": int(summary["valid_pixels"]),
        "geojson_features": len(features),
        "ward_rows": len(ward_rows),
        "priority_codes_present": int(len(np.unique(priority[priority != CLASS_NODATA]))),
        "priority_map_pngs": 1,
        "valid_area_km2": float(summary["valid_area_km2"]),
    }


def run(*, overwrite: bool = False) -> dict[str, Any]:
    outputs = (
        OUTPUT_DIR / "intervention_priority.tif",
        OUTPUT_DIR / "cooling_recommendations.geojson",
        OUTPUT_DIR / "ward_recommendations.csv",
        OUTPUT_DIR / "cooling_dashboard.json",
        OUTPUT_DIR / "cooling_summary.json",
        VISUALIZATION_PATH,
        REPORT_PATH,
    )
    if not overwrite:
        existing = [str(path) for path in outputs if path.exists()]
        if existing:
            raise FileExistsError(
                "Phase 8 outputs already exist: "
                + ", ".join(existing)
                + "; use --overwrite to replace Phase 8 outputs only."
            )

    inputs = _load_inputs()
    components = inputs["components"]
    vegetation = inputs["valid"] & (inputs["land_cover"] == 2)
    focus = inputs["valid"] & np.isin(inputs["classes"], HIGH_CLASSES) & (
        inputs["frequency"] >= MIN_HOTSPOT_FREQUENCY
    )
    distance_vegetation, _ = distance_to_sources(
        vegetation,
        abs(inputs["transform"].e),
        abs(inputs["transform"].a),
    )
    distance_focus, nearest_indices = distance_to_sources(
        focus,
        abs(inputs["transform"].e),
        abs(inputs["transform"].a),
    )
    near_vegetation = distance_vegetation <= PROXIMITY_METERS
    near_focus = distance_focus <= PROXIMITY_METERS
    masks, focus = build_candidate_masks(
        inputs["classes"],
        inputs["frequency"],
        components,
        inputs["land_cover"],
        inputs["valid"],
        near_vegetation,
        near_focus,
    )
    nearest_classes = nearest_frequency = nearest_score = None
    if nearest_indices is not None:
        nearest_row, nearest_col = nearest_indices
        nearest_classes = inputs["classes"][nearest_row, nearest_col]
        nearest_frequency = inputs["frequency"][nearest_row, nearest_col]
        nearest_score = inputs["score"][nearest_row, nearest_col]
    priority = _build_priority_map(
        masks,
        inputs["classes"],
        inputs["frequency"],
        inputs["valid"],
        nearest_classes,
        nearest_frequency,
    )
    priority_path = OUTPUT_DIR / "intervention_priority.tif"
    write_raster(
        priority_path,
        priority,
        crs=inputs["crs"],
        transform=inputs["transform"],
        nodata=CLASS_NODATA,
        descriptions=("intervention_screening_priority",),
        tags={
            "study_area": "GHMC, Hyderabad, Telangana, India",
            "screening_method": "rule-based evidence screening; not confirmed site suitability",
            "priority_codes": "0=assessed non-candidate; 1=P1; 2=P2; 3=P3",
            "high_susceptibility_classes": "4=High; 5=Very High",
            "minimum_hotspot_frequency": str(MIN_HOTSPOT_FREQUENCY),
            "hotspot_observation_count": "4",
            "grid": "native Phase 7 EPSG:32644 Landsat 30 m",
            "intervention_area_is_estimated": "false",
            "no_data_policy": "outside GHMC or unassessed input remains NoData 255",
        },
        overwrite=overwrite,
    )
    _render_map(priority, inputs, overwrite=overwrite)

    priority_area: dict[str, dict[str, float | int]] = {}
    for code, label in PRIORITY_LABELS.items():
        selected = priority == code
        count = int(np.count_nonzero(selected))
        area = _mask_area(selected, inputs["pixel_area_km2"])
        priority_area[label] = {
            "pixel_count": count,
            "area_km2": area,
            "percent_of_valid_assessed_area": (
                100.0 * area / (inputs["valid_pixels"] * inputs["pixel_area_km2"])
                if inputs["valid_pixels"]
                else 0.0
            ),
        }

    geojson_features: list[dict[str, Any]] = []
    intervention_summaries: list[dict[str, Any]] = []
    for intervention in RASTER_INTERVENTIONS:
        mask = masks[intervention]
        additions = _raster_recommendation_features(
            intervention,
            mask,
            inputs,
            nearest_classes=nearest_classes,
            nearest_frequency=nearest_frequency,
            nearest_score=nearest_score,
        )
        geojson_features.extend(additions)
        ward_count = int(
            sum(
                np.any(mask & (inputs["ward_index"] == ward["code"]))
                for ward in inputs["ward_records"]
            )
        )
        intervention_summaries.append(
            {
                "intervention": INTERVENTION_LABELS[intervention],
                "intervention_type": intervention,
                "screened_pixel_count": int(np.count_nonzero(mask)),
                "screened_area_km2": _mask_area(mask, inputs["pixel_area_km2"]),
                "feature_count": len(additions),
                "ward_count": ward_count,
                "area_is_estimated_treatable_area": False,
            }
        )

    for intervention in ("urban_parks", "green_roofs", "cool_roofs"):
        evidence = masks[intervention]
        feature_count = 0
        ward_count = 0
        for ward in inputs["ward_records"]:
            ward_mask = inputs["ward_index"] == ward["code"]
            support_mask = evidence & ward_mask
            if not support_mask.any():
                continue
            geojson_features.append(
                _ward_level_feature(
                    intervention,
                    ward,
                    evidence,
                    ward_mask & inputs["valid"],
                    inputs,
                )
            )
            feature_count += 1
            ward_count += 1
        intervention_summaries.append(
            {
                "intervention": INTERVENTION_LABELS[intervention],
                "intervention_type": intervention,
                "screened_pixel_count": int(np.count_nonzero(evidence)),
                "screened_area_km2": _mask_area(evidence, inputs["pixel_area_km2"]),
                "feature_count": feature_count,
                "ward_count": ward_count,
                "area_is_estimated_treatable_area": False,
                "geometry_is_site_specific": False,
            }
        )

    ward_rows, csv_data = _summarize_wards(
        inputs,
        masks,
        nearest_classes,
        nearest_frequency,
    )
    _write_geojson(geojson_features, overwrite=overwrite)
    write_csv(
        OUTPUT_DIR / "ward_recommendations.csv",
        csv_data[0],
        csv_data[1:],
        overwrite=overwrite,
    )

    assessed_area = inputs["valid_pixels"] * inputs["pixel_area_km2"]
    high_mask = masks["high_susceptibility"]
    built_mask = masks["built_up"]
    vegetation_mask = masks["vegetation"]
    low_vegetation_mask = masks["low_vegetation"]
    ghmc_area_without_ward_polygon = max(
        0.0,
        inputs["ghmc_area_km2"] - inputs["ward_coverage_km2"],
    )
    summary: dict[str, Any] = {
        "generated_utc": datetime.now().astimezone().isoformat(),
        "study_area": "Greater Hyderabad Municipal Corporation, Telangana, India",
        "interpretation": (
            "rule-based cooling intervention screening; not confirmed site availability, "
            "engineering suitability, or guaranteed cooling benefit"
        ),
        "ground_truth_validated": False,
        "human_heat_risk_model": False,
        "input_dates": {
            "sentinel_indices_and_land_cover": "2025-05-07",
            "landsat_hotspot_period_start": "2025-04-14",
            "landsat_hotspot_period_end": "2025-05-08",
            "landsat_observation_count": 4,
        },
        "grid": {
            "crs": inputs["crs"].to_string(),
            "resolution_m": [float(abs(inputs["transform"].a)), float(abs(inputs["transform"].e))],
            "width": inputs["shape"][1],
            "height": inputs["shape"][0],
            "pixel_area_km2": inputs["pixel_area_km2"],
        },
        "ghmc_area_km2": inputs["ghmc_area_km2"],
        "valid_pixels": inputs["valid_pixels"],
        "valid_area_km2": assessed_area,
        "valid_percent_of_ghmc_pixel_centers": (
            100.0 * inputs["valid_pixels"] / inputs["ghmc_pixel_centers"]
        ),
        "high_or_very_high_area_km2": _mask_area(high_mask, inputs["pixel_area_km2"]),
        "high_or_very_high_percent": 100.0 * _mask_area(high_mask, inputs["pixel_area_km2"]) / assessed_area,
        "persistent_heat_focus_area_km2": _mask_area(focus, inputs["pixel_area_km2"]),
        "built_up_area_km2": _mask_area(built_mask, inputs["pixel_area_km2"]),
        "vegetation_area_km2": _mask_area(vegetation_mask, inputs["pixel_area_km2"]),
        "low_vegetation_area_km2": _mask_area(low_vegetation_mask, inputs["pixel_area_km2"]),
        "ward_count": len(inputs["ward_records"]),
        "ward_boundary_coverage_percent": (
            100.0 * inputs["ward_coverage_km2"] / inputs["ghmc_area_km2"]
        ),
        "ghmc_area_without_ward_polygon_km2": ghmc_area_without_ward_polygon,
        "priority_area": priority_area,
        "interventions": intervention_summaries,
        "ward_recommendations": ward_rows,
        "screening_rules": {
            "required_susceptibility_categories": ["High", "Very High"],
            "minimum_hotspot_frequency": MIN_HOTSPOT_FREQUENCY,
            "hotspot_observation_count": 4,
            "low_vegetation_risk_score_minimum": LOW_VEGETATION_RISK_THRESHOLD,
            "high_ndbi_risk_score_minimum": BUILT_SURFACE_RISK_THRESHOLD,
            "low_ndwi_risk_score_minimum": LOW_MOISTURE_RISK_THRESHOLD,
            "water_ndwi_risk_score_maximum": WATER_NDWI_RISK_MAX,
            "proximity_distance_m": PROXIMITY_METERS,
            "priority_1_minimum_share": 0.5,
            "priority_2_minimum_share": 0.5,
        },
        "area_semantics": (
            "screened raster area is a rule-matching evidence footprint, not confirmed "
            "available or treatable intervention area; estimated intervention area is null"
        ),
        "output_paths": {
            "geojson": "data/processed/cooling_recommendations/cooling_recommendations.geojson",
            "ward_csv": "data/processed/cooling_recommendations/ward_recommendations.csv",
            "dashboard": "data/processed/cooling_recommendations/cooling_dashboard.json",
            "priority_raster": "data/processed/cooling_recommendations/intervention_priority.tif",
            "priority_map": "data/processed/visualizations/intervention_priority_map.png",
        },
    }
    write_json(
        OUTPUT_DIR / "cooling_summary.json",
        {key: value for key, value in summary.items() if key != "ward_recommendations"},
        overwrite=overwrite,
    )
    dashboard = {
        "schema_version": 1,
        "generated_utc": summary["generated_utc"],
        "summary": {
            key: value
            for key, value in summary.items()
            if key not in {"ward_recommendations", "priority_area", "interventions"}
        },
        "priority_area": priority_area,
        "interventions": intervention_summaries,
        "wards": ward_rows,
        "caveats": [
            "Screening zones do not confirm site availability, ownership, or engineering suitability.",
            "No intervention area or temperature reduction is estimated.",
            "Phase 7 is not ground-truth validated and is not a human heat-risk model.",
            "Phase 5 bare-land and agricultural labels have weak precision and do not trigger rules.",
            "Hotspot frequency covers four Landsat dates over 24 days, not a long-term trend.",
        ],
    }
    write_json(
        OUTPUT_DIR / "cooling_dashboard.json",
        dashboard,
        overwrite=overwrite,
    )
    summary["_ghmc"] = inputs["ghmc"]
    report_summary = {
        key: value for key, value in summary.items() if key != "_ghmc"
    }
    write_text(REPORT_PATH, _report_text(report_summary), overwrite=overwrite)
    validation = validate_outputs(summary)
    summary.pop("_ghmc")
    summary["validation"] = validation
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace Phase 8 outputs only; Phase 1–7 data are never modified.",
    )
    arguments = parser.parse_args()
    summary = run(overwrite=arguments.overwrite)
    print(json.dumps({key: value for key, value in summary.items() if key != "ward_recommendations"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
