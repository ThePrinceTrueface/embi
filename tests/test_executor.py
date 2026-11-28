"""Unit tests for DownloadExecutor and YtDlpAdapter.download."""

import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

from embi.execution.executor import DownloadExecutor
from embi.execution.ytdlp_adapter import YtDlpAdapter
from embi.media.models import NormalizedFormat, NormalizedMedia
from embi.planning.models import DownloadPlan, MediaMode, PlanStatus, ThumbnailMode


def _sample_media_and_plan(output_dir: Path) -> tuple[NormalizedMedia, DownloadPlan]:
    media = NormalizedMedia(
        id="vid1",
        title="Test",
        url="https://youtube.com/watch?v=vid1",
        formats=[
            NormalizedFormat(
                format_id="22",
                container="mp4",
                resolution="720p",
                has_video=True,
                has_audio=True,
            )
        ],
    )
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="22",
        output_dir=str(output_dir),
        actions=["download_video"],
    )
    return media, plan


def test_executor_downloads_and_reports_files(tmp_path: Path) -> None:
    media, plan = _sample_media_and_plan(tmp_path)
    out_file = str(tmp_path / "Test.mp4")

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        return {"requested_downloads": [{"filepath": out_file}]}

    mock_ydl.extract_info.side_effect = _fake_extract

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        executor = DownloadExecutor(adapter=YtDlpAdapter())
        result = executor.execute(plan, media)

    assert ydl_cls.call_args.args[0]["outtmpl"] == str(tmp_path / "%(title)s.%(ext)s")
    assert result.success is True
    assert result.cancelled is False
    assert out_file in result.output_files


def test_adapter_download_filename_styles(tmp_path: Path) -> None:
    from embi.config.settings import FilenameStyle

    _, plan = _sample_media_and_plan(tmp_path)
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.return_value = {
        "requested_downloads": [{"filepath": str(tmp_path / "Test [Arte].mp4")}]
    }

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        adapter = YtDlpAdapter()
        adapter.download(plan, filename_style=FilenameStyle.TITLE_BRACKETS)
        assert ydl_cls.call_args.args[0]["outtmpl"] == str(
            tmp_path / "%(title)s%(channel,uploader& [{}]|)s.%(ext)s"
        )

        adapter.download(plan, filename_style=FilenameStyle.TITLE_PARENS)
        assert ydl_cls.call_args.args[0]["outtmpl"] == str(
            tmp_path / "%(title)s%(channel,uploader& ({})|)s.%(ext)s"
        )


def test_adapter_download_supports_cancellation(tmp_path: Path) -> None:
    _, plan = _sample_media_and_plan(tmp_path)
    cancel_event = threading.Event()
    cancel_event.set()

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        # Simulate yt-dlp invoking progress_hooks
        hooks = ydl_cls.call_args.args[0]["progress_hooks"]
        for hook in hooks:
            hook({"status": "downloading", "downloaded_bytes": 100})
        return {}

    mock_ydl.extract_info.side_effect = _fake_extract

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        adapter = YtDlpAdapter()
        result = adapter.download(plan, cancel_event=cancel_event)

    assert result.success is False
    assert result.cancelled is True


def test_adapter_download_thumbnail_modes(tmp_path: Path) -> None:
    _, base_plan = _sample_media_and_plan(tmp_path)

    for mode, expected_pp in [
        (ThumbnailMode.EMBED, [{"key": "EmbedThumbnail", "already_have_thumbnail": False}]),
        (ThumbnailMode.BOTH, [{"key": "EmbedThumbnail", "already_have_thumbnail": True}]),
        (ThumbnailMode.SIDECAR, None),
    ]:
        plan = base_plan.model_copy(update={"thumbnail": True, "thumbnail_mode": mode})
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value = mock_ydl
        mock_ydl.extract_info.return_value = {}

        with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as cls:
            result = YtDlpAdapter().download(plan)

        assert result.success is True
        opts = cls.call_args.args[0]
        assert opts["writethumbnail"] is True
        assert opts.get("postprocessors") == expected_pp


def test_adapter_download_audio_extracts_before_embedding_thumbnail(tmp_path: Path) -> None:
    media = NormalizedMedia(
        id="aud1",
        title="Song",
        url="https://youtube.com/watch?v=aud1",
        formats=[
            NormalizedFormat(
                format_id="140",
                container="m4a",
                has_video=False,
                has_audio=True,
            )
        ],
    )
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.AUDIO,
        audio_format_id="140",
        audio_format="m4a",
        thumbnail=True,
        thumbnail_mode=ThumbnailMode.EMBED,
        output_dir=str(tmp_path),
        actions=["download_audio", "extract_audio", "download_thumbnail", "embed_thumbnail"],
    )
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.return_value = {}

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as cls:
        result = DownloadExecutor(adapter=YtDlpAdapter()).execute(
            plan, media, ffmpeg_available=True
        )

    assert result.success is True
    opts = cls.call_args.args[0]
    assert opts["postprocessors"] == [
        {"key": "FFmpegExtractAudio", "preferredcodec": "m4a", "preferredquality": "0"},
        {"key": "EmbedThumbnail", "already_have_thumbnail": False},
    ]


def test_adapter_download_attaches_and_ignores_cookies(tmp_path: Path) -> None:
    _, plan = _sample_media_and_plan(tmp_path)
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.return_value = {}

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        YtDlpAdapter(cookies=str(cookie_file)).download(plan)
        assert ydl_cls.call_args.args[0]["cookiefile"] == str(cookie_file)

        YtDlpAdapter(cookies="SID=abc; HSID=xyz").download(plan)
        assert ydl_cls.call_args.args[0]["http_headers"]["Cookie"] == "SID=abc; HSID=xyz"

        YtDlpAdapter(cookies=str(cookie_file)).download(plan, ignore_cookies=True)
        ignored_opts = ydl_cls.call_args.args[0]
        assert "cookiefile" not in ignored_opts
        assert "http_headers" not in ignored_opts
