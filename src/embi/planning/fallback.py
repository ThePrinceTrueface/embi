"""Deterministic fallback policies for video resolution, audio language, and subtitles."""

import re
from dataclasses import dataclass, field

from embi.config.settings import ResolutionConfig, SubtitlesConfig
from embi.media.models import NormalizedFormat, NormalizedMedia
from embi.planning.language import resolve_matching_languages
from embi.planning.models import MediaRequest, ResolutionLevel, SubtitleSourcePolicy


def _parse_height(resolution: str | None) -> int | None:
    if not resolution or resolution == "best-compatible":
        return None
    match = re.search(r"(\d+)", resolution)
    return int(match.group(1)) if match else None


def _rank_video_candidates(
    candidates: list[NormalizedFormat],
    container: str | None,
    audio_target_kbps: float | None = None,
) -> list[NormalizedFormat]:
    def _rank(fmt: NormalizedFormat) -> tuple[bool, bool, bool, float, int, float]:
        abr = fmt.abr_kbps
        audio_unknown = fmt.has_audio and abr is None
        if fmt.has_audio and abr is not None:
            audio_rank = abs(abr - audio_target_kbps) if audio_target_kbps is not None else -abr
        else:
            audio_rank = 0.0
        container_mismatch = bool(container and fmt.container and fmt.container != container)
        return (
            fmt.has_audio,
            audio_unknown,
            container_mismatch,
            audio_rank,
            -(fmt.height or 0),
            -(fmt.tbr_kbps or 0.0),
        )

    return sorted(
        candidates,
        key=_rank,
    )


@dataclass
class VideoResolutionOutcome:
    """Outcome of video format resolution."""

    format: NormalizedFormat | None
    level: ResolutionLevel
    deviations: list[str] = field(default_factory=list)
    reason: str | None = None


def resolve_video_with_fallback(
    media: NormalizedMedia,
    requested_resolution: str | None,
    container: str | None,
    policy: ResolutionConfig,
    *,
    audio_target_kbps: float | None = None,
) -> VideoResolutionOutcome:
    """Resolve a video format according to exact match and configured fallback policy."""
    video_formats = [fmt for fmt in media.formats if fmt.has_video]
    if not video_formats:
        return VideoResolutionOutcome(
            format=None,
            level=ResolutionLevel.IMPOSSIBLE,
            reason="No video formats are available for this media.",
        )

    if not requested_resolution or requested_resolution == "best-compatible":
        ranked = _rank_video_candidates(video_formats, container, audio_target_kbps)
        return VideoResolutionOutcome(format=ranked[0], level=ResolutionLevel.EXACT_MATCH)

    exact = [fmt for fmt in video_formats if fmt.resolution == requested_resolution]
    if exact:
        ranked = _rank_video_candidates(exact, container, audio_target_kbps)
        return VideoResolutionOutcome(format=ranked[0], level=ResolutionLevel.EXACT_MATCH)

    target_height = _parse_height(requested_resolution)
    if target_height is None or policy.strategy == "exact":
        return VideoResolutionOutcome(
            format=None,
            level=ResolutionLevel.IMPOSSIBLE,
            reason=f"Requested resolution '{requested_resolution}' is unavailable.",
        )

    lower = [fmt for fmt in video_formats if fmt.height is not None and fmt.height < target_height]
    higher = [fmt for fmt in video_formats if fmt.height is not None and fmt.height > target_height]

    if policy.strategy == "closest-lower" and lower:
        # Highest available resolution below target
        max_lower_height = max(fmt.height for fmt in lower if fmt.height is not None)
        best_lower = _rank_video_candidates(
            [fmt for fmt in lower if fmt.height == max_lower_height],
            container,
            audio_target_kbps,
        )[0]
        return VideoResolutionOutcome(
            format=best_lower,
            level=ResolutionLevel.LOW_IMPACT_ALTERNATIVE,
            deviations=[
                f"Requested {requested_resolution} unavailable; "
                f"using closest lower ({best_lower.resolution})."
            ],
        )

    if (policy.strategy == "closest-higher" or not lower) and policy.allow_higher and higher:
        min_higher_height = min(fmt.height for fmt in higher if fmt.height is not None)
        best_higher = _rank_video_candidates(
            [fmt for fmt in higher if fmt.height == min_higher_height],
            container,
            audio_target_kbps,
        )[0]
        level = (
            ResolutionLevel.MATERIAL_COMPROMISE
            if policy.confirm_on_upgrade
            else ResolutionLevel.LOW_IMPACT_ALTERNATIVE
        )
        return VideoResolutionOutcome(
            format=best_higher,
            level=level,
            deviations=[
                f"Requested {requested_resolution} unavailable; "
                f"upgrading to {best_higher.resolution}."
            ],
        )

    return VideoResolutionOutcome(
        format=None,
        level=ResolutionLevel.IMPOSSIBLE,
        reason=f"No compatible video format found for '{requested_resolution}'.",
    )


@dataclass
class SubtitleResolutionOutcome:
    """Outcome of subtitle resolution."""

    languages: list[str]
    include_auto: bool
    level: ResolutionLevel
    warnings: list[str] = field(default_factory=list)
    deviations: list[str] = field(default_factory=list)
    reason: str | None = None


def resolve_subtitles_with_fallback(
    media: NormalizedMedia,
    request: MediaRequest,
    subtitles_config: SubtitlesConfig,
    *,
    fallback_language: str | None = None,
    fallback_enabled: bool = False,
) -> SubtitleResolutionOutcome:
    """Resolve subtitle languages while respecting manual vs. automatic policies."""
    if not request.subtitles.enabled:
        return SubtitleResolutionOutcome(
            languages=[], include_auto=False, level=ResolutionLevel.EXACT_MATCH
        )

    requested_langs = request.subtitles.languages
    if not requested_langs:
        return SubtitleResolutionOutcome(
            languages=[],
            include_auto=False,
            level=ResolutionLevel.EXACT_MATCH,
            warnings=["Subtitles enabled but no subtitle languages were specified."],
        )

    selected: list[str] = []
    use_auto = False
    level = ResolutionLevel.EXACT_MATCH
    deviations: list[str] = []
    warnings: list[str] = []

    for lang in requested_langs:
        manual_matches = resolve_matching_languages(lang, media.subtitles.manual.keys())
        if manual_matches:
            selected.append(manual_matches[0])
            continue

        auto_matches = resolve_matching_languages(lang, media.subtitles.automatic.keys())
        if auto_matches and request.subtitles.source_policy != SubtitleSourcePolicy.MANUAL_ONLY:
            matched_auto = auto_matches[0]
            if (
                request.subtitles.source_policy == SubtitleSourcePolicy.AUTO_ALLOWED
                or subtitles_config.auto_generated_allowed
            ):
                selected.append(matched_auto)
                use_auto = True
                if level == ResolutionLevel.EXACT_MATCH:
                    level = ResolutionLevel.LOW_IMPACT_ALTERNATIVE
                warnings.append(f"Using automatic captions for '{matched_auto}'.")
                continue

            if request.interactive and not request.auto:
                selected.append(matched_auto)
                use_auto = True
                level = ResolutionLevel.MATERIAL_COMPROMISE
                deviations.append(
                    f"Manual subtitles for '{lang}' are unavailable; "
                    f"automatic captions ({matched_auto}) are available."
                )
                continue

            return SubtitleResolutionOutcome(
                languages=[],
                include_auto=False,
                level=ResolutionLevel.IMPOSSIBLE,
                reason=(
                    f"Manual subtitles for '{lang}' are unavailable "
                    "and auto-captions are disallowed."
                ),
            )

        if fallback_enabled and fallback_language and fallback_language != "original":
            fb_manual = resolve_matching_languages(fallback_language, media.subtitles.manual.keys())
            if fb_manual:
                if fb_manual[0] not in selected:
                    selected.append(fb_manual[0])
                if level == ResolutionLevel.EXACT_MATCH:
                    level = ResolutionLevel.LOW_IMPACT_ALTERNATIVE
                deviations.append(
                    f"Requested subtitle language '{lang}' unavailable; "
                    f"using fallback language '{fb_manual[0]}'."
                )
                continue

        return SubtitleResolutionOutcome(
            languages=[],
            include_auto=False,
            level=ResolutionLevel.IMPOSSIBLE,
            reason=f"Requested subtitle language '{lang}' is unavailable.",
        )

    if len(selected) > 2:
        warnings.append(
            f"Requesting {len(selected)} subtitle languages at once increases the risk of "
            "YouTube HTTP 429 rate-limiting; consider requesting 1-2 languages at a time."
        )

    return SubtitleResolutionOutcome(
        languages=selected,
        include_auto=use_auto,
        level=level,
        warnings=warnings,
        deviations=deviations,
    )
