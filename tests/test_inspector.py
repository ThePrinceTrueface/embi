"""Unit tests for YtDlpAdapter, metadata normalization, and MediaInspector."""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from yt_dlp.utils import DownloadError

from embi.execution.ytdlp_adapter import YtDlpAdapter, YtDlpError
from embi.media.inspector import MediaInspector
from embi.media.models import AvailabilityState
from embi.media.normalizer import normalize_extractor_info


def _sample_raw_info() -> dict[str, Any]:
    return {
        "id": "abc123",
        "title": "Introduction to Python",
        "webpage_url": "https://youtube.com/watch?v=abc123",
        "extractor_key": "Youtube",
        "duration": 1840,
        "thumbnail": "https://img.example.com/thumb.jpg",
        "formats": [
            {
                "format_id": "137",
                "ext": "mp4",
                "height": 1080,
                "width": 1920,
                "fps": 30,
                "vcodec": "avc1.640028",
                "acodec": "none",
                "filesize": 50_000_000,
            },
            {
                "format_id": "140",
                "ext": "m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "language": "fr",
                "tbr": 128.0,
            },
        ],
        "subtitles": {"fr": [{"ext": "vtt"}, {"ext": "srt"}], "en": [{"ext": "vtt"}]},
        "automatic_captions": {"es": [{"ext": "vtt"}]},
    }


def test_normalize_extractor_info_maps_formats_audio_and_subtitles() -> None:
    media = normalize_extractor_info(_sample_raw_info(), url="https://youtube.com/watch?v=abc123")
    assert media.id == "abc123"
    assert media.title == "Introduction to Python"
    assert media.source == "Youtube"
    assert media.duration_seconds == 1840
    assert media.thumbnail_available == AvailabilityState.AVAILABLE
    assert len(media.formats) == 2
    assert media.formats[0].resolution == "1080p"
    assert media.formats[0].has_video is True
    assert media.formats[0].has_audio is False
    assert media.formats[1].has_video is False
    assert media.formats[1].has_audio is True
    assert media.audio_availability == AvailabilityState.AVAILABLE
    assert media.audio_tracks[0].language == "fr"
    assert media.subtitles.availability == AvailabilityState.AVAILABLE
    assert media.subtitles.manual["fr"] == ["vtt", "srt"]
    assert media.subtitles.automatic["es"] == ["vtt"]


def test_normalize_extractor_info_distinguishes_unknown_from_unavailable() -> None:
    minimal_raw = {"title": "Minimal"}
    media = normalize_extractor_info(minimal_raw, url="https://example.com/v")
    assert media.thumbnail_available == AvailabilityState.UNKNOWN
    assert media.audio_availability == AvailabilityState.UNKNOWN
    assert media.subtitles.availability == AvailabilityState.UNKNOWN
    assert media.duration_seconds is None

    explicit_none_raw = {
        "title": "Explicit None",
        "thumbnail": None,
        "subtitles": {},
        "automatic_captions": {},
    }
    media_explicit = normalize_extractor_info(explicit_none_raw, url="https://example.com/v")
    assert media_explicit.thumbnail_available == AvailabilityState.UNAVAILABLE
    assert media_explicit.subtitles.availability == AvailabilityState.UNAVAILABLE


def test_ytdlp_adapter_inspect_uses_download_false() -> None:
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.return_value = _sample_raw_info()

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        adapter = YtDlpAdapter()
        result = adapter.inspect("https://youtube.com/watch?v=abc123")

    assert result["id"] == "abc123"
    mock_ydl.extract_info.assert_called_once_with(
        "https://youtube.com/watch?v=abc123", download=False
    )
    opts = ydl_cls.call_args.args[0]
    assert opts["skip_download"] is True


def test_ytdlp_adapter_wraps_download_error() -> None:
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.side_effect = DownloadError("Video unavailable")

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl):
        adapter = YtDlpAdapter()
        with pytest.raises(YtDlpError, match="Failed to inspect media URL"):
            adapter.inspect("https://youtube.com/watch?v=bad")


def test_media_inspector_returns_normalized_media() -> None:
    fake_adapter = MagicMock(spec=YtDlpAdapter)
    fake_adapter.inspect.return_value = _sample_raw_info()

    inspector = MediaInspector(adapter=fake_adapter)
    media = inspector.inspect("https://youtube.com/watch?v=abc123")
    assert media.title == "Introduction to Python"
    assert len(media.formats) == 2


def test_ytdlp_adapter_inspect_attaches_and_ignores_cookies(tmp_path: Path) -> None:
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.return_value = _sample_raw_info()

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        YtDlpAdapter(cookies=str(cookie_file)).inspect("https://youtube.com/watch?v=abc123")
        assert ydl_cls.call_args.args[0]["cookiefile"] == str(cookie_file)

        YtDlpAdapter(cookies="SID=abc; PREF=1").inspect("https://youtube.com/watch?v=abc123")
        assert ydl_cls.call_args.args[0]["http_headers"]["Cookie"] == "SID=abc; PREF=1"

        YtDlpAdapter(cookies=str(cookie_file)).inspect(
            "https://youtube.com/watch?v=abc123", ignore_cookies=True
        )
        ignored_opts = ydl_cls.call_args.args[0]
        assert "cookiefile" not in ignored_opts
        assert "http_headers" not in ignored_opts


def test_normalize_extractor_info_marks_approximate_filesize() -> None:
    media = normalize_extractor_info(
        {
            "formats": [
                {"format_id": "exact", "filesize": 1000},
                {"format_id": "approximate", "filesize_approx": 2000},
            ]
        },
        url="https://youtube.com/watch?v=size",
    )

    assert media.formats[0].filesize_bytes == 1000
    assert media.formats[0].filesize_is_approximate is False
    assert media.formats[1].filesize_bytes == 2000
    assert media.formats[1].filesize_is_approximate is True
