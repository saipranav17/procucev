"""REST CRUD endpoints for transcriptions."""

from __future__ import annotations

import logging
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.transcription import (
    PaginatedTranscriptions,
    TranscriptionCreate,
    TranscriptionRead,
    TranscriptionUpdate,
)
from app.services import transcription_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/transcriptions", tags=["Transcriptions"])


@router.post(
    "",
    response_model=TranscriptionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new transcription",
)
async def create_transcription(
    payload: TranscriptionCreate,
    db: AsyncSession = Depends(get_db),
) -> TranscriptionRead:
    """Create a transcription manually or from recorded output."""
    record = await transcription_service.create_transcription(db, payload)
    logger.info("Created transcription id=%s engine=%s", record.id, record.engine)
    return TranscriptionRead.model_validate(record)


@router.get(
    "",
    response_model=PaginatedTranscriptions,
    summary="List transcriptions with pagination, search, and sorting",
)
async def list_transcriptions(
    page: int = Query(default=1, ge=1, description="1-based page number"),
    page_size: int = Query(default=10, ge=1, le=100, description="Items per page"),
    q: str | None = Query(default=None, max_length=200, description="Search query"),
    sort_by: Literal["created_at", "updated_at", "duration_seconds", "title"] = Query(
        default="created_at"
    ),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    db: AsyncSession = Depends(get_db),
) -> PaginatedTranscriptions:
    """Return a paginated, searchable, and sortable list of transcriptions."""
    return await transcription_service.list_transcriptions(
        session=db,
        page=page,
        page_size=page_size,
        q=q,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get(
    "/{transcription_id}",
    response_model=TranscriptionRead,
    summary="Get a single transcription by ID",
)
async def get_transcription(
    transcription_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> TranscriptionRead:
    """Retrieve a single transcription and its segments by UUID."""
    record = await transcription_service.get_transcription(db, transcription_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transcription {transcription_id} not found.",
        )
    return TranscriptionRead.model_validate(record)


@router.put(
    "/{transcription_id}",
    response_model=TranscriptionRead,
    summary="Update a transcription's title, text, or languages",
)
async def update_transcription(
    transcription_id: uuid.UUID,
    payload: TranscriptionUpdate,
    db: AsyncSession = Depends(get_db),
) -> TranscriptionRead:
    """Update an existing transcription by UUID."""
    record = await transcription_service.update_transcription(db, transcription_id, payload)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transcription {transcription_id} not found.",
        )
    logger.info("Updated transcription id=%s", record.id)
    return TranscriptionRead.model_validate(record)


@router.delete(
    "/{transcription_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a transcription by ID",
)
async def delete_transcription(
    transcription_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Delete a transcription and its segments by UUID."""
    deleted = await transcription_service.delete_transcription(db, transcription_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transcription {transcription_id} not found.",
        )
    logger.info("Deleted transcription id=%s", transcription_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
