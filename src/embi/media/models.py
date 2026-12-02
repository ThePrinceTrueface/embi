"""Normalized, bounded media metadata schemas."""

from enum import StrEnum

from pydantic import BaseModel, Field


class AvailabilityState(StrEnum):
    """Distinguishes confirmed availability from explicit absence or unknown metadata."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


class NormalizedFormat(BaseModel):
    """Compact representation of a single media format/stream."""

    format_id: str
    container: str | None = None
    resolution: str | None = None
    height: int | None = None
    width: int | None = None
    fps: float | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    has_video: bool = False
    has_audio: bool = False
    filesize_bytes: int | None = None
    filesize_is_approximate: bool = False
    tbr_kbps: float | None = None
    abr_kbps: float | None = None


class NormalizedAudioTrack(BaseModel):
    """Compact representation of a detected audio language/track."""

    language: str | None = None
    codec: str | None = None
    is_original: bool = False
    format_ids: list[str] = Field(default_factory=list)
    original_format_ids: list[str] = Field(default_factory=list)


class NormalizedSubtitles(BaseModel):
    """Manual and automatic subtitle availability."""

    manual: dict[str, list[str]] = Field(default_factory=dict)
    automatic: dict[str, list[str]] = Field(default_factory=dict)
    availability: AvailabilityState = AvailabilityState.UNKNOWN


class NormalizedMedia(BaseModel):
    """Bounded, structured media metadata exposed to planning and CLI layers."""

    id: str | None = None
    title: str | None = None
    channel: str | None = None
    url: str
    source: str | None = None
    duration_seconds: int | None = None
    thumbnail_available: AvailabilityState = AvailabilityState.UNKNOWN
    thumbnail_url: str | None = None
    formats: list[NormalizedFormat] = Field(default_factory=list)
    audio_tracks: list[NormalizedAudioTrack] = Field(default_factory=list)
    audio_availability: AvailabilityState = AvailabilityState.UNKNOWN
    subtitles: NormalizedSubtitles = Field(default_factory=NormalizedSubtitles)
