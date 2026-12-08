"""Database models for transcriptions and timed segments."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Text, func, text as sa_text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""


class Transcription(Base):
    """Stores a full speech-to-text or manually created transcription."""

    __tablename__ = "transcriptions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    detected_languages: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=sa_text("'{}'::text[]")
    )
    engine: Mapped[str] = mapped_column(Text, nullable=False, default="manual")
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    segments: Mapped[list["TranscriptionSegment"]] = relationship(
        back_populates="transcription",
        cascade="all, delete-orphan",
        order_by="TranscriptionSegment.start",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_transcriptions_created_at", "created_at"),
        Index(
            "ix_transcriptions_text_fts",
            sa_text("to_tsvector('simple', text)"),
            postgresql_using="gin",
        ),
    )


class TranscriptionSegment(Base):
    """Stores an individual timed segment belonging to a transcription."""

    __tablename__ = "transcription_segments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    transcription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transcriptions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    start: Mapped[float] = mapped_column(Float, nullable=False)
    end: Mapped[float] = mapped_column(Float, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False, default="unknown")

    transcription: Mapped["Transcription"] = relationship(back_populates="segments")
