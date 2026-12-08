"""Four-level deterministic preference resolver."""

import re

from embi.config.settings import EmbiConfig
from embi.media.models import AvailabilityState, NormalizedFormat, NormalizedMedia
from embi.planning.fallback import resolve_subtitles_with_fallback, resolve_video_with_fallback
from embi.planning.language import resolve_matching_languages
from embi.planning.models import (
    THUMBNAIL_FORMATS,
    DownloadPlan,
    MediaMode,
    MediaRequest,
    PlanStatus,
    ResolutionLevel,
    ThumbnailMode,
    normalize_thumbnail_format,
)

_LEVEL_RANK: dict[ResolutionLevel, int] = {
    ResolutionLevel.EXACT_MATCH: 0,
    ResolutionLevel.LOW_IMPACT_ALTERNATIVE: 1,
    ResolutionLevel.MATERIAL_COMPROMISE: 2,
    ResolutionLevel.IMPOSSIBLE: 3,
}


def _worst_level(a: ResolutionLevel, b: ResolutionLevel) -> ResolutionLevel:
    return a if _LEVEL_RANK[a] >= _LEVEL_RANK[b] else b


def _parse_audio_bitrate_kbps(audio_quality: str | None) -> float | None:
    """Parse target audio bitrate in kbps; return None for 'best'."""
    if not audio_quality:
        return 192.0
    normalized = audio_quality.strip().lower()
    if normalized in {"best", "max", "highest"}:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)", normalized)
    if match:
        return float(match.group(1))
    return 192.0


def _match_audio_track_ids(
    media: NormalizedMedia, requested_language: str
) -> tuple[str | None, set[str]]:
    available_langs = [t.language for t in media.audio_tracks if t.language is not None]
    matched_langs = resolve_matching_languages(requested_language, available_langs)
    target_lang = matched_langs[0] if matched_langs else None
    matching_ids = (
        {
            fid
            for track in media.audio_tracks
            if track.language == target_lang
            for fid in track.format_ids
        }
        if target_lang is not None
        else set()
    )
    return target_lang, matching_ids


def _select_audio_format(
    media: NormalizedMedia,
    requested_language: str | None,
    *,
    audio_quality: str | None = None,
    fallback_language: str | None = None,
    fallback_enabled: bool = False,
) -> tuple[NormalizedFormat | None, str | None, str | None]:
    audio_formats = [fmt for fmt in media.formats if fmt.has_audio]
    if not audio_formats:
        return None, "No audio formats are available for this media.", None

    fallback_deviation: str | None = None
    prefer_original = not requested_language or requested_language == "original"

    if requested_language and requested_language != "original":
        _, matching_ids = _match_audio_track_ids(media, requested_language)
        matching = [fmt for fmt in audio_formats if fmt.format_id in matching_ids]
        if not matching:
            available = sorted({t.language for t in media.audio_tracks if t.language is not None})
            avail_text = ", ".join(available) if available else "none detected"
            if fallback_enabled and fallback_language:
                fb_clean = fallback_language.strip()
                if fb_clean == "original":
                    prefer_original = True
                    fallback_deviation = (
                        f"Requested audio language '{requested_language}' unavailable; "
                        "using fallback language 'original'."
                    )
                else:
                    fb_lang, fb_ids = _match_audio_track_ids(media, fb_clean)
                    fb_matching = [fmt for fmt in audio_formats if fmt.format_id in fb_ids]
                    if not fb_matching:
                        return (
                            None,
                            f"Requested audio language '{requested_language}' and fallback "
                            f"'{fb_clean}' are unavailable (available: {avail_text}).",
                            None,
                        )
                    audio_formats = fb_matching
                    fallback_deviation = (
                        f"Requested audio language '{requested_language}' unavailable; "
                        f"using fallback language '{fb_lang}'."
                    )
            else:
                return (
                    None,
                    f"Requested audio language '{requested_language}' is unavailable "
                    f"(available: {avail_text}).",
                    None,
                )
        else:
            audio_formats = matching

    original_ids = {
        fid for track in media.audio_tracks if track.is_original for fid in track.format_ids
    }
    target_kbps = _parse_audio_bitrate_kbps(audio_quality)

    if target_kbps is None:
        audio_formats.sort(
            key=lambda f: (
                f.format_id in original_ids if prefer_original else False,
                not f.has_video,
                f.tbr_kbps or 0.0,
            ),
            reverse=True,
        )
        return audio_formats[0], None, fallback_deviation

    def _bitrate_rank(fmt: NormalizedFormat) -> tuple[bool, bool, int, float, float, float]:
        is_orig = fmt.format_id in original_ids if prefer_original else False
        tbr = fmt.tbr_kbps
        if tbr is None or tbr <= 0:
            return (not is_orig, fmt.has_video, 1, 0.0, 0.0, 0.0)
        primary_dist = abs(tbr - target_kbps)
        dist = min(primary_dist, abs(tbr - 182.0)) if target_kbps == 192.0 else primary_dist
        return (not is_orig, fmt.has_video, 0, dist, primary_dist, -tbr)

    audio_formats.sort(key=_bitrate_rank)
    return audio_formats[0], None, fallback_deviation


def _filter_compatible_video_media(
    media: NormalizedMedia,
    requested_language: str | None,
) -> tuple[NormalizedMedia, str | None]:
    """Keep video-only formats and muxed formats compatible with the requested audio language."""
    video_formats = [fmt for fmt in media.formats if fmt.has_video]
    if not video_formats or not media.audio_tracks:
        return media, None

    prefer_original = not requested_language or requested_language == "original"
    if prefer_original:
        if all(track.language is None for track in media.audio_tracks):
            return media, None
        verified_original_ids = {
            fid for track in media.audio_tracks for fid in track.original_format_ids
        }
        compatible = [
            fmt
            for fmt in video_formats
            if not fmt.has_audio or fmt.format_id in verified_original_ids
        ]
        if not compatible:
            return (
                media,
                "Original audio track could not be verified for muxed video format(s).",
            )
    else:
        assert requested_language is not None
        track_langs = [track.language for track in media.audio_tracks if track.language]
        matched_langs = set(resolve_matching_languages(requested_language, track_langs))
        matching_ids = {
            fid
            for track in media.audio_tracks
            if track.language in matched_langs
            for fid in track.format_ids
        }
        compatible = [
            fmt for fmt in video_formats if not fmt.has_audio or fmt.format_id in matching_ids
        ]
        if not compatible:
            return (
                media,
                f"No video format can be paired with requested audio language "
                f"'{requested_language}'.",
            )

    audio_only_formats = [fmt for fmt in media.formats if not fmt.has_video]
    return media.model_copy(update={"formats": [*compatible, *audio_only_formats]}), None


def _finalize_confirmation_status(
    overall_level: ResolutionLevel,
    request: MediaRequest,
    cfg: EmbiConfig,
    *,
    media_url: str,
    deviations: list[str],
) -> tuple[PlanStatus, bool, DownloadPlan | None]:
    """Determine final PlanStatus or return an INFEASIBLE plan if confirmation is blocked."""
    if overall_level == ResolutionLevel.MATERIAL_COMPROMISE and not request.auto:
        if request.interactive and cfg.interaction.fallback_confirmation:
            return PlanStatus.NEEDS_CONFIRMATION, True, None
        if not request.interactive:
            return (
                PlanStatus.INFEASIBLE,
                False,
                DownloadPlan(
                    status=PlanStatus.INFEASIBLE,
                    url=media_url,
                    media_type=request.mode,
                    output_dir=request.output_dir,
                    output_filename=request.output_filename,
                    resolution_level=ResolutionLevel.MATERIAL_COMPROMISE,
                    deviations=deviations,
                    reason=(
                        "Material compromise requires confirmation, "
                        "but non-interactive mode is active."
                    ),
                ),
            )
    return PlanStatus.READY, False, None


def _resolve_subtitle_plan(
    request: MediaRequest,
    media: NormalizedMedia,
    cfg: EmbiConfig,
) -> DownloadPlan:
    """Resolve a subtitle-only plan, enabling subtitles regardless of the subtitles switch."""
    effective_fallback_enabled = (
        request.fallback_language_enabled
        if request.fallback_language_enabled is not None
        else cfg.download.fallback_language_enabled
    )
    effective_fallback_lang = (
        request.fallback_language
        if request.fallback_language is not None
        else cfg.download.fallback_language
    )
    forced_subtitles = request.subtitles.model_copy(
        update={
            "enabled": True,
            "languages": list(request.subtitles.languages) or list(cfg.subtitles.languages),
        }
    )
    if not forced_subtitles.languages:
        return DownloadPlan(
            status=PlanStatus.INFEASIBLE,
            url=media.url,
            media_type=MediaMode.SUBTITLE,
            output_dir=request.output_dir,
            output_filename=request.output_filename,
            resolution_level=ResolutionLevel.IMPOSSIBLE,
            reason="Subtitle mode requires at least one subtitle language.",
        )

    forced_request = request.model_copy(update={"subtitles": forced_subtitles})
    sub_outcome = resolve_subtitles_with_fallback(
        media,
        forced_request,
        cfg.subtitles,
        fallback_language=effective_fallback_lang,
        fallback_enabled=effective_fallback_enabled,
    )
    if sub_outcome.level == ResolutionLevel.IMPOSSIBLE or not sub_outcome.languages:
        return DownloadPlan(
            status=PlanStatus.INFEASIBLE,
            url=media.url,
            media_type=MediaMode.SUBTITLE,
            output_dir=request.output_dir,
            output_filename=request.output_filename,
            resolution_level=ResolutionLevel.IMPOSSIBLE,
            reason=sub_outcome.reason or "No matching subtitles are available for this media.",
        )

    status, requires_confirmation, blocked_plan = _finalize_confirmation_status(
        sub_outcome.level,
        forced_request,
        cfg,
        media_url=media.url,
        deviations=sub_outcome.deviations,
    )
    if blocked_plan is not None:
        return blocked_plan

    return DownloadPlan(
        status=status,
        url=media.url,
        media_type=MediaMode.SUBTITLE,
        subtitle_languages=sub_outcome.languages,
        subtitle_format=forced_subtitles.format,
        include_auto_subtitles=sub_outcome.include_auto,
        thumbnail=False,
        thumbnail_mode=ThumbnailMode.SIDECAR,
        thumbnail_format="original",
        output_dir=request.output_dir,
        output_filename=request.output_filename,
        actions=["download_subtitles"],
        warnings=list(sub_outcome.warnings),
        deviations=list(sub_outcome.deviations),
        resolution_level=sub_outcome.level,
        requires_confirmation=requires_confirmation,
    )


def _resolve_thumbnail_plan(
    request: MediaRequest,
    media: NormalizedMedia,
    cfg: EmbiConfig,
) -> DownloadPlan:
    """Resolve a thumbnail-only plan using the best native thumbnail and optional conversion."""
    if media.thumbnail_available == AvailabilityState.UNAVAILABLE:
        return DownloadPlan(
            status=PlanStatus.INFEASIBLE,
            url=media.url,
            media_type=MediaMode.THUMBNAIL,
            output_dir=request.output_dir,
            output_filename=request.output_filename,
            resolution_level=ResolutionLevel.IMPOSSIBLE,
            reason="Thumbnail requested but none is available from source.",
        )

    thumb_fmt = normalize_thumbnail_format(
        request.thumbnail_format or cfg.download.thumbnail_format
    )
    if thumb_fmt not in THUMBNAIL_FORMATS:
        return DownloadPlan(
            status=PlanStatus.INFEASIBLE,
            url=media.url,
            media_type=MediaMode.THUMBNAIL,
            output_dir=request.output_dir,
            output_filename=request.output_filename,
            resolution_level=ResolutionLevel.IMPOSSIBLE,
            reason=(
                f"Unsupported thumbnail format '{thumb_fmt}'. "
                f"Expected one of: {', '.join(THUMBNAIL_FORMATS)}."
            ),
        )

    return DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.THUMBNAIL,
        thumbnail=True,
        thumbnail_mode=ThumbnailMode.SIDECAR,
        thumbnail_format=thumb_fmt,
        output_dir=request.output_dir,
        output_filename=request.output_filename,
        actions=["download_thumbnail"],
        resolution_level=ResolutionLevel.EXACT_MATCH,
    )


def resolve_plan(
    request: MediaRequest,
    media: NormalizedMedia,
    config: EmbiConfig | None = None,
) -> DownloadPlan:
    """Resolve user preferences against NormalizedMedia using deterministic policies."""
    cfg = config if config is not None else EmbiConfig()
    if request.mode == MediaMode.SUBTITLE:
        return _resolve_subtitle_plan(request, media, cfg)
    if request.mode == MediaMode.THUMBNAIL:
        return _resolve_thumbnail_plan(request, media, cfg)
    actions: list[str] = []
    warnings: list[str] = []
    deviations: list[str] = []
    overall_level = ResolutionLevel.EXACT_MATCH

    video_fmt: NormalizedFormat | None = None
    audio_fmt: NormalizedFormat | None = None
    resolved_audio_format: str | None = None
    effective_audio_quality = (
        request.audio_quality or cfg.download.audio_quality
    ).strip() or "192kbps"
    effective_fallback_enabled = (
        request.fallback_language_enabled
        if request.fallback_language_enabled is not None
        else cfg.download.fallback_language_enabled
    )
    effective_fallback_lang = (
        request.fallback_language
        if request.fallback_language is not None
        else cfg.download.fallback_language
    )

    if request.mode == MediaMode.VIDEO:
        target_kbps = _parse_audio_bitrate_kbps(effective_audio_quality)
        video_media, compat_reason = _filter_compatible_video_media(media, request.audio_language)
        if compat_reason is not None:
            return DownloadPlan(
                status=PlanStatus.INFEASIBLE,
                url=media.url,
                media_type=request.mode,
                output_dir=request.output_dir,
                output_filename=request.output_filename,
                resolution_level=ResolutionLevel.IMPOSSIBLE,
                reason=compat_reason,
            )
        video_outcome = resolve_video_with_fallback(
            video_media,
            request.resolution,
            request.container,
            cfg.resolution,
            audio_target_kbps=target_kbps,
        )
        if video_outcome.level == ResolutionLevel.IMPOSSIBLE or video_outcome.format is None:
            return DownloadPlan(
                status=PlanStatus.INFEASIBLE,
                url=media.url,
                media_type=request.mode,
                output_dir=request.output_dir,
                output_filename=request.output_filename,
                resolution_level=ResolutionLevel.IMPOSSIBLE,
                reason=video_outcome.reason,
            )
        video_fmt = video_outcome.format
        overall_level = _worst_level(overall_level, video_outcome.level)
        deviations.extend(video_outcome.deviations)
        actions.append("download_video")

        if video_fmt.has_audio:
            if video_fmt.abr_kbps is None and (
                (request.audio_language and request.audio_language != "original")
                or any(track.original_format_ids for track in media.audio_tracks)
            ):
                warnings.append(
                    f"Audio bitrate is unknown for muxed format '{video_fmt.format_id}'."
                )
        else:
            audio_fmt, audio_err, fb_dev = _select_audio_format(
                media,
                request.audio_language,
                audio_quality=effective_audio_quality,
                fallback_language=effective_fallback_lang,
                fallback_enabled=effective_fallback_enabled,
            )
            if audio_err is not None:
                return DownloadPlan(
                    status=PlanStatus.INFEASIBLE,
                    url=media.url,
                    media_type=request.mode,
                    output_dir=request.output_dir,
                    output_filename=request.output_filename,
                    resolution_level=ResolutionLevel.IMPOSSIBLE,
                    reason=audio_err,
                )
            if fb_dev:
                overall_level = _worst_level(overall_level, ResolutionLevel.LOW_IMPACT_ALTERNATIVE)
                deviations.append(fb_dev)
            if audio_fmt is not None and audio_fmt.format_id != video_fmt.format_id:
                actions.append("download_audio")
    else:
        audio_fmt, audio_err, fb_dev = _select_audio_format(
            media,
            request.audio_language,
            audio_quality=effective_audio_quality,
            fallback_language=effective_fallback_lang,
            fallback_enabled=effective_fallback_enabled,
        )
        if audio_err is not None or audio_fmt is None:
            return DownloadPlan(
                status=PlanStatus.INFEASIBLE,
                url=media.url,
                media_type=request.mode,
                output_dir=request.output_dir,
                output_filename=request.output_filename,
                resolution_level=ResolutionLevel.IMPOSSIBLE,
                reason=audio_err or "No audio format available.",
            )
        if fb_dev:
            overall_level = _worst_level(overall_level, ResolutionLevel.LOW_IMPACT_ALTERNATIVE)
            deviations.append(fb_dev)
        actions.append("download_audio")
        resolved_audio_format = (
            request.audio_format or cfg.download.audio_format
        ).strip().lower() or "m4a"
        if resolved_audio_format != "best":
            actions.append("extract_audio")

    sub_outcome = resolve_subtitles_with_fallback(
        media,
        request,
        cfg.subtitles,
        fallback_language=effective_fallback_lang,
        fallback_enabled=effective_fallback_enabled,
    )
    if sub_outcome.level == ResolutionLevel.IMPOSSIBLE:
        return DownloadPlan(
            status=PlanStatus.INFEASIBLE,
            url=media.url,
            media_type=request.mode,
            output_dir=request.output_dir,
            output_filename=request.output_filename,
            resolution_level=ResolutionLevel.IMPOSSIBLE,
            reason=sub_outcome.reason,
        )
    overall_level = _worst_level(overall_level, sub_outcome.level)
    warnings.extend(sub_outcome.warnings)
    deviations.extend(sub_outcome.deviations)
    if sub_outcome.languages:
        actions.append("download_subtitles")

    include_thumbnail = request.thumbnail
    resolved_thumb_mode = request.thumbnail_mode
    if include_thumbnail and media.thumbnail_available == AvailabilityState.UNAVAILABLE:
        warnings.append("Thumbnail requested but none is available from source.")
        include_thumbnail = False
    elif include_thumbnail:
        effective_container = (
            resolved_audio_format
            if request.mode == MediaMode.AUDIO
            else (request.container.lower() if request.container else "")
        )
        if resolved_thumb_mode in {
            ThumbnailMode.EMBED,
            ThumbnailMode.BOTH,
        } and effective_container in {"webm", "wav", "aac"}:
            warnings.append(
                f"Container '{effective_container}' does not support embedded thumbnails; "
                "saving thumbnail as sidecar file instead."
            )
            overall_level = _worst_level(overall_level, ResolutionLevel.LOW_IMPACT_ALTERNATIVE)
            resolved_thumb_mode = ThumbnailMode.SIDECAR

        actions.append("download_thumbnail")
        if resolved_thumb_mode in {ThumbnailMode.EMBED, ThumbnailMode.BOTH}:
            actions.append("embed_thumbnail")

    status, requires_confirmation, blocked_plan = _finalize_confirmation_status(
        overall_level,
        request,
        cfg,
        media_url=media.url,
        deviations=deviations,
    )
    if blocked_plan is not None:
        return blocked_plan

    resolved_thumb_format = normalize_thumbnail_format(
        request.thumbnail_format or cfg.download.thumbnail_format
    )

    return DownloadPlan(
        status=status,
        url=media.url,
        media_type=request.mode,
        video_format_id=video_fmt.format_id if video_fmt else None,
        audio_format_id=audio_fmt.format_id if audio_fmt else None,
        container=request.container,
        audio_format=resolved_audio_format,
        audio_quality=effective_audio_quality,
        subtitle_languages=sub_outcome.languages,
        subtitle_format=request.subtitles.format if sub_outcome.languages else None,
        include_auto_subtitles=sub_outcome.include_auto,
        thumbnail=include_thumbnail,
        thumbnail_mode=resolved_thumb_mode,
        thumbnail_format=resolved_thumb_format,
        embed_metadata=request.embed_metadata,
        output_dir=request.output_dir,
        output_filename=request.output_filename,
        actions=actions,
        warnings=warnings,
        deviations=deviations,
        resolution_level=overall_level,
        requires_confirmation=requires_confirmation,
    )
