"""Create GREEN SHIELD PostGIS tables and indexes.

Revision ID: 20261130_01
Revises:
Create Date: 2026-11-30
"""

from __future__ import annotations

from alembic import op
import geoalchemy2
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261130_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public")

    op.create_table(
        "wards",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ward_id", sa.String(length=128), nullable=False),
        sa.Column("ward_name", sa.String(length=256), nullable=False),
        sa.Column(
            "geometry",
            geoalchemy2.Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.Column("area_km2", sa.Float(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ward_id", name="uq_wards_ward_id"),
    )
    op.create_index("ix_wards_ward_id", "wards", ["ward_id"], unique=False)
    op.create_index(
        "ix_wards_geometry_gist",
        "wards",
        ["geometry"],
        unique=False,
        postgresql_using="gist",
    )

    op.create_table(
        "satellite_acquisitions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("acquisition_date", sa.Date(), nullable=False),
        sa.Column("satellite_name", sa.String(length=128), nullable=False),
        sa.Column("sensor_name", sa.String(length=128), nullable=False),
        sa.Column("data_source", sa.String(length=512), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "acquisition_date",
            "satellite_name",
            "sensor_name",
            "data_source",
            name="uq_acquisition_source",
        ),
    )
    op.create_index(
        "ix_satellite_acquisitions_date",
        "satellite_acquisitions",
        ["acquisition_date"],
        unique=False,
    )

    op.create_table(
        "heat_statistics",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ward_id", sa.String(length=128), nullable=False),
        sa.Column("acquisition_id", sa.Integer(), nullable=False),
        sa.Column("mean_lst", sa.Float(), nullable=True),
        sa.Column("min_lst", sa.Float(), nullable=True),
        sa.Column("max_lst", sa.Float(), nullable=True),
        sa.Column("hotspot_area_km2", sa.Float(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["acquisition_id"],
            ["satellite_acquisitions.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["ward_id"], ["wards.ward_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "ward_id",
            "acquisition_id",
            name="uq_heat_ward_acquisition",
        ),
    )
    op.create_index("ix_heat_statistics_ward_id", "heat_statistics", ["ward_id"])
    op.create_index(
        "ix_heat_statistics_acquisition_id",
        "heat_statistics",
        ["acquisition_id"],
    )

    op.create_table(
        "land_cover_statistics",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ward_id", sa.String(length=128), nullable=False),
        sa.Column("built_up_area_km2", sa.Float(), nullable=True),
        sa.Column("vegetation_area_km2", sa.Float(), nullable=True),
        sa.Column("water_area_km2", sa.Float(), nullable=True),
        sa.Column("bare_land_area_km2", sa.Float(), nullable=True),
        sa.Column("agricultural_area_km2", sa.Float(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["ward_id"], ["wards.ward_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ward_id", name="uq_land_cover_ward"),
    )
    op.create_index(
        "ix_land_cover_statistics_ward_id",
        "land_cover_statistics",
        ["ward_id"],
    )

    op.create_table(
        "heat_susceptibility",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ward_id", sa.String(length=128), nullable=False),
        sa.Column("susceptibility_score", sa.Float(), nullable=True),
        sa.Column("susceptibility_category", sa.String(length=32), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["ward_id"], ["wards.ward_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ward_id", name="uq_susceptibility_ward"),
    )
    op.create_index(
        "ix_heat_susceptibility_ward_id",
        "heat_susceptibility",
        ["ward_id"],
    )
    op.create_index(
        "ix_heat_susceptibility_category",
        "heat_susceptibility",
        ["susceptibility_category"],
    )

    op.create_table(
        "cooling_recommendations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ward_id", sa.String(length=128), nullable=True),
        sa.Column("source_ward_id", sa.String(length=128), nullable=True),
        sa.Column("intervention_type", sa.String(length=64), nullable=False),
        sa.Column("priority_level", sa.String(length=128), nullable=False),
        sa.Column(
            "supporting_indicators",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "geometry",
            geoalchemy2.Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.Column("screened_area_km2", sa.Float(), nullable=True),
        sa.Column("source_key", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["ward_id"], ["wards.ward_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_key", name="uq_recommendation_source_key"),
    )
    op.create_index(
        "ix_cooling_recommendations_ward_id",
        "cooling_recommendations",
        ["ward_id"],
    )
    op.create_index(
        "ix_cooling_recommendations_geometry_gist",
        "cooling_recommendations",
        ["geometry"],
        unique=False,
        postgresql_using="gist",
    )

    op.create_table(
        "intervention_scenarios",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("scenario_id", sa.String(length=128), nullable=False),
        sa.Column("intervention_type", sa.String(length=64), nullable=False),
        sa.Column("requested_percentage", sa.Float(), nullable=True),
        sa.Column("selected_area_km2", sa.Float(), nullable=True),
        sa.Column("actual_coverage_percentage", sa.Float(), nullable=True),
        sa.Column(
            "temperature_change_estimated",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scenario_id", name="uq_intervention_scenario_id"),
    )
    op.create_index(
        "ix_intervention_scenarios_type",
        "intervention_scenarios",
        ["intervention_type"],
    )


def downgrade() -> None:
    op.drop_index("ix_intervention_scenarios_type", table_name="intervention_scenarios")
    op.drop_table("intervention_scenarios")
    op.drop_index(
        "ix_cooling_recommendations_geometry_gist",
        table_name="cooling_recommendations",
    )
    op.drop_index(
        "ix_cooling_recommendations_ward_id",
        table_name="cooling_recommendations",
    )
    op.drop_table("cooling_recommendations")
    op.drop_index(
        "ix_heat_susceptibility_category",
        table_name="heat_susceptibility",
    )
    op.drop_index(
        "ix_heat_susceptibility_ward_id",
        table_name="heat_susceptibility",
    )
    op.drop_table("heat_susceptibility")
    op.drop_index("ix_land_cover_statistics_ward_id", table_name="land_cover_statistics")
    op.drop_table("land_cover_statistics")
    op.drop_index(
        "ix_heat_statistics_acquisition_id",
        table_name="heat_statistics",
    )
    op.drop_index("ix_heat_statistics_ward_id", table_name="heat_statistics")
    op.drop_table("heat_statistics")
    op.drop_index(
        "ix_satellite_acquisitions_date",
        table_name="satellite_acquisitions",
    )
    op.drop_table("satellite_acquisitions")
    op.drop_index("ix_wards_geometry_gist", table_name="wards")
    op.drop_index("ix_wards_ward_id", table_name="wards")
    op.drop_table("wards")
