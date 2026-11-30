"""Idempotent ingestion of the project's existing geospatial products."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import math
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from geoalchemy2.shape import from_shape
from pyproj import CRS, Transformer
from rasterio.features import geometry_mask
from rasterio.windows import Window, from_bounds, transform as window_transform
from shapely import make_valid
from shapely.errors import GEOSException
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.ops import transform as transform_geometry
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.orm import Session

from backend.app.core.config import Settings
from backend.app.db.models import (
    CoolingRecommendation,
    HeatStatistic,
    HeatSusceptibility,
    InterventionScenario,
    LandCoverStatistic,
    SatelliteAcquisition,
    Ward,
)
from backend.app.services.data_service import ProductService

logger = logging.getLogger("greenshield.database.ingestion")

EXPECTED_RASTER_CRS = CRS.from_epsg(32644)
GEOMETRY_SRID = 4326
CLASS_AREAS = (
    ("Very Low", "Very Low area km2"),
    ("Low", "Low area km2"),
    ("Moderate", "Moderate area km2"),
    ("High", "High area km2"),
    ("Very High", "Very High area km2"),
)
LAND_COVER_FIELDS = {
    1: "built_up_area_km2",
    2: "vegetation_area_km2",
    3: "water_area_km2",
    4: "bare_land_area_km2",
    5: "agricultural_area_km2",
}


class IngestionError(RuntimeError):
    """An existing product is malformed or cannot be safely ingested."""


def _read_csv(path: Path) -> list[dict[str, str]]:
    try:
        with path.open(newline="", encoding="utf-8-sig") as source:
            reader = csv.DictReader(source)
            if reader.fieldnames is None:
                raise IngestionError(f"CSV has no header: {path}")
            return list(reader)
    except OSError as exc:
        raise IngestionError(f"Could not read required CSV product: {path}") from exc


def _read_feature_collection(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IngestionError(f"Could not read required GeoJSON product: {path}") from exc
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection" or not isinstance(
        payload.get("features"), list
    ):
        raise IngestionError(f"Expected a GeoJSON FeatureCollection: {path}")
    return payload["features"]


def _number(value: str | None, field: str) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        number = float(value)
    except ValueError as exc:
        raise IngestionError(f"Invalid numeric value for {field}.") from exc
    if not math.isfinite(number):
        raise IngestionError(f"Non-finite numeric value for {field}.")
    return number


def _bool(value: str, field: str) -> bool:
    normalized = value.strip().lower()
    if normalized not in {"true", "false"}:
        raise IngestionError(f"Invalid boolean value for {field}.")
    return normalized == "true"


def _as_multipolygon(raw_geometry: dict[str, Any]) -> tuple[MultiPolygon, bool]:
    geometry = shape(raw_geometry)
    repaired = not geometry.is_valid
    if repaired:
        geometry = make_valid(geometry)
    if geometry.is_empty:
        raise ValueError("geometry is empty")
    if isinstance(geometry, Polygon):
        result = MultiPolygon([geometry])
    elif isinstance(geometry, MultiPolygon):
        result = geometry
    else:
        polygons = [
            part
            for part in getattr(geometry, "geoms", ())
            if isinstance(part, Polygon)
        ]
        if not polygons:
            raise ValueError("geometry has no polygonal components")
        result = MultiPolygon(polygons)
    if result.is_empty or not result.is_valid:
        raise ValueError("geometry remains invalid after repair")
    return result, repaired


def _upsert(
    session: Session,
    model: type[Any],
    rows: list[dict[str, Any]],
    conflict_columns: tuple[str, ...],
    update_columns: tuple[str, ...],
) -> None:
    if not rows:
        return
    statement = postgresql_insert(model).values(rows)
    if not update_columns:
        session.execute(
            statement.on_conflict_do_nothing(
                index_elements=[getattr(model, column) for column in conflict_columns]
            )
        )
        return
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[getattr(model, column) for column in conflict_columns],
            set_={
                column: getattr(statement.excluded, column)
                for column in update_columns
            },
        )
    )


def _read_wards(data_dir: Path) -> tuple[list[dict[str, Any]], dict[str, MultiPolygon], Counter]:
    path = data_dir / "raw/boundaries/ghmc-wards.geojson"
    features = _read_feature_collection(path)
    records: list[dict[str, Any]] = []
    projected: dict[str, MultiPolygon] = {}
    counts: Counter = Counter()
    area_transformer = Transformer.from_crs(4326, EXPECTED_RASTER_CRS, always_xy=True)
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            counts["ward_invalid_feature"] += 1
            logger.warning("Skipping malformed ward feature %s.", index)
            continue
        properties = feature.get("properties") or {}
        if not isinstance(properties, dict):
            counts["ward_invalid_properties"] += 1
            logger.warning("Skipping ward feature %s with invalid properties.", index)
            continue
        ward_id = properties.get("@id")
        ward_name = properties.get("name")
        raw_geometry = feature.get("geometry")
        if not isinstance(ward_id, str) or not ward_id.strip():
            counts["ward_missing_id"] += 1
            logger.warning("Skipping ward feature %s without a source identifier.", index)
            continue
        if not isinstance(ward_name, str) or not ward_name.strip():
            counts["ward_missing_name"] += 1
            logger.warning("Skipping ward %s without a source name.", ward_id)
            continue
        if not isinstance(raw_geometry, dict):
            counts["ward_missing_geometry"] += 1
            logger.warning("Skipping ward %s without geometry.", ward_id)
            continue
        try:
            geometry, repaired = _as_multipolygon(raw_geometry)
            projected_geometry = transform_geometry(area_transformer.transform, geometry)
            if projected_geometry.is_empty or not projected_geometry.is_valid:
                raise ValueError("projected geometry is invalid")
            area_km2 = projected_geometry.area / 1_000_000
            if not math.isfinite(area_km2) or area_km2 <= 0:
                raise ValueError("projected area is not positive and finite")
        except (GEOSException, TypeError, ValueError) as exc:
            counts["ward_invalid_geometry"] += 1
            logger.warning("Skipping invalid ward geometry ward_id=%s reason=%s", ward_id, exc)
            continue
        if repaired:
            counts["ward_geometry_repaired"] += 1
            logger.warning("Repaired invalid ward geometry ward_id=%s.", ward_id)
        records.append(
            {
                "ward_id": ward_id,
                "ward_name": ward_name.strip(),
                "geometry": from_shape(geometry, srid=GEOMETRY_SRID),
                "area_km2": area_km2,
            }
        )
        projected[ward_id] = projected_geometry
    return records, projected, counts


def _window_for_geometry(
    dataset: rasterio.io.DatasetReader,
    projected_geometry: MultiPolygon,
) -> tuple[Window, np.ndarray] | None:
    if dataset.crs is None or CRS.from_user_input(dataset.crs) != EXPECTED_RASTER_CRS:
        raise IngestionError(f"Expected raster CRS EPSG:32644: {dataset.name}")
    raw_window = from_bounds(*projected_geometry.bounds, transform=dataset.transform)
    col_start = max(0, math.floor(raw_window.col_off))
    row_start = max(0, math.floor(raw_window.row_off))
    col_stop = min(dataset.width, math.ceil(raw_window.col_off + raw_window.width))
    row_stop = min(dataset.height, math.ceil(raw_window.row_off + raw_window.height))
    if col_stop <= col_start or row_stop <= row_start:
        return None
    window = Window(col_start, row_start, col_stop - col_start, row_stop - row_start)
    inside = geometry_mask(
        [mapping(projected_geometry)],
        out_shape=(int(window.height), int(window.width)),
        transform=window_transform(window, dataset.transform),
        all_touched=False,
        invert=True,
    )
    return window, inside


def _valid_pixels(
    values: np.ndarray,
    geometry_mask_values: np.ndarray,
    nodata: int | float | None,
) -> np.ndarray:
    valid = geometry_mask_values & np.isfinite(values)
    if nodata is not None:
        valid &= values != nodata
    return valid


def _scene_rasters(data_dir: Path) -> list[tuple[date, str, Path, Path]]:
    result: list[tuple[date, str, Path, Path]] = []
    lst_dir = data_dir / "processed/landsat/lst"
    hotspot_dir = data_dir / "processed/urban_heat"
    for lst_path in sorted(lst_dir.glob("*_LST_C.tif")):
        match = re.search(r"_(20\d{6})_", lst_path.name)
        if match is None:
            continue
        acquisition_date = date.fromisoformat(
            f"{match.group(1)[:4]}-{match.group(1)[4:6]}-{match.group(1)[6:]}"
        )
        scene_id = lst_path.name.removesuffix("_LST_C.tif")
        hotspot_path = hotspot_dir / f"hotspots_{acquisition_date.isoformat()}.tif"
        result.append((acquisition_date, scene_id, lst_path, hotspot_path))
    return result


def _heat_rows(
    data_dir: Path,
    projected_wards: dict[str, MultiPolygon],
    acquisition_ids: dict[str, int],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for _, scene_id, lst_path, hotspot_path in _scene_rasters(data_dir):
        acquisition_id = acquisition_ids.get(scene_id)
        if acquisition_id is None:
            continue
        try:
            lst_dataset = rasterio.open(lst_path)
        except OSError as exc:
            raise IngestionError(f"Could not read LST raster {lst_path}") from exc
        with lst_dataset as lst:
            hotspot_context = (
                rasterio.open(hotspot_path)
                if hotspot_path.is_file()
                else None
            )
            try:
                if hotspot_context is not None and (
                    hotspot_context.crs != lst.crs
                    or hotspot_context.transform != lst.transform
                    or hotspot_context.shape != lst.shape
                ):
                    raise IngestionError(
                        f"Hotspot raster grid differs from LST raster: {hotspot_path}"
                    )
                pixel_area_km2 = abs(
                    lst.transform.a * lst.transform.e
                    - lst.transform.b * lst.transform.d
                ) / 1_000_000
                for ward_id, geometry in projected_wards.items():
                    window_mask = _window_for_geometry(lst, geometry)
                    if window_mask is None:
                        rows.append(
                            {
                                "ward_id": ward_id,
                                "acquisition_id": acquisition_id,
                                "mean_lst": None,
                                "min_lst": None,
                                "max_lst": None,
                                "hotspot_area_km2": None,
                            }
                        )
                        continue
                    window, inside = window_mask
                    lst_values = lst.read(1, window=window, masked=False)
                    valid = _valid_pixels(lst_values, inside, lst.nodata)
                    if not valid.any():
                        mean_lst = min_lst = max_lst = hotspot_area = None
                    else:
                        valid_values = lst_values[valid].astype(np.float64, copy=False)
                        mean_lst = float(np.mean(valid_values))
                        min_lst = float(np.min(valid_values))
                        max_lst = float(np.max(valid_values))
                        if hotspot_context is None:
                            hotspot_area = None
                        else:
                            hotspot_values = hotspot_context.read(1, window=window, masked=False)
                            hotspot_valid = _valid_pixels(
                                hotspot_values, inside, hotspot_context.nodata
                            )
                            matching_valid = hotspot_valid & valid
                            if np.count_nonzero(matching_valid) != np.count_nonzero(valid):
                                hotspot_area = None
                            else:
                                hotspot_area = float(
                                    np.count_nonzero(
                                        (hotspot_values == 1) & matching_valid
                                    )
                                    * pixel_area_km2
                                )
                    rows.append(
                        {
                            "ward_id": ward_id,
                            "acquisition_id": acquisition_id,
                            "mean_lst": mean_lst,
                            "min_lst": min_lst,
                            "max_lst": max_lst,
                            "hotspot_area_km2": hotspot_area,
                        }
                    )
            finally:
                if hotspot_context is not None:
                    hotspot_context.close()
    return rows


def _land_cover_rows(
    data_dir: Path,
    projected_wards: dict[str, MultiPolygon],
) -> list[dict[str, Any]]:
    path = data_dir / "processed/land_cover/land_cover_2025-05-07.tif"
    try:
        dataset = rasterio.open(path)
    except OSError as exc:
        raise IngestionError(f"Could not read land-cover raster {path}") from exc
    with dataset as raster:
        pixel_area_km2 = abs(
            raster.transform.a * raster.transform.e
            - raster.transform.b * raster.transform.d
        ) / 1_000_000
        rows: list[dict[str, Any]] = []
        for ward_id, geometry in projected_wards.items():
            window_mask = _window_for_geometry(raster, geometry)
            counts = {class_id: 0 for class_id in LAND_COVER_FIELDS}
            valid_count = 0
            if window_mask is not None:
                window, inside = window_mask
                values = raster.read(1, window=window, masked=False)
                valid = _valid_pixels(values, inside, raster.nodata)
                valid &= np.isin(values, tuple(LAND_COVER_FIELDS))
                valid_count = int(np.count_nonzero(valid))
                counts = {
                    class_id: int(np.count_nonzero(valid & (values == class_id)))
                    for class_id in LAND_COVER_FIELDS
                }
            rows.append(
                {
                    "ward_id": ward_id,
                    **{
                        field: (
                            counts[class_id] * pixel_area_km2
                            if valid_count > 0
                            else None
                        )
                        for class_id, field in LAND_COVER_FIELDS.items()
                    },
                }
            )
    return rows


def _susceptibility_rows(
    data_dir: Path,
    known_wards: set[str],
) -> tuple[list[dict[str, Any]], Counter]:
    path = data_dir / "processed/heat_susceptibility/ward_susceptibility_summary.csv"
    records: list[dict[str, Any]] = []
    counts: Counter = Counter()
    for row in _read_csv(path):
        ward_id = row.get("ward_id")
        if ward_id not in known_wards:
            counts["susceptibility_unknown_ward"] += 1
            logger.warning("Skipping susceptibility row for unknown ward_id=%s.", ward_id)
            continue
        class_areas = [
            (name, _number(row.get(field), field))
            for name, field in CLASS_AREAS
        ]
        available = [(name, area) for name, area in class_areas if area is not None]
        category = (
            max(available, key=lambda item: item[1])[0]
            if available and any(area > 0 for _, area in available)
            else None
        )
        records.append(
            {
                "ward_id": ward_id,
                "susceptibility_score": _number(
                    row.get("mean_susceptibility_score"), "mean_susceptibility_score"
                ),
                "susceptibility_category": category,
            }
        )
    return records, counts


def _recommendation_rows(
    data_dir: Path,
    known_wards: set[str],
) -> tuple[list[dict[str, Any]], Counter]:
    path = data_dir / "processed/cooling_recommendations/cooling_recommendations.geojson"
    features = _read_feature_collection(path)
    records: list[dict[str, Any]] = []
    counts: Counter = Counter()
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            counts["recommendation_invalid_feature"] += 1
            logger.warning("Skipping malformed recommendation feature %s.", index)
            continue
        properties = feature.get("properties") or {}
        if not isinstance(properties, dict):
            counts["recommendation_invalid_properties"] += 1
            logger.warning("Skipping recommendation feature %s with invalid properties.", index)
            continue
        raw_geometry = feature.get("geometry")
        if not isinstance(raw_geometry, dict):
            counts["recommendation_missing_geometry"] += 1
            logger.warning("Skipping recommendation feature %s without geometry.", index)
            continue
        try:
            geometry, repaired = _as_multipolygon(raw_geometry)
        except (GEOSException, TypeError, ValueError) as exc:
            counts["recommendation_invalid_geometry"] += 1
            logger.warning("Skipping invalid recommendation feature %s: %s", index, exc)
            continue
        if repaired:
            counts["recommendation_geometry_repaired"] += 1
            logger.warning("Repaired invalid recommendation geometry feature=%s.", index)
        source_ward_id = properties.get("ward_id")
        ward_id = source_ward_id if source_ward_id in known_wards else None
        if source_ward_id and ward_id is None:
            counts["recommendation_unmatched_ward"] += 1
        source_key = hashlib.sha256(
            json.dumps(
                {"geometry": raw_geometry, "properties": properties},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        indicators = dict(properties)
        records.append(
            {
                "ward_id": ward_id,
                "source_ward_id": source_ward_id,
                "intervention_type": str(properties.get("intervention_type", "unknown")),
                "priority_level": str(properties.get("priority_level", "unspecified")),
                "supporting_indicators": indicators,
                "geometry": from_shape(geometry, srid=GEOMETRY_SRID),
                "screened_area_km2": _number(
                    str(properties.get("screened_area_km2", ""))
                    if properties.get("screened_area_km2") is not None
                    else "",
                    "screened_area_km2",
                ),
                "source_key": source_key,
            }
        )
    return records, counts


def _scenario_rows(data_dir: Path) -> list[dict[str, Any]]:
    path = data_dir / "processed/cooling_simulation/scenario_comparison.csv"
    records: list[dict[str, Any]] = []
    for row in _read_csv(path):
        scenario_id = row.get("scenario_id", "")
        match = re.fullmatch(r"([a-z0-9_]+)_p(\d+(?:p\d+)?)", scenario_id)
        if match is None:
            raise IngestionError(f"Invalid scenario identifier in source CSV: {scenario_id}")
        temperature_estimated = _bool(
            row.get("temperature_change_estimated", ""), "temperature_change_estimated"
        )
        if temperature_estimated:
            raise IngestionError(
                f"Scenario {scenario_id} claims estimated temperature change; refusing import."
            )
        records.append(
            {
                "scenario_id": scenario_id,
                "intervention_type": match.group(1),
                "requested_percentage": _number(
                    row.get("requested_percent_of_eligible"), "requested percentage"
                ),
                "selected_area_km2": _number(
                    row.get("selected_area_km2"), "selected area"
                ),
                "actual_coverage_percentage": _number(
                    row.get("actual_coverage_percent_of_eligible"),
                    "actual coverage percentage",
                ),
                "temperature_change_estimated": temperature_estimated,
            }
        )
    return records


def ingest_all(session: Session, data_dir: Path) -> dict[str, Any]:
    """Upsert current source products and return explicit coverage/skip counts."""
    data_dir = data_dir.resolve()
    ward_records, projected_wards, counts = _read_wards(data_dir)
    _upsert(
        session,
        Ward,
        ward_records,
        ("ward_id",),
        ("ward_name", "geometry", "area_km2"),
    )
    session.flush()
    known_wards = set(projected_wards)

    product_service = ProductService(
        Settings(project_root=data_dir.parent, data_dir=data_dir)
    )
    acquisitions = product_service.list_acquisitions()
    acquisition_records: list[dict[str, Any]] = []
    for item in acquisitions:
        satellite = str(item["satellite"])
        scene_id = str(item["scene_id"])
        sensor_name = (
            "MSI"
            if satellite.startswith("Sentinel")
            else "OLI/TIRS"
            if satellite == "Landsat 8"
            else "OLI-2/TIRS-2"
        )
        acquisition_records.append(
            {
                "acquisition_date": date.fromisoformat(item["acquisition_date"]),
                "satellite_name": satellite,
                "sensor_name": sensor_name,
                "data_source": scene_id,
            }
        )
    _upsert(
        session,
        SatelliteAcquisition,
        acquisition_records,
        ("acquisition_date", "satellite_name", "sensor_name", "data_source"),
        (),
    )
    session.flush()
    acquisition_ids = {
        row.data_source: row.id
        for row in session.scalars(select(SatelliteAcquisition)).all()
    }

    heat_records = _heat_rows(data_dir, projected_wards, acquisition_ids)
    _upsert(
        session,
        HeatStatistic,
        heat_records,
        ("ward_id", "acquisition_id"),
        ("mean_lst", "min_lst", "max_lst", "hotspot_area_km2"),
    )

    land_cover_records = _land_cover_rows(data_dir, projected_wards)
    _upsert(
        session,
        LandCoverStatistic,
        land_cover_records,
        ("ward_id",),
        (
            "built_up_area_km2",
            "vegetation_area_km2",
            "water_area_km2",
            "bare_land_area_km2",
            "agricultural_area_km2",
        ),
    )

    susceptibility_records, susceptibility_counts = _susceptibility_rows(
        data_dir, known_wards
    )
    counts.update(susceptibility_counts)
    _upsert(
        session,
        HeatSusceptibility,
        susceptibility_records,
        ("ward_id",),
        ("susceptibility_score", "susceptibility_category"),
    )

    recommendation_records, recommendation_counts = _recommendation_rows(
        data_dir, known_wards
    )
    counts.update(recommendation_counts)
    _upsert(
        session,
        CoolingRecommendation,
        recommendation_records,
        ("source_key",),
        (
            "ward_id",
            "source_ward_id",
            "intervention_type",
            "priority_level",
            "supporting_indicators",
            "geometry",
            "screened_area_km2",
        ),
    )

    scenario_records = _scenario_rows(data_dir)
    _upsert(
        session,
        InterventionScenario,
        scenario_records,
        ("scenario_id",),
        (
            "intervention_type",
            "requested_percentage",
            "selected_area_km2",
            "actual_coverage_percentage",
            "temperature_change_estimated",
        ),
    )
    return {
        "wards": len(ward_records),
        "satellite_acquisitions": len(acquisition_records),
        "heat_statistics": len(heat_records),
        "land_cover_statistics": len(land_cover_records),
        "heat_susceptibility": len(susceptibility_records),
        "cooling_recommendations": len(recommendation_records),
        "intervention_scenarios": len(scenario_records),
        "skipped_or_repaired": dict(counts),
        "source_coverage": {
            "ward_boundaries": "Existing 145-feature GHMC ward GeoJSON; not assumed to cover GHMC fully.",
            "heat_statistics": "Zonal summaries of existing Landsat LST and hotspot rasters; missing pixels remain null.",
            "land_cover_statistics": "Zonal summaries of classified pixels; unclassified areas are not filled.",
            "susceptibility": "Existing ward summary CSV; category is the largest reported class area.",
            "recommendations": "Existing GeoJSON; GHMC_UNASSIGNED features retain source_ward_id and have nullable ward_id.",
            "scenarios": "Existing Phase 9 scenario comparison CSV; no temperature change is estimated.",
        },
    }
