"""Environment-backed settings for the GREEN SHIELD API."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    project_root: Path
    data_dir: Path
    api_prefix: str = "/api/v1"
    cors_origins: tuple[str, ...] = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "https://greensheild-1.vercel.app",
)
    max_raster_pixels: int = 4_000_000
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    log_level: str = "INFO"
    database_url: str | None = None

    def __post_init__(self) -> None:
        if not self.api_prefix.startswith("/") or self.api_prefix.endswith("/"):
            raise ValueError("GREENSHIELD_API_PREFIX must start with '/' and not end with '/'.")
        if self.max_raster_pixels < 1:
            raise ValueError("API_MAX_RASTER_PIXELS must be a positive integer.")
        if not 1 <= self.api_port <= 65535:
            raise ValueError("API_PORT must be between 1 and 65535.")
        if not isinstance(getattr(logging, self.log_level.upper(), None), int):
            raise ValueError(f"LOG_LEVEL is not a valid logging level: {self.log_level}")

    @classmethod
    def from_environment(cls) -> Settings:
        default_root = Path(__file__).resolve().parents[3]
        project_root = Path(
            os.getenv("GREENSHIELD_PROJECT_ROOT", str(default_root))
        ).expanduser().resolve()
        configured_data_dir = os.getenv("GREENSHIELD_DATA_DIR", "").strip()
        data_dir = (
            Path(configured_data_dir).expanduser()
            if configured_data_dir
            else Path("data")
        )
        if not data_dir.is_absolute():
            data_dir = project_root / data_dir
        data_dir = data_dir.resolve()
        raw_origins = os.getenv(
            "GREENSHIELD_CORS_ORIGINS",
            "http://localhost:3000,http://127.0.0.1:3000",
        )
        origins = tuple(origin.strip() for origin in raw_origins.split(",") if origin.strip())
        try:
            max_raster_pixels = int(os.getenv("API_MAX_RASTER_PIXELS", "4000000"))
            api_port = int(os.getenv("API_PORT", "8000"))
        except ValueError as exc:
            raise ValueError("API_PORT and API_MAX_RASTER_PIXELS must be integers.") from exc
        return cls(
            project_root=project_root,
            data_dir=data_dir,
            api_prefix=os.getenv("GREENSHIELD_API_PREFIX", "/api/v1"),
            cors_origins=origins,
            max_raster_pixels=max_raster_pixels,
            api_host=os.getenv("API_HOST", "127.0.0.1"),
            api_port=api_port,
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            database_url=os.getenv("DATABASE_URL", "").strip() or None,
        )
