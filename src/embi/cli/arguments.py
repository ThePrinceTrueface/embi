"""CLI argument normalization and request-building helpers."""

from embi.config.settings import EmbiConfig
from embi.planning.models import (
    MediaMode,
    MediaRequest,
    SubtitlePreferences,
    SubtitleSourcePolicy,
    ThumbnailMode,
)
from embi.planning.validation import (
    ValidationErrorDetail,
    validate_media_url,
    validate_output_directory,
    validate_output_filename,
)


def build_media_request(
    *,
    url: str,
    config: EmbiConfig,
    audio_language: str | None = None,
    video_format: str | None = None,
    audio_format: str | None = None,
    thumbnail: bool | None = None,
    thumbnail_mode: ThumbnailMode | None = None,
    quality: str | None = None,
    audio_quality: str | None = None,
    fallback_language_enabled: bool | None = None,
    fallback_language: str | None = None,
    subtitles: bool | None = None,
    subtitle_format: str | None = None,
    audio_only: bool = False,
    video_only: bool = False,
    subtitle_languages: list[str] | None = None,
    subtitles_auto: bool | None = None,
    output_filename: str | None = None,
    filename_style: str | None = None,
    output_dir: str | None = None,
    embed_metadata: bool = False,
    non_interactive: bool = False,
    auto: bool = False,
    debug: bool = False,
    ignore_cookies: bool = False,
) -> MediaRequest:
    """Merge CLI flags with configuration defaults and validate inputs."""
    if audio_only and video_only:
        raise ValidationErrorDetail(
            "Options '-a/--audio-only' and '-v/--video' cannot be used together."
        )

    validated_url = validate_media_url(url)

    resolved_dir = str(
        validate_output_directory(output_dir if output_dir is not None else config.output.directory)
    )
    resolved_filename = (
        validate_output_filename(output_filename) if output_filename is not None else None
    )

    if audio_only:
        mode = MediaMode.AUDIO
    elif video_only:
        mode = MediaMode.VIDEO
    else:
        mode = config.download.media_type

    resolved_sub_langs = (
        subtitle_languages if subtitle_languages is not None else list(config.subtitles.languages)
    )
    subs_enabled = (
        subtitles
        if subtitles is not None
        else (bool(resolved_sub_langs) or config.subtitles.enabled)
    )
    auto_allowed = (
        subtitles_auto if subtitles_auto is not None else config.subtitles.auto_generated_allowed
    )
    sub_policy = (
        SubtitleSourcePolicy.AUTO_ALLOWED
        if subtitles_auto is True
        else config.subtitles.source_policy
    )
    if auto_allowed and sub_policy == SubtitleSourcePolicy.MANUAL_ONLY:
        sub_policy = SubtitleSourcePolicy.AUTO_ALLOWED

    interactive = not non_interactive and config.interaction.mode == "interactive"

    return MediaRequest(
        url=validated_url,
        mode=mode,
        resolution=quality if quality is not None else config.download.quality,
        audio_quality=(
            audio_quality if audio_quality is not None else config.download.audio_quality
        ),
        audio_language=(
            audio_language if audio_language is not None else config.download.audio_language
        ),
        fallback_language_enabled=(
            fallback_language_enabled
            if fallback_language_enabled is not None
            else config.download.fallback_language_enabled
        ),
        fallback_language=(
            fallback_language
            if fallback_language is not None
            else config.download.fallback_language
        ),
        container=video_format if video_format is not None else config.download.container,
        audio_format=audio_format if audio_format is not None else config.download.audio_format,
        subtitles=SubtitlePreferences(
            enabled=subs_enabled,
            languages=resolved_sub_langs,
            format=subtitle_format if subtitle_format is not None else config.subtitles.format,
            source_policy=sub_policy,
        ),
        thumbnail=thumbnail if thumbnail is not None else config.download.thumbnail,
        thumbnail_mode=(
            thumbnail_mode if thumbnail_mode is not None else config.download.thumbnail_mode
        ),
        embed_metadata=embed_metadata,
        output_dir=resolved_dir,
        output_filename=resolved_filename,
        filename_style=(
            filename_style if filename_style is not None else config.output.filename_style.value
        ),
        auto=auto,
        interactive=interactive,
        debug=debug,
        ignore_cookies=ignore_cookies,
    )
