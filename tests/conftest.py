"""Pytest fixtures ensuring clean async PostgreSQL engine lifecycle per test."""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("APP_ENV", "test")

from app.core.config import get_settings
from app.core.database import dispose_engine
from app.main import app


@pytest.fixture(autouse=True)
def _reset_settings_and_engine():
    """Ensure settings and async engine do not leak across test event loops."""
    get_settings.cache_clear()
    yield


@pytest_asyncio.fixture
async def async_client() -> AsyncGenerator[AsyncClient, None]:
    """Yield an async HTTP client bound to the FastAPI app with clean engine disposal."""
    await dispose_engine()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    await dispose_engine()
