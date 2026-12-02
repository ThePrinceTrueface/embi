"""Unit tests for the deterministic download planner and plan validator."""

import pytest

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
    SubtitlePreferences,
    SubtitleSourcePolicy,
)
from embi.planning.planner import build_download_plan
from embi.planning.validation import ValidationErrorDetail, validate_plan


def _sample_media() -> NormalizedMedia:
    return NormalizedMedia(
        id="vid1",
        title="Python Course",
        url="https://youtube.com/watch?v=vid1",
        source="Youtube",
        thumbnail_available=AvailabilityState.AVAILABLE,
        formats=[
            NormalizedFormat(
                format_id="136",
                container="mp4",
                resolution="720p",
                height=720,
                video_codec="h264",
                has_video=True,
                has_audio=False,
                tbr_kbps=1500.0,
            ),
            NormalizedFormat(
                format_id="140",
                container="m4a",
                audio_codec="aac",
                has_video=False,
                has_audio=True,
                tbr_kbps=128.0,
            ),
        ],
        audio_tracks=[NormalizedAudioTrack(language="fr", codec="aac", format_ids=["140"])],
        audio_availability=AvailabilityState.AVAILABLE,
        subtitles=NormalizedSubtitles(
            manual={"fr": ["srt"]},
            automatic={"en": ["vtt"]},
            availability=AvailabilityState.AVAILABLE,
        ),
    )


def test_build_download_plan_exact_match_video_audio_subs_thumb() -> None:
    media = _sample_media()
    request = MediaRequest(
        url=media.url,
        mode=MediaMode.VIDEO,
        resolution="720p",
        audio_language="fr",
        container="mp4",
        subtitles=SubtitlePreferences(enabled=True, languages=["fr"], format="srt"),
        thumbnail=True,
    )
    plan = build_download_plan(request, media)
    assert plan.status == PlanStatus.READY
    assert plan.video_format_id == "136"
    assert plan.audio_format_id == "140"
    assert plan.subtitle_languages == ["fr"]
    assert plan.thumbnail is True
    assert plan.actions == [
        "download_video",
        "download_audio",
        "download_subtitles",
        "download_thumbnail",
        "embed_thumbnail",
    ]
    validate_plan(plan, media)


def test_build_download_plan_audio_only() -> None:
    media = _sample_media()
    request = MediaRequest(url=media.url, mode=MediaMode.AUDIO, audio_language="fr")
    plan = build_download_plan(request, media)
    assert plan.status == PlanStatus.READY
    assert plan.video_format_id is None
    assert plan.audio_format_id == "140"
    assert plan.audio_format == "m4a"
    assert plan.actions == ["download_audio", "extract_audio"]


def test_build_download_plan_infeasible_when_language_missing() -> None:
    media = _sample_media()
    request = MediaRequest(url=media.url, resolution="720p", audio_language="de")
    plan = build_download_plan(request, media)
    assert plan.status == PlanStatus.INFEASIBLE
    assert "de" in (plan.reason or "")


def test_build_download_plan_respects_manual_only_subtitles() -> None:
    media = _sample_media()
    request = MediaRequest(
        url=media.url,
        resolution="720p",
        subtitles=SubtitlePreferences(
            enabled=True,
            languages=["en"],
            source_policy=SubtitleSourcePolicy.MANUAL_ONLY,
        ),
    )
    plan = build_download_plan(request, media)
    assert plan.status == PlanStatus.INFEASIBLE


def test_validate_plan_rejects_unknown_format_id() -> None:
    media = _sample_media()
    request = MediaRequest(url=media.url, resolution="720p")
    plan = build_download_plan(request, media)
    plan.video_format_id = "9999"
    with pytest.raises(ValidationErrorDetail, match="Unknown video_format_id"):
        validate_plan(plan, media)


def test_validate_plan_requires_ffmpeg_when_merging_streams() -> None:
    media = _sample_media()
    request = MediaRequest(url=media.url, resolution="720p", audio_language="fr")
    plan = build_download_plan(request, media)
    with pytest.raises(ValidationErrorDetail, match="FFmpeg is required"):
        validate_plan(plan, media, ffmpeg_available=False)


def test_audio_quality_defaults_to_192kbps_with_182kbps_fallback() -> None:
    media_with_192 = NormalizedMedia(
        id="aud1",
        title="Audio Test",
        url="https://youtube.com/watch?v=aud1",
        formats=[
            NormalizedFormat(format_id="a128", container="m4a", has_audio=True, tbr_kbps=128.0),
            NormalizedFormat(format_id="a192", container="m4a", has_audio=True, tbr_kbps=192.0),
            NormalizedFormat(format_id="a320", container="m4a", has_audio=True, tbr_kbps=320.0),
        ],
    )
    plan = build_download_plan(
        MediaRequest(url=media_with_192.url, mode=MediaMode.AUDIO),
        media_with_192,
    )
    assert plan.audio_format_id == "a192"
    assert plan.audio_quality == "192kbps"

    media_fallback_182 = NormalizedMedia(
        id="aud2",
        title="Audio Fallback",
        url="https://youtube.com/watch?v=aud2",
        formats=[
            NormalizedFormat(format_id="a128", container="m4a", has_audio=True, tbr_kbps=128.0),
            NormalizedFormat(format_id="a182", container="m4a", has_audio=True, tbr_kbps=182.0),
            NormalizedFormat(format_id="a256", container="m4a", has_audio=True, tbr_kbps=256.0),
        ],
    )
    plan_fb = build_download_plan(
        MediaRequest(url=media_fallback_182.url, mode=MediaMode.AUDIO),
        media_fallback_182,
    )
    assert plan_fb.audio_format_id == "a182"

    plan_best = build_download_plan(
        MediaRequest(url=media_with_192.url, mode=MediaMode.AUDIO, audio_quality="best"),
        media_with_192,
    )
    assert plan_best.audio_format_id == "a320"
