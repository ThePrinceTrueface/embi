"""Download (Video & Audio) tab view for the Embi AI TUI."""

import threading

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Label, ProgressBar, Select, Static, Switch

from embi.cli.arguments import build_media_request
from embi.cli.presentation import format_download_media_summary
from embi.execution.executor import DownloadExecutor
from embi.execution.process import validate_binary
from embi.execution.ytdlp_adapter import YtDlpError
from embi.media.inspector import MediaInspector
from embi.planning.models import DownloadPlan, MediaMode, PlanStatus, ThumbnailMode
from embi.planning.planner import build_download_plan
from embi.planning.validation import ValidationErrorDetail, validate_media_url
from embi.tui.modals import ConfirmDownloadModal, format_plan_summary


class DownloadView(VerticalScroll):
    """Wrapper view around Embi's deterministic download & audio pipeline."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._cancel_event: threading.Event | None = None
        self._busy = False

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel"):
            yield Label("Media URL", classes="field-label")
            yield Input(placeholder="https://youtube.com/watch?v=...", id="dl-url")

            with Horizontal(classes="row"):
                with Vertical(classes="col"):
                    yield Label("Mode", classes="field-label")
                    yield Select(
                        [("Video", MediaMode.VIDEO.value), ("Audio only", MediaMode.AUDIO.value)],
                        value=MediaMode.VIDEO.value,
                        allow_blank=False,
                        id="dl-mode",
                    )
                with Vertical(classes="col"):
                    yield Label(
                        "Quality (e.g. best-compatible, 1080p, 720p)", classes="field-label"
                    )
                    yield Input(placeholder="config default", id="dl-quality")
                with Vertical(classes="col-last"):
                    yield Label("Container / Audio format", classes="field-label")
                    yield Input(placeholder="mp4 / m4a (default)", id="dl-format")

            with Horizontal(classes="row"):
                with Vertical(classes="col"):
                    yield Label("Audio language", classes="field-label")
                    yield Input(placeholder="original / fr / en", id="dl-lang")
                with Vertical(classes="col"):
                    yield Label("Subtitle languages", classes="field-label")
                    yield Input(placeholder="fr,en (optional)", id="dl-sub-langs")
                with Vertical(classes="col-last"):
                    yield Label("Output filename (-o, optional)", classes="field-label")
                    yield Input(placeholder="Leave blank for config style", id="dl-output-name")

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
                with Horizontal(classes="switch-row"):
                    yield Switch(value=False, id="dl-subtitles")
                    yield Label("Subtitles", classes="switch-label")
                with Horizontal(classes="switch-row"):
                    yield Switch(value=False, id="dl-auto")
                    yield Label("Auto", classes="switch-label")

            with Horizontal(classes="row"):
                yield Button("Plan", id="dl-plan-btn")
                yield Button("Download", variant="primary", id="dl-start-btn")
                yield Button("Cancel", variant="error", id="dl-cancel-btn", disabled=True)

        with Vertical(classes="panel"):
            yield Label("Plan & Progress", classes="section-title")
            yield Static("", id="dl-media-info", classes="status-line")
            yield ProgressBar(total=100, show_eta=False, id="dl-progress")
            yield Static("Ready.", id="dl-status", classes="status-line")
            yield Static("", id="dl-plan-preview")

    def on_mount(self) -> None:
        self.sync_from_config()

    def sync_from_config(self) -> None:
        """Populate default switches and placeholders from the active EmbiConfig."""
        cfg = self.app.embi_config  # type: ignore[attr-defined]
        self.query_one("#dl-quality", Input).placeholder = f"default: {cfg.download.quality}"
        self.query_one(
            "#dl-format", Input
        ).placeholder = f"default: {cfg.download.container} / {cfg.download.audio_format}"
        self.query_one("#dl-lang", Input).placeholder = f"default: {cfg.download.audio_language}"
        sub_default = ",".join(cfg.subtitles.languages) or "none"
        self.query_one("#dl-sub-langs", Input).placeholder = f"default: {sub_default}"
        self.query_one(
            "#dl-output-name", Input
        ).placeholder = f"default style: {cfg.output.filename_style.value}"
        self.query_one("#dl-thumbnail", Switch).value = cfg.download.thumbnail
        self.query_one("#dl-thumb-mode", Select).value = cfg.download.thumbnail_mode.value
        self.query_one("#dl-subtitles", Switch).value = cfg.subtitles.enabled

    def set_url(self, url: str) -> None:
        """Pre-fill the URL input field."""
        self.query_one("#dl-url", Input).value = url

    def _set_status(self, message: str) -> None:
        self.query_one("#dl-status", Static).update(message)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.query_one("#dl-plan-btn", Button).disabled = busy
        self.query_one("#dl-start-btn", Button).disabled = busy
        self.query_one("#dl-cancel-btn", Button).disabled = not busy

    def _build_request_from_inputs(self):
        cfg = self.app.embi_config  # type: ignore[attr-defined]
        raw_url = self.query_one("#dl-url", Input).value.strip()
        validated_url = validate_media_url(raw_url)
        mode_val = str(self.query_one("#dl-mode", Select).value)
        audio_only = mode_val == MediaMode.AUDIO.value

        quality = self.query_one("#dl-quality", Input).value.strip() or None
        fmt = self.query_one("#dl-format", Input).value.strip() or None
        lang = self.query_one("#dl-lang", Input).value.strip() or None
        sub_langs_raw = self.query_one("#dl-sub-langs", Input).value.strip()
        sub_langs = [p.strip() for p in sub_langs_raw.split(",") if p.strip()] or None
        out_name = self.query_one("#dl-output-name", Input).value.strip() or None

        thumb = self.query_one("#dl-thumbnail", Switch).value
        thumb_mode = ThumbnailMode(str(self.query_one("#dl-thumb-mode", Select).value))
        subs = self.query_one("#dl-subtitles", Switch).value
        auto = self.query_one("#dl-auto", Switch).value

        return build_media_request(
            url=validated_url,
            config=cfg,
            audio_language=lang or ("original" if audio_only else None),
            video_format=None if audio_only else fmt,
            audio_format=fmt if audio_only else None,
            audio_only=audio_only,
            quality=quality,
            thumbnail=thumb,
            thumbnail_mode=thumb_mode,
            subtitles=subs,
            subtitle_languages=sub_langs,
            output_filename=out_name,
            auto=auto,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "dl-plan-btn":
            self._run_acquisition(execute=False)
        elif event.button.id == "dl-start-btn":
            self._run_acquisition(execute=True)
        elif event.button.id == "dl-cancel-btn" and self._cancel_event is not None:
            self._cancel_event.set()
            self._set_status("Cancelling download...")

    def _confirm_plan_sync(self, plan: DownloadPlan, needs_fallback: bool) -> bool:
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

    @work(thread=True)
    def _run_acquisition(self, *, execute: bool) -> None:
        if self._busy:
            return
        self.app.call_from_thread(self._set_busy, True)
        self.app.call_from_thread(self.query_one("#dl-progress", ProgressBar).update, progress=0)
        self._cancel_event = threading.Event()

        try:
            request = self._build_request_from_inputs()
            cfg = self.app.embi_config  # type: ignore[attr-defined]
            self.app.call_from_thread(self._set_status, f"Inspecting {request.url}...")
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

            if not execute:
                self.app.call_from_thread(self._set_status, "Plan resolved (dry run).")
                return

            if plan.status == PlanStatus.NEEDS_CONFIRMATION and not request.auto:
                if not self._confirm_plan_sync(plan, True):
                    self.app.call_from_thread(self._set_status, "Download cancelled.")
                    return
                plan.status = PlanStatus.READY

            def _on_progress(status: dict[str, object]) -> None:
                if status.get("status") == "downloading":
                    total = status.get("total_bytes") or status.get("total_bytes_estimate")
                    downloaded = status.get("downloaded_bytes") or 0
                    if isinstance(total, (int, float)) and total > 0:
                        pct = min(100.0, float(downloaded) / float(total) * 100.0)
                        self.app.call_from_thread(
                            self.query_one("#dl-progress", ProgressBar).update,
                            progress=pct,
                        )
                        self.app.call_from_thread(
                            self.query_one("#dl-media-info", Static).update,
                            format_download_media_summary(
                                media,
                                plan,
                                downloaded_bytes=float(downloaded)
                                if isinstance(downloaded, (int, float))
                                else 0.0,
                                total_bytes=float(total),
                            ),
                        )
                elif status.get("status") == "finished":
                    self.app.call_from_thread(
                        self.query_one("#dl-progress", ProgressBar).update,
                        progress=100,
                    )

            self.app.call_from_thread(self._set_status, "Downloading...")
            ffmpeg_ok = validate_binary("ffmpeg", cfg.tools.ffmpeg_path).available
            result = DownloadExecutor(cookies=cfg.download.cookies).execute(
                plan,
                media,
                ffmpeg_available=ffmpeg_ok,
                progress_callback=_on_progress,
                cancel_event=self._cancel_event,
                filename_style=cfg.output.filename_style,
                filename_template=cfg.output.filename_template,
            )

            if result.cancelled:
                self.app.call_from_thread(self._set_status, "Download cancelled.")
            elif result.success:
                files = ", ".join(result.output_files) if result.output_files else "saved"
                self.app.call_from_thread(self._set_status, f"Complete: {files}")
            else:
                self.app.call_from_thread(
                    self._set_status,
                    f"Failed: {result.error_message or 'Unknown error'}",
                )
        except (ValidationErrorDetail, YtDlpError) as exc:
            self.app.call_from_thread(self._set_status, f"Error: {exc}")
        finally:
            self._cancel_event = None
            self.app.call_from_thread(self._set_busy, False)
