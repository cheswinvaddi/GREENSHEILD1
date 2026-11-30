"""SQLAlchemy models for persisted GREEN SHIELD analysis products."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


class Ward(Base):
    __tablename__ = "wards"
    __table_args__ = (
        UniqueConstraint("ward_id", name="uq_wards_ward_id"),
        Index("ix_wards_ward_id", "ward_id"),
        Index("ix_wards_geometry_gist", "geometry", postgresql_using="gist"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ward_id: Mapped[str] = mapped_column(String(128), nullable=False)
    ward_name: Mapped[str] = mapped_column(String(256), nullable=False)
    geometry: Mapped[Any] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False),
        nullable=False,
    )
    area_km2: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SatelliteAcquisition(Base):
    __tablename__ = "satellite_acquisitions"
    __table_args__ = (
        UniqueConstraint(
            "acquisition_date",
            "satellite_name",
            "sensor_name",
            "data_source",
            name="uq_acquisition_source",
        ),
        Index("ix_satellite_acquisitions_date", "acquisition_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    acquisition_date: Mapped[date] = mapped_column(Date, nullable=False)
    satellite_name: Mapped[str] = mapped_column(String(128), nullable=False)
    sensor_name: Mapped[str] = mapped_column(String(128), nullable=False)
    data_source: Mapped[str] = mapped_column(String(512), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class HeatStatistic(Base):
    __tablename__ = "heat_statistics"
    __table_args__ = (
        UniqueConstraint("ward_id", "acquisition_id", name="uq_heat_ward_acquisition"),
        Index("ix_heat_statistics_ward_id", "ward_id"),
        Index("ix_heat_statistics_acquisition_id", "acquisition_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ward_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("wards.ward_id", ondelete="CASCADE"), nullable=False
    )
    acquisition_id: Mapped[int] = mapped_column(
        ForeignKey("satellite_acquisitions.id", ondelete="CASCADE"), nullable=False
    )
    mean_lst: Mapped[float | None] = mapped_column(Float)
    min_lst: Mapped[float | None] = mapped_column(Float)
    max_lst: Mapped[float | None] = mapped_column(Float)
    hotspot_area_km2: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LandCoverStatistic(Base):
    __tablename__ = "land_cover_statistics"
    __table_args__ = (
        UniqueConstraint("ward_id", name="uq_land_cover_ward"),
        Index("ix_land_cover_statistics_ward_id", "ward_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ward_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("wards.ward_id", ondelete="CASCADE"), nullable=False
    )
    built_up_area_km2: Mapped[float | None] = mapped_column(Float)
    vegetation_area_km2: Mapped[float | None] = mapped_column(Float)
    water_area_km2: Mapped[float | None] = mapped_column(Float)
    bare_land_area_km2: Mapped[float | None] = mapped_column(Float)
    agricultural_area_km2: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class HeatSusceptibility(Base):
    __tablename__ = "heat_susceptibility"
    __table_args__ = (
        UniqueConstraint("ward_id", name="uq_susceptibility_ward"),
        Index("ix_heat_susceptibility_ward_id", "ward_id"),
        Index("ix_heat_susceptibility_category", "susceptibility_category"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ward_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("wards.ward_id", ondelete="CASCADE"), nullable=False
    )
    susceptibility_score: Mapped[float | None] = mapped_column(Float)
    susceptibility_category: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CoolingRecommendation(Base):
    __tablename__ = "cooling_recommendations"
    __table_args__ = (
        UniqueConstraint("source_key", name="uq_recommendation_source_key"),
        Index("ix_cooling_recommendations_ward_id", "ward_id"),
        Index(
            "ix_cooling_recommendations_geometry_gist",
            "geometry",
            postgresql_using="gist",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ward_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("wards.ward_id", ondelete="SET NULL")
    )
    source_ward_id: Mapped[str | None] = mapped_column(String(128))
    intervention_type: Mapped[str] = mapped_column(String(64), nullable=False)
    priority_level: Mapped[str] = mapped_column(String(128), nullable=False)
    supporting_indicators: Mapped[dict[str, Any]] = mapped_column(
        JSON_DOCUMENT, nullable=False
    )
    geometry: Mapped[Any] = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False),
        nullable=False,
    )
    screened_area_km2: Mapped[float | None] = mapped_column(Float)
    source_key: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class InterventionScenario(Base):
    __tablename__ = "intervention_scenarios"
    __table_args__ = (
        UniqueConstraint("scenario_id", name="uq_intervention_scenario_id"),
        Index("ix_intervention_scenarios_type", "intervention_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scenario_id: Mapped[str] = mapped_column(String(128), nullable=False)
    intervention_type: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_percentage: Mapped[float | None] = mapped_column(Float)
    selected_area_km2: Mapped[float | None] = mapped_column(Float)
    actual_coverage_percentage: Mapped[float | None] = mapped_column(Float)
    temperature_change_estimated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
