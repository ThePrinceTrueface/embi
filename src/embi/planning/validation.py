"""Validation helpers for URLs, output directories, and filenames."""

import re
from pathlib import Path
from urllib.parse import urlparse

from embi.media.models import NormalizedMedia
from embi.planning.models import (
    THUMBNAIL_FORMATS,
    DownloadPlan,
    MediaMode,
    PlanStatus,
    ThumbnailMode,
)

_ALLOWED_ACTIONS = {
    "download_video",
    "download_audio",
    "extract_audio",
    "download_subtitles",
    "download_thumbnail",
    "embed_thumbnail",
}


class ValidationErrorDetail(ValueError):
    """Raised when a user-supplied URL, output path, or filename is unsafe or invalid."""


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def validate_media_url(url: str) -> str:
    """Validate that a media URL uses http or https and includes a network location."""
    cleaned = url.strip()
    if not cleaned:
        raise ValidationErrorDetail("Media URL must not be empty.")

    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise ValidationErrorDetail(
            f"Unsupported URL scheme '{parsed.scheme or 'none'}'. Use http:// or https://."
        )
    if not parsed.netloc:
        raise ValidationErrorDetail("Media URL must include a valid host.")
    return cleaned


def validate_output_directory(directory: str, base_dir: Path | None = None) -> Path:
    """Resolve and validate an output directory path."""
    cleaned = directory.strip()
    if not cleaned:
        raise ValidationErrorDetail("Output directory must not be empty.")

    candidate = Path(cleaned).expanduser()
    if not candidate.is_absolute():
        anchor = base_dir if base_dir is not None else Path.cwd()
        candidate = anchor / candidate

    resolved = candidate.resolve()
    if resolved.exists() and not resolved.is_dir():
        raise ValidationErrorDetail(f"Output path '{resolved}' exists and is not a directory.")
    return resolved


def validate_output_filename(filename: str) -> str:
    """Validate a user-supplied output filename and reject path traversal."""
    cleaned = filename.strip()
    if not cleaned:
        raise ValidationErrorDetail("Output filename must not be empty.")

    if "/" in cleaned or "\\" in cleaned or ".." in Path(cleaned).parts:
        raise ValidationErrorDetail(
            "Output filename must not contain directory separators or '..'."
        )

    if _INVALID_FILENAME_CHARS.search(cleaned):
        raise ValidationErrorDetail("Output filename contains invalid filesystem characters.")

    return cleaned


def plan_requires_ffmpeg(plan: DownloadPlan) -> bool:
    """Return True when the plan requires FFmpeg (merging, audio extract, or thumb embed)."""
    needs_merge = (
        plan.media_type == MediaMode.VIDEO
        and plan.video_format_id is not None
        and plan.audio_format_id is not None
        and plan.video_format_id != plan.audio_format_id
    )
    needs_audio_extract = (
        plan.media_type == MediaMode.AUDIO
        and bool(plan.audio_format)
        and plan.audio_format != "best"
    )
    needs_thumb_embed = plan.thumbnail and plan.thumbnail_mode in {
        ThumbnailMode.EMBED,
        ThumbnailMode.BOTH,
    }
    needs_thumb_convert = plan.thumbnail and plan.thumbnail_format != "original"
    return needs_merge or needs_audio_extract or needs_thumb_embed or needs_thumb_convert


def validate_plan(
    plan: DownloadPlan,
    media: NormalizedMedia,
    *,
    ffmpeg_available: bool = True,
) -> None:
    """Validate a DownloadPlan independently before execution."""
    if plan.status != PlanStatus.READY:
        raise ValidationErrorDetail(
            f"Plan is not ready for execution (status={plan.status.value})."
        )

    validate_media_url(plan.url)
    validate_output_directory(plan.output_dir)
    if plan.output_filename is not None:
        validate_output_filename(plan.output_filename)

    if not plan.actions:
        raise ValidationErrorDetail("Plan contains no executable actions.")

    unknown_actions = set(plan.actions) - _ALLOWED_ACTIONS
    if unknown_actions:
        raise ValidationErrorDetail(f"Plan contains unsupported actions: {sorted(unknown_actions)}")

    known_format_ids = {fmt.format_id for fmt in media.formats}
    if plan.media_type == MediaMode.VIDEO and not plan.video_format_id:
        raise ValidationErrorDetail("Video plan must specify a video_format_id.")
    if plan.video_format_id and plan.video_format_id not in known_format_ids:
        raise ValidationErrorDetail(f"Unknown video_format_id '{plan.video_format_id}'.")
    if plan.audio_format_id and plan.audio_format_id not in known_format_ids:
        raise ValidationErrorDetail(f"Unknown audio_format_id '{plan.audio_format_id}'.")

    if plan.thumbnail_format not in THUMBNAIL_FORMATS:
        raise ValidationErrorDetail(
            f"Unsupported thumbnail_format '{plan.thumbnail_format}'. "
            f"Expected one of: {', '.join(THUMBNAIL_FORMATS)}."
        )
    if plan.media_type == MediaMode.SUBTITLE and not plan.subtitle_languages:
        raise ValidationErrorDetail("Subtitle plan must specify at least one subtitle language.")
    if plan.media_type == MediaMode.THUMBNAIL and not plan.thumbnail:
        raise ValidationErrorDetail("Thumbnail plan must have thumbnail=True.")

    if plan_requires_ffmpeg(plan) and not ffmpeg_available:
        raise ValidationErrorDetail(
            "FFmpeg is required for this plan (stream merging, audio extraction, "
            "or thumbnail processing), "
            "but FFmpeg is not configured or available. Run 'embi setup' or 'embi doctor'."
        )
