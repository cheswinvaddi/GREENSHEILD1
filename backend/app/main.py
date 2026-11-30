"""GREEN SHIELD FastAPI application."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from backend.app.api.routes import router
from backend.app.api.database_routes import database_router
from backend.app.core.config import Settings
from backend.app.core.database import close_runtime, create_database_runtime
from backend.app.core.errors import (
    DatabaseUnavailable,
    ProductNotFound,
    ProductReadError,
    RasterWindowOutOfBounds,
    RasterWindowTooLarge,
)
from backend.app.core.logging_config import configure_logging
from backend.app.services.data_service import ProductService
from backend.app.services.raster_service import RasterService

logger = logging.getLogger("greenshield.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    try:
        yield
    finally:
        close_runtime(app.state.database_runtime)


def create_app(settings: Settings | None = None) -> FastAPI:
    active_settings = settings or Settings.from_environment()
    configure_logging(active_settings)
    app = FastAPI(
        title="GREEN SHIELD API",
        description=(
            "Read-only geospatial API for validated Hyderabad heat, land-cover, "
            "susceptibility, hotspot, ward, recommendation, and scenario products."
        ),
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )
    app.state.settings = active_settings
    app.state.product_service = ProductService(active_settings)
    app.state.raster_service = RasterService(active_settings)
    app.state.database_runtime = create_database_runtime(active_settings.database_url)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(active_settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "HEAD", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=[
            "X-Raster-CRS",
            "X-Raster-Width",
            "X-Raster-Height",
        ],
    )

    @app.middleware("http")
    async def request_logging(request: Request, call_next: Callable):
        started = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - started) * 1000
        logger.info(
            "request method=%s path=%s status=%s duration_ms=%.1f",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    @app.exception_handler(ProductNotFound)
    async def product_not_found(request: Request, exc: ProductNotFound) -> JSONResponse:
        logger.info("Product not found path=%s detail=%s", request.url.path, exc)
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(RasterWindowOutOfBounds)
    async def raster_window_out_of_bounds(
        request: Request,
        exc: RasterWindowOutOfBounds,
    ) -> JSONResponse:
        del request
        return JSONResponse(status_code=416, content={"detail": str(exc)})

    @app.exception_handler(RasterWindowTooLarge)
    async def raster_window_too_large(
        request: Request,
        exc: RasterWindowTooLarge,
    ) -> JSONResponse:
        del request
        return JSONResponse(status_code=413, content={"detail": str(exc)})

    @app.exception_handler(ProductReadError)
    async def product_read_error(request: Request, exc: ProductReadError) -> JSONResponse:
        logger.error("Product read failure path=%s detail=%s", request.url.path, exc)
        return JSONResponse(status_code=500, content={"detail": str(exc)})

    @app.exception_handler(DatabaseUnavailable)
    async def database_unavailable(
        request: Request,
        exc: DatabaseUnavailable,
    ) -> JSONResponse:
        logger.error("Database service unavailable path=%s detail=%s", request.url.path, exc)
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.exception(
            "Database request failed path=%s error_type=%s",
            request.url.path,
            type(exc).__name__,
        )
        return JSONResponse(
            status_code=503,
            content={"detail": "The database service is temporarily unavailable."},
        )

    app.include_router(router, prefix=active_settings.api_prefix)
    app.include_router(database_router, prefix=f"{active_settings.api_prefix}/db")
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.app.main:app",
        host=app.state.settings.api_host,
        port=app.state.settings.api_port,
    )
