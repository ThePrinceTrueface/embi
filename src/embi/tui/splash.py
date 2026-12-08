"""Animated startup splash screen for the Embi AI TUI."""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Center, Middle, Vertical
from textual.screen import Screen
from textual.widgets import Button, Static

from embi import __version__

_EMBI_BITMAP: tuple[str, ...] = (
    "1111  10001  1110   111",
    "1000  11011  1001   010",
    "1110  10101  1110   010",
    "1000  10001  1001   010",
    "1111  10001  1110   111",
)

# Red gradient palette from bright crimson-red at top to deep burgundy at bottom.
_RED_GRADIENT: tuple[tuple[str, ...], ...] = (
    ("#ff4d6d", "#ff3355", "#ff1a40", "#ff0033"),
    ("#ff1a40", "#ff0033", "#e6002e", "#cc0029"),
    ("#e6002e", "#cc0029", "#b30024", "#99001f"),
    ("#b30024", "#99001f", "#80001a", "#730017"),
    ("#80001a", "#730017", "#660014", "#520010"),
)


def build_embi_logo() -> Text:
    """Render the EMBI block-square logo with a multi-stop red gradient."""
    logo = Text()
    for row_idx, row in enumerate(_EMBI_BITMAP):
        palette = _RED_GRADIENT[row_idx % len(_RED_GRADIENT)]
        row_len = max(1, len(row))
        for col_idx, cell in enumerate(row):
            if cell == "1":
                stop = min(len(palette) - 1, (col_idx * len(palette)) // row_len)
                logo.append("██", style=palette[stop])
            else:
                logo.append("  ")
        if row_idx < len(_EMBI_BITMAP) - 1:
            logo.append("\n")
    return logo


class SplashScreen(Screen[None]):
    """Startup splash screen displaying the EMBI red-gradient block logo and start button."""

    BINDINGS = [("enter", "enter_app", "Open Embi")]

    def compose(self) -> ComposeResult:
        with Center(id="splash-center"), Middle(id="splash-middle"), Vertical(id="splash-box"):
            yield Static(build_embi_logo(), id="splash-logo")
            yield Static(
                f"Embi AI v{__version__} — Deterministic media downloader & AI planner",
                id="splash-tagline",
            )
            yield Static(
                "Smart video, audio & subtitle resolution with local keyring security.",
                id="splash-subtitle",
            )
            yield Button("Open Embi", id="splash-start-btn", variant="error")
            yield Static("Press Enter or click to continue", id="splash-hint")

    def on_mount(self) -> None:
        self.query_one("#splash-start-btn", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "splash-start-btn":
            self.action_enter_app()

    def action_enter_app(self) -> None:
        if self.is_mounted:
            self.dismiss(None)
