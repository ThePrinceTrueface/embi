"""Modal confirmation screens for the Embi AI TUI."""

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static, Switch

from embi.planning.models import DownloadPlan, MediaMode, MediaRequest, ThumbnailMode


def format_plan_summary(plan: DownloadPlan) -> str:
    """Format a deterministic DownloadPlan into a compact, readable summary."""
    lines = [
        f"Mode        : {plan.media_type.value}",
        f"Status      : {plan.status.value} ({plan.resolution_level.value})",
        f"Output dir  : {plan.output_dir}",
    ]
    if plan.output_filename:
        lines.append(f"Filename    : {plan.output_filename}")
    if plan.video_format_id:
        lines.append(f"Video fmt   : {plan.video_format_id} ({plan.container or 'auto'})")
    if plan.audio_format_id:
        qual = f", {plan.audio_quality}" if plan.audio_quality else ""
        lines.append(f"Audio fmt   : {plan.audio_format_id} ({plan.audio_format or 'auto'}{qual})")
    if plan.thumbnail:
        lines.append(f"Thumbnail   : {plan.thumbnail_mode.value}")
    if plan.subtitle_languages:
        lines.append(f"Subtitles   : {', '.join(plan.subtitle_languages)}")
    if plan.warnings:
        lines.append("")
        lines.extend(f"! {warning}" for warning in plan.warnings)
    return "\n".join(lines)


class ConfirmDownloadModal(ModalScreen[bool]):
    """Confirm execution of a resolved DownloadPlan."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, plan: DownloadPlan, *, needs_fallback_confirm: bool = False) -> None:
        super().__init__()
        self.plan = plan
        self.needs_fallback_confirm = needs_fallback_confirm

    def compose(self) -> ComposeResult:
        title = (
            "Accept fallback download plan?"
            if self.needs_fallback_confirm
            else "Execute download plan?"
        )
        with Vertical(id="modal-box"):
            yield Label(title, id="modal-title")
            yield Static(format_plan_summary(self.plan), id="modal-body")
            with Horizontal(id="modal-actions"):
                yield Button("Cancel", id="modal-cancel")
                yield Button("Confirm", variant="primary", id="modal-confirm")

    def action_cancel(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "modal-confirm")


class ConfirmResetModal(ModalScreen[bool]):
    """Confirm resetting Embi configuration to factory defaults."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-box"):
            yield Label("Reset configuration to defaults?", id="modal-title")
            yield Static(
                "This overwrites your saved config.toml with factory default values.",
                id="modal-body",
            )
            with Horizontal(id="modal-actions"):
                yield Button("Cancel", id="modal-cancel")
                yield Button("Reset", variant="error", id="modal-confirm")

    def action_cancel(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "modal-confirm")


class ItemSettingsModal(ModalScreen[MediaRequest | None]):
    """Edit per-item download preferences for a PENDING queue entry."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, request: MediaRequest, *, title: str | None = None) -> None:
        super().__init__()
        self._request = request.model_copy(deep=True)
        self._title = (title or "").strip() or request.url

    def compose(self) -> ComposeResult:
        req = self._request
        with Vertical(id="modal-box", classes="item-settings-modal"):
            yield Label("Item download settings", id="modal-title")
            with VerticalScroll(id="modal-settings-body"):
                yield Label(self._title, classes="field-label")
                with Horizontal(classes="row"):
                    with Vertical(classes="col"):
                        yield Label("Mode", classes="field-label")
                        yield Select(
                            [
                                ("Video", MediaMode.VIDEO.value),
                                ("Audio only", MediaMode.AUDIO.value),
                            ],
                            value=req.mode.value,
                            allow_blank=False,
                            id="item-mode",
                        )
                    with Vertical(classes="col"):
                        yield Label("Video quality", classes="field-label")
                        yield Input(value=req.resolution or "", id="item-quality")
                    with Vertical(classes="col-last"):
                        yield Label("Video container", classes="field-label")
                        yield Input(
                            value=req.container or "",
                            placeholder="mp4",
                            id="item-container",
                        )
                with Horizontal(classes="row"):
                    with Vertical(classes="col"):
                        yield Label("Audio quality", classes="field-label")
                        yield Input(
                            value=req.audio_quality or "",
                            placeholder="192kbps",
                            id="item-audio-quality",
                        )
                    with Vertical(classes="col"):
                        yield Label("Audio format", classes="field-label")
                        yield Input(
                            value=req.audio_format or "",
                            placeholder="m4a",
                            id="item-audio-format",
                        )
                    with Vertical(classes="col-last"):
                        yield Label("Audio language", classes="field-label")
                        yield Input(value=req.audio_language or "", id="item-lang")
                with Horizontal(classes="row"):
                    with Vertical(classes="col"):
                        yield Label("Subtitle languages", classes="field-label")
                        yield Input(
                            value=",".join(req.subtitles.languages),
                            id="item-sub-langs",
                        )
                    with Vertical(classes="col-last"):
                        yield Label("Output filename", classes="field-label")
                        yield Input(value=req.output_filename or "", id="item-output-name")
                with Horizontal(classes="row"):
                    with Horizontal(classes="switch-row"):
                        yield Switch(value=req.thumbnail, id="item-thumbnail")
                        yield Label("Thumbnail", classes="switch-label")
                    with Vertical(classes="col"):
                        yield Select(
                            [
                                ("embed", ThumbnailMode.EMBED.value),
                                ("sidecar", ThumbnailMode.SIDECAR.value),
                                ("both", ThumbnailMode.BOTH.value),
                            ],
                            value=req.thumbnail_mode.value,
                            allow_blank=False,
                            id="item-thumb-mode",
                        )
                    with Horizontal(classes="switch-row"):
                        yield Switch(value=req.subtitles.enabled, id="item-subtitles")
                        yield Label("Subtitles", classes="switch-label")
                    with Horizontal(classes="switch-row"):
                        yield Switch(value=req.auto, id="item-auto")
                        yield Label("Auto", classes="switch-label")
            with Horizontal(id="modal-actions"):
                yield Button("Cancel", id="modal-cancel")
                yield Button("Apply", variant="primary", id="modal-confirm")

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "modal-confirm":
            self.dismiss(None)
            return
        mode_val = str(self.query_one("#item-mode", Select).value)
        audio_only = mode_val == MediaMode.AUDIO.value
        sub_raw = self.query_one("#item-sub-langs", Input).value.strip()
        sub_langs = [part.strip() for part in sub_raw.split(",") if part.strip()]
        updated = self._request.model_copy(deep=True)
        updated.mode = MediaMode.AUDIO if audio_only else MediaMode.VIDEO
        updated.resolution = self.query_one("#item-quality", Input).value.strip() or None
        updated.audio_quality = self.query_one("#item-audio-quality", Input).value.strip() or None
        updated.container = self.query_one("#item-container", Input).value.strip().lower() or None
        updated.audio_format = (
            self.query_one("#item-audio-format", Input).value.strip().lower() or None
        )
        updated.audio_language = self.query_one("#item-lang", Input).value.strip() or None
        updated.output_filename = self.query_one("#item-output-name", Input).value.strip() or None
        updated.thumbnail = self.query_one("#item-thumbnail", Switch).value
        updated.thumbnail_mode = ThumbnailMode(
            str(self.query_one("#item-thumb-mode", Select).value)
        )
        updated.subtitles.enabled = self.query_one("#item-subtitles", Switch).value
        updated.subtitles.languages = sub_langs
        updated.auto = self.query_one("#item-auto", Switch).value
        self.dismiss(updated)
