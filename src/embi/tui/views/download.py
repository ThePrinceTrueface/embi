"""Download (Video & Audio) tab view with a bounded parallel queue."""

from __future__ import annotations

import threading
from pathlib import Path

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Input, Label, ProgressBar, Select, Static, Switch

from embi.cli.arguments import build_media_request
from embi.cli.presentation import format_download_media_summary, format_plan_size_preview
from embi.config.manager import ConfigManager
from embi.config.settings import CollisionPolicy
from embi.execution.process import validate_binary
from embi.execution.queue_cache import QueueCacheStore
from embi.execution.queue_runner import (
    DownloadQueueRunner,
    QueueError,
    QueueItem,
    QueueItemStatus,
)
from embi.execution.ytdlp_adapter import YtDlpError
from embi.media.inspector import MediaInspector
from embi.planning.models import MediaMode, MediaRequest, PlanStatus, ThumbnailMode
from embi.planning.planner import build_download_plan
from embi.planning.validation import ValidationErrorDetail, validate_media_url
from embi.tui.choices import (
    AUDIO_FORMAT_OPTIONS,
    AUDIO_QUALITY_OPTIONS,
    FILENAME_STYLE_OPTIONS,
    LANGUAGE_OPTIONS,
    SUBTITLE_LANGUAGE_OPTIONS,
    THUMBNAIL_FORMAT_OPTIONS,
    VIDEO_CONTAINER_OPTIONS,
    VIDEO_QUALITY_OPTIONS,
    set_select_value,
)
from embi.tui.modals import (
    CollisionModal,
    ConfirmDownloadModal,
    ItemSettingsModal,
    format_plan_summary,
)


def _prefs_summary(item: QueueItem) -> str:
    req = item.request
    plan = item.plan
    if req.mode == MediaMode.SUBTITLE:
        langs = ",".join(plan.subtitle_languages or req.subtitles.languages) or "none"
        fmt = plan.subtitle_format or req.subtitles.format
        return f"{req.mode.value} · langs={langs} · fmt={fmt}"
    if req.mode == MediaMode.THUMBNAIL:
        return f"{req.mode.value} · format={plan.thumbnail_format}"
    if req.mode == MediaMode.AUDIO:
        fmt = req.audio_format or plan.audio_format or "audio"
        quality = req.audio_quality or plan.audio_quality or "192kbps"
    else:
        fmt = req.container or plan.container or "video"
        quality = req.resolution or "default"
    lang = req.audio_language or "original"
    thumb = f"{plan.thumbnail_mode.value} ({plan.thumbnail_format})" if plan.thumbnail else "off"
    return f"{req.mode.value} · {quality} · {fmt} · lang={lang} · thumb={thumb}"


def _size_summary(item: QueueItem) -> str:
    return format_plan_size_preview(item.media, item.plan)


def _status_badge_text(item: QueueItem) -> str:
    if item.status == QueueItemStatus.RUNNING and item.stage:
        return f"RUNNING · {item.stage.upper()}"
    return item.status.value.upper()


class QueueItemAction(Message):
    """User action emitted from a queue item card."""

    def __init__(self, item_id: str, action: str) -> None:
        super().__init__()
        self.item_id = item_id
        self.action = action


class QueueItemCard(Vertical):
    """Full-width card for one queued download with per-item controls."""

    def __init__(self, item: QueueItem, **kwargs: object) -> None:
        super().__init__(classes=f"queue-card status-{item.status.value}", **kwargs)
        self.item_id = item.id
        self._item = item
        self._rendered_status = item.status
        self._rendered_badge = _status_badge_text(item)
        self._rendered_error = item.error or ""
        self._rendered_prefs = _prefs_summary(item)
        self._rendered_size = _size_summary(item)

    def compose(self) -> ComposeResult:
        item = self._item
        title = item.media.title or item.url
        with Horizontal(classes="queue-card-header"):
            yield Static(title, classes="queue-card-title")
            yield Static(_status_badge_text(item), classes="queue-status-badge")
        yield Static(_prefs_summary(item), classes="queue-card-prefs")
        yield Static(_size_summary(item), classes="queue-card-size")
        yield ProgressBar(
            total=100,
            show_eta=False,
            classes="queue-card-progress",
        )
        with Horizontal(classes="queue-card-actions"):
            if item.status == QueueItemStatus.PENDING:
                yield Button("Start", variant="primary", classes="card-start")
                yield Button("Settings", classes="card-settings")
                yield Button("Remove", variant="error", classes="card-remove")
            elif item.status == QueueItemStatus.RUNNING:
                yield Button("Pause", classes="card-pause")
                yield Button("Cancel", variant="error", classes="card-cancel")
                yield Button("Remove", variant="error", classes="card-remove")
            elif item.status == QueueItemStatus.PAUSED:
                yield Button("Resume", variant="primary", classes="card-resume")
                yield Button("Restart", classes="card-restart")
                yield Button("Cancel", variant="error", classes="card-cancel")
                yield Button("Remove", variant="error", classes="card-remove")
            elif item.status == QueueItemStatus.FAILED:
                yield Button("Retry", variant="primary", classes="card-retry")
                yield Button("Restart", classes="card-restart")
                yield Button("Remove", variant="error", classes="card-remove")
            else:
                yield Button("Remove", variant="error", classes="card-remove")
            yield Button("Copy URL", classes="card-copy-url")
        if item.error:
            yield Static(item.error, classes="queue-card-error")

    def on_mount(self) -> None:
        self.query_one(ProgressBar).update(progress=self._item.progress)

    def update_item(self, item: QueueItem) -> bool:
        """Update progress in-place when structure/status is unchanged; return False to rebuild."""
        prefs = _prefs_summary(item)
        size = _size_summary(item)
        error = item.error or ""
        if (
            item.status != self._rendered_status
            or error != self._rendered_error
            or prefs != self._rendered_prefs
            or size != self._rendered_size
        ):
            return False
        self._item = item
        badge_text = _status_badge_text(item)
        if badge_text != self._rendered_badge:
            self.query_one(".queue-status-badge", Static).update(badge_text)
            self._rendered_badge = badge_text
        self.query_one(ProgressBar).update(progress=item.progress)
        return True

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        classes = set(event.button.classes)
        action_map = {
            "card-start": "start",
            "card-settings": "settings",
            "card-remove": "remove",
            "card-pause": "pause",
            "card-cancel": "cancel",
            "card-resume": "resume",
            "card-retry": "retry",
            "card-restart": "restart",
            "card-copy-url": "copy_url",
        }
        for class_name, action in action_map.items():
            if class_name in classes:
                self.post_message(QueueItemAction(self.item_id, action))
                return


class DownloadView(VerticalScroll):
    """Composer + parallel download queue for Embi's deterministic pipeline."""

    def __init__(
        self,
        *,
        queue_cache_path: Path | None = None,
        persist_queue: bool = True,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._composer_busy = False
        self._queue_cache_path = queue_cache_path
        self._persist_queue = persist_queue
        self._queue: DownloadQueueRunner | None = None
        self._refresh_lock = threading.Lock()
        self._refresh_pending = False
        self._ui_thread_id: int | None = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel"):
            yield Label("Media URL", classes="field-label")
            yield Input(placeholder="https://youtube.com/watch?v=...", id="dl-url")

            with Horizontal(classes="row"):
                with Vertical(classes="col"):
                    yield Label("Mode", classes="field-label")
                    yield Select(
                        [
                            ("Video", MediaMode.VIDEO.value),
                            ("Audio only", MediaMode.AUDIO.value),
                            ("Subtitle only", MediaMode.SUBTITLE.value),
                            ("Thumbnail only", MediaMode.THUMBNAIL.value),
                        ],
                        value=MediaMode.VIDEO.value,
                        allow_blank=False,
                        id="dl-mode",
                    )
                with Vertical(classes="col"):
                    yield Label("Video quality", classes="field-label")
                    yield Select(
                        VIDEO_QUALITY_OPTIONS,
                        value="best-compatible",
                        allow_blank=False,
                        id="dl-quality",
                    )
                with Vertical(classes="col"):
                    yield Label("Video container", classes="field-label")
                    yield Select(
                        VIDEO_CONTAINER_OPTIONS,
                        value="mp4",
                        allow_blank=False,
                        id="dl-container",
                    )
                with Vertical(classes="col"):
                    yield Label("Audio quality", classes="field-label")
                    yield Select(
                        AUDIO_QUALITY_OPTIONS,
                        value="192kbps",
                        allow_blank=False,
                        id="dl-audio-quality",
                    )
                with Vertical(classes="col-last"):
                    yield Label("Audio format", classes="field-label")
                    yield Select(
                        AUDIO_FORMAT_OPTIONS,
                        value="m4a",
                        allow_blank=False,
                        id="dl-audio-format",
                    )

            with Horizontal(classes="row"):
                with Vertical(classes="col"):
                    yield Label("Audio language", classes="field-label")
                    yield Select(
                        LANGUAGE_OPTIONS,
                        value="original",
                        allow_blank=False,
                        id="dl-lang",
                    )
                with Horizontal(classes="switch-row"):
                    yield Switch(value=False, id="dl-lang-fallback-enabled")
                    yield Label("Language fallback", classes="switch-label")
                with Vertical(classes="col"):
                    yield Label("Fallback language", classes="field-label")
                    yield Select(
                        LANGUAGE_OPTIONS,
                        value="original",
                        allow_blank=False,
                        id="dl-lang-fallback",
                    )
                with Vertical(classes="col"):
                    yield Label("Subtitle languages", classes="field-label")
                    yield Select(
                        SUBTITLE_LANGUAGE_OPTIONS,
                        value="",
                        allow_blank=False,
                        id="dl-sub-langs",
                    )
                with Vertical(classes="col-last"):
                    yield Label("Filename style", classes="field-label")
                    yield Select(
                        FILENAME_STYLE_OPTIONS,
                        value="title",
                        allow_blank=False,
                        id="dl-filename-style",
                    )

            with Horizontal(classes="row"):
                with Horizontal(classes="switch-row"):
                    yield Switch(value=True, id="dl-thumbnail")
                    yield Label("Thumbnail", classes="switch-label")
                with Vertical(classes="col"):
                    yield Select(
                        [
                            ("embed", ThumbnailMode.EMBED.value),
                            ("sidecar", ThumbnailMode.SIDECAR.value),
                            ("both", ThumbnailMode.BOTH.value),
                        ],
                        value=ThumbnailMode.EMBED.value,
                        allow_blank=False,
                        id="dl-thumb-mode",
                    )
                with Vertical(classes="col"):
                    yield Select(
                        THUMBNAIL_FORMAT_OPTIONS,
                        value="original",
                        allow_blank=False,
                        id="dl-thumb-format",
                    )
                with Horizontal(classes="switch-row"):
                    yield Switch(value=False, id="dl-subtitles")
                    yield Label("Subtitles", classes="switch-label")
                with Horizontal(classes="switch-row"):
                    yield Switch(value=False, id="dl-auto")
                    yield Label("Auto", classes="switch-label")

            with Horizontal(classes="row"):
                yield Button("Plan", id="dl-plan-btn")
                yield Button("Add to queue", variant="primary", id="dl-add-btn")

            yield Static("", id="dl-media-info", classes="status-line")
            yield Static("", id="dl-plan-preview")
            yield Static("Ready.", id="dl-status", classes="status-line")

        with Vertical(classes="panel", id="dl-queue-panel"):
            with Horizontal(classes="queue-header"):
                yield Label("Download queue", classes="section-title")
                yield Button("Download all", variant="primary", id="dl-download-all-btn")
                yield Button("Clear completed", id="dl-clear-btn")
            yield Vertical(id="dl-queue-list")

    def on_mount(self) -> None:
        self._ui_thread_id = threading.get_ident()
        self.sync_from_config()
        self._ensure_queue()
        self._render_queue()

    def on_unmount(self) -> None:
        if self._queue is not None:
            self._queue.shutdown(wait=False)
            self._queue = None

    def sync_from_config(self) -> None:
        """Populate default switches, selects, and placeholders from the active EmbiConfig."""
        cfg = self.app.embi_config  # type: ignore[attr-defined]
        set_select_value(
            self.query_one("#dl-quality", Select),
            VIDEO_QUALITY_OPTIONS,
            cfg.download.quality,
            default="best-compatible",
        )
        set_select_value(
            self.query_one("#dl-container", Select),
            VIDEO_CONTAINER_OPTIONS,
            cfg.download.container,
            default="mp4",
        )
        set_select_value(
            self.query_one("#dl-audio-quality", Select),
            AUDIO_QUALITY_OPTIONS,
            cfg.download.audio_quality,
            default="192kbps",
        )
        set_select_value(
            self.query_one("#dl-audio-format", Select),
            AUDIO_FORMAT_OPTIONS,
            cfg.download.audio_format,
            default="m4a",
        )
        set_select_value(
            self.query_one("#dl-lang", Select),
            LANGUAGE_OPTIONS,
            cfg.download.audio_language,
            default="original",
        )
        self.query_one(
            "#dl-lang-fallback-enabled", Switch
        ).value = cfg.download.fallback_language_enabled
        set_select_value(
            self.query_one("#dl-lang-fallback", Select),
            LANGUAGE_OPTIONS,
            cfg.download.fallback_language,
            default="original",
        )
        set_select_value(
            self.query_one("#dl-sub-langs", Select),
            SUBTITLE_LANGUAGE_OPTIONS,
            ",".join(cfg.subtitles.languages),
            default="",
        )
        set_select_value(
            self.query_one("#dl-filename-style", Select),
            FILENAME_STYLE_OPTIONS,
            cfg.output.filename_style.value,
            default="title",
        )
        self.query_one("#dl-thumbnail", Switch).value = cfg.download.thumbnail
        self.query_one("#dl-thumb-mode", Select).value = cfg.download.thumbnail_mode.value
        set_select_value(
            self.query_one("#dl-thumb-format", Select),
            THUMBNAIL_FORMAT_OPTIONS,
            cfg.download.thumbnail_format,
            default="original",
        )
        self.query_one("#dl-subtitles", Switch).value = cfg.subtitles.enabled
        self._sync_mode_controls()
        if self._queue is not None:
            self._queue.set_max_parallel(cfg.download.max_parallel)
            self._queue.ffmpeg_available = validate_binary(
                "ffmpeg", cfg.tools.ffmpeg_path
            ).available
            self._queue.filename_style = cfg.output.filename_style
            self._queue.filename_template = cfg.output.filename_template
            self._queue.collision_policy = cfg.output.collision_policy
            self._queue.cookies = cfg.download.cookies

    def set_url(self, url: str) -> None:
        """Pre-fill the URL input field."""
        self.query_one("#dl-url", Input).value = url

    def _set_status(self, message: str) -> None:
        self.query_one("#dl-status", Static).update(message)

    def _set_composer_busy(self, busy: bool) -> None:
        self._composer_busy = busy
        self.query_one("#dl-plan-btn", Button).disabled = busy
        self.query_one("#dl-add-btn", Button).disabled = busy

    def _ensure_queue(self) -> DownloadQueueRunner:
        if self._queue is None:
            self._rebuild_queue_runner()
        assert self._queue is not None
        return self._queue

    def _rebuild_queue_runner(self) -> None:
        cfg = self.app.embi_config  # type: ignore[attr-defined]
        if self._queue is not None:
            self._queue.shutdown(wait=False)

        ffmpeg_ok = validate_binary("ffmpeg", cfg.tools.ffmpeg_path).available

        def _on_change() -> None:
            self._schedule_queue_refresh()

        cache_store = QueueCacheStore(self._queue_cache_path) if self._persist_queue else None

        self._queue = DownloadQueueRunner(
            max_parallel=cfg.download.max_parallel,
            ffmpeg_available=ffmpeg_ok,
            filename_style=cfg.output.filename_style,
            filename_template=cfg.output.filename_template,
            collision_policy=cfg.output.collision_policy,
            collision_callback=self._resolve_collision_from_worker,
            cookies=cfg.download.cookies,
            on_change=_on_change,
            cache_store=cache_store,
        )

    def _resolve_collision_from_worker(
        self,
        src_path: Path,
        existing_dest: Path,
        suggested_rename: Path,
    ) -> CollisionPolicy:
        done = threading.Event()
        choice: list[CollisionPolicy] = [CollisionPolicy.RENAME]

        def _on_dismiss(result: tuple[CollisionPolicy, bool] | None) -> None:
            if result is not None:
                policy, remember = result
                choice[0] = policy
                if remember and policy != CollisionPolicy.ASK:
                    cfg = self.app.embi_config.model_copy(deep=True)  # type: ignore[attr-defined]
                    cfg.output.collision_policy = policy
                    ConfigManager().save(cfg)
                    self.app.refresh_config(cfg)  # type: ignore[attr-defined]
            done.set()

        def _open_modal() -> None:
            self.app.push_screen(
                CollisionModal(src_path, existing_dest, suggested_rename),
                callback=_on_dismiss,
            )

        self.app.call_from_thread(_open_modal)
        done.wait()
        return choice[0]

    def _schedule_queue_refresh(self) -> None:
        with self._refresh_lock:
            if self._refresh_pending:
                return
            self._refresh_pending = True

        if self._ui_thread_id is not None and threading.get_ident() == self._ui_thread_id:
            self.call_after_refresh(self._flush_queue_refresh)
            return

        try:
            self.app.call_from_thread(self._flush_queue_refresh)
        except RuntimeError:
            with self._refresh_lock:
                self._refresh_pending = False

    def _flush_queue_refresh(self) -> None:
        with self._refresh_lock:
            self._refresh_pending = False
        self._render_queue()

    def _render_queue(self) -> None:
        queue_list = self.query_one("#dl-queue-list", Vertical)
        runner = self._ensure_queue()
        items = list(reversed(runner.items()))
        existing_cards = list(queue_list.query(QueueItemCard))
        if len(existing_cards) == len(items) and all(
            card.item_id == item.id and card.update_item(item)
            for card, item in zip(existing_cards, items, strict=True)
        ):
            return
        queue_list.remove_children()
        for item in items:
            queue_list.mount(QueueItemCard(item))

    def _sync_mode_controls(self) -> None:
        mode_val = str(self.query_one("#dl-mode", Select).value)
        sub_switch = self.query_one("#dl-subtitles", Switch)
        thumb_switch = self.query_one("#dl-thumbnail", Switch)
        sub_switch.disabled = mode_val == MediaMode.SUBTITLE.value
        thumb_switch.disabled = mode_val == MediaMode.THUMBNAIL.value

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "dl-mode":
            self._sync_mode_controls()

    def _build_request_from_inputs(self) -> MediaRequest:
        cfg = self.app.embi_config  # type: ignore[attr-defined]
        raw_url = self.query_one("#dl-url", Input).value.strip()
        validated_url = validate_media_url(raw_url)
        mode_val = str(self.query_one("#dl-mode", Select).value)
        audio_only = mode_val == MediaMode.AUDIO.value
        subtitles_only = mode_val == MediaMode.SUBTITLE.value
        thumbnail_only = mode_val == MediaMode.THUMBNAIL.value

        quality = str(self.query_one("#dl-quality", Select).value)
        video_container = str(self.query_one("#dl-container", Select).value).lower()
        audio_quality = str(self.query_one("#dl-audio-quality", Select).value)
        audio_fmt = str(self.query_one("#dl-audio-format", Select).value).lower()
        lang = str(self.query_one("#dl-lang", Select).value)
        fallback_enabled = self.query_one("#dl-lang-fallback-enabled", Switch).value
        fallback_lang = str(self.query_one("#dl-lang-fallback", Select).value)
        sub_langs_raw = str(self.query_one("#dl-sub-langs", Select).value or "").strip()
        sub_langs = [p.strip() for p in sub_langs_raw.split(",") if p.strip()]
        if subtitles_only and not sub_langs and not cfg.subtitles.languages:
            raise ValidationErrorDetail(
                "Subtitle mode requires selecting at least one subtitle language."
            )
        filename_style = str(self.query_one("#dl-filename-style", Select).value)

        thumb = self.query_one("#dl-thumbnail", Switch).value
        thumb_mode = ThumbnailMode(str(self.query_one("#dl-thumb-mode", Select).value))
        thumb_format = str(self.query_one("#dl-thumb-format", Select).value)
        subs = self.query_one("#dl-subtitles", Switch).value
        auto = self.query_one("#dl-auto", Switch).value

        return build_media_request(
            url=validated_url,
            config=cfg,
            audio_language=lang or ("original" if audio_only else None),
            fallback_language_enabled=fallback_enabled,
            fallback_language=fallback_lang,
            video_format=video_container,
            audio_format=audio_fmt,
            audio_only=audio_only,
            subtitles_only=subtitles_only,
            thumbnail_only=thumbnail_only,
            quality=quality,
            audio_quality=audio_quality,
            thumbnail=thumb,
            thumbnail_mode=thumb_mode,
            thumbnail_format=thumb_format,
            subtitles=subs,
            subtitle_languages=sub_langs,
            filename_style=filename_style,
            auto=auto,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "dl-plan-btn":
            self._start_composer(enqueue=False)
        elif event.button.id == "dl-add-btn":
            self._start_composer(enqueue=True)
        elif event.button.id == "dl-download-all-btn":
            self._download_all()
        elif event.button.id == "dl-clear-btn":
            self._ensure_queue().clear_completed()
            self._render_queue()

    def on_queue_item_action(self, message: QueueItemAction) -> None:
        runner = self._ensure_queue()
        try:
            if message.action == "start":
                self._start_item(message.item_id)
            elif message.action == "resume":
                runner.resume(message.item_id)
            elif message.action == "retry":
                runner.retry(message.item_id)
            elif message.action == "restart":
                runner.restart(message.item_id)
            elif message.action == "pause":
                runner.pause(message.item_id)
            elif message.action == "cancel":
                runner.cancel(message.item_id)
            elif message.action == "remove":
                runner.remove(message.item_id)
            elif message.action == "settings":
                self._open_settings(message.item_id)
            elif message.action == "copy_url":
                self._copy_item_url(message.item_id)
                return
        except QueueError as exc:
            self._set_status(str(exc))
        self._render_queue()

    def _copy_item_url(self, item_id: str) -> None:
        item = self._ensure_queue().get(item_id)
        if item is None:
            return
        self.app.copy_to_clipboard(item.url)
        self._set_status(f"Copied URL: {item.url}")
        self.app.notify(f"Copied URL: {item.url}", title="Clipboard", timeout=3)

    def _confirm_plan_sync(self, plan, needs_fallback: bool) -> bool:
        decision: dict[str, bool] = {"ok": False}
        done = threading.Event()

        def _on_dismiss(result: bool | None) -> None:
            decision["ok"] = bool(result)
            done.set()

        self.app.call_from_thread(
            self.app.push_screen,
            ConfirmDownloadModal(plan, needs_fallback_confirm=needs_fallback),
            _on_dismiss,
        )
        done.wait()
        return decision["ok"]

    def _start_item(self, item_id: str) -> None:
        runner = self._ensure_queue()
        item = runner.get(item_id)
        if item is None:
            return
        if (
            item.plan.status == PlanStatus.NEEDS_CONFIRMATION
            and not item.request.auto
            and item.status == QueueItemStatus.PENDING
        ):

            def _after(confirmed: bool | None) -> None:
                if not confirmed:
                    self._set_status("Start cancelled.")
                    return
                current = runner.get(item_id)
                if current is None:
                    return
                current.plan.status = PlanStatus.READY
                try:
                    runner.start(item_id)
                except QueueError as exc:
                    self._set_status(str(exc))
                self._render_queue()

            self.app.push_screen(
                ConfirmDownloadModal(item.plan, needs_fallback_confirm=True),
                _after,
            )
            return
        if item.plan.status == PlanStatus.NEEDS_CONFIRMATION:
            item.plan.status = PlanStatus.READY
        runner.start(item_id)

    def _download_all(self) -> None:
        runner = self._ensure_queue()
        for item in runner.items():
            if (
                item.status == QueueItemStatus.PENDING
                and item.plan.status == PlanStatus.NEEDS_CONFIRMATION
            ):
                item.plan.status = PlanStatus.READY
        try:
            runner.start_all()
        except QueueError as exc:
            self._set_status(str(exc))
        self._render_queue()

    def _open_settings(self, item_id: str) -> None:
        runner = self._ensure_queue()
        item = runner.get(item_id)
        if item is None or item.status != QueueItemStatus.PENDING:
            self._set_status("Settings are only available for pending items.")
            return

        def _apply(updated: MediaRequest | None) -> None:
            if updated is None:
                return
            cfg = self.app.embi_config  # type: ignore[attr-defined]
            current = runner.get(item_id)
            if current is None:
                return
            plan = build_download_plan(updated, current.media, cfg)
            if plan.status == PlanStatus.INFEASIBLE:
                self._set_status("Updated plan is infeasible.")
                return
            try:
                runner.update_pending(item_id, request=updated, plan=plan)
            except QueueError as exc:
                self._set_status(str(exc))
                return
            self._set_status("Item settings updated.")
            self._render_queue()

        self.app.push_screen(
            ItemSettingsModal(item.request, title=item.media.title or item.url),
            _apply,
        )

    def _start_composer(self, *, enqueue: bool) -> None:
        if self._composer_busy:
            return
        try:
            request = self._build_request_from_inputs()
        except ValidationErrorDetail as exc:
            self._set_status(f"Error: {exc}")
            return
        self._set_composer_busy(True)
        self._set_status(f"Inspecting {request.url}...")
        self._run_composer(request=request, enqueue=enqueue)

    @work(thread=True)
    def _run_composer(self, *, request: MediaRequest, enqueue: bool) -> None:
        try:
            cfg = self.app.embi_config  # type: ignore[attr-defined]
            media = MediaInspector(cookies=cfg.download.cookies).inspect(request.url)
            plan = build_download_plan(request, media, cfg)

            self.app.call_from_thread(
                self.query_one("#dl-media-info", Static).update,
                format_download_media_summary(media, plan),
            )
            self.app.call_from_thread(
                self.query_one("#dl-plan-preview", Static).update,
                format_plan_summary(plan),
            )

            if plan.status == PlanStatus.INFEASIBLE:
                self.app.call_from_thread(self._set_status, "Plan infeasible.")
                return

            if not enqueue:
                self.app.call_from_thread(self._set_status, "Plan resolved (dry run).")
                return

            if plan.status == PlanStatus.NEEDS_CONFIRMATION and not request.auto:
                if not self._confirm_plan_sync(plan, True):
                    self.app.call_from_thread(self._set_status, "Add to queue cancelled.")
                    return
                plan.status = PlanStatus.READY

            try:
                self._ensure_queue().add(request=request, media=media, plan=plan)
            except QueueError as exc:
                self.app.call_from_thread(self._set_status, str(exc))
                return

            self.app.call_from_thread(self._set_status, f"Queued: {media.title or request.url}")
        except (ValidationErrorDetail, YtDlpError) as exc:
            self.app.call_from_thread(self._set_status, f"Error: {exc}")
        finally:
            self.app.call_from_thread(self._set_composer_busy, False)
