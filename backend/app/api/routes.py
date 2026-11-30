"""Read-only REST endpoints for existing GREEN SHIELD products."""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import ValidationError

from backend.app.schemas.products import (
    AcquisitionInfo,
    DashboardSummary,
    FeatureCollection,
    HealthResponse,
    HotspotInfo,
    ScenarioCatalog,
    WardRecommendationStatisticsResponse,
    WardStatisticsResponse,
)
from backend.app.schemas.raster import RasterSubset
from backend.app.services.data_service import ProductService
from backend.app.services.raster_service import RasterService

router = APIRouter()
logger = logging.getLogger("greenshield.api")


class GeoJSONResponse(JSONResponse):
    media_type = "application/geo+json"


def _products(request: Request) -> ProductService:
    return request.app.state.product_service


def _rasters(request: Request) -> RasterService:
    return request.app.state.raster_service


def _raster_subset(
    col_off: int | None = Query(default=None, ge=0),
    row_off: int | None = Query(default=None, ge=0),
    width: int | None = Query(default=None, gt=0),
    height: int | None = Query(default=None, gt=0),
    west: float | None = Query(default=None, ge=-180, le=180),
    south: float | None = Query(default=None, ge=-90, le=90),
    east: float | None = Query(default=None, ge=-180, le=180),
    north: float | None = Query(default=None, ge=-90, le=90),
) -> RasterSubset:
    try:
        return RasterSubset(
            col_off=col_off,
            row_off=row_off,
            width=width,
            height=height,
            west=west,
            south=south,
            east=east,
            north=north,
        )
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc


def _raster_response(
    request: Request,
    product: str,
    path: Path,
    subset: RasterSubset,
) -> Response:
    payload, metadata = _rasters(request).read_window(path, subset)
    logger.info(
        "Served raster product=%s size=%sx%s crs=%s",
        product,
        metadata["width"],
        metadata["height"],
        metadata["crs"],
    )
    return Response(
        content=payload,
        media_type="image/tiff",
        headers={
            "Content-Disposition": f'attachment; filename="{metadata["filename"]}"',
            "X-Raster-CRS": metadata["crs"],
            "X-Raster-Width": str(metadata["width"]),
            "X-Raster-Height": str(metadata["height"]),
            "X-Raster-Window": metadata["window"],
        },
    )


@router.get("/health", response_model=HealthResponse, tags=["system"])
def health(request: Request) -> HealthResponse:
    return HealthResponse(
        status="ok",
        api_version=request.app.version,
        data_directory_configured=request.app.state.settings.data_dir.is_dir(),
    )


@router.get("/acquisitions", response_model=list[AcquisitionInfo], tags=["satellite"])
def acquisitions(
    service: Annotated[ProductService, Depends(_products)],
) -> list[AcquisitionInfo]:
    """List processed satellite acquisitions and the products available by date."""
    return [
        AcquisitionInfo.model_validate(item)
        for item in service.list_acquisitions()
    ]


@router.get("/dashboard/summary", response_model=DashboardSummary, tags=["dashboard"])
def dashboard_summary(
    service: Annotated[ProductService, Depends(_products)],
) -> DashboardSummary:
    """Expose precomputed project summaries for the frontend dashboard."""
    return DashboardSummary.model_validate(service.dashboard_summary())


@router.get(
    "/heat-maps/{acquisition_date}",
    response_class=Response,
    responses={200: {"content": {"image/tiff": {"schema": {"type": "string", "format": "binary"}}}}},
    tags=["rasters"],
)
def heat_map(
    request: Request,
    acquisition_date: date,
    subset: Annotated[RasterSubset, Depends(_raster_subset)],
    layer: Literal["lst", "intensity"] = Query(
        default="lst",
        description="Landsat surface temperature in Celsius or scene-relative heat intensity.",
    ),
) -> Response:
    """Return a Landsat LST or scene-relative intensity GeoTIFF, optionally windowed."""
    path = _products(request).heat_map_path(acquisition_date, layer)
    return _raster_response(request, f"heat-map:{layer}", path, subset)


@router.get(
    "/land-cover",
    response_class=Response,
    responses={200: {"content": {"image/tiff": {"schema": {"type": "string", "format": "binary"}}}}},
    tags=["rasters"],
)
def land_cover(
    request: Request,
    subset: Annotated[RasterSubset, Depends(_raster_subset)],
) -> Response:
    """Return the existing five-class land-cover GeoTIFF."""
    path = _products(request).land_cover_path()
    return _raster_response(request, "land-cover", path, subset)


@router.get(
    "/heat-susceptibility/{layer}",
    response_class=Response,
    responses={200: {"content": {"image/tiff": {"schema": {"type": "string", "format": "binary"}}}}},
    tags=["rasters"],
)
def heat_susceptibility(
    request: Request,
    layer: Literal["score", "class"],
    subset: Annotated[RasterSubset, Depends(_raster_subset)],
) -> Response:
    """Return the exploratory susceptibility score or category raster."""
    path = _products(request).susceptibility_path(layer)
    return _raster_response(request, f"susceptibility:{layer}", path, subset)


@router.get(
    "/hotspots/{acquisition_date}",
    response_class=Response,
    responses={200: {"content": {"image/tiff": {"schema": {"type": "string", "format": "binary"}}}}},
    tags=["rasters"],
)
def hotspot_raster(
    request: Request,
    acquisition_date: date,
    subset: Annotated[RasterSubset, Depends(_raster_subset)],
) -> Response:
    """Return the binary scene-relative hotspot GeoTIFF."""
    path = _products(request).hotspot_path(acquisition_date)
    return _raster_response(request, "hotspot", path, subset)


@router.get("/hotspots/{acquisition_date}/info", response_model=HotspotInfo, tags=["hotspots"])
def hotspot_info(
    acquisition_date: date,
    service: Annotated[ProductService, Depends(_products)],
) -> HotspotInfo:
    """Return precomputed hotspot and LST statistics for one acquisition."""
    return HotspotInfo.model_validate(service.hotspot_info(acquisition_date))


@router.get(
    "/wards/statistics",
    response_model=WardStatisticsResponse,
    tags=["wards"],
)
def ward_statistics(
    service: Annotated[ProductService, Depends(_products)],
    ward_id: str | None = Query(default=None, description="Optional source ward identifier."),
) -> WardStatisticsResponse:
    """Return Phase 7 susceptibility statistics for all wards or one ward."""
    return WardStatisticsResponse.model_validate(service.ward_statistics(ward_id))


@router.get(
    "/wards/recommendations",
    response_model=WardRecommendationStatisticsResponse,
    tags=["wards"],
)
def ward_recommendations(
    service: Annotated[ProductService, Depends(_products)],
    ward_id: str | None = Query(default=None, description="Optional source ward identifier."),
) -> WardRecommendationStatisticsResponse:
    """Return precomputed Phase 8 intervention-screening summaries by ward."""
    return WardRecommendationStatisticsResponse.model_validate(
        service.ward_recommendations(ward_id)
    )


@router.get(
    "/wards/boundaries",
    response_model=FeatureCollection,
    response_class=GeoJSONResponse,
    tags=["wards"],
)
def ward_boundaries(
    service: Annotated[ProductService, Depends(_products)],
) -> FeatureCollection:
    """Return the existing source GHMC ward boundaries as GeoJSON."""
    return FeatureCollection.model_validate(service.ward_boundaries())


@router.get(
    "/cooling-recommendations",
    response_model=FeatureCollection,
    response_class=GeoJSONResponse,
    tags=["recommendations"],
)
def cooling_recommendations(
    service: Annotated[ProductService, Depends(_products)],
    ward_id: str | None = Query(default=None),
    intervention_type: str | None = Query(
        default=None,
        pattern="^(tree_plantation|green_corridor|permeable_surfaces|waterbody_conservation|urban_parks|green_roofs|cool_roofs)$",
    ),
) -> FeatureCollection:
    """Return evidence-screened recommendations as filtered GeoJSON."""
    return FeatureCollection.model_validate(
        service.cooling_recommendations(ward_id, intervention_type)
    )


@router.get(
    "/intervention-scenarios",
    response_model=ScenarioCatalog,
    tags=["scenarios"],
)
def intervention_scenarios(
    service: Annotated[ProductService, Depends(_products)],
    intervention_type: str | None = Query(
        default=None,
        pattern="^(vegetation_increase|builtup_to_green_space|green_roofs|tree_coverage|green_corridors)$",
    ),
    percentage: float | None = Query(default=None, ge=0, le=100),
) -> ScenarioCatalog:
    """List the existing Phase 9 scenario outputs; this endpoint does not rerun simulations."""
    return ScenarioCatalog.model_validate(
        service.intervention_scenarios(intervention_type, percentage)
    )


@router.get(
    "/intervention-scenarios/{scenario_id}/raster",
    response_class=Response,
    responses={200: {"content": {"image/tiff": {"schema": {"type": "string", "format": "binary"}}}}},
    tags=["scenarios"],
)
def intervention_scenario_raster(
    request: Request,
    scenario_id: str,
    subset: Annotated[RasterSubset, Depends(_raster_subset)],
) -> Response:
    """Return the four-band Phase 9 scenario GeoTIFF, optionally windowed."""
    path = _products(request).scenario_raster_path(scenario_id)
    return _raster_response(request, f"scenario:{scenario_id}", path, subset)


@router.get(
    "/intervention-scenarios/{scenario_id}/map",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}}},
    tags=["scenarios"],
)
def intervention_scenario_map(
    scenario_id: str,
    service: Annotated[ProductService, Depends(_products)],
) -> FileResponse:
    """Return the pre-rendered scenario comparison map."""
    return FileResponse(
        service.scenario_map_path(scenario_id),
        media_type="image/png",
        filename=f"{scenario_id}.png",
    )
