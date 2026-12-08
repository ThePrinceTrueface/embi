"""Unit tests for the 4-level resolution engine and fallback policies."""

from embi.config.settings import EmbiConfig
from embi.media.models import (
    AvailabilityState,
    NormalizedAudioTrack,
    NormalizedFormat,
    NormalizedMedia,
    NormalizedSubtitles,
)
from embi.planning.models import (
    MediaMode,
    MediaRequest,
    PlanStatus,
    ResolutionLevel,
    SubtitlePreferences,
    SubtitleSourcePolicy,
    ThumbnailMode,
)
from embi.planning.resolver import resolve_plan


def _media_with_resolutions(heights: list[int]) -> NormalizedMedia:
    formats = [
        NormalizedFormat(
            format_id=f"v{h}",
            container="mp4",
            resolution=f"{h}p",
            height=h,
            has_video=True,
            has_audio=True,
            tbr_kbps=float(h * 2),
        )
        for h in heights
    ]
    return NormalizedMedia(
        id="vid1",
        title="Test",
        url="https://youtube.com/watch?v=vid1",
        formats=formats,
        audio_tracks=[
            NormalizedAudioTrack(
                language="en",
                codec="aac",
                is_original=True,
                format_ids=[f"v{height}" for height in heights],
                original_format_ids=[f"v{height}" for height in heights],
            )
        ],
        audio_availability=AvailabilityState.AVAILABLE,
        subtitles=NormalizedSubtitles(
            manual={"en": ["srt"]},
            automatic={"fr": ["vtt"]},
            availability=AvailabilityState.AVAILABLE,
        ),
    )


def test_exact_match_requires_no_confirmation() -> None:
    media = _media_with_resolutions([480, 720, 1080])
    req = MediaRequest(url=media.url, resolution="720p")
    plan = resolve_plan(req, media, EmbiConfig())
    assert plan.status == PlanStatus.READY
    assert plan.resolution_level == ResolutionLevel.EXACT_MATCH
    assert plan.requires_confirmation is False
    assert plan.video_format_id == "v720"


def test_closest_lower_fallback_is_low_impact_alternative() -> None:
    media = _media_with_resolutions([480, 1080])
    req = MediaRequest(url=media.url, resolution="720p")
    plan = resolve_plan(req, media, EmbiConfig())
    assert plan.status == PlanStatus.READY
    assert plan.resolution_level == ResolutionLevel.LOW_IMPACT_ALTERNATIVE
    assert plan.video_format_id == "v480"
    assert plan.requires_confirmation is False
    assert plan.deviations


def test_upgrade_fallback_requires_confirmation_when_interactive() -> None:
    media = _media_with_resolutions([1080])
    req = MediaRequest(url=media.url, resolution="720p", interactive=True)
    plan = resolve_plan(req, media, EmbiConfig())
    assert plan.status == PlanStatus.NEEDS_CONFIRMATION
    assert plan.resolution_level == ResolutionLevel.MATERIAL_COMPROMISE
    assert plan.requires_confirmation is True
    assert plan.video_format_id == "v1080"


def test_upgrade_fallback_fails_in_non_interactive_without_auto() -> None:
    media = _media_with_resolutions([1080])
    req = MediaRequest(url=media.url, resolution="720p", interactive=False, auto=False)
    plan = resolve_plan(req, media, EmbiConfig())
    assert plan.status == PlanStatus.INFEASIBLE


def test_upgrade_fallback_succeeds_with_auto_mode() -> None:
    media = _media_with_resolutions([1080])
    req = MediaRequest(url=media.url, resolution="720p", interactive=False, auto=True)
    plan = resolve_plan(req, media, EmbiConfig())
    assert plan.status == PlanStatus.READY
    assert plan.video_format_id == "v1080"


def test_video_prefers_video_only_with_requested_audio_over_muxed_video() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=language",
        formats=[
            NormalizedFormat(
                format_id="v720-en",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                tbr_kbps=1800.0,
                abr_kbps=128.0,
            ),
            NormalizedFormat(
                format_id="v720-only",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=False,
                tbr_kbps=1600.0,
            ),
            NormalizedFormat(
                format_id="a-fr",
                has_audio=True,
                tbr_kbps=124.0,
                abr_kbps=124.0,
            ),
        ],
        audio_tracks=[
            NormalizedAudioTrack(
                language="en",
                format_ids=["v720-en"],
                original_format_ids=["v720-en"],
                is_original=True,
            ),
            NormalizedAudioTrack(language="fr", format_ids=["a-fr"]),
        ],
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="fr",
            audio_quality="124kbps",
        ),
        media,
    )

    assert plan.status == PlanStatus.READY
    assert plan.video_format_id == "v720-only"
    assert plan.audio_format_id == "a-fr"


def test_video_prefers_video_only_over_matching_muxed_at_same_resolution() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=separate-streams",
        formats=[
            NormalizedFormat(
                format_id="v720-only",
                container="mp4",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=False,
                tbr_kbps=1600.0,
            ),
            NormalizedFormat(
                format_id="v720-fr",
                container="mp4",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                tbr_kbps=1800.0,
                abr_kbps=128.0,
            ),
            NormalizedFormat(
                format_id="a-fr",
                container="m4a",
                has_audio=True,
                tbr_kbps=124.0,
                abr_kbps=124.0,
            ),
        ],
        audio_tracks=[
            NormalizedAudioTrack(language="fr", format_ids=["v720-fr", "a-fr"]),
        ],
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            container="mp4",
            audio_language="fr",
            audio_quality="124kbps",
        ),
        media,
    )

    assert plan.status == PlanStatus.READY
    assert plan.video_format_id == "v720-only"
    assert plan.audio_format_id == "a-fr"
    assert "download_audio" in plan.actions


def test_video_uses_matching_muxed_audio_without_adding_a_second_track() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=muxed",
        formats=[
            NormalizedFormat(
                format_id="v720-fr-160",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                tbr_kbps=1800.0,
                abr_kbps=160.0,
            ),
            NormalizedFormat(
                format_id="v720-fr-128",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                tbr_kbps=1600.0,
                abr_kbps=128.0,
            ),
        ],
        audio_tracks=[
            NormalizedAudioTrack(
                language="fr",
                format_ids=["v720-fr-160", "v720-fr-128"],
            )
        ],
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="fr",
            audio_quality="124kbps",
        ),
        media,
    )

    assert plan.status == PlanStatus.READY
    assert plan.video_format_id == "v720-fr-128"
    assert plan.audio_format_id is None
    assert "download_audio" not in plan.actions


def test_video_warns_when_matching_muxed_audio_bitrate_is_unknown() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=unknown-abr",
        formats=[
            NormalizedFormat(
                format_id="v720-fr",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                tbr_kbps=1800.0,
            )
        ],
        audio_tracks=[NormalizedAudioTrack(language="fr", format_ids=["v720-fr"])],
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="fr",
            audio_quality="124kbps",
        ),
        media,
    )

    assert plan.status == PlanStatus.READY
    assert plan.video_format_id == "v720-fr"
    assert plan.audio_format_id is None
    assert any("Audio bitrate is unknown" in warning for warning in plan.warnings)


def test_video_does_not_pair_wrong_muxed_audio_with_requested_language() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=wrong-language",
        formats=[
            NormalizedFormat(
                format_id="v720-en",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                tbr_kbps=1800.0,
                abr_kbps=128.0,
            ),
            NormalizedFormat(
                format_id="a-fr",
                has_audio=True,
                tbr_kbps=124.0,
                abr_kbps=124.0,
            ),
        ],
        audio_tracks=[
            NormalizedAudioTrack(language="en", format_ids=["v720-en"]),
            NormalizedAudioTrack(language="fr", format_ids=["a-fr"]),
        ],
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="fr",
            audio_quality="124kbps",
        ),
        media,
    )

    assert plan.status == PlanStatus.INFEASIBLE
    assert "No video format can be paired" in (plan.reason or "")


def test_video_requires_verified_original_for_muxed_fallback() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=unknown-original",
        formats=[
            NormalizedFormat(
                format_id="v720-en",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                tbr_kbps=1800.0,
                abr_kbps=128.0,
            )
        ],
        audio_tracks=[
            NormalizedAudioTrack(
                language="en",
                format_ids=["v720-en"],
                is_original=True,
            )
        ],
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="original",
        ),
        media,
    )

    assert plan.status == PlanStatus.INFEASIBLE
    assert "could not be verified" in (plan.reason or "")


def test_video_reuses_muxed_format_when_original_track_is_verified() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=verified-original",
        formats=[
            NormalizedFormat(
                format_id="v720-original",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                tbr_kbps=1800.0,
                abr_kbps=128.0,
            )
        ],
        audio_tracks=[
            NormalizedAudioTrack(
                language="en",
                format_ids=["v720-original"],
                original_format_ids=["v720-original"],
                is_original=True,
            )
        ],
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="original",
        ),
        media,
    )

    assert plan.status == PlanStatus.READY
    assert plan.video_format_id == "v720-original"
    assert plan.audio_format_id is None
    assert "download_audio" not in plan.actions


def test_video_falls_back_to_video_only_when_no_matching_muxed_format_exists() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=fallback",
        formats=[
            NormalizedFormat(
                format_id="v720-en",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                tbr_kbps=1800.0,
                abr_kbps=128.0,
            ),
            NormalizedFormat(
                format_id="v480-only",
                resolution="480p",
                height=480,
                has_video=True,
                has_audio=False,
                tbr_kbps=800.0,
            ),
            NormalizedFormat(
                format_id="a-fr",
                has_audio=True,
                tbr_kbps=124.0,
                abr_kbps=124.0,
            ),
        ],
        audio_tracks=[
            NormalizedAudioTrack(language="en", format_ids=["v720-en"]),
            NormalizedAudioTrack(language="fr", format_ids=["a-fr"]),
        ],
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="fr",
            audio_quality="124kbps",
        ),
        media,
    )

    assert plan.status == PlanStatus.READY
    assert plan.video_format_id == "v480-only"
    assert plan.audio_format_id == "a-fr"
    assert plan.deviations


def test_manual_first_subtitles_prompt_for_auto_captions_in_interactive() -> None:
    media = _media_with_resolutions([720])
    req = MediaRequest(
        url=media.url,
        resolution="720p",
        interactive=True,
        subtitles=SubtitlePreferences(
            enabled=True, languages=["fr"], source_policy=SubtitleSourcePolicy.MANUAL_FIRST
        ),
    )
    plan = resolve_plan(req, media, EmbiConfig())
    assert plan.status == PlanStatus.NEEDS_CONFIRMATION
    assert plan.resolution_level == ResolutionLevel.MATERIAL_COMPROMISE
    assert plan.include_auto_subtitles is True


def test_manual_first_subtitles_disallowed_in_auto_without_config_opt_in() -> None:
    media = _media_with_resolutions([720])
    req = MediaRequest(
        url=media.url,
        resolution="720p",
        interactive=False,
        auto=True,
        subtitles=SubtitlePreferences(
            enabled=True, languages=["fr"], source_policy=SubtitleSourcePolicy.MANUAL_FIRST
        ),
    )
    plan = resolve_plan(req, media, EmbiConfig())
    assert plan.status == PlanStatus.INFEASIBLE


def test_audio_language_never_silently_substituted_even_in_auto() -> None:
    media = _media_with_resolutions([720])
    req = MediaRequest(
        url=media.url,
        mode=MediaMode.AUDIO,
        audio_language="es",
        interactive=False,
        auto=True,
    )
    plan = resolve_plan(req, media, EmbiConfig())
    assert plan.status == PlanStatus.INFEASIBLE
    assert "es" in (plan.reason or "")


def test_thumbnail_embed_default_and_webm_fallback() -> None:
    media = _media_with_resolutions([720]).model_copy(
        update={"thumbnail_available": AvailabilityState.AVAILABLE}
    )

    embed_req = MediaRequest(url=media.url, resolution="720p", container="mp4", thumbnail=True)
    embed_plan = resolve_plan(embed_req, media, EmbiConfig())
    assert embed_plan.thumbnail is True
    assert embed_plan.thumbnail_mode == ThumbnailMode.EMBED
    assert "embed_thumbnail" in embed_plan.actions

    sidecar_req = MediaRequest(
        url=media.url,
        resolution="720p",
        container="mp4",
        thumbnail=True,
        thumbnail_mode=ThumbnailMode.SIDECAR,
    )
    sidecar_plan = resolve_plan(sidecar_req, media, EmbiConfig())
    assert sidecar_plan.thumbnail_mode == ThumbnailMode.SIDECAR
    assert "embed_thumbnail" not in sidecar_plan.actions

    webm_req = MediaRequest(url=media.url, resolution="720p", container="webm", thumbnail=True)
    webm_plan = resolve_plan(webm_req, media, EmbiConfig())
    assert webm_plan.thumbnail_mode == ThumbnailMode.SIDECAR
    assert webm_plan.resolution_level == ResolutionLevel.LOW_IMPACT_ALTERNATIVE
    assert any("webm" in w.lower() for w in webm_plan.warnings)


def test_language_matching_conflates_regional_variants() -> None:
    media = NormalizedMedia(
        id="lang1",
        title="Lang Test",
        url="https://youtube.com/watch?v=lang1",
        formats=[
            NormalizedFormat(
                format_id="136",
                container="mp4",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=False,
            ),
            NormalizedFormat(
                format_id="140-fr-fr",
                container="m4a",
                has_video=False,
                has_audio=True,
                tbr_kbps=128.0,
            ),
            NormalizedFormat(
                format_id="140-en",
                container="m4a",
                has_video=False,
                has_audio=True,
                tbr_kbps=128.0,
            ),
        ],
        audio_tracks=[
            NormalizedAudioTrack(language="fr-FR", codec="mp4a", format_ids=["140-fr-fr"]),
            NormalizedAudioTrack(language="en", codec="mp4a", format_ids=["140-en"]),
        ],
        subtitles=NormalizedSubtitles(
            manual={"en-US": ["vtt"], "fr": ["srt"]},
            automatic={"es-419": ["vtt"]},
            availability=AvailabilityState.AVAILABLE,
        ),
    )

    # 'fr' matches 'fr-FR' audio and 'fr' subtitle
    plan_fr = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="fr",
            subtitles=SubtitlePreferences(enabled=True, languages=["en"]),
        ),
        media,
        EmbiConfig(),
    )
    assert plan_fr.status == PlanStatus.READY
    assert plan_fr.audio_format_id == "140-fr-fr"
    assert plan_fr.subtitle_languages == ["en-US"]

    # 'en-EN' matches 'en' audio and 'fr-FR' matches 'fr' subtitle
    plan_en = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="en-EN",
            subtitles=SubtitlePreferences(enabled=True, languages=["fr-FR"]),
        ),
        media,
        EmbiConfig(),
    )
    assert plan_en.status == PlanStatus.READY
    assert plan_en.audio_format_id == "140-en"
    assert plan_en.subtitle_languages == ["fr"]


def test_audio_mode_prefers_original_track_and_defaults_to_m4a() -> None:
    media = NormalizedMedia(
        id="aud1",
        title="Music Track",
        url="https://youtube.com/watch?v=aud1",
        thumbnail_available=AvailabilityState.AVAILABLE,
        formats=[
            NormalizedFormat(
                format_id="251-dub",
                container="webm",
                has_video=False,
                has_audio=True,
                tbr_kbps=160.0,
            ),
            NormalizedFormat(
                format_id="140-orig",
                container="m4a",
                has_video=False,
                has_audio=True,
                tbr_kbps=128.0,
                abr_kbps=128.0,
            ),
        ],
        audio_tracks=[
            NormalizedAudioTrack(
                language="fr", codec="opus", is_original=False, format_ids=["251-dub"]
            ),
            NormalizedAudioTrack(
                language="en",
                codec="mp4a",
                is_original=True,
                format_ids=["140-orig"],
                original_format_ids=["140-orig"],
            ),
        ],
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            mode=MediaMode.AUDIO,
            audio_language="original",
            thumbnail=True,
        ),
        media,
        EmbiConfig(),
    )
    assert plan.status == PlanStatus.READY
    assert plan.audio_format_id == "140-orig"
    assert plan.audio_format == "m4a"
    assert plan.thumbnail_mode == ThumbnailMode.EMBED
    assert plan.actions == [
        "download_audio",
        "extract_audio",
        "download_thumbnail",
        "embed_thumbnail",
    ]


def test_video_resolution_falls_back_to_closest_available() -> None:
    """When 720p is unavailable, the closest lower available resolution (e.g. 600p) is chosen."""
    media = NormalizedMedia(
        id="vid600",
        title="600p Video",
        url="https://youtube.com/watch?v=vid600",
        formats=[
            NormalizedFormat(
                format_id="v480",
                container="mp4",
                resolution="480p",
                height=480,
                has_video=True,
                has_audio=True,
            ),
            NormalizedFormat(
                format_id="v600",
                container="mp4",
                resolution="600p",
                height=600,
                has_video=True,
                has_audio=True,
            ),
        ],
    )
    plan = resolve_plan(MediaRequest(url=media.url, resolution="720p"), media, EmbiConfig())
    assert plan.status == PlanStatus.READY
    assert plan.video_format_id == "v600"
    assert plan.resolution_level == ResolutionLevel.LOW_IMPACT_ALTERNATIVE
    assert any("600p" in dev for dev in plan.deviations)


def test_language_fallback_enabled_vs_disabled() -> None:
    """Fallback language is only used when fallback_language_enabled is True."""
    media = NormalizedMedia(
        id="langfb",
        title="Fallback Lang Test",
        url="https://youtube.com/watch?v=langfb",
        formats=[
            NormalizedFormat(
                format_id="136",
                container="mp4",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=False,
            ),
            NormalizedFormat(
                format_id="140-en",
                container="m4a",
                has_video=False,
                has_audio=True,
                tbr_kbps=128.0,
            ),
        ],
        audio_tracks=[
            NormalizedAudioTrack(
                language="en", codec="mp4a", is_original=True, format_ids=["140-en"]
            ),
        ],
    )

    plan_strict = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="es",
            fallback_language_enabled=False,
            fallback_language="en",
        ),
        media,
        EmbiConfig(),
    )
    assert plan_strict.status == PlanStatus.INFEASIBLE

    plan_fallback = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            audio_language="es",
            fallback_language_enabled=True,
            fallback_language="en",
        ),
        media,
        EmbiConfig(),
    )
    assert plan_fallback.status == PlanStatus.READY
    assert plan_fallback.audio_format_id == "140-en"
    assert plan_fallback.resolution_level == ResolutionLevel.LOW_IMPACT_ALTERNATIVE
    assert any("fallback language" in dev.lower() for dev in plan_fallback.deviations)


def test_subtitles_warn_when_more_than_two_languages_requested() -> None:
    """Requesting >2 subtitle languages emits an HTTP 429 rate-limit warning."""
    media = NormalizedMedia(
        id="multisub",
        title="Multi Sub Test",
        url="https://youtube.com/watch?v=multisub",
        formats=[
            NormalizedFormat(
                format_id="22",
                container="mp4",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
            )
        ],
        subtitles=NormalizedSubtitles(
            manual={"en": ["srt"], "fr": ["srt"], "es": ["srt"]},
        ),
    )

    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            resolution="720p",
            subtitles=SubtitlePreferences(enabled=True, languages=["en", "fr", "es"]),
        ),
        media,
        EmbiConfig(),
    )
    assert plan.status == PlanStatus.READY
    assert any("3 subtitle languages" in w and "429" in w for w in plan.warnings)


def test_subtitle_mode_enables_subtitles_without_switch() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=subonly",
        subtitles=NormalizedSubtitles(
            manual={"fr": ["srt"]},
            availability=AvailabilityState.AVAILABLE,
        ),
    )
    plan = resolve_plan(
        MediaRequest(
            url=media.url,
            mode=MediaMode.SUBTITLE,
            subtitles=SubtitlePreferences(enabled=False, languages=["fr"], format="srt"),
        ),
        media,
        EmbiConfig(),
    )

    assert plan.status == PlanStatus.READY
    assert plan.media_type == MediaMode.SUBTITLE
    assert plan.subtitle_languages == ["fr"]
    assert plan.actions == ["download_subtitles"]


def test_thumbnail_mode_uses_best_native_or_requested_format() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=thumbonly",
        thumbnail_available=AvailabilityState.AVAILABLE,
    )
    plan_original = resolve_plan(
        MediaRequest(url=media.url, mode=MediaMode.THUMBNAIL),
        media,
        EmbiConfig(),
    )
    assert plan_original.status == PlanStatus.READY
    assert plan_original.thumbnail is True
    assert plan_original.thumbnail_mode == ThumbnailMode.SIDECAR
    assert plan_original.thumbnail_format == "original"
    assert plan_original.actions == ["download_thumbnail"]

    plan_webp = resolve_plan(
        MediaRequest(url=media.url, mode=MediaMode.THUMBNAIL, thumbnail_format="webp"),
        media,
        EmbiConfig(),
    )
    assert plan_webp.status == PlanStatus.READY
    assert plan_webp.thumbnail_format == "webp"
