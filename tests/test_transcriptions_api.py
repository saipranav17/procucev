"""CRUD and health endpoint tests backed by PostgreSQL."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_endpoint(async_client: AsyncClient) -> None:
    """Health endpoint should report PostgreSQL connectivity and active STT engine."""
    response = await async_client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"
    assert data["stt_engine"] in ("whisper", "gemini")


@pytest.mark.asyncio
async def test_transcription_crud_lifecycle(async_client: AsyncClient) -> None:
    """Verify Create, Read, List/Search/Sort/Paginate, Update, and Delete against PostgreSQL."""
    unique_tag = uuid.uuid4().hex[:8]
    created_ids: list[str] = []

    try:
        # 1. Create with blank title -> auto-generated from first words
        create_res = await async_client.post(
            "/api/transcriptions",
            json={
                "text": f"Namaste team {unique_tag} aaj hum deployment pipeline review karenge",
                "detected_languages": ["hi", "en"],
                "engine": "manual",
                "duration_seconds": 14.2,
                "segments": [
                    {
                        "start": 0.0,
                        "end": 4.5,
                        "text": f"Namaste team {unique_tag}",
                        "language": "hi",
                    },
                    {
                        "start": 4.5,
                        "end": 14.2,
                        "text": "aaj hum deployment pipeline review karenge",
                        "language": "en",
                    },
                ],
            },
        )
        assert create_res.status_code == 201, create_res.text
        created = create_res.json()
        tid = created["id"]
        created_ids.append(tid)
        assert created["title"].startswith("Namaste team")
        assert created["detected_languages"] == ["hi", "en"]
        assert len(created["segments"]) == 2

        # Create a second record for pagination & sorting verification
        second_res = await async_client.post(
            "/api/transcriptions",
            json={
                "title": f"Second Note {unique_tag}",
                "text": f"यह एक हिंदी परीक्षण है {unique_tag} for full-text search",
                "detected_languages": ["hi", "en"],
                "engine": "manual",
                "duration_seconds": 30.0,
            },
        )
        assert second_res.status_code == 201
        created_ids.append(second_res.json()["id"])

        # 2. Read single
        get_res = await async_client.get(f"/api/transcriptions/{tid}")
        assert get_res.status_code == 200
        assert get_res.json()["id"] == tid

        # 3. Search & Pagination
        search_res = await async_client.get(
            "/api/transcriptions",
            params={"q": unique_tag, "page": 1, "page_size": 1, "sort_by": "duration_seconds", "sort_order": "desc"},
        )
        assert search_res.status_code == 200
        page1 = search_res.json()
        assert page1["total"] == 2
        assert page1["total_pages"] == 2
        assert len(page1["items"]) == 1
        assert page1["items"][0]["duration_seconds"] == 30.0

        # 4. Update
        update_res = await async_client.put(
            f"/api/transcriptions/{tid}",
            json={"title": f"Edited Title {unique_tag}", "text": f"Updated transcript {unique_tag}"},
        )
        assert update_res.status_code == 200
        updated = update_res.json()
        assert updated["title"] == f"Edited Title {unique_tag}"
        assert updated["text"] == f"Updated transcript {unique_tag}"

        # 5. Delete
        del_res = await async_client.delete(f"/api/transcriptions/{tid}")
        assert del_res.status_code == 204
        created_ids.remove(tid)

        missing_res = await async_client.get(f"/api/transcriptions/{tid}")
        assert missing_res.status_code == 404
    finally:
        for leftover_id in created_ids:
            await async_client.delete(f"/api/transcriptions/{leftover_id}")


@pytest.mark.asyncio
async def test_validation_and_not_found_errors(async_client: AsyncClient) -> None:
    """Verify proper 404 and 422 responses for invalid inputs and missing IDs."""
    blank_res = await async_client.post(
        "/api/transcriptions",
        json={"text": "   "},
    )
    assert blank_res.status_code == 422

    missing_id = uuid.uuid4()
    not_found = await async_client.get(f"/api/transcriptions/{missing_id}")
    assert not_found.status_code == 404

    empty_put = await async_client.put(f"/api/transcriptions/{missing_id}", json={})
    assert empty_put.status_code == 422
