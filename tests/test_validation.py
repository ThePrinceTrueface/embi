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
