"""Pydantic schemas for transcription CRUD and health endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import get_settings


class TranscriptionSegmentCreate(BaseModel):
    """Input schema for creating a timed transcription segment."""

    start: float = Field(..., ge=0.0)
    end: float = Field(..., ge=0.0)
    text: str = Field(..., min_length=1, max_length=20_000)
    language: str = Field(default="unknown", min_length=1, max_length=32)

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        """Trim surrounding whitespace and reject blank segments."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Segment text cannot be empty.")
        return cleaned

    @model_validator(mode="after")
    def validate_times(self) -> "TranscriptionSegmentCreate":
        """Ensure segment end is not earlier than start."""
        if self.end < self.start:
            self.end = self.start
        return self


class TranscriptionSegmentRead(BaseModel):
    """Output schema for a stored transcription segment."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    transcription_id: uuid.UUID
    start: float
    end: float
    text: str
    language: str


class TranscriptionCreate(BaseModel):
    """Input schema for creating a transcription manually or from a recording."""

    title: str | None = Field(default=None, max_length=250)
    text: str = Field(..., min_length=1)
    detected_languages: list[str] = Field(default_factory=list, max_length=20)
    engine: str = Field(default="manual", min_length=1, max_length=64)
    duration_seconds: float = Field(default=0.0, ge=0.0, le=86_400.0)
    segments: list[TranscriptionSegmentCreate] = Field(default_factory=list, max_length=5_000)

    @field_validator("text")
    @classmethod
    def validate_text_length(cls, value: str) -> str:
        """Validate non-empty text within configured max length."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Transcription text cannot be empty.")
        max_len = get_settings().api_max_text_length
        if len(cleaned) > max_len:
            raise ValueError(f"Transcription text exceeds maximum length of {max_len} characters.")
        return cleaned

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        """Normalize empty titles to None so service auto-generates them."""
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("detected_languages")
    @classmethod
    def normalize_languages(cls, value: list[str]) -> list[str]:
        """Deduplicate and normalize detected language codes."""
        seen: list[str] = []
        for lang in value:
            code = lang.strip().lower()
            if code and code not in seen:
                seen.append(code)
        return seen


class TranscriptionUpdate(BaseModel):
    """Input schema for updating an existing transcription's title, text, or languages."""

    title: str | None = Field(default=None, max_length=250)
    text: str | None = Field(default=None, min_length=1)
    detected_languages: list[str] | None = Field(default=None, max_length=20)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        """Trim title whitespace when provided."""
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Title cannot be blank when provided.")
        return cleaned

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str | None) -> str | None:
        """Validate non-empty text within configured max length when provided."""
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Text cannot be blank when provided.")
        max_len = get_settings().api_max_text_length
        if len(cleaned) > max_len:
            raise ValueError(f"Transcription text exceeds maximum length of {max_len} characters.")
        return cleaned

    @field_validator("detected_languages")
    @classmethod
    def normalize_languages(cls, value: list[str] | None) -> list[str] | None:
        """Deduplicate and normalize language codes when provided."""
        if value is None:
            return None
        seen: list[str] = []
        for lang in value:
            code = lang.strip().lower()
            if code and code not in seen:
                seen.append(code)
        return seen

    @model_validator(mode="after")
    def require_any_field(self) -> "TranscriptionUpdate":
        """Reject empty update payloads."""
        if self.title is None and self.text is None and self.detected_languages is None:
            raise ValueError("At least one field (title, text, or detected_languages) must be provided.")
        return self


class TranscriptionRead(BaseModel):
    """Full output schema for a single transcription with segments."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    text: str
    detected_languages: list[str]
    engine: str
    duration_seconds: float
    created_at: datetime
    updated_at: datetime
    segments: list[TranscriptionSegmentRead] = Field(default_factory=list)


class PaginatedTranscriptions(BaseModel):
    """Paginated list response for transcription history."""

    items: list[TranscriptionRead]
    total: int
    page: int
    page_size: int
    total_pages: int


class HealthResponse(BaseModel):
    """Health check response payload."""

    status: str
    database: str
    stt_engine: str
    whisper_model: str
