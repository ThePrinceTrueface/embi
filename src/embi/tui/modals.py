"""Modal confirmation screens for the Embi AI TUI."""

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static

from embi.planning.models import DownloadPlan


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
        lines.append(f"Audio fmt   : {plan.audio_format_id} ({plan.audio_format or 'auto'})")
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
