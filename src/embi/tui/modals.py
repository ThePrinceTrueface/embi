"""Modal confirmation screens for the Embi AI TUI."""

from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Select, Static, Switch

from embi.config.settings import CollisionPolicy
from embi.execution.temp_files import format_size
from embi.planning.models import (
    DownloadPlan,
    MediaMode,
    MediaRequest,
    ThumbnailMode,
    normalize_thumbnail_format,
)
from embi.tui.choices import (
    AUDIO_FORMAT_OPTIONS,
    AUDIO_QUALITY_OPTIONS,
    FILENAME_STYLE_OPTIONS,
    LANGUAGE_OPTIONS,
    SUBTITLE_LANGUAGE_OPTIONS,
    THUMBNAIL_FORMAT_OPTIONS,
    VIDEO_CONTAINER_OPTIONS,
    VIDEO_QUALITY_OPTIONS,
    options_with_value,
)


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


class CollisionModal(ModalScreen[tuple[CollisionPolicy, bool]]):
    """Prompt the user when a finished download collides with an existing file."""

    BINDINGS = [("escape", "skip", "Skip")]

    def __init__(
        self,
        src_path: Path,
        existing_dest: Path,
        suggested_rename: Path,
    ) -> None:
        super().__init__()
        self.src_path = src_path
        self.existing_dest = existing_dest
        self.suggested_rename = suggested_rename

    @staticmethod
    def _safe_size(path: Path) -> str:
        try:
            return format_size(path.stat().st_size) if path.is_file() else "unknown"
        except OSError:
            return "unknown"

    def compose(self) -> ComposeResult:
        body = "\n".join(
            [
                f"File        : {self.existing_dest.name}",
                f"Destination : {self.existing_dest.parent}",
                f"Existing    : {self._safe_size(self.existing_dest)}",
                f"New file    : {self._safe_size(self.src_path)}",
                f"Rename to   : {self.suggested_rename.name}",
            ]
        )
        with Vertical(id="modal-box"):
            yield Label("File already exists", id="modal-title")
            yield Static(body, id="modal-body")
            with Horizontal(classes="switch-row", id="modal-collision-remember-row"):
                yield Switch(value=False, id="modal-collision-remember")
                yield Label(
                    "Remember this choice as default (don't ask again)",
                    classes="switch-label",
                )
            with Horizontal(id="modal-actions"):
                yield Button("Skip", id="modal-skip")
                yield Button("Overwrite", variant="error", id="modal-overwrite")
                yield Button(
                    "Rename (auto)",
                    variant="primary",
                    id="modal-rename",
                )

    def _remember(self) -> bool:
        return self.query_one("#modal-collision-remember", Switch).value

    def action_skip(self) -> None:
        self.dismiss((CollisionPolicy.SKIP, self._remember()))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "modal-overwrite":
            self.dismiss((CollisionPolicy.OVERWRITE, self._remember()))
        elif event.button.id == "modal-rename":
            self.dismiss((CollisionPolicy.RENAME, self._remember()))
        else:
            self.dismiss((CollisionPolicy.SKIP, self._remember()))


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
                                ("Subtitle only", MediaMode.SUBTITLE.value),
                                ("Thumbnail only", MediaMode.THUMBNAIL.value),
                            ],
                            value=req.mode.value,
                            allow_blank=False,
                            id="item-mode",
                        )
                    with Vertical(classes="col"):
                        yield Label("Video quality", classes="field-label")
                        yield Select(
                            options_with_value(VIDEO_QUALITY_OPTIONS, req.resolution),
                            value=req.resolution or "best-compatible",
                            allow_blank=False,
                            id="item-quality",
                        )
                    with Vertical(classes="col-last"):
                        yield Label("Video container", classes="field-label")
                        yield Select(
                            options_with_value(VIDEO_CONTAINER_OPTIONS, req.container),
                            value=req.container or "mp4",
                            allow_blank=False,
                            id="item-container",
                        )
                with Horizontal(classes="row"):
                    with Vertical(classes="col"):
                        yield Label("Audio quality", classes="field-label")
                        yield Select(
                            options_with_value(AUDIO_QUALITY_OPTIONS, req.audio_quality),
                            value=req.audio_quality or "192kbps",
                            allow_blank=False,
                            id="item-audio-quality",
                        )
                    with Vertical(classes="col"):
                        yield Label("Audio format", classes="field-label")
                        yield Select(
                            options_with_value(AUDIO_FORMAT_OPTIONS, req.audio_format),
                            value=req.audio_format or "m4a",
                            allow_blank=False,
                            id="item-audio-format",
                        )
                    with Vertical(classes="col-last"):
                        yield Label("Audio language", classes="field-label")
                        yield Select(
                            options_with_value(LANGUAGE_OPTIONS, req.audio_language),
                            value=req.audio_language or "original",
                            allow_blank=False,
                            id="item-lang",
                        )
                with Horizontal(classes="row"):
                    with Horizontal(classes="switch-row"):
                        yield Switch(
                            value=bool(req.fallback_language_enabled),
                            id="item-lang-fallback-enabled",
                        )
                        yield Label("Language fallback", classes="switch-label")
                    with Vertical(classes="col"):
                        yield Label("Fallback language", classes="field-label")
                        yield Select(
                            options_with_value(LANGUAGE_OPTIONS, req.fallback_language),
                            value=req.fallback_language or "original",
                            allow_blank=False,
                            id="item-lang-fallback",
                        )
                    with Vertical(classes="col"):
                        yield Label("Subtitle languages", classes="field-label")
                        sub_value = ",".join(req.subtitles.languages)
                        yield Select(
                            options_with_value(SUBTITLE_LANGUAGE_OPTIONS, sub_value),
                            value=sub_value,
                            allow_blank=False,
                            id="item-sub-langs",
                        )
                    with Vertical(classes="col-last"):
                        yield Label("Filename style", classes="field-label")
                        yield Select(
                            options_with_value(FILENAME_STYLE_OPTIONS, req.filename_style),
                            value=req.filename_style or "title",
                            allow_blank=False,
                            id="item-filename-style",
                        )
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
                    with Vertical(classes="col"):
                        yield Select(
                            options_with_value(THUMBNAIL_FORMAT_OPTIONS, req.thumbnail_format),
                            value=req.thumbnail_format or "original",
                            allow_blank=False,
                            id="item-thumb-format",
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
        mode = MediaMode(mode_val)
        sub_raw = str(self.query_one("#item-sub-langs", Select).value or "").strip()
        sub_langs = [part.strip() for part in sub_raw.split(",") if part.strip()]
        updated = self._request.model_copy(deep=True)
        updated.mode = mode
        updated.resolution = str(self.query_one("#item-quality", Select).value)
        updated.audio_quality = str(self.query_one("#item-audio-quality", Select).value)
        updated.container = str(self.query_one("#item-container", Select).value).lower()
        updated.audio_format = str(self.query_one("#item-audio-format", Select).value).lower()
        updated.audio_language = str(self.query_one("#item-lang", Select).value)
        updated.fallback_language_enabled = self.query_one(
            "#item-lang-fallback-enabled", Switch
        ).value
        updated.fallback_language = str(self.query_one("#item-lang-fallback", Select).value)
        updated.filename_style = str(self.query_one("#item-filename-style", Select).value)
        updated.thumbnail = (
            True if mode == MediaMode.THUMBNAIL else self.query_one("#item-thumbnail", Switch).value
        )
        updated.thumbnail_mode = (
            ThumbnailMode.SIDECAR
            if mode == MediaMode.THUMBNAIL
            else ThumbnailMode(str(self.query_one("#item-thumb-mode", Select).value))
        )
        updated.thumbnail_format = normalize_thumbnail_format(
            str(self.query_one("#item-thumb-format", Select).value)
        )
        updated.subtitles.enabled = (
            True if mode == MediaMode.SUBTITLE else self.query_one("#item-subtitles", Switch).value
        )
        updated.subtitles.languages = sub_langs
        updated.auto = self.query_one("#item-auto", Switch).value
        self.dismiss(updated)
