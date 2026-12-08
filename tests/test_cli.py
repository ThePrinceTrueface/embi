"""Unit tests for the Embi AI CLI hierarchy, aliases, and configuration commands."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from embi import __version__
from embi.cli.app import app
from embi.cli.presentation import format_plan_size_preview
from embi.execution.ytdlp_adapter import YtDlpError
from embi.media.models import (
    AvailabilityState,
    NormalizedAudioTrack,
    NormalizedFormat,
    NormalizedMedia,
    NormalizedSubtitles,
)
from embi.planning.models import DownloadPlan, DownloadResult, MediaMode, PlanStatus

runner = CliRunner()


def test_format_plan_size_preview_separate_streams() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=size",
        formats=[
            NormalizedFormat(
                format_id="video",
                has_video=True,
                filesize_bytes=100 * 1024 * 1024,
            ),
            NormalizedFormat(
                format_id="audio",
                has_audio=True,
                filesize_bytes=20 * 1024 * 1024,
            ),
        ],
    )
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="video",
        audio_format_id="audio",
    )

    assert format_plan_size_preview(media, plan) == (
        "Vidéo: 100.0 MB · Audio: 20.0 MB · Total: 120.0 MB"
    )


def test_format_plan_size_preview_muxed_stream() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=muxed",
        formats=[
            NormalizedFormat(
                format_id="muxed",
                has_video=True,
                has_audio=True,
                filesize_bytes=120 * 1024 * 1024,
            )
        ],
    )
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="muxed",
        audio_format_id=None,
    )

    assert format_plan_size_preview(media, plan) == "Muxée: 120.0 MB"


def test_format_plan_size_preview_unknown_stream_sizes() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=unknown",
        formats=[
            NormalizedFormat(format_id="video", has_video=True),
            NormalizedFormat(format_id="audio", has_audio=True),
        ],
    )
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="video",
        audio_format_id="audio",
    )

    assert format_plan_size_preview(media, plan) == (
        "Vidéo: Unknown · Audio: Unknown · Total: Unknown"
    )


def test_format_plan_size_preview_does_not_estimate_size_from_bitrate() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=estimated",
        duration_seconds=100,
        formats=[
            NormalizedFormat(
                format_id="video",
                has_video=True,
                tbr_kbps=100.0,
            ),
            NormalizedFormat(
                format_id="audio",
                has_audio=True,
                abr_kbps=128.0,
            ),
        ],
    )
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="video",
        audio_format_id="audio",
    )

    assert format_plan_size_preview(media, plan) == (
        "Vidéo: Unknown · Audio: Unknown · Total: Unknown"
    )


def test_format_plan_size_preview_marks_yt_dlp_approximate_sizes() -> None:
    media = NormalizedMedia(
        url="https://youtube.com/watch?v=approximate",
        formats=[
            NormalizedFormat(
                format_id="video",
                has_video=True,
                filesize_bytes=100 * 1024 * 1024,
                filesize_is_approximate=True,
            ),
            NormalizedFormat(
                format_id="audio",
                has_audio=True,
                filesize_bytes=20 * 1024 * 1024,
            ),
        ],
    )
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="video",
        audio_format_id="audio",
    )

    assert format_plan_size_preview(media, plan) == (
        "Vidéo: ≈100.0 MB · Audio: 20.0 MB · Total: ≈120.0 MB"
    )


def test_cli_help() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for cmd in (
        "download",
        "inspect",
        "ask",
        "chat",
        "config",
        "setup",
        "doctor",
        "version",
        "help",
    ):
        assert cmd in result.output


def test_cli_version_command() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_cli_version_flag() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_cli_help_command() -> None:
    result = runner.invoke(app, ["help"])
    assert result.exit_code == 0
    assert "Embi AI" in result.output


def test_cli_download_parses_aliases(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(tmp_path / "config.toml"))
    sample_media = NormalizedMedia(
        id="xxxx",
        title="Course",
        url="https://youtube.com/watch?v=xxxx",
        thumbnail_available=AvailabilityState.AVAILABLE,
        formats=[
            NormalizedFormat(
                format_id="22",
                container="mp4",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=False,
            ),
            NormalizedFormat(
                format_id="140",
                container="m4a",
                has_video=False,
                has_audio=True,
            ),
        ],
        audio_tracks=[NormalizedAudioTrack(language="fr", codec="aac", format_ids=["140"])],
        audio_availability=AvailabilityState.AVAILABLE,
        subtitles=NormalizedSubtitles(
            manual={"fr": ["srt"]},
            availability=AvailabilityState.AVAILABLE,
        ),
    )
    sample_result = DownloadResult(
        success=True,
        output_files=[str(tmp_path / "out" / "course.mp4")],
    )

    with (
        patch("embi.cli.commands.media.MediaInspector.inspect", return_value=sample_media),
        patch("embi.cli.commands.media.DownloadExecutor.execute", return_value=sample_result),
    ):
        result = runner.invoke(
            app,
            [
                "download",
                "https://youtube.com/watch?v=xxxx",
                "-l",
                "fr",
                "-vf",
                "mp4",
                "-t",
                "-q",
                "720p",
                "-s",
                "-sf",
                "srt",
                "-sl",
                "fr",
                "-sa",
                "-o",
                "course",
                "-p",
                str(tmp_path / "out"),
                "-c",
                "-n",
                "-d",
            ],
        )
    assert result.exit_code == 0
    assert "720p" in result.output or "22" in result.output
    assert "Download complete" in result.output


def test_cli_download_rejects_conflicting_audio_and_video(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(tmp_path / "config.toml"))
    result = runner.invoke(app, ["download", "https://youtube.com/watch?v=xxxx", "-a", "-v"])
    assert result.exit_code == 1
    assert "ERROR" in result.output


def test_cli_download_rejects_invalid_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(tmp_path / "config.toml"))
    result = runner.invoke(app, ["download", "not-a-url"])
    assert result.exit_code == 1
    assert "ERROR" in result.output


def test_cli_inspect_valid_and_invalid_url() -> None:
    sample_media = NormalizedMedia(
        id="xxxx",
        title="Sample Video",
        url="https://youtube.com/watch?v=xxxx",
        source="Youtube",
        duration_seconds=90,
        thumbnail_available=AvailabilityState.AVAILABLE,
        formats=[
            NormalizedFormat(
                format_id="22",
                container="mp4",
                resolution="720p",
                video_codec="h264",
                has_video=True,
                has_audio=True,
            )
        ],
        audio_tracks=[NormalizedAudioTrack(language="fr", codec="aac", format_ids=["22"])],
        audio_availability=AvailabilityState.AVAILABLE,
        subtitles=NormalizedSubtitles(
            manual={"fr": ["srt"]},
            automatic={"en": ["vtt"]},
            availability=AvailabilityState.AVAILABLE,
        ),
    )
    with patch("embi.cli.commands.media.MediaInspector.inspect", return_value=sample_media):
        ok = runner.invoke(app, ["inspect", "https://youtube.com/watch?v=xxxx"])
    assert ok.exit_code == 0
    assert "Sample Video" in ok.output
    assert "720p" in ok.output
    assert "Inspection complete" in ok.output

    with patch(
        "embi.cli.commands.media.MediaInspector.inspect",
        side_effect=YtDlpError("Network error"),
    ):
        err = runner.invoke(app, ["inspect", "https://youtube.com/watch?v=xxxx"])
    assert err.exit_code == 1
    assert "ERROR" in err.output

    bad = runner.invoke(app, ["inspect", "ftp://example.com/file"])
    assert bad.exit_code == 1


def test_cli_config_show_and_reset(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))

    show_res = runner.invoke(app, ["config", "show"])
    assert show_res.exit_code == 0
    assert "best-compatible" in show_res.output

    # Create config file first, then test confirmation abort
    cfg_path.write_text('[download]\nquality = "480p"\n', encoding="utf-8")
    abort_res = runner.invoke(app, ["config", "reset"], input="n\n")
    assert abort_res.exit_code == 0
    assert "CANCELLED" in abort_res.output
    assert "480p" in cfg_path.read_text(encoding="utf-8")

    # Confirm reset with --yes
    reset_res = runner.invoke(app, ["config", "reset", "--yes"])
    assert reset_res.exit_code == 0
    assert "SUCCESS" in reset_res.output
    assert "best-compatible" in cfg_path.read_text(encoding="utf-8")


def test_cli_setup_and_doctor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(tmp_path / "config.toml"))
    with patch("embi.cli.commands.system.resolve_binary_path", return_value=None):
        assert runner.invoke(app, ["setup", "--non-interactive"]).exit_code == 0
    assert runner.invoke(app, ["doctor"]).exit_code == 0


def test_cli_ask_fails_cleanly_when_ai_disabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(tmp_path / "config.toml"))
    res = runner.invoke(app, ["ask", "Download this video in 720p"])
    assert res.exit_code == 1
    assert "ERROR" in res.output


def test_cli_ask_executes_validated_plan(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[ai]\nenabled = true\nprovider = "gemini"\nmodel = "gemini-2.5-flash"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    sample_media = NormalizedMedia(
        id="xxxx",
        title="Course",
        url="https://youtube.com/watch?v=xxxx",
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
    )
    sample_result = DownloadResult(
        success=True,
        output_files=[str(tmp_path / "course.mp4")],
    )

    from embi.ai.schemas import AIResponse

    with (
        patch(
            "embi.ai.provider.OpenAICompatibleProvider.chat",
            return_value=AIResponse(
                content='{"url": "https://youtube.com/watch?v=xxxx", "resolution": "720p"}'
            ),
        ),
        patch("embi.cli.commands.media.MediaInspector.inspect", return_value=sample_media),
        patch("embi.cli.commands.media.DownloadExecutor.execute", return_value=sample_result),
    ):
        res = runner.invoke(app, ["ask", "Download 720p", "--auto"])

    assert res.exit_code == 0
    assert "Download complete" in res.output


def test_cli_audio_command_defaults_vs_download_audio_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[download]\naudio_language = "fr"\nthumbnail = false\naudio_format = "m4a"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))

    sample_media = NormalizedMedia(
        id="aud1",
        title="Track",
        url="https://youtube.com/watch?v=aud1",
        thumbnail_available=AvailabilityState.AVAILABLE,
        formats=[
            NormalizedFormat(
                format_id="140-orig",
                container="m4a",
                has_video=False,
                has_audio=True,
                tbr_kbps=128.0,
            ),
            NormalizedFormat(
                format_id="140-fr",
                container="m4a",
                has_video=False,
                has_audio=True,
                tbr_kbps=128.0,
            ),
        ],
        audio_tracks=[
            NormalizedAudioTrack(
                language="en", codec="mp4a", is_original=True, format_ids=["140-orig"]
            ),
            NormalizedAudioTrack(
                language="fr", codec="mp4a", is_original=False, format_ids=["140-fr"]
            ),
        ],
    )
    sample_result = DownloadResult(success=True, output_files=[str(tmp_path / "Track.m4a")])

    with (
        patch("embi.cli.commands.media.MediaInspector.inspect", return_value=sample_media),
        patch("embi.cli.commands.media.validate_binary") as mock_bin,
        patch(
            "embi.cli.commands.media.DownloadExecutor.execute", return_value=sample_result
        ) as mock_exec,
    ):
        mock_bin.return_value.available = True
        res_audio = runner.invoke(app, ["audio", sample_media.url])
        audio_plan = mock_exec.call_args.args[0]

        res_dl = runner.invoke(app, ["download", sample_media.url, "-a"])
        dl_plan = mock_exec.call_args.args[0]

    assert res_audio.exit_code == 0
    assert audio_plan.audio_format_id == "140-orig"
    assert audio_plan.audio_format == "m4a"
    assert audio_plan.thumbnail is True

    assert res_dl.exit_code == 0
    assert dl_plan.audio_format_id == "140-fr"
    assert dl_plan.audio_format == "m4a"
    assert dl_plan.thumbnail is False


def test_cli_chat_interactive_session_retains_context_and_exits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[ai]\nenabled = true\nprovider = "gemini"\nmodel = "gemini-2.5-flash"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    from embi.ai.schemas import AIResponse, ToolCall

    sample_media = NormalizedMedia(
        id="xxxx",
        title="Course",
        url="https://youtube.com/watch?v=xxxx",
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
    )
    sample_result = DownloadResult(
        success=True,
        output_files=[str(tmp_path / "course.mp4")],
    )

    responses = [
        AIResponse(content="Video inspected: 720p MP4 is available."),
        AIResponse(
            tool_calls=[
                ToolCall(
                    id="tc1",
                    name="execute_download",
                    arguments={"url": "https://youtube.com/watch?v=xxxx", "resolution": "720p"},
                )
            ]
        ),
        AIResponse(content="Downloaded 720p video."),
    ]

    with (
        patch("embi.ai.provider.OpenAICompatibleProvider.chat", side_effect=responses),
        patch("embi.cli.commands.media.MediaInspector.inspect", return_value=sample_media),
        patch("embi.cli.commands.media.DownloadExecutor.execute", return_value=sample_result),
    ):
        res = runner.invoke(
            app,
            ["chat", "--auto"],
            input="Inspect https://youtube.com/watch?v=xxxx\nDownload it in 720p\nexit\n",
        )

    assert res.exit_code == 0
    assert "Video inspected: 720p MP4 is available." in res.output
    assert "Download complete" in res.output
    assert "Downloaded 720p video." in res.output
    assert "Chat session ended." in res.output


def test_cli_chat_non_interactive_requires_prompt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(tmp_path / "config.toml"))
    res = runner.invoke(app, ["chat", "-n"])
    assert res.exit_code == 1
    assert "ERROR" in res.output


def test_cli_chat_renders_markdown_reply(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[ai]\nenabled = true\nprovider = "gemini"\nmodel = "gemini-2.5-flash"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    from embi.ai.schemas import AIResponse

    with patch(
        "embi.ai.provider.OpenAICompatibleProvider.chat",
        return_value=AIResponse(content="Hello **world**\n\n- item 1\n- item 2"),
    ):
        res = runner.invoke(app, ["chat", "-n", "Say hi"])

    assert res.exit_code == 0
    assert "Embi >" in res.output
    assert "Hello world" in res.output
    assert "**world**" not in res.output
    assert "item 1" in res.output


def test_cli_setup_filename_style_saves_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))

    res = runner.invoke(
        app,
        [
            "setup",
            "--only",
            "download",
            "--output-dir",
            str(tmp_path / "dl"),
            "--filename-style",
            "title_brackets",
            "--non-interactive",
        ],
    )
    assert res.exit_code == 0
    saved = cfg_path.read_text(encoding="utf-8")
    assert 'filename_style = "title_brackets"' in saved


def test_cli_tui_help() -> None:
    res = runner.invoke(app, ["tui", "--help"])
    assert res.exit_code == 0
    assert "Launch the interactive Embi AI terminal user interface." in res.output


def test_cli_download_renders_media_info(tmp_path: Path) -> None:
    sample_media = NormalizedMedia(
        id="vid1",
        title="My Clip",
        channel="Arte",
        url="https://youtube.com/watch?v=vid1",
        formats=[
            NormalizedFormat(
                format_id="22",
                container="mp4",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                filesize_bytes=5 * 1024 * 1024,
            )
        ],
    )
    sample_result = DownloadResult(success=True, output_files=[str(tmp_path / "My Clip.mp4")])
    with (
        patch("embi.cli.commands.media.MediaInspector.inspect", return_value=sample_media),
        patch("embi.cli.commands.media.DownloadExecutor.execute", return_value=sample_result),
    ):
        res = runner.invoke(
            app,
            ["download", sample_media.url, "-o", "My Clip", "--auto"],
        )
    assert res.exit_code == 0
    assert "My Clip" in res.output
    assert "Arte" in res.output
    assert "5.0 MB" in res.output


def test_cli_setup_persists_cookies_and_ignore_cookies_bypasses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

    setup_res = runner.invoke(
        app,
        [
            "setup",
            "--only",
            "download",
            "--output-dir",
            str(tmp_path / "dl"),
            "--cookies",
            str(cookie_file),
            "--non-interactive",
        ],
    )
    assert setup_res.exit_code == 0
    assert "cookies = " in cfg_path.read_text(encoding="utf-8")

    raw_info = {
        "id": "vid1",
        "title": "My Clip",
        "webpage_url": "https://youtube.com/watch?v=vid1",
        "extractor_key": "Youtube",
        "formats": [
            {
                "format_id": "22",
                "ext": "mp4",
                "height": 720,
                "vcodec": "avc1",
                "acodec": "mp4a",
            }
        ],
        "requested_downloads": [{"filepath": str(tmp_path / "dl" / "My Clip.mp4")}],
    }
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.return_value = raw_info

    with patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls:
        res_with = runner.invoke(app, ["inspect", "https://youtube.com/watch?v=vid1"])
        assert res_with.exit_code == 0
        assert ydl_cls.call_args.args[0]["cookiefile"] == str(cookie_file)

        res_ignored = runner.invoke(
            app, ["inspect", "https://youtube.com/watch?v=vid1", "--ignore-cookies"]
        )
        assert res_ignored.exit_code == 0
        assert "cookiefile" not in ydl_cls.call_args.args[0]

        dl_ignored = runner.invoke(
            app,
            ["download", "https://youtube.com/watch?v=vid1", "--auto", "--ignore-cookies"],
        )
        assert dl_ignored.exit_code == 0
        for call in ydl_cls.call_args_list[-2:]:
            assert "cookiefile" not in call.args[0]


def test_cli_setup_ai_api_key_flag_and_interactive_prompt_use_keyring(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    monkeypatch.delenv("EMBI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    store: dict[str, str] = {}
    monkeypatch.setattr(
        "embi.cli.commands.system.set_api_key",
        lambda provider, key: store.__setitem__(provider.strip().lower(), key),
    )
    monkeypatch.setattr(
        "embi.ai.provider.get_api_key",
        lambda provider: store.get(provider.strip().lower()),
    )

    res_flag = runner.invoke(
        app,
        [
            "setup",
            "--only",
            "ai",
            "--ai-provider",
            "gemini",
            "--ai-api-key",
            "flag-secret",
            "--non-interactive",
        ],
    )
    assert res_flag.exit_code == 0
    assert store.get("gemini") == "flag-secret"
    assert "flag-secret" not in cfg_path.read_text(encoding="utf-8")

    res_prompt = runner.invoke(
        app,
        ["setup", "--only", "ai"],
        input="y\ngemini\ngemini-2.5-flash\n\nprompt-secret\n",
    )
    assert res_prompt.exit_code == 0
    assert store.get("gemini") == "prompt-secret"
    assert "prompt-secret" not in cfg_path.read_text(encoding="utf-8")


def test_cli_setup_and_download_network_options(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))

    setup_res = runner.invoke(
        app,
        [
            "setup",
            "--only",
            "download",
            "--output-dir",
            str(tmp_path / "dl"),
            "--impersonate",
            "safari",
            "--sleep-subtitles",
            "20",
            "--sleep-interval",
            "5",
            "--no-ignore-subtitle-errors",
            "--non-interactive",
        ],
    )
    assert setup_res.exit_code == 0
    saved = cfg_path.read_text(encoding="utf-8")
    assert 'impersonate = "safari"' in saved
    assert "sleep_subtitles = 20.0" in saved
    assert "sleep_interval = 5.0" in saved
    assert "ignore_subtitle_errors = false" in saved

    raw_info = {
        "id": "vid1",
        "title": "My Clip",
        "webpage_url": "https://youtube.com/watch?v=vid1",
        "extractor_key": "Youtube",
        "formats": [
            {
                "format_id": "22",
                "ext": "mp4",
                "height": 720,
                "vcodec": "avc1",
                "acodec": "mp4a",
            }
        ],
        "requested_downloads": [{"filepath": str(tmp_path / "dl" / "My Clip.mp4")}],
    }
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.return_value = raw_info

    with (
        patch("embi.execution.ytdlp_adapter._resolve_impersonate_target", return_value=None),
        patch("embi.execution.ytdlp_adapter.yt_dlp.YoutubeDL", return_value=mock_ydl) as ydl_cls,
    ):
        dl_res = runner.invoke(
            app,
            [
                "download",
                "https://youtube.com/watch?v=vid1",
                "--auto",
                "--impersonate",
                "none",
                "--sleep-subtitles",
                "8",
                "--sleep-interval",
                "3",
                "--ignore-subtitle-errors",
            ],
        )
    assert dl_res.exit_code == 0
    dl_opts = ydl_cls.call_args_list[-1].args[0]
    assert "impersonate" not in dl_opts
    assert dl_opts["sleep_interval"] == 3.0


def test_cli_subtitles_and_thumbnail_commands(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(tmp_path / "config.toml"))
    sample_media = NormalizedMedia(
        id="aux",
        title="Aux Media",
        url="https://youtube.com/watch?v=aux",
        thumbnail_available=AvailabilityState.AVAILABLE,
        subtitles=NormalizedSubtitles(
            manual={"fr": ["srt"]},
            availability=AvailabilityState.AVAILABLE,
        ),
    )
    sample_result = DownloadResult(
        success=True,
        output_files=[str(tmp_path / "out" / "aux.srt")],
    )

    with (
        patch("embi.cli.commands.media.MediaInspector.inspect", return_value=sample_media),
        patch(
            "embi.cli.commands.media.DownloadExecutor.execute", return_value=sample_result
        ) as exec_mock,
    ):
        res_sub = runner.invoke(
            app,
            ["subtitles", "https://youtube.com/watch?v=aux", "-sl", "fr", "-sf", "srt"],
        )
        assert res_sub.exit_code == 0
        sub_plan = exec_mock.call_args.args[0]
        assert sub_plan.media_type == MediaMode.SUBTITLE
        assert sub_plan.subtitle_languages == ["fr"]

        res_thumb = runner.invoke(
            app,
            ["thumbnail", "https://youtube.com/watch?v=aux", "-tf", "webp"],
        )
        assert res_thumb.exit_code == 0
        thumb_plan = exec_mock.call_args.args[0]
        assert thumb_plan.media_type == MediaMode.THUMBNAIL
        assert thumb_plan.thumbnail is True
        assert thumb_plan.thumbnail_format == "webp"

        res_dl_sub = runner.invoke(
            app,
            ["download", "https://youtube.com/watch?v=aux", "--subtitles-only", "-sl", "fr"],
        )
        assert res_dl_sub.exit_code == 0
        assert exec_mock.call_args.args[0].media_type == MediaMode.SUBTITLE

        res_dl_thumb = runner.invoke(
            app,
            ["download", "https://youtube.com/watch?v=aux", "--thumbnail-only", "-tf", "png"],
        )
        assert res_dl_thumb.exit_code == 0
        dl_thumb_plan = exec_mock.call_args.args[0]
        assert dl_thumb_plan.media_type == MediaMode.THUMBNAIL
        assert dl_thumb_plan.thumbnail_format == "png"


def test_cli_default_entrypoint_dispatch_and_setup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))

    # Default (no config file): launches TUI when invoked with no arguments
    with patch("embi.cli.app.tui_command") as tui_mock:
        res_default = runner.invoke(app, [])
    assert res_default.exit_code == 0
    tui_mock.assert_called_once_with()

    # --help still shows help even when default_entrypoint is 'tui'
    with patch("embi.cli.app.tui_command") as tui_mock:
        res_help_flag = runner.invoke(app, ["--help"])
    assert res_help_flag.exit_code == 0
    assert "Usage:" in res_help_flag.output
    tui_mock.assert_not_called()

    # Setup --default-entrypoint help persists to config and shows help on no-args
    setup_res = runner.invoke(
        app,
        [
            "setup",
            "--only",
            "download",
            "--output-dir",
            str(tmp_path / "dl"),
            "--default-entrypoint",
            "help",
            "--non-interactive",
        ],
    )
    assert setup_res.exit_code == 0
    assert 'default_entrypoint = "help"' in cfg_path.read_text(encoding="utf-8")

    with patch("embi.cli.app.tui_command") as tui_mock:
        res_help = runner.invoke(app, [])
    assert res_help.exit_code == 0
    assert "Usage:" in res_help.output
    tui_mock.assert_not_called()

    # Configured to 'chat': launches chat_command on no-args
    cfg_path.write_text('[interaction]\ndefault_entrypoint = "chat"\n', encoding="utf-8")
    with patch("embi.cli.app.chat_command") as chat_mock:
        res_chat = runner.invoke(app, [])
    assert res_chat.exit_code == 0
    chat_mock.assert_called_once_with(
        prompt=None, non_interactive=False, auto=False, ignore_cookies=False
    )
