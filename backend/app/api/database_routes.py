"""PostGIS-backed read endpoints over ingested project products."""

from __future__ import annotations

import json
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db.dependencies import get_database_session
from backend.app.db.models import (
    CoolingRecommendation,
    HeatStatistic,
    HeatSusceptibility,
    InterventionScenario,
    LandCoverStatistic,
    SatelliteAcquisition,
    Ward,
)
from backend.app.schemas.database import (
    DatabaseHeatStatistic,
    DatabaseLandCoverStatistic,
    DatabasePage,
    DatabaseRecommendation,
    DatabaseScenario,
    DatabaseSusceptibility,
    DatabaseWard,
    SpatialBounds,
)

database_router = APIRouter(tags=["database"])
SessionDependency = Annotated[Session, Depends(get_database_session)]
BoundsDependency = Annotated[SpatialBounds, Query()]


def _envelope(bounds: SpatialBounds):
    if not bounds.is_set:
        return None
    return func.ST_SetSRID(
        func.ST_MakeEnvelope(bounds.west, bounds.south, bounds.east, bounds.north),
        4326,
    )


def _page(
    session: Session,
    count_statement,
    rows_statement,
    limit: int,
    offset: int,
):
    total = int(session.scalar(count_statement) or 0)
    rows = session.execute(rows_statement.limit(limit).offset(offset)).all()
    return total, rows


def _geometry_json(value: str) -> dict:
    if not value:
        raise HTTPException(status_code=500, detail="A stored spatial feature has no geometry.")
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=500,
            detail="A stored spatial feature has invalid GeoJSON.",
        ) from exc


@database_router.get("/wards", response_model=DatabasePage[DatabaseWard])
def list_database_wards(
    session: SessionDependency,
    bounds: BoundsDependency,
    susceptibility_category: str | None = Query(
        default=None,
        pattern="^(Very Low|Low|Moderate|High|Very High)$",
    ),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> DatabasePage[DatabaseWard]:
    statement = select(Ward, func.ST_AsGeoJSON(Ward.geometry))
    count_statement = select(func.count()).select_from(Ward)
    envelope = _envelope(bounds)
    if envelope is not None:
        predicate = func.ST_Intersects(Ward.geometry, envelope)
        statement = statement.where(predicate)
        count_statement = count_statement.where(predicate)
    if susceptibility_category is not None:
        statement = statement.join(
            HeatSusceptibility,
            HeatSusceptibility.ward_id == Ward.ward_id,
        ).where(HeatSusceptibility.susceptibility_category == susceptibility_category)
        count_statement = count_statement.join(
            HeatSusceptibility,
            HeatSusceptibility.ward_id == Ward.ward_id,
        ).where(HeatSusceptibility.susceptibility_category == susceptibility_category)
    statement = statement.order_by(Ward.ward_id)
    total, rows = _page(session, count_statement, statement, limit, offset)
    return DatabasePage[DatabaseWard](
        total=total,
        limit=limit,
        offset=offset,
        items=[
            DatabaseWard(
                ward_id=ward.ward_id,
                ward_name=ward.ward_name,
                area_km2=ward.area_km2,
                geometry=_geometry_json(geometry),
                created_at=ward.created_at,
            )
            for ward, geometry in rows
        ],
    )


@database_router.get("/wards/{ward_id:path}", response_model=DatabaseWard)
def get_database_ward(
    ward_id: str,
    session: SessionDependency,
) -> DatabaseWard:
    result = session.execute(
        select(Ward, func.ST_AsGeoJSON(Ward.geometry)).where(Ward.ward_id == ward_id)
    ).one_or_none()
    if result is None:
        raise HTTPException(status_code=404, detail=f"Ward {ward_id} is not available.")
    ward, geometry = result
    return DatabaseWard(
        ward_id=ward.ward_id,
        ward_name=ward.ward_name,
        area_km2=ward.area_km2,
        geometry=_geometry_json(geometry),
        created_at=ward.created_at,
    )


@database_router.get(
    "/heat-statistics",
    response_model=DatabasePage[DatabaseHeatStatistic],
)
def database_heat_statistics(
    session: SessionDependency,
    ward_id: str | None = Query(default=None),
    acquisition_date: date | None = Query(default=None),
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
) -> DatabasePage[DatabaseHeatStatistic]:
    statement = (
        select(HeatStatistic, SatelliteAcquisition)
        .join(SatelliteAcquisition, SatelliteAcquisition.id == HeatStatistic.acquisition_id)
    )
    count_statement = select(func.count()).select_from(
        HeatStatistic.__table__.join(
            SatelliteAcquisition.__table__,
            SatelliteAcquisition.id == HeatStatistic.acquisition_id,
        )
    )
    if ward_id is not None:
        statement = statement.where(HeatStatistic.ward_id == ward_id)
        count_statement = count_statement.where(HeatStatistic.ward_id == ward_id)
    if acquisition_date is not None:
        statement = statement.where(
            SatelliteAcquisition.acquisition_date == acquisition_date
        )
        count_statement = count_statement.where(
            SatelliteAcquisition.acquisition_date == acquisition_date
        )
    statement = statement.order_by(
        SatelliteAcquisition.acquisition_date,
        HeatStatistic.ward_id,
    )
    total, rows = _page(session, count_statement, statement, limit, offset)
    return DatabasePage[DatabaseHeatStatistic](
        total=total,
        limit=limit,
        offset=offset,
        items=[
            DatabaseHeatStatistic(
                ward_id=statistic.ward_id,
                acquisition_date=acquisition.acquisition_date,
                satellite_name=acquisition.satellite_name,
                sensor_name=acquisition.sensor_name,
                mean_lst=statistic.mean_lst,
                min_lst=statistic.min_lst,
                max_lst=statistic.max_lst,
                hotspot_area_km2=statistic.hotspot_area_km2,
                created_at=statistic.created_at,
            )
            for statistic, acquisition in rows
        ],
    )


@database_router.get(
    "/land-cover-statistics",
    response_model=DatabasePage[DatabaseLandCoverStatistic],
)
def database_land_cover_statistics(
    session: SessionDependency,
    ward_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> DatabasePage[DatabaseLandCoverStatistic]:
    statement = select(LandCoverStatistic)
    count_statement = select(func.count()).select_from(LandCoverStatistic)
    if ward_id is not None:
        statement = statement.where(LandCoverStatistic.ward_id == ward_id)
        count_statement = count_statement.where(LandCoverStatistic.ward_id == ward_id)
    statement = statement.order_by(LandCoverStatistic.ward_id)
    total, rows = _page(session, count_statement, statement, limit, offset)
    return DatabasePage[DatabaseLandCoverStatistic](
        total=total,
        limit=limit,
        offset=offset,
        items=[
            DatabaseLandCoverStatistic.model_validate(row[0])
            for row in rows
        ],
    )


@database_router.get(
    "/susceptibility",
    response_model=DatabasePage[DatabaseSusceptibility],
)
def database_susceptibility(
    session: SessionDependency,
    ward_id: str | None = Query(default=None),
    category: str | None = Query(
        default=None,
        pattern="^(Very Low|Low|Moderate|High|Very High)$",
    ),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> DatabasePage[DatabaseSusceptibility]:
    statement = select(HeatSusceptibility)
    count_statement = select(func.count()).select_from(HeatSusceptibility)
    if ward_id is not None:
        statement = statement.where(HeatSusceptibility.ward_id == ward_id)
        count_statement = count_statement.where(HeatSusceptibility.ward_id == ward_id)
    if category is not None:
        statement = statement.where(
            HeatSusceptibility.susceptibility_category == category
        )
        count_statement = count_statement.where(
            HeatSusceptibility.susceptibility_category == category
        )
    statement = statement.order_by(HeatSusceptibility.ward_id)
    total, rows = _page(session, count_statement, statement, limit, offset)
    return DatabasePage[DatabaseSusceptibility](
        total=total,
        limit=limit,
        offset=offset,
        items=[
            DatabaseSusceptibility.model_validate(row[0])
            for row in rows
        ],
    )


@database_router.get(
    "/recommendations",
    response_model=DatabasePage[DatabaseRecommendation],
)
def database_recommendations(
    session: SessionDependency,
    bounds: BoundsDependency,
    ward_id: str | None = Query(default=None),
    intervention_type: str | None = Query(default=None, min_length=1, max_length=64),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> DatabasePage[DatabaseRecommendation]:
    statement = select(
        CoolingRecommendation,
        func.ST_AsGeoJSON(CoolingRecommendation.geometry),
    )
    count_statement = select(func.count()).select_from(CoolingRecommendation)
    if ward_id is not None:
        statement = statement.where(CoolingRecommendation.source_ward_id == ward_id)
        count_statement = count_statement.where(
            CoolingRecommendation.source_ward_id == ward_id
        )
    if intervention_type is not None:
        statement = statement.where(
            CoolingRecommendation.intervention_type == intervention_type
        )
        count_statement = count_statement.where(
            CoolingRecommendation.intervention_type == intervention_type
        )
    envelope = _envelope(bounds)
    if envelope is not None:
        predicate = func.ST_Intersects(CoolingRecommendation.geometry, envelope)
        statement = statement.where(predicate)
        count_statement = count_statement.where(predicate)
    statement = statement.order_by(
        CoolingRecommendation.source_ward_id,
        CoolingRecommendation.intervention_type,
        CoolingRecommendation.id,
    )
    total, rows = _page(session, count_statement, statement, limit, offset)
    return DatabasePage[DatabaseRecommendation](
        total=total,
        limit=limit,
        offset=offset,
        items=[
            DatabaseRecommendation(
                id=recommendation.id,
                ward_id=recommendation.ward_id,
                source_ward_id=recommendation.source_ward_id,
                intervention_type=recommendation.intervention_type,
                priority_level=recommendation.priority_level,
                supporting_indicators=recommendation.supporting_indicators,
                geometry=_geometry_json(geometry),
                screened_area_km2=recommendation.screened_area_km2,
                created_at=recommendation.created_at,
            )
            for recommendation, geometry in rows
        ],
    )


@database_router.get(
    "/scenarios",
    response_model=DatabasePage[DatabaseScenario],
)
def database_scenarios(
    session: SessionDependency,
    intervention_type: str | None = Query(default=None, min_length=1, max_length=64),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> DatabasePage[DatabaseScenario]:
    statement = select(InterventionScenario)
    count_statement = select(func.count()).select_from(InterventionScenario)
    if intervention_type is not None:
        statement = statement.where(
            InterventionScenario.intervention_type == intervention_type
        )
        count_statement = count_statement.where(
            InterventionScenario.intervention_type == intervention_type
        )
    statement = statement.order_by(InterventionScenario.scenario_id)
    total, rows = _page(session, count_statement, statement, limit, offset)
    return DatabasePage[DatabaseScenario](
        total=total,
        limit=limit,
        offset=offset,
        items=[
            DatabaseScenario.model_validate(row[0])
            for row in rows
        ],
    )
