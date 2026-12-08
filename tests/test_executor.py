"""Unit tests for DownloadExecutor and YtDlpAdapter.download."""

import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

from embi.config.settings import CollisionPolicy
from embi.execution.executor import DownloadExecutor
from embi.execution.temp_files import (
    clear_temp_download_dir,
    get_temp_dir_stats,
    list_temp_files,
)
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

    temp_dir = tmp_path / "embi_temp"
    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        executor = DownloadExecutor(adapter=YtDlpAdapter(temp_dir=temp_dir))
        result = executor.execute(plan, media)

    opts = ydl_cls.call_args.args[0]
    assert Path(opts["outtmpl"]).name == "%(title)s.%(ext)s"
    assert Path(opts["paths"]["temp"]).parent == temp_dir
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

    temp_dir = tmp_path / "embi_temp"
    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        adapter = YtDlpAdapter(temp_dir=temp_dir)
        adapter.download(plan, filename_style=FilenameStyle.TITLE_BRACKETS)
        assert (
            Path(ydl_cls.call_args.args[0]["outtmpl"]).name
            == "%(title)s%(channel,uploader& [{}]|)s.%(ext)s"
        )

        adapter.download(plan, filename_style=FilenameStyle.TITLE_PARENS)
        assert (
            Path(ydl_cls.call_args.args[0]["outtmpl"]).name
            == "%(title)s%(channel,uploader& ({})|)s.%(ext)s"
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


def test_adapter_download_stages_in_temp_and_moves_only_completed_files(tmp_path: Path) -> None:
    output_dir = tmp_path / "downloads"
    temp_dir = tmp_path / "embi_temp" / "downloading"
    _, base_plan = _sample_media_and_plan(output_dir)
    plan = base_plan.model_copy(
        update={
            "thumbnail": True,
            "thumbnail_mode": ThumbnailMode.SIDECAR,
            "output_dir": str(output_dir),
        }
    )

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        staging_dir = Path(ydl_cls.call_args.args[0]["paths"]["temp"])
        video_file = staging_dir / "Sample Video.mp4"
        thumb_file = staging_dir / "Sample Video.webp"
        part_file = staging_dir / "Sample Video.mp4.part"
        video_file.write_bytes(b"video-data")
        thumb_file.write_bytes(b"thumb-data")
        part_file.write_bytes(b"partial-data")
        return {"requested_downloads": [{"filepath": str(video_file)}]}

    mock_ydl.extract_info.side_effect = _fake_extract

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        result = YtDlpAdapter(temp_dir=temp_dir).download(plan)

    assert result.success is True
    final_video = output_dir / "Sample Video.mp4"
    final_thumb = output_dir / "Sample Video.webp"
    assert final_video.is_file()
    assert final_thumb.is_file()
    assert not (output_dir / "Sample Video.mp4.part").exists()
    assert str(final_video) in result.output_files
    assert str(final_thumb) in result.output_files
    assert list_temp_files(temp_dir) == []


def test_temp_files_list_and_clear(tmp_path: Path) -> None:
    temp_dir = tmp_path / "temp" / "downloading"
    job_dir = temp_dir / "job_001"
    job_dir.mkdir(parents=True)
    f1 = job_dir / "part1.mp4.part"
    f2 = temp_dir / "orphan.ytdl"
    f1.write_bytes(b"abcd")
    f2.write_bytes(b"123456")

    count, total_bytes = get_temp_dir_stats(temp_dir)
    assert count == 2
    assert total_bytes == 10

    removed, freed = clear_temp_download_dir(temp_dir)
    assert removed == 2
    assert freed == 10
    assert temp_dir.is_dir()
    assert list_temp_files(temp_dir) == []


def test_adapter_download_collision_rename_with_companions(tmp_path: Path) -> None:
    output_dir = tmp_path / "downloads"
    output_dir.mkdir(parents=True)
    (output_dir / "Sample Video.mp4").write_bytes(b"original-video")
    (output_dir / "Sample Video.webp").write_bytes(b"original-thumb")
    (output_dir / "Sample Video.fr.srt").write_bytes(b"original-sub")

    temp_dir = tmp_path / "embi_temp"
    _, base_plan = _sample_media_and_plan(output_dir)
    plan = base_plan.model_copy(
        update={
            "thumbnail": True,
            "thumbnail_mode": ThumbnailMode.SIDECAR,
            "subtitle_languages": ["fr"],
            "output_dir": str(output_dir),
        }
    )

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        staging_dir = Path(ydl_cls.call_args.args[0]["paths"]["temp"])
        video_file = staging_dir / "Sample Video.mp4"
        thumb_file = staging_dir / "Sample Video.webp"
        sub_file = staging_dir / "Sample Video.fr.srt"
        video_file.write_bytes(b"new-video")
        thumb_file.write_bytes(b"new-thumb")
        sub_file.write_bytes(b"new-sub")
        return {"requested_downloads": [{"filepath": str(video_file)}]}

    mock_ydl.extract_info.side_effect = _fake_extract

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        result = YtDlpAdapter(temp_dir=temp_dir).download(
            plan,
            collision_policy=CollisionPolicy.RENAME,
        )

    assert result.success is True
    assert (output_dir / "Sample Video.mp4").read_bytes() == b"original-video"
    assert (output_dir / "Sample Video (1).mp4").read_bytes() == b"new-video"
    assert (output_dir / "Sample Video (1).webp").read_bytes() == b"new-thumb"
    assert (output_dir / "Sample Video (1).fr.srt").read_bytes() == b"new-sub"


def test_adapter_download_collision_overwrite_and_skip(tmp_path: Path) -> None:
    output_dir = tmp_path / "downloads"
    output_dir.mkdir(parents=True)
    existing = output_dir / "Sample Video.mp4"
    existing.write_bytes(b"old-data")

    temp_dir = tmp_path / "embi_temp"
    _, base_plan = _sample_media_and_plan(output_dir)
    plan = base_plan.model_copy(update={"output_dir": str(output_dir)})

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        staging_dir = Path(ydl_cls.call_args.args[0]["paths"]["temp"])
        video_file = staging_dir / "Sample Video.mp4"
        video_file.write_bytes(b"new-data")
        return {"requested_downloads": [{"filepath": str(video_file)}]}

    mock_ydl.extract_info.side_effect = _fake_extract

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        skip_res = YtDlpAdapter(temp_dir=temp_dir).download(
            plan,
            collision_policy=CollisionPolicy.SKIP,
        )
    assert skip_res.success is True
    assert skip_res.output_files == []
    assert existing.read_bytes() == b"old-data"
    assert any("Skipped" in w for w in skip_res.warnings)

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        overwrite_res = YtDlpAdapter(temp_dir=temp_dir).download(
            plan,
            collision_policy=CollisionPolicy.OVERWRITE,
        )
    assert overwrite_res.success is True
    assert existing.read_bytes() == b"new-data"


def test_adapter_download_collision_ask_callback_and_fallback(tmp_path: Path) -> None:
    output_dir = tmp_path / "downloads"
    output_dir.mkdir(parents=True)
    (output_dir / "Sample Video.mp4").write_bytes(b"old-data")

    temp_dir = tmp_path / "embi_temp"
    _, base_plan = _sample_media_and_plan(output_dir)
    plan = base_plan.model_copy(update={"output_dir": str(output_dir)})

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        staging_dir = Path(ydl_cls.call_args.args[0]["paths"]["temp"])
        video_file = staging_dir / "Sample Video.mp4"
        video_file.write_bytes(b"callback-data")
        return {"requested_downloads": [{"filepath": str(video_file)}]}

    mock_ydl.extract_info.side_effect = _fake_extract

    calls: list[tuple[str, str]] = []

    def _cb(_src: Path, existing_dest: Path, suggested: Path) -> CollisionPolicy:
        calls.append((existing_dest.name, suggested.name))
        return CollisionPolicy.OVERWRITE

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        cb_res = YtDlpAdapter(temp_dir=temp_dir).download(
            plan,
            collision_policy=CollisionPolicy.ASK,
            collision_callback=_cb,
        )
    assert cb_res.success is True
    assert calls == [("Sample Video.mp4", "Sample Video (1).mp4")]
    assert (output_dir / "Sample Video.mp4").read_bytes() == b"callback-data"

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        fallback_res = YtDlpAdapter(temp_dir=temp_dir).download(
            plan,
            collision_policy=CollisionPolicy.ASK,
            collision_callback=None,
        )
    assert fallback_res.success is True
    assert (output_dir / "Sample Video (1).mp4").read_bytes() == b"callback-data"
    assert any("already exists; renamed" in w for w in fallback_res.warnings)


def test_adapter_download_reports_postprocessor_and_finalizing_stages(tmp_path: Path) -> None:
    output_dir = tmp_path / "downloads"
    output_dir.mkdir(parents=True)
    temp_dir = tmp_path / "embi_temp"
    _, base_plan = _sample_media_and_plan(output_dir)
    plan = base_plan.model_copy(update={"output_dir": str(output_dir)})

    events: list[dict[str, object]] = []
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        opts = ydl_cls.call_args.args[0]
        for hook in opts["progress_hooks"]:
            hook({"status": "finished", "filename": str(output_dir / "Test.mp4")})
        for pp_hook in opts["postprocessor_hooks"]:
            pp_hook({"status": "started", "postprocessor": "Merger"})
            pp_hook({"status": "started", "postprocessor": "FFmpegExtractAudio"})
            pp_hook({"status": "started", "postprocessor": "EmbedThumbnail"})
            pp_hook({"status": "finished", "postprocessor": "EmbedThumbnail"})
        return {"requested_downloads": []}

    mock_ydl.extract_info.side_effect = _fake_extract

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        res = YtDlpAdapter(temp_dir=temp_dir).download(
            plan,
            progress_callback=lambda s: events.append(dict(s)),
        )

    assert res.success is True
    stages = [e.get("stage") for e in events if e.get("status") == "postprocessing"]
    assert stages == [
        "Merging streams",
        "Converting audio",
        "Embedding thumbnail",
        "Post-processing",
        "Finalizing files",
    ]


def test_adapter_postprocessor_hook_supports_cancellation(tmp_path: Path) -> None:
    _, plan = _sample_media_and_plan(tmp_path)
    cancel_event = threading.Event()
    cancel_event.set()

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        for hook in ydl_cls.call_args.args[0]["postprocessor_hooks"]:
            hook({"status": "started", "postprocessor": "Merger"})
        return {}

    mock_ydl.extract_info.side_effect = _fake_extract

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        res = YtDlpAdapter().download(plan, cancel_event=cancel_event)

    assert res.success is False
    assert res.cancelled is True


def test_adapter_finalize_move_error_preserves_staging_and_returns_failure(tmp_path: Path) -> None:
    output_dir = tmp_path / "downloads"
    output_dir.mkdir(parents=True)
    temp_dir = tmp_path / "embi_temp"
    _, base_plan = _sample_media_and_plan(output_dir)
    plan = base_plan.model_copy(update={"output_dir": str(output_dir)})

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    staged_paths: list[Path] = []

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        staging_dir = Path(ydl_cls.call_args.args[0]["paths"]["temp"])
        video_file = staging_dir / "Test.mp4"
        video_file.write_bytes(b"downloaded-payload")
        staged_paths.append(video_file)
        return {"requested_downloads": [{"filepath": str(video_file)}]}

    mock_ydl.extract_info.side_effect = _fake_extract

    with (
        patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls,
        patch(
            "embi.execution.ytdlp_adapter.shutil.move",
            side_effect=OSError("No space left on device"),
        ),
    ):
        res = YtDlpAdapter(temp_dir=temp_dir).download(plan, staging_job_id="job_move_err")

    assert res.success is False
    assert res.cancelled is False
    assert res.error is not None
    assert "Failed to move downloaded file(s) to output directory" in res.error
    assert "No space left on device" in res.error
    assert len(staged_paths) == 1
    assert staged_paths[0].exists()


def test_describe_download_stage_distinguishes_streams() -> None:
    from embi.execution.ytdlp_adapter import describe_download_stage

    assert (
        describe_download_stage({"info_dict": {"vcodec": "avc1", "acodec": "none"}})
        == "Downloading video"
    )
    assert (
        describe_download_stage({"info_dict": {"vcodec": "none", "acodec": "mp4a"}})
        == "Downloading audio"
    )
    assert (
        describe_download_stage({"info_dict": {"vcodec": "avc1", "acodec": "mp4a"}})
        == "Downloading"
    )
    assert describe_download_stage({"stage": "Custom stage"}) == "Custom stage"


def test_adapter_download_applies_impersonate_and_sleep_options(tmp_path: Path) -> None:
    output_dir = tmp_path / "downloads"
    output_dir.mkdir(parents=True)
    temp_dir = tmp_path / "embi_temp"
    _, base_plan = _sample_media_and_plan(output_dir)
    plan = base_plan.model_copy(
        update={
            "output_dir": str(output_dir),
            "subtitle_languages": ["fr"],
        }
    )

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        staging_dir = Path(ydl_cls.call_args.args[0]["paths"]["temp"])
        video_file = staging_dir / "Test.mp4"
        video_file.write_bytes(b"video-bytes")
        return {"requested_downloads": [{"filepath": str(video_file)}]}

    mock_ydl.extract_info.side_effect = _fake_extract

    with (
        patch("embi.execution.ytdlp_adapter._resolve_impersonate_target", return_value="chrome"),
        patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls,
    ):
        res = YtDlpAdapter(
            temp_dir=temp_dir,
            impersonate="chrome",
            sleep_requests=1.5,
            sleep_subtitles=12.0,
            sleep_interval=4.0,
            max_sleep_interval=8.0,
            ignore_subtitle_errors=True,
        ).download(plan)

    assert res.success is True
    opts = ydl_cls.call_args.args[0]
    assert opts["impersonate"] == "chrome"
    assert opts["sleep_interval_requests"] == 1.5
    assert opts["sleep_interval_subtitles"] == 12.0
    assert opts["sleep_interval"] == 4.0
    assert opts["max_sleep_interval"] == 8.0
    assert opts["ignoreerrors"] is True


def test_adapter_download_ignores_subtitle_429_when_main_media_succeeds(tmp_path: Path) -> None:
    output_dir = tmp_path / "downloads"
    output_dir.mkdir(parents=True)
    temp_dir = tmp_path / "embi_temp"
    _, base_plan = _sample_media_and_plan(output_dir)
    plan = base_plan.model_copy(
        update={
            "output_dir": str(output_dir),
            "subtitle_languages": ["fr"],
        }
    )

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        opts = ydl_cls.call_args.args[0]
        opts["logger"].error("ERROR: Unable to download video subtitles for 'fr': HTTP Error 429")
        staging_dir = Path(opts["paths"]["temp"])
        video_file = staging_dir / "Sample Video.mp4"
        video_file.write_bytes(b"video-payload")
        return {"requested_downloads": [{"filepath": str(video_file)}]}

    mock_ydl.extract_info.side_effect = _fake_extract

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        res = YtDlpAdapter(temp_dir=temp_dir, ignore_subtitle_errors=True).download(plan)

    assert res.success is True
    assert len(res.output_files) == 1
    assert any("HTTP Error 429" in w or "subtitle" in w.lower() for w in res.warnings)


def test_adapter_download_fails_with_actionable_429_when_no_media_produced(tmp_path: Path) -> None:
    output_dir = tmp_path / "downloads"
    output_dir.mkdir(parents=True)
    temp_dir = tmp_path / "embi_temp"
    _, base_plan = _sample_media_and_plan(output_dir)
    plan = base_plan.model_copy(
        update={
            "output_dir": str(output_dir),
            "subtitle_languages": ["fr"],
        }
    )

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl

    def _fake_extract(url: str, download: bool = True) -> dict[str, object]:
        opts = ydl_cls.call_args.args[0]
        opts["logger"].error("ERROR: HTTP Error 429: Too Many Requests")
        return {}

    mock_ydl.extract_info.side_effect = _fake_extract

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        res = YtDlpAdapter(temp_dir=temp_dir, ignore_subtitle_errors=True).download(plan)

    assert res.success is False
    assert res.error is not None
    assert "429" in res.error
    assert "--cookies" in res.error
    assert "--impersonate" in res.error


def test_adapter_download_subtitle_and_thumbnail_modes(tmp_path: Path) -> None:
    media = NormalizedMedia(
        id="aux1",
        title="Aux",
        url="https://youtube.com/watch?v=aux1",
    )
    sub_plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.SUBTITLE,
        subtitle_languages=["fr"],
        subtitle_format="srt",
        output_dir=str(tmp_path),
        actions=["download_subtitles"],
    )
    thumb_plan_orig = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.THUMBNAIL,
        thumbnail=True,
        thumbnail_mode=ThumbnailMode.SIDECAR,
        thumbnail_format="original",
        output_dir=str(tmp_path),
        actions=["download_thumbnail"],
    )
    thumb_plan_png = thumb_plan_orig.model_copy(update={"thumbnail_format": "png"})

    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.return_value = {"requested_downloads": []}

    temp_dir = tmp_path / "embi_temp"
    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        adapter = YtDlpAdapter(temp_dir=temp_dir)
        adapter.download(sub_plan)
        sub_opts = ydl_cls.call_args.args[0]
        assert sub_opts["skip_download"] is True
        assert sub_opts["writesubtitles"] is True
        assert sub_opts["writethumbnail"] is False
        assert "format" not in sub_opts

        adapter.download(thumb_plan_orig)
        orig_opts = ydl_cls.call_args.args[0]
        assert orig_opts["skip_download"] is True
        assert orig_opts["writethumbnail"] is True
        assert orig_opts["writesubtitles"] is False
        assert "postprocessors" not in orig_opts

        adapter.download(thumb_plan_png)
        png_opts = ydl_cls.call_args.args[0]
        assert png_opts["postprocessors"] == [
            {
                "key": "FFmpegThumbnailsConvertor",
                "format": "png",
                "when": "after_video",
            }
        ]
