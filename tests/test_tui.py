"""Headless Textual tests for EmbiTuiApp."""

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest
from textual.widgets import (
    Button,
    DataTable,
    Input,
    Select,
    Static,
    Switch,
    Tab,
    TabbedContent,
)

from embi.ai.schemas import AIResponse, ToolCall
from embi.config.settings import CollisionPolicy, EmbiConfig, FilenameStyle
from embi.diagnostics.doctor import DiagnosticItem, DiagnosticReport
from embi.execution.queue_runner import QueueItemStatus
from embi.media.models import AvailabilityState, NormalizedFormat, NormalizedMedia
from embi.planning.models import DownloadPlan, DownloadResult, MediaMode, MediaRequest, PlanStatus
from embi.tui.app import EmbiTuiApp
from embi.tui.modals import CollisionModal
from embi.tui.splash import SplashScreen


def _sample_media() -> NormalizedMedia:
    return NormalizedMedia(
        id="vid1",
        title="Sample Video",
        channel="Arte",
        url="https://youtube.com/watch?v=vid1",
        source="Youtube",
        thumbnail_available=AvailabilityState.AVAILABLE,
        formats=[
            NormalizedFormat(
                format_id="22",
                container="mp4",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
                filesize_bytes=10 * 1024 * 1024,
            )
        ],
    )


def test_tui_tab_navigation_and_inspect_to_download(tmp_path: Path) -> None:
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path / "dl")
    media = _sample_media()

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg)
        async with app.run_test(size=(120, 40)) as pilot:
            tabs = app.query_one("#main-tabs", TabbedContent)
            assert tabs.active == "tab-download"

            await pilot.press("2")
            await pilot.pause(0.05)
            assert tabs.active == "tab-inspect"

            app.query_one("#insp-url", Input).value = media.url
            with patch("embi.tui.views.inspect.MediaInspector.inspect", return_value=media):
                await pilot.click("#insp-btn")
                await app.workers.wait_for_complete()
                await pilot.pause()

            table = app.query_one("#insp-table", DataTable)
            assert table.row_count == 1
            await pilot.click("#insp-use-btn")
            await pilot.pause()
            assert tabs.active == "tab-download"
            assert app.query_one("#dl-url", Input).value == media.url

    asyncio.run(_run())


def test_tui_download_dry_run_and_execute(tmp_path: Path) -> None:
    """Test the queue-based download flow: Plan (dry-run), Add to queue, Settings, and Start."""
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path / "dl")
    media = _sample_media()
    result = DownloadResult(success=True, output_files=[str(tmp_path / "dl" / "Sample Video.mp4")])

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg)
        async with app.run_test(size=(120, 40)) as pilot:
            app.query_one("#dl-url", Input).value = media.url
            with (
                patch("embi.tui.views.download.MediaInspector.inspect", return_value=media),
                patch("embi.tui.views.download.validate_binary") as mock_bin,
                patch("embi.execution.queue_runner.DownloadExecutor.execute", return_value=result),
            ):
                mock_bin.return_value.available = True

                # Dry-run plan — should populate media info without enqueuing.
                await pilot.click("#dl-plan-btn")
                await app.workers.wait_for_complete()
                await pilot.pause()

                media_info = str(app.query_one("#dl-media-info", Static).render())
                assert "Sample Video" in media_info
                status = str(app.query_one("#dl-status", Static).render())
                assert "dry run" in status.lower() or "plan" in status.lower()

                # Add to queue — must not deadlock between runner lock and UI thread.
                await pilot.click("#dl-add-btn")
                await app.workers.wait_for_complete()
                await pilot.pause(0.05)

                cards = list(app.query(".queue-card"))
                assert len(cards) == 1
                assert len(list(app.query(".card-settings"))) == 1
                size_preview = str(app.query_one(".queue-card-size", Static).render())
                assert "Muxée: 10.0 MB" in size_preview

                # Open Settings on PENDING item: modal should show video title, not URL,
                # and expose separate audio_quality field.
                app.query_one(".card-settings").scroll_visible(animate=False)
                await pilot.pause(0.05)
                await pilot.click(".card-settings")
                await pilot.pause(0.05)
                labels = [str(lbl.render()) for lbl in app.screen.query(".field-label")]
                assert any("Sample Video" in text for text in labels)
                assert all(media.url not in text for text in labels)
                assert app.screen.query_one("#item-container", Select).value == "mp4"
                assert app.screen.query_one("#item-audio-format", Select).value == "m4a"
                assert app.screen.query_one("#item-sub-langs", Select).value == ""
                assert app.screen.query_one("#item-filename-style", Select).value == "title"
                app.screen.query_one("#item-audio-quality", Select).value = "256kbps"
                app.screen.query_one("#item-sub-langs", Select).value = "fr,en"
                app.screen.query_one("#item-filename-style", Select).value = "title_brackets"
                await pilot.click("#modal-confirm")
                await pilot.pause(0.05)

                # Start the queued item and wait for completion.
                app.query_one(".card-start").scroll_visible(animate=False)
                await pilot.pause(0.05)
                await pilot.click(".card-start")
                for _ in range(40):
                    await pilot.pause(0.05)
                    if app.query(".queue-card.status-completed"):
                        break

                assert len(list(app.query(".queue-card.status-completed"))) == 1
                # Settings button is hidden once item is no longer PENDING.
                assert len(list(app.query(".card-settings"))) == 0

    asyncio.run(_run())


def test_tui_chat_markdown_and_confirmation_modal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path / "dl")
    cfg.ai.enabled = True
    cfg.ai.provider = "gemini"
    cfg.ai.model = "gemini-2.5-flash"

    media = _sample_media()
    result = DownloadResult(success=True, output_files=[str(tmp_path / "dl" / "Sample Video.mp4")])
    responses = [
        AIResponse(
            tool_calls=[
                ToolCall(
                    id="tc1",
                    name="execute_download",
                    arguments={"url": media.url, "resolution": "720p"},
                )
            ]
        ),
        AIResponse(content="Done! Downloaded **Sample Video**."),
    ]

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("3")
            await pilot.pause(0.05)

            with (
                patch("embi.ai.provider.OpenAICompatibleProvider.chat", side_effect=responses),
                patch("embi.tui.views.chat.MediaInspector.inspect", return_value=media),
                patch("embi.tui.views.chat.DownloadExecutor.execute", return_value=result),
            ):
                app.query_one("#chat-input", Input).value = f"Download {media.url}"
                await pilot.click("#chat-send-btn")
                for _ in range(60):
                    await pilot.pause(0.05)
                    if app.screen.id != "_default":
                        await pilot.pause(0.05)
                        break
                # Confirm the download in ConfirmDownloadModal
                await pilot.click("#modal-confirm")
                await app.workers.wait_for_complete()
                await pilot.pause()

            chat_log = app.query_one("#chat-log")
            assert len(chat_log.children) >= 4

    asyncio.run(_run())


def test_tui_config_save_and_doctor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path / "dl")

    report = DiagnosticReport(
        items=[DiagnosticItem(name="FFmpeg", status="OK", detail="ffmpeg found")]
    )

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("4")
            await pilot.pause(0.05)
            app.query_one("#cfg-filename-style", Select).value = FilenameStyle.TITLE_PARENS.value
            app.query_one("#cfg-save-btn").scroll_visible(animate=False)
            await pilot.pause(0.05)
            await pilot.click("#cfg-save-btn")
            await pilot.pause()
            assert 'filename_style = "title_parens"' in cfg_path.read_text(encoding="utf-8")

            await pilot.press("5")
            await pilot.pause()
            with patch("embi.tui.views.doctor.run_diagnostics", return_value=report):
                await pilot.click("#doc-run-btn")
                await app.workers.wait_for_complete()
                await pilot.pause()

            table = app.query_one("#doc-table", DataTable)
            assert table.row_count == 1

    asyncio.run(_run())


def test_tui_active_tab_label_remains_visible(tmp_path: Path) -> None:
    """Active tab labels must keep a non-empty content region and readable contrast."""
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path / "dl")

    def _assert_active_tab_visible(app: EmbiTuiApp, expected_label: str) -> None:
        active_tabs = list(app.query("Tab.-active"))
        assert len(active_tabs) == 1
        active_tab = active_tabs[0]
        assert isinstance(active_tab, Tab)
        assert expected_label in str(active_tab.label)
        assert active_tab.content_region.height >= 1
        assert active_tab.content_region.width >= len(expected_label)
        assert active_tab.styles.color != active_tab.styles.background

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            _assert_active_tab_visible(app, "Download")

            # Click on a tab directly (gives focus to Tabs) and verify label stays visible.
            await pilot.click("#--content-tab-tab-inspect")
            await pilot.pause(0.05)
            _assert_active_tab_visible(app, "Inspect")

            # Switch via key binding back to Download and verify again.
            await pilot.press("1")
            await pilot.pause(0.05)
            _assert_active_tab_visible(app, "Download")

    asyncio.run(_run())


def test_tui_queue_adds_newest_item_on_top(tmp_path: Path) -> None:
    """Newly added queue items must appear at the top of the visual stack."""
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path / "dl")
    first = _sample_media()
    second = _sample_media().model_copy(
        update={
            "id": "vid2",
            "title": "Second Video",
            "url": "https://youtube.com/watch?v=vid2",
        }
    )

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg)
        async with app.run_test(size=(120, 40)) as pilot:
            with patch(
                "embi.tui.views.download.MediaInspector.inspect",
                side_effect=[first, second],
            ):
                app.query_one("#dl-url", Input).value = first.url
                await pilot.click("#dl-add-btn")
                await app.workers.wait_for_complete()
                await pilot.pause()

                app.query_one("#dl-url", Input).value = second.url
                await pilot.click("#dl-add-btn")
                await app.workers.wait_for_complete()
                await pilot.pause()

            cards = list(app.query("#dl-queue-list QueueItemCard"))
            assert len(cards) == 2
            titles = [str(card.query_one(".queue-card-title", Static).render()) for card in cards]
            assert titles[0] == "Second Video"
            assert titles[1] == "Sample Video"

    asyncio.run(_run())


def test_tui_select_controls_and_language_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """DownloadView and ConfigView expose Select dropdowns and language fallback toggle."""
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path / "dl")

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg)
        async with app.run_test(size=(120, 40)) as pilot:
            # DownloadView uses Select controls for quality, container, audio, and languages.
            assert app.query_one("#dl-quality", Select).value == "best-compatible"
            assert app.query_one("#dl-container", Select).value == "mp4"
            assert app.query_one("#dl-audio-quality", Select).value == "192kbps"
            assert app.query_one("#dl-audio-format", Select).value == "m4a"
            assert app.query_one("#dl-lang", Select).value == "original"
            assert app.query_one("#dl-lang-fallback-enabled", Switch).value is False
            assert app.query_one("#dl-lang-fallback", Select).value == "original"
            assert app.query_one("#dl-sub-langs", Select).value == ""
            assert app.query_one("#dl-filename-style", Select).value == "title"

            # ConfigView saves fallback, subtitle languages, and AI provider via Select controls.
            await pilot.press("4")
            await pilot.pause(0.05)
            app.query_one("#cfg-quality", Select).value = "720p"
            app.query_one("#cfg-audio-quality", Select).value = "320kbps"
            app.query_one("#cfg-lang-fallback-enabled", Switch).value = True
            app.query_one("#cfg-lang-fallback", Select).value = "en"
            app.query_one("#cfg-sub-format", Select).value = "vtt"
            app.query_one("#cfg-sub-langs", Select).value = "fr,en"
            app.query_one("#cfg-ai-provider", Select).value = "gemini"
            await pilot.pause(0.05)
            assert app.query_one("#cfg-ai-model", Input).value == "gemini-2.5-flash"

            app.query_one("#cfg-save-btn").scroll_visible(animate=False)
            await pilot.pause(0.05)
            await pilot.click("#cfg-save-btn")
            await pilot.pause(0.05)

            saved_text = cfg_path.read_text(encoding="utf-8")
            assert 'quality = "720p"' in saved_text
            assert 'audio_quality = "320kbps"' in saved_text
            assert "fallback_language_enabled = true" in saved_text
            assert 'fallback_language = "en"' in saved_text
            assert 'format = "vtt"' in saved_text
            assert 'languages = ["fr", "en"]' in saved_text
            assert 'provider = "gemini"' in saved_text

    asyncio.run(_run())


def test_tui_config_api_key_stored_in_keyring_not_toml(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """API keys entered in ConfigView go to the OS keyring and are never written to config.toml."""
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    monkeypatch.delenv("EMBI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    store: dict[str, str] = {}
    monkeypatch.setattr("embi.config.secrets.get_api_key", lambda provider: store.get(provider))
    monkeypatch.setattr(
        "embi.ai.provider.get_api_key", lambda provider: store.get(provider.strip().lower())
    )
    monkeypatch.setattr(
        "embi.tui.views.config.set_api_key",
        lambda provider, key: store.__setitem__(provider.strip().lower(), key),
    )
    monkeypatch.setattr(
        "embi.tui.views.config.delete_api_key",
        lambda provider: store.pop(provider.strip().lower(), None) is not None,
    )

    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path / "dl")

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("4")
            await pilot.pause(0.05)

            app.query_one("#cfg-ai-provider", Select).value = "gemini"
            await pilot.pause(0.05)
            assert str(app.query_one("#cfg-ai-key-status", Static).render()) == "Not configured"

            app.query_one("#cfg-ai-api-key", Input).value = "super-secret-key"
            app.query_one("#cfg-save-btn").scroll_visible(animate=False)
            await pilot.pause(0.05)
            await pilot.click("#cfg-save-btn")
            await pilot.pause(0.05)

            assert store.get("gemini") == "super-secret-key"
            assert app.query_one("#cfg-ai-api-key", Input).value == ""
            assert (
                str(app.query_one("#cfg-ai-key-status", Static).render())
                == "Configured (OS keyring)"
            )
            assert "super-secret-key" not in cfg_path.read_text(encoding="utf-8")

            app.query_one("#cfg-ai-key-clear-btn").scroll_visible(animate=False)
            await pilot.pause(0.05)
            await pilot.click("#cfg-ai-key-clear-btn")
            await pilot.pause(0.05)

            assert "gemini" not in store
            assert str(app.query_one("#cfg-ai-key-status", Static).render()) == "Not configured"

    asyncio.run(_run())


def test_tui_splash_screen_renders_and_dismisses_on_button_click(tmp_path: Path) -> None:
    cfg = EmbiConfig(download_dir=tmp_path)

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg, show_splash=True)
        async with app.run_test() as pilot:
            await pilot.pause()
            assert isinstance(app.screen, SplashScreen)
            logo_text = str(app.screen.query_one("#splash-logo", Static).render())
            tagline_text = str(app.screen.query_one("#splash-tagline", Static).render())
            start_btn = app.screen.query_one("#splash-start-btn", Button)
            assert "██" in logo_text
            assert "Embi AI" in tagline_text
            assert "Open Embi" in str(start_btn.label)

            await pilot.click("#splash-start-btn")
            await pilot.pause()
            assert not isinstance(app.screen, SplashScreen)

    asyncio.run(_run())


def test_tui_splash_screen_dismisses_on_enter(tmp_path: Path) -> None:
    cfg = EmbiConfig(download_dir=tmp_path)

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg, show_splash=True)
        async with app.run_test() as pilot:
            await pilot.pause()
            assert isinstance(app.screen, SplashScreen)

            await pilot.press("enter")
            await pilot.pause()
            assert not isinstance(app.screen, SplashScreen)

    asyncio.run(_run())


def test_tui_temp_tab_lists_and_clears_temp_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    temp_dir = tmp_path / "embi" / "temp" / "downloading"
    job_dir = temp_dir / "job_abc123"
    job_dir.mkdir(parents=True)
    part_file = job_dir / "video.mp4.part"
    thumb_file = job_dir / "video.webp"
    part_file.write_bytes(b"12345")
    thumb_file.write_bytes(b"67890")
    monkeypatch.setenv("EMBI_TEMP_DIR", str(temp_dir))

    cfg = EmbiConfig(download_dir=tmp_path)

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg, show_splash=False)
        async with app.run_test() as pilot:
            await pilot.press("6")
            await pilot.pause()
            table = app.query_one("#temp-table", DataTable)
            clear_btn = app.query_one("#temp-clear-btn", Button)
            assert table.row_count == 2
            assert clear_btn.disabled is False

            await pilot.click("#temp-clear-btn")
            await pilot.pause()
            assert table.row_count == 0
            assert clear_btn.disabled is True
            assert not part_file.exists()
            assert not thumb_file.exists()

    asyncio.run(_run())


def test_tui_startup_cleans_temp_files_and_shows_toast_only_when_detected(
    tmp_path: Path,
) -> None:
    temp_dir = tmp_path / "embi" / "temp" / "downloading"
    job_dir = temp_dir / "job_prev"
    job_dir.mkdir(parents=True)
    leftover = job_dir / "old_video.mp4.part"
    leftover.write_bytes(b"1234567890")

    cfg = EmbiConfig(download_dir=tmp_path)

    async def _run_with_files() -> None:
        app = EmbiTuiApp(
            config=cfg,
            show_splash=False,
            temp_dir=temp_dir,
            auto_clean_temp=True,
        )
        with patch.object(app, "notify") as mock_notify:
            async with app.run_test() as pilot:
                await pilot.pause()
                assert not leftover.exists()
                mock_notify.assert_called_once()
                msg = mock_notify.call_args.args[0]
                assert "1 temporary file(s)" in msg

    async def _run_empty() -> None:
        app = EmbiTuiApp(
            config=cfg,
            show_splash=False,
            temp_dir=temp_dir,
            auto_clean_temp=True,
        )
        with patch.object(app, "notify") as mock_notify:
            async with app.run_test() as pilot:
                await pilot.pause()
                mock_notify.assert_not_called()

    asyncio.run(_run_with_files())
    asyncio.run(_run_empty())


def test_tui_startup_cleanup_toast_waits_for_splash_dismiss(tmp_path: Path) -> None:
    temp_dir = tmp_path / "embi" / "temp" / "downloading"
    job_dir = temp_dir / "job_prev"
    job_dir.mkdir(parents=True)
    leftover = job_dir / "old.ytdl"
    leftover.write_bytes(b"abc")

    cfg = EmbiConfig(download_dir=tmp_path)

    async def _run() -> None:
        app = EmbiTuiApp(
            config=cfg,
            show_splash=True,
            temp_dir=temp_dir,
            auto_clean_temp=True,
        )
        with patch.object(app, "notify") as mock_notify:
            async with app.run_test() as pilot:
                await pilot.pause()
                assert not leftover.exists()
                mock_notify.assert_not_called()

                await pilot.press("enter")
                await pilot.pause()
                mock_notify.assert_called_once()

    asyncio.run(_run())


def test_tui_collision_modal_and_remember_default(tmp_path: Path) -> None:
    src = tmp_path / "staging" / "Video.mp4"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"new")
    dest = tmp_path / "downloads" / "Video.mp4"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"old")
    suggested = tmp_path / "downloads" / "Video (1).mp4"

    cfg = EmbiConfig(download_dir=tmp_path)
    results: list[tuple[CollisionPolicy, bool] | None] = []

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg, show_splash=False)
        async with app.run_test() as pilot:
            await app.push_screen(
                CollisionModal(src, dest, suggested),
                callback=results.append,
            )
            await pilot.pause()
            assert isinstance(app.screen, CollisionModal)

            await pilot.click("#modal-collision-remember")
            await pilot.click("#modal-rename")
            await pilot.pause()
            assert results == [(CollisionPolicy.RENAME, True)]

    asyncio.run(_run())


def test_tui_queue_card_copy_url_available_across_statuses(tmp_path: Path) -> None:
    cfg = EmbiConfig(download_dir=tmp_path)
    media = _sample_media()
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="22",
        output_dir=str(tmp_path),
    )
    req = MediaRequest(url=media.url, output_dir=str(tmp_path))

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg, show_splash=False)
        async with app.run_test() as pilot:
            dl_view = app.query_one("#view-download")
            runner = dl_view._ensure_queue()  # type: ignore[attr-defined]
            item = runner.add(request=req, media=media, plan=plan)
            dl_view._render_queue()  # type: ignore[attr-defined]
            await pilot.pause()

            app.query_one(".card-copy-url").scroll_visible(animate=False)
            await pilot.pause()
            with patch.object(app, "copy_to_clipboard") as mock_copy:
                await pilot.click(".card-copy-url")
                await pilot.pause()
                mock_copy.assert_called_once_with(media.url)

            item.status = QueueItemStatus.COMPLETED
            item.progress = 100.0
            dl_view._render_queue()  # type: ignore[attr-defined]
            await pilot.pause()

            app.query_one(".card-copy-url").scroll_visible(animate=False)
            await pilot.pause()
            with patch.object(app, "copy_to_clipboard") as mock_copy:
                await pilot.click(".card-copy-url")
                await pilot.pause()
                mock_copy.assert_called_once_with(media.url)

    asyncio.run(_run())


def test_tui_persists_non_completed_queue_across_restarts(tmp_path: Path) -> None:
    """Non-completed queue items must be restored on TUI restart without re-inspecting."""
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)
    cache_path = tmp_path / "queue_cache.json"

    media_done = _sample_media()
    media_done.id = "vid-done"
    media_done.title = "Completed Video"
    media_done.url = "https://youtube.com/watch?v=done"

    media_pending = _sample_media()
    media_pending.id = "vid-pending"
    media_pending.title = "Pending Video"
    media_pending.url = "https://youtube.com/watch?v=pending"

    plan_done = DownloadPlan(
        status=PlanStatus.READY,
        url=media_done.url,
        media_type=MediaMode.VIDEO,
        video_format_id="22",
        output_dir=str(tmp_path),
    )
    plan_pending = DownloadPlan(
        status=PlanStatus.READY,
        url=media_pending.url,
        media_type=MediaMode.VIDEO,
        video_format_id="22",
        output_dir=str(tmp_path),
    )
    req_done = MediaRequest(url=media_done.url, output_dir=str(tmp_path), auto=True)
    req_pending = MediaRequest(url=media_pending.url, output_dir=str(tmp_path), auto=True)

    async def _run() -> None:
        app1 = EmbiTuiApp(config=cfg, show_splash=False, queue_cache_path=cache_path)
        result = DownloadResult(success=True, output_files=[str(tmp_path / "done.mp4")])
        with patch("embi.execution.queue_runner.DownloadExecutor.execute", return_value=result):
            async with app1.run_test() as pilot:
                dl_view = app1.query_one("#view-download")
                runner = dl_view._ensure_queue()  # type: ignore[attr-defined]
                done_item = runner.add(request=req_done, media=media_done, plan=plan_done)
                runner.add(request=req_pending, media=media_pending, plan=plan_pending)
                runner.start(done_item.id)
                for _ in range(30):
                    await pilot.pause(0.05)
                    if app1.query(".queue-card.status-completed"):
                        break
                assert len(list(app1.query(".queue-card.status-completed"))) == 1

        app2 = EmbiTuiApp(config=cfg, show_splash=False, queue_cache_path=cache_path)
        with patch(
            "embi.media.inspector.MediaInspector.inspect",
            side_effect=AssertionError("Cache restore must not call MediaInspector.inspect"),
        ):
            async with app2.run_test() as pilot:
                await pilot.pause()
                cards = list(app2.query("#dl-queue-list QueueItemCard"))
                assert len(cards) == 1
                title = str(cards[0].query_one(".queue-card-title", Static).render())
                assert title == "Pending Video"

    asyncio.run(_run())


def test_tui_collision_modal_is_centered_modal(tmp_path: Path) -> None:
    """CollisionModal must center cleanly, use a Switch toggle, and keep Rename compact."""
    from textual.widgets import Button, Switch

    from embi.config.settings import CollisionPolicy
    from embi.tui.modals import CollisionModal

    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)
    long_name = "A" * 100 + " (1).mp4"

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg, show_splash=False)
        results: list[tuple[CollisionPolicy, bool] | None] = []
        async with app.run_test() as pilot:
            modal = CollisionModal(
                tmp_path / "staging" / "video.mp4",
                tmp_path / ("A" * 100 + ".mp4"),
                tmp_path / long_name,
            )
            app.push_screen(modal, callback=results.append)
            await pilot.pause()

            assert modal.styles.align == ("center", "middle")
            assert modal.styles.background.a < 1.0
            remember_switch = modal.query_one("#modal-collision-remember", Switch)
            assert remember_switch.value is False
            rename_btn = modal.query_one("#modal-rename", Button)
            assert str(rename_btn.label) == "Rename (auto)"

            remember_switch.toggle()
            await pilot.pause()
            await pilot.click("#modal-rename")
            await pilot.pause()
            assert results == [(CollisionPolicy.RENAME, True)]

    asyncio.run(_run())


def test_tui_splash_screen_is_centered(tmp_path: Path) -> None:
    """SplashScreen must center #splash-box both horizontally and vertically."""
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg, show_splash=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            box = screen.query_one("#splash-box")
            screen_region = screen.region
            box_region = box.region
            left_margin = box_region.x - screen_region.x
            right_margin = (screen_region.x + screen_region.width) - (
                box_region.x + box_region.width
            )
            top_margin = box_region.y - screen_region.y
            bottom_margin = (screen_region.y + screen_region.height) - (
                box_region.y + box_region.height
            )
            assert abs(left_margin - right_margin) <= 1
            assert abs(top_margin - bottom_margin) <= 1

    asyncio.run(_run())


def test_tui_failed_card_supports_retry_and_restart(tmp_path: Path) -> None:
    """FAILED queue cards must expose Retry (resume) and Restart (from zero) actions."""
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)
    media = _sample_media()
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="22",
        output_dir=str(tmp_path),
    )
    req = MediaRequest(url=media.url, output_dir=str(tmp_path), auto=True)
    part_file = tmp_path / "video.mp4.part"
    part_file.write_text("partial", encoding="utf-8")

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg, show_splash=False)
        success_result = DownloadResult(success=True, output_files=[str(tmp_path / "done.mp4")])
        with patch(
            "embi.execution.queue_runner.DownloadExecutor.execute", return_value=success_result
        ):
            async with app.run_test(size=(120, 50)) as pilot:
                dl_view = app.query_one("#view-download")
                runner = dl_view._ensure_queue()  # type: ignore[attr-defined]
                item = runner.add(request=req, media=media, plan=plan)
                item.status = QueueItemStatus.FAILED
                item.error = "Temporary error"
                item.artifact_paths = [str(part_file)]
                dl_view._render_queue()  # type: ignore[attr-defined]
                await pilot.pause()

                assert app.query_one(".card-retry") is not None
                assert app.query_one(".card-restart") is not None

                app.query_one(".card-retry").scroll_visible(animate=False)
                await pilot.pause()
                await pilot.click(".card-retry")
                for _ in range(30):
                    await pilot.pause(0.05)
                    if app.query(".queue-card.status-completed"):
                        break
                assert len(list(app.query(".queue-card.status-completed"))) == 1
                assert part_file.exists()

                item.status = QueueItemStatus.FAILED
                item.error = "Another error"
                item.artifact_paths = [str(part_file)]
                dl_view._render_queue()  # type: ignore[attr-defined]
                await pilot.pause()

                app.query_one(".card-restart").scroll_visible(animate=False)
                await pilot.pause()
                await pilot.click(".card-restart")
                for _ in range(30):
                    await pilot.pause(0.05)
                    if app.query(".queue-card.status-completed"):
                        break
                assert len(list(app.query(".queue-card.status-completed"))) == 1
                assert not part_file.exists()

    asyncio.run(_run())


def test_tui_queue_card_displays_and_updates_running_stage(tmp_path: Path) -> None:
    """QueueItemCard badge reflects active stage (e.g. Merging streams) in-place."""
    from textual.widgets import Static

    from embi.execution.queue_runner import QueueItemStatus

    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)
    media = _sample_media()
    req = MediaRequest(url=media.url)
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="22",
        output_dir=str(tmp_path),
    )

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg, show_splash=False)
        async with app.run_test(size=(120, 50)) as pilot:
            dl_view = app.query_one("#view-download")
            runner = dl_view._ensure_queue()  # type: ignore[attr-defined]
            item = runner.add(request=req, media=media, plan=plan)
            item.status = QueueItemStatus.RUNNING
            item.stage = "Downloading"
            item.progress = 50.0
            dl_view._render_queue()  # type: ignore[attr-defined]
            await pilot.pause()

            card = app.query_one("#dl-queue-list QueueItemCard")
            badge = card.query_one(".queue-status-badge", Static)
            assert str(badge.render()) == "RUNNING · DOWNLOADING"

            item.progress = 100.0
            item.stage = "Merging streams"
            dl_view._render_queue()  # type: ignore[attr-defined]
            await pilot.pause()

            same_card = app.query_one("#dl-queue-list QueueItemCard")
            assert same_card is card
            assert str(badge.render()) == "RUNNING · MERGING STREAMS"

    asyncio.run(_run())


def test_tui_subtitle_and_thumbnail_modes_without_switch(tmp_path: Path) -> None:
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path / "dl")

    async def _run() -> None:
        app = EmbiTuiApp(config=cfg)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            dl_view = app.query_one("DownloadView")
            app.query_one("#dl-url", Input).value = "https://youtube.com/watch?v=aux"
            app.query_one("#dl-mode", Select).value = MediaMode.SUBTITLE.value
            app.query_one("#dl-sub-langs", Select).value = "fr"
            app.query_one("#dl-subtitles", Switch).value = False
            await pilot.pause()

            assert app.query_one("#dl-subtitles", Switch).disabled is True
            sub_req = dl_view._build_request_from_inputs()  # type: ignore[attr-defined]
            assert sub_req.mode == MediaMode.SUBTITLE
            assert sub_req.subtitles.enabled is True
            assert sub_req.subtitles.languages == ["fr"]

            app.query_one("#dl-mode", Select).value = MediaMode.THUMBNAIL.value
            app.query_one("#dl-thumb-format", Select).value = "png"
            await pilot.pause()

            assert app.query_one("#dl-thumbnail", Switch).disabled is True
            thumb_req = dl_view._build_request_from_inputs()  # type: ignore[attr-defined]
            assert thumb_req.mode == MediaMode.THUMBNAIL
            assert thumb_req.thumbnail is True
            assert thumb_req.thumbnail_format == "png"

    asyncio.run(_run())
