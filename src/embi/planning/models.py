"""Core Pydantic schemas for requests, subtitle preferences, and download plans."""

from enum import StrEnum

from pydantic import BaseModel, Field


class MediaMode(StrEnum):
    """Supported media acquisition modes."""

    VIDEO = "video"
    AUDIO = "audio"
    SUBTITLE = "subtitle"
    THUMBNAIL = "thumbnail"


THUMBNAIL_FORMATS: tuple[str, ...] = ("original", "jpg", "png", "webp")


def normalize_thumbnail_format(value: str | None) -> str:
    """Normalize a thumbnail format string, defaulting empty values to 'original'."""
    cleaned = (value or "original").strip().lower()
    if not cleaned:
        return "original"
    if cleaned == "jpeg":
        return "jpg"
    return cleaned


class SubtitleSourcePolicy(StrEnum):
    """Policy governing manual vs. automatic subtitle selection."""

    MANUAL_FIRST = "manual-first"
    AUTO_ALLOWED = "auto-allowed"
    MANUAL_ONLY = "manual-only"


class PlanStatus(StrEnum):
    """Lifecycle status of a structured download plan."""

    READY = "ready"
    NEEDS_CONFIRMATION = "needs_confirmation"
    INFEASIBLE = "infeasible"
    CANCELLED = "cancelled"


class ResolutionLevel(StrEnum):
    """Four-level deterministic resolution outcome."""

    EXACT_MATCH = "exact_match"
    LOW_IMPACT_ALTERNATIVE = "low_impact_alternative"
    MATERIAL_COMPROMISE = "material_compromise"
    IMPOSSIBLE = "impossible"


class ThumbnailMode(StrEnum):
    """How a requested thumbnail should be handled relative to the media file."""

    EMBED = "embed"
    SIDECAR = "sidecar"
    BOTH = "both"


class SubtitlePreferences(BaseModel):
    """User preferences for subtitle retrieval and conversion."""

    enabled: bool = False
    languages: list[str] = Field(default_factory=list)
    format: str = "srt"
    source_policy: SubtitleSourcePolicy = SubtitleSourcePolicy.MANUAL_FIRST


class MediaRequest(BaseModel):
    """Canonical representation of a user media acquisition request."""

    url: str = Field(min_length=1)
    mode: MediaMode = MediaMode.VIDEO
    resolution: str | None = None
    audio_quality: str | None = None
    audio_language: str | None = None
    fallback_language_enabled: bool | None = None
    fallback_language: str | None = None
    container: str | None = None
    audio_format: str | None = None
    subtitles: SubtitlePreferences = Field(default_factory=SubtitlePreferences)
    thumbnail: bool = False
    thumbnail_mode: ThumbnailMode = ThumbnailMode.EMBED
    thumbnail_format: str = "original"
    embed_metadata: bool = False
    output_dir: str = "./downloads"
    output_filename: str | None = None
    filename_style: str | None = None
    auto: bool = False
    interactive: bool = True
    debug: bool = False
    ignore_cookies: bool = False


class DownloadPlan(BaseModel):
    """Validated execution plan produced by the planning layer."""

    status: PlanStatus
    url: str = ""
    media_type: MediaMode
    video_format_id: str | None = None
    audio_format_id: str | None = None
    container: str | None = None
    audio_format: str | None = None
    audio_quality: str | None = None
    subtitle_languages: list[str] = Field(default_factory=list)
    subtitle_format: str | None = None
    include_auto_subtitles: bool = False
    thumbnail: bool = False
    thumbnail_mode: ThumbnailMode = ThumbnailMode.EMBED
    thumbnail_format: str = "original"
    embed_metadata: bool = False
    output_dir: str = "./downloads"
    output_filename: str | None = None
    actions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    deviations: list[str] = Field(default_factory=list)
    resolution_level: ResolutionLevel = ResolutionLevel.EXACT_MATCH
    reason: str | None = None
    requires_confirmation: bool = False


class DownloadResult(BaseModel):
    """Structured result of a download execution."""

    success: bool
    cancelled: bool = False
    output_files: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
