"""Pydantic configuration schemas for Embi AI."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from embi.planning.models import MediaMode, SubtitleSourcePolicy, ThumbnailMode


class FilenameStyle(StrEnum):
    """Supported default filename styles when no explicit -o name is provided."""

    TITLE = "title"
    TITLE_BRACKETS = "title_brackets"
    TITLE_PARENS = "title_parens"


class CollisionPolicy(StrEnum):
    """How Embi handles filename collisions when moving finished downloads."""

    ASK = "ask"
    RENAME = "rename"
    OVERWRITE = "overwrite"
    SKIP = "skip"


class DefaultEntrypoint(StrEnum):
    """Default action when `embi` is invoked with no subcommand."""

    TUI = "tui"
    HELP = "help"
    CHAT = "chat"


class ToolsConfig(BaseModel):
    """External tool executable paths."""

    yt_dlp_path: str = ""
    ffmpeg_path: str = ""
    ffprobe_path: str = ""


class DownloadConfig(BaseModel):
    """Default download preferences."""

    media_type: MediaMode = MediaMode.VIDEO
    quality: str = "best-compatible"
    audio_quality: str = "192kbps"
    container: str = "mp4"
    audio_format: str = "m4a"
    audio_language: str = "original"
    fallback_language_enabled: bool = False
    fallback_language: str = "original"
    thumbnail: bool = False
    thumbnail_mode: ThumbnailMode = ThumbnailMode.EMBED
    thumbnail_format: str = "original"
    cookies: str = ""
    impersonate: str = "chrome"
    sleep_requests: float = Field(default=0.75, ge=0.0, le=60.0)
    sleep_subtitles: float = Field(default=15.0, ge=0.0, le=120.0)
    sleep_interval: float = Field(default=0.0, ge=0.0, le=120.0)
    max_sleep_interval: float = Field(default=0.0, ge=0.0, le=180.0)
    ignore_subtitle_errors: bool = True
    max_parallel: int = Field(default=3, ge=1, le=5)


class ResolutionConfig(BaseModel):
    """Resolution fallback policy settings."""

    strategy: Literal["closest-lower", "closest-higher", "exact"] = "closest-lower"
    allow_higher: bool = True
    confirm_on_upgrade: bool = True


class SubtitlesConfig(BaseModel):
    """Default subtitle retrieval and conversion settings."""

    enabled: bool = False
    languages: list[str] = Field(default_factory=list)
    format: str = "srt"
    source_policy: SubtitleSourcePolicy = SubtitleSourcePolicy.MANUAL_FIRST
    auto_generated_allowed: bool = False


class InteractionConfig(BaseModel):
    """User interaction mode settings."""

    mode: Literal["interactive", "non-interactive"] = "interactive"
    fallback_confirmation: bool = True
    default_entrypoint: DefaultEntrypoint = DefaultEntrypoint.TUI


class OutputConfig(BaseModel):
    """Default output directory and filename template."""

    directory: str = "./downloads"
    filename_style: FilenameStyle = FilenameStyle.TITLE
    filename_template: str = "{title}"
    collision_policy: CollisionPolicy = CollisionPolicy.ASK


class AIConfig(BaseModel):
    """AI provider and timeout settings."""

    enabled: bool = False
    provider: str = ""
    model: str = ""
    base_url: str = ""
    timeout_seconds: int = Field(default=60, ge=1, le=600)


class EmbiConfig(BaseModel):
    """Root configuration model for Embi AI."""

    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    download: DownloadConfig = Field(default_factory=DownloadConfig)
    resolution: ResolutionConfig = Field(default_factory=ResolutionConfig)
    subtitles: SubtitlesConfig = Field(default_factory=SubtitlesConfig)
    interaction: InteractionConfig = Field(default_factory=InteractionConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
