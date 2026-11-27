"""Unit tests for core Pydantic planning schemas."""

import pytest
from pydantic import ValidationError

from embi.planning.models import (
    DownloadPlan,
    MediaMode,
    MediaRequest,
    PlanStatus,
    SubtitlePreferences,
    SubtitleSourcePolicy,
)


def test_media_request_defaults() -> None:
    request = MediaRequest(url="https://example.com/watch?v=123")
    assert request.mode == MediaMode.VIDEO
    assert request.subtitles.enabled is False
    assert request.subtitles.source_policy == SubtitleSourcePolicy.MANUAL_FIRST
    assert request.interactive is True
    assert request.auto is False


def test_media_request_rejects_empty_url() -> None:
    with pytest.raises(ValidationError):
        MediaRequest(url="")


def test_media_request_custom_subtitles() -> None:
    request = MediaRequest(
        url="https://example.com/watch?v=123",
        mode=MediaMode.AUDIO,
        subtitles=SubtitlePreferences(
            enabled=True,
            languages=["fr"],
            format="vtt",
            source_policy=SubtitleSourcePolicy.MANUAL_ONLY,
        ),
    )
    assert request.mode == MediaMode.AUDIO
    assert request.subtitles.languages == ["fr"]
    assert request.subtitles.source_policy == SubtitleSourcePolicy.MANUAL_ONLY


def test_download_plan_validation() -> None:
    plan = DownloadPlan(
        status=PlanStatus.READY,
        media_type=MediaMode.VIDEO,
        actions=["download_video", "download_thumbnail"],
    )
    assert plan.status == PlanStatus.READY
    assert plan.requires_confirmation is False
    assert plan.warnings == []


def test_download_plan_rejects_invalid_status() -> None:
    with pytest.raises(ValidationError):
        DownloadPlan(status="unknown", media_type=MediaMode.VIDEO)  # type: ignore[arg-type]
