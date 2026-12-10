from __future__ import annotations

import os
import unittest
from datetime import date
from pathlib import Path
from urllib.parse import quote

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from backend.app.core.config import Settings
from backend.app.core.database import normalize_database_url
from backend.app.db.ingestion import ingest_all
from backend.app.db.models import (
    CoolingRecommendation,
    HeatStatistic,
    HeatSusceptibility,
    InterventionScenario,
    LandCoverStatistic,
    SatelliteAcquisition,
    Ward,
)
from backend.app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"


class PostGISIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        configured_url = os.environ.get("GREENSHIELD_TEST_DATABASE_URL")
        if not configured_url:
            raise unittest.SkipTest(
                "Set GREENSHIELD_TEST_DATABASE_URL to an isolated PostGIS database."
            )
        base_url = make_url(configured_url)
        database_name = (base_url.database or "").lower()
        if "test" not in database_name:
            raise RuntimeError(
                "GREENSHIELD_TEST_DATABASE_URL must target a database whose name contains 'test'."
            )
        cls.test_url = normalize_database_url(configured_url)
        cls.engine = create_engine(cls.test_url, pool_pre_ping=True)
        with cls.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            cls.schema = connection.scalar(text("SELECT current_schema()"))
            available = connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'postgis')")
            )
        if not available:
            cls.engine.dispose()
            raise RuntimeError("The test PostgreSQL server does not have PostGIS installed.")

        previous_url = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = cls.test_url
        try:
            migration_config = Config(str(PROJECT_ROOT / "alembic.ini"))
            command.upgrade(migration_config, "head")
            command.check(migration_config)
        finally:
            if previous_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous_url
        cls.session_factory = sessionmaker(
            bind=cls.engine,
            autoflush=False,
            expire_on_commit=False,
        )
        with cls.session_factory() as session, session.begin():
            cls.ingestion_report = ingest_all(session, DATA_DIR)

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "engine", None) is not None:
            cls.engine.dispose()

    def test_connection_migration_tables_and_spatial_indexes(self) -> None:
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT 1")), 1)
            self.assertIn("POSTGIS", connection.scalar(text("SELECT postgis_full_version()")))
        table_names = set(inspect(self.engine).get_table_names(schema=self.schema))
        self.assertTrue(
            {
                "wards",
                "satellite_acquisitions",
                "heat_statistics",
                "land_cover_statistics",
                "heat_susceptibility",
                "cooling_recommendations",
                "intervention_scenarios",
                "alembic_version",
            }.issubset(table_names)
        )
        with self.engine.connect() as connection:
            gist_indexes = connection.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE schemaname = :schema AND indexdef ILIKE '%USING gist%'"
                ),
                {"schema": self.schema},
            ).scalars().all()
            self.assertGreaterEqual(len(gist_indexes), 2)
            srids = connection.execute(
                text("SELECT DISTINCT ST_SRID(geometry) FROM wards")
            ).scalars().all()
            self.assertEqual(srids, [4326])

    def test_database_transaction_rolls_back_uncommitted_changes(self) -> None:
        source = "phase14-transaction-rollback"
        with self.assertRaisesRegex(RuntimeError, "force isolated transaction rollback"):
            with self.session_factory.begin() as session:
                session.add(
                    SatelliteAcquisition(
                        acquisition_date=date(2099, 1, 1),
                        satellite_name="Phase 14 test",
                        sensor_name="rollback check",
                        data_source=source,
                    )
                )
                session.flush()
                self.assertIsNotNone(
                    session.scalar(
                        select(SatelliteAcquisition.id).where(
                            SatelliteAcquisition.data_source == source
                        )
                    )
                )
                raise RuntimeError("force isolated transaction rollback")

        with self.session_factory() as session:
            rolled_back = session.scalar(
                select(SatelliteAcquisition.id).where(
                    SatelliteAcquisition.data_source == source
                )
            )
        self.assertIsNone(rolled_back)

    def test_ingestion_is_idempotent_and_preserves_partial_coverage(self) -> None:
        with self.session_factory() as session, session.begin():
            first = ingest_all(session, DATA_DIR)
        with self.session_factory() as session, session.begin():
            second = ingest_all(session, DATA_DIR)
            counts = {
                "wards": session.query(Ward).count(),
                "acquisitions": session.query(SatelliteAcquisition).count(),
                "heat": session.query(HeatStatistic).count(),
                "land_cover": session.query(LandCoverStatistic).count(),
                "susceptibility": session.query(HeatSusceptibility).count(),
                "recommendations": session.query(CoolingRecommendation).count(),
                "scenarios": session.query(InterventionScenario).count(),
            }
            valid_geometries = session.execute(
                text("SELECT count(*) FROM wards WHERE ST_IsValid(geometry)")
            ).scalar_one()
            unassigned = session.query(CoolingRecommendation).filter(
                CoolingRecommendation.ward_id.is_(None)
            ).count()
            missing_estimates = session.execute(
                text(
                    "SELECT count(*) FROM cooling_recommendations "
                    "WHERE jsonb_typeof("
                    "supporting_indicators->'estimated_intervention_area_km2') = 'null'"
                )
            ).scalar_one()
        self.assertEqual(first["wards"], second["wards"])
        self.assertEqual(first["cooling_recommendations"], second["cooling_recommendations"])
        self.assertEqual(counts["wards"], self.ingestion_report["wards"])
        self.assertEqual(counts["acquisitions"], 5)
        self.assertEqual(counts["heat"], 4 * counts["wards"])
        self.assertEqual(counts["land_cover"], counts["wards"])
        self.assertEqual(counts["susceptibility"], counts["wards"])
        self.assertEqual(counts["recommendations"], 696)
        self.assertEqual(counts["scenarios"], 15)
        self.assertEqual(valid_geometries, counts["wards"])
        self.assertGreater(unassigned, 0)
        self.assertGreater(missing_estimates, 0)

    def test_database_api_supports_filters_and_spatial_queries(self) -> None:
        settings = Settings(
            project_root=PROJECT_ROOT,
            data_dir=DATA_DIR,
            database_url=self.test_url,
        )
        app = create_app(settings)
        try:
            with TestClient(app) as client:
                wards = client.get(
                    "/api/v1/db/wards",
                    params={
                        "west": 78.44,
                        "south": 17.39,
                        "east": 78.50,
                        "north": 17.45,
                        "limit": 10,
                    },
                )
                self.assertEqual(wards.status_code, 200, wards.text)
                self.assertGreater(wards.json()["total"], 0)
                ward_id = wards.json()["items"][0]["ward_id"]
                ward_detail = client.get(f"/api/v1/db/wards/{quote(ward_id, safe='')}")
                self.assertEqual(ward_detail.status_code, 200, ward_detail.text)
                self.assertEqual(ward_detail.json()["ward_id"], ward_id)

                heat = client.get(
                    "/api/v1/db/heat-statistics",
                    params={"ward_id": ward_id, "acquisition_date": "2025-04-14"},
                )
                self.assertEqual(heat.status_code, 200, heat.text)
                self.assertEqual(heat.json()["total"], 1)

                land_cover = client.get(
                    "/api/v1/db/land-cover-statistics",
                    params={"ward_id": ward_id},
                )
                self.assertEqual(land_cover.status_code, 200, land_cover.text)
                self.assertEqual(land_cover.json()["total"], 1)
                self.assertIsNotNone(land_cover.json()["items"][0]["water_area_km2"])
                with self.session_factory() as session, session.begin():
                    statistic = session.scalar(
                        select(LandCoverStatistic).where(
                            LandCoverStatistic.ward_id == ward_id
                        )
                    )
                    self.assertIsNotNone(statistic)
                    statistic.water_area_km2 = None
                nullable_land_cover = client.get(
                    "/api/v1/db/land-cover-statistics",
                    params={"ward_id": ward_id},
                )
                self.assertIsNone(
                    nullable_land_cover.json()["items"][0]["water_area_km2"]
                )

                susceptibility = client.get(
                    "/api/v1/db/susceptibility",
                    params={"category": "High"},
                )
                self.assertEqual(susceptibility.status_code, 200, susceptibility.text)
                self.assertGreater(susceptibility.json()["total"], 0)

                recommendations = client.get(
                    "/api/v1/db/recommendations",
                    params={
                        "west": 78.44,
                        "south": 17.39,
                        "east": 78.50,
                        "north": 17.45,
                        "limit": 10,
                    },
                )
                self.assertEqual(recommendations.status_code, 200, recommendations.text)
                self.assertGreater(recommendations.json()["total"], 0)

                unassigned = client.get(
                    "/api/v1/db/recommendations",
                    params={"ward_id": "GHMC_UNASSIGNED"},
                )
                self.assertEqual(unassigned.status_code, 200, unassigned.text)
                self.assertTrue(
                    all(item["ward_id"] is None for item in unassigned.json()["items"])
                )
                self.assertIn(
                    "estimated_intervention_area_km2",
                    unassigned.json()["items"][0]["supporting_indicators"],
                )

                scenarios = client.get(
                    "/api/v1/db/scenarios",
                    params={"intervention_type": "green_roofs"},
                )
                self.assertEqual(scenarios.status_code, 200, scenarios.text)
                self.assertEqual(scenarios.json()["total"], 3)
                self.assertFalse(
                    any(
                        item["temperature_change_estimated"]
                        for item in scenarios.json()["items"]
                    )
                )
        finally:
            app.state.database_runtime.engine.dispose()

    def test_migration_can_roll_back_and_reapply(self) -> None:
        self.engine.dispose()
        previous_url = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = self.test_url
        migration_config = Config(str(PROJECT_ROOT / "alembic.ini"))
        try:
            command.downgrade(migration_config, "-1")
            tables = set(inspect(self.engine).get_table_names(schema=self.schema))
            self.assertIn("alembic_version", tables)
            self.assertIn("spatial_ref_sys", tables)
            self.assertNotIn("wards", tables)
            command.upgrade(migration_config, "head")
            command.check(migration_config)
            self.assertIn("wards", inspect(self.engine).get_table_names(schema=self.schema))
        finally:
            if previous_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous_url


if __name__ == "__main__":
    unittest.main()
