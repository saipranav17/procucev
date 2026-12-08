"""CRUD and search service for transcription records."""

from __future__ import annotations

import math
import uuid
from typing import Literal

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.transcription import Transcription, TranscriptionSegment
from app.schemas.transcription import (
    PaginatedTranscriptions,
    TranscriptionCreate,
    TranscriptionRead,
    TranscriptionUpdate,
)


def generate_title(text: str, max_words: int = 7, max_chars: int = 72) -> str:
    """Generate a concise title from the opening words of a transcript."""
    words = text.strip().split()
    if not words:
        return "Untitled Transcription"
    snippet = " ".join(words[:max_words])
    if len(snippet) > max_chars:
        snippet = snippet[: max_chars - 3].rstrip() + "..."
    elif len(words) > max_words:
        snippet += "..."
    return snippet


async def create_transcription(
    session: AsyncSession,
    payload: TranscriptionCreate,
) -> Transcription:
    """Persist a new transcription and its optional timed segments."""
    title = payload.title or generate_title(payload.text)
    transcription = Transcription(
        title=title,
        text=payload.text,
        detected_languages=payload.detected_languages,
        engine=payload.engine,
        duration_seconds=payload.duration_seconds,
    )
    for seg in payload.segments:
        transcription.segments.append(
            TranscriptionSegment(
                start=seg.start,
                end=seg.end,
                text=seg.text,
                language=seg.language,
            )
        )

    session.add(transcription)
    await session.commit()
    await session.refresh(transcription)
    return transcription


async def list_transcriptions(
    session: AsyncSession,
    page: int = 1,
    page_size: int = 10,
    q: str | None = None,
    sort_by: Literal["created_at", "updated_at", "duration_seconds", "title"] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
) -> PaginatedTranscriptions:
    """List transcriptions with pagination, full-text/ILIKE search, and sorting."""
    filters = []
    if q and q.strip():
        query_str = q.strip()
        like_pattern = f"%{query_str}%"
        ts_match = func.to_tsvector("simple", Transcription.text).op("@@")(
            func.plainto_tsquery("simple", query_str)
        )
        filters.append(
            or_(
                ts_match,
                Transcription.title.ilike(like_pattern),
                Transcription.text.ilike(like_pattern),
            )
        )

    count_stmt = select(func.count(Transcription.id))
    for f in filters:
        count_stmt = count_stmt.where(f)
    total = int((await session.execute(count_stmt)).scalar_one() or 0)

    sort_column_map = {
        "created_at": Transcription.created_at,
        "updated_at": Transcription.updated_at,
        "duration_seconds": Transcription.duration_seconds,
        "title": Transcription.title,
    }
    sort_column = sort_column_map.get(sort_by, Transcription.created_at)
    order_clause = asc(sort_column) if sort_order == "asc" else desc(sort_column)

    offset = (page - 1) * page_size
    stmt = (
        select(Transcription)
        .options(selectinload(Transcription.segments))
        .order_by(order_clause, desc(Transcription.created_at))
        .offset(offset)
        .limit(page_size)
    )
    for f in filters:
        stmt = stmt.where(f)

    rows = (await session.execute(stmt)).scalars().all()
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    return PaginatedTranscriptions(
        items=[TranscriptionRead.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


async def get_transcription(
    session: AsyncSession,
    transcription_id: uuid.UUID,
) -> Transcription | None:
    """Fetch a single transcription with its segments by UUID."""
    stmt = (
        select(Transcription)
        .options(selectinload(Transcription.segments))
        .where(Transcription.id == transcription_id)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def update_transcription(
    session: AsyncSession,
    transcription_id: uuid.UUID,
    payload: TranscriptionUpdate,
) -> Transcription | None:
    """Update title, text, or detected languages for an existing transcription."""
    transcription = await get_transcription(session, transcription_id)
    if transcription is None:
        return None

    if payload.title is not None:
        transcription.title = payload.title
    if payload.text is not None:
        transcription.text = payload.text
    if payload.detected_languages is not None:
        transcription.detected_languages = payload.detected_languages

    await session.commit()
    await session.refresh(transcription)
    return transcription


async def delete_transcription(
    session: AsyncSession,
    transcription_id: uuid.UUID,
) -> bool:
    """Delete a transcription (and cascade segments) by UUID."""
    transcription = await get_transcription(session, transcription_id)
    if transcription is None:
        return False

    await session.delete(transcription)
    await session.commit()
    return True
