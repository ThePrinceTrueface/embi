"""Unit tests for URL, output directory, and filename validation."""

from pathlib import Path

import pytest

from embi.planning.validation import (
    ValidationErrorDetail,
    validate_media_url,
    validate_output_directory,
    validate_output_filename,
)


def test_validate_media_url_accepts_http_and_https() -> None:
    assert (
        validate_media_url("https://youtube.com/watch?v=abc") == "https://youtube.com/watch?v=abc"
    )
    assert validate_media_url("  http://example.com/video  ") == "http://example.com/video"


@pytest.mark.parametrize(
    "bad_url", ["", "   ", "ftp://example.com/a", "file:///etc/passwd", "https://"]
)
def test_validate_media_url_rejects_invalid(bad_url: str) -> None:
    with pytest.raises(ValidationErrorDetail):
        validate_media_url(bad_url)


def test_validate_output_directory_resolves_relative_path(tmp_path: Path) -> None:
    resolved = validate_output_directory("./downloads", base_dir=tmp_path)
    assert resolved == (tmp_path / "downloads").resolve()


def test_validate_output_directory_rejects_existing_file(tmp_path: Path) -> None:
    file_path = tmp_path / "not_a_dir"
    file_path.write_text("data", encoding="utf-8")
    with pytest.raises(ValidationErrorDetail):
        validate_output_directory(str(file_path))


def test_validate_output_filename_accepts_safe_name() -> None:
    assert validate_output_filename("course_01") == "course_01"


@pytest.mark.parametrize("bad_name", ["", "../escape", "sub/file", "sub\\file", "bad:name"])
def test_validate_output_filename_rejects_unsafe_name(bad_name: str) -> None:
    with pytest.raises(ValidationErrorDetail):
        validate_output_filename(bad_name)


def test_plan_requires_ffmpeg_for_thumbnail_conversion_only() -> None:
    from embi.media.models import NormalizedMedia
    from embi.planning.models import DownloadPlan, MediaMode, PlanStatus, ThumbnailMode
    from embi.planning.validation import plan_requires_ffmpeg, validate_plan

    media = NormalizedMedia(url="https://youtube.com/watch?v=thumb")
    original_plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.THUMBNAIL,
        thumbnail=True,
        thumbnail_mode=ThumbnailMode.SIDECAR,
        thumbnail_format="original",
        actions=["download_thumbnail"],
    )
    assert plan_requires_ffmpeg(original_plan) is False
    validate_plan(original_plan, media, ffmpeg_available=False)

    png_plan = original_plan.model_copy(update={"thumbnail_format": "png"})
    assert plan_requires_ffmpeg(png_plan) is True
    with pytest.raises(ValidationErrorDetail):
        validate_plan(png_plan, media, ffmpeg_available=False)
    validate_plan(png_plan, media, ffmpeg_available=True)
