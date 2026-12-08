"""FastAPI application entrypoint."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.health import router as health_router
from app.api.transcriptions import router as transcriptions_router
from app.api.ws import router as ws_router
from app.core.config import get_settings
from app.core.database import dispose_engine
from app.core.logging import configure_logging
from app.stt.factory import get_stt_engine, reset_stt_engine

STATIC_DIR = Path(__file__).resolve().parent / "static"


async def _warmup_whisper_background() -> None:
    """Warm up and cache the Whisper model in the background without blocking startup."""
    try:
        engine = get_stt_engine()
        await engine.warmup()
    except Exception as exc:  # pragma: no cover - defensive startup guard
        logging.getLogger(__name__).warning("STT warmup skipped/failed: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize logging on startup and clean up resources on shutdown."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger = logging.getLogger(__name__)
    logger.info(
        "Starting %s (env=%s, stt_engine=%s, whisper_model=%s)",
        settings.app_name,
        settings.app_env,
        settings.stt_engine,
        settings.whisper_model,
    )
    warmup_task: asyncio.Task[None] | None = None
    if settings.stt_engine == "whisper" and settings.app_env != "test":
        warmup_task = asyncio.create_task(_warmup_whisper_background())

    yield

    if warmup_task is not None and not warmup_task.done():
        warmup_task.cancel()
    reset_stt_engine()
    await dispose_engine()
    logger.info("Application shutdown complete.")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        description="Real-time multilingual (Hindi + English code-mixed) Speech-to-Text API & Dashboard",
        version="1.0.0",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router)
    application.include_router(transcriptions_router)
    application.include_router(ws_router)

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/", include_in_schema=False)
    async def serve_index():
        index_file = STATIC_DIR / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        return JSONResponse({"message": f"{settings.app_name} API is running. Docs at /docs."})

    return application


app = create_app()
