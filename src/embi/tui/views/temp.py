"""Temporary download files cleanup tab view for the Embi AI TUI."""

from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Static

from embi.execution.temp_files import (
    clear_temp_download_dir,
    format_size,
    get_temp_download_dir,
    list_temp_files,
)


class TempView(Vertical):
    """View for inspecting and clearing leftover Embi temporary download files."""

    def __init__(
        self,
        *,
        temp_dir: Path | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self._temp_dir = temp_dir

    @property
    def active_temp_dir(self) -> Path:
        """Return the temporary download directory managed by this view."""
        return self._temp_dir if self._temp_dir is not None else get_temp_download_dir()

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel"):
            yield Static(f"Temp folder: {self.active_temp_dir}", id="temp-path")
            with Horizontal(id="temp-actions"):
                yield Button("Refresh", variant="default", id="temp-refresh-btn")
                yield Button("Clear Temp Files", variant="error", id="temp-clear-btn")
                yield Static("Scanning temporary folder...", id="temp-summary")
        yield DataTable(id="temp-table")

    def on_mount(self) -> None:
        table = self.query_one("#temp-table", DataTable)
        table.add_columns("File", "Size")
        self.refresh_entries()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "temp-refresh-btn":
            self.refresh_entries()
        elif event.button.id == "temp-clear-btn":
            self._clear_entries()

    def refresh_entries(self) -> None:
        """Scan the temporary download folder and refresh the table and summary."""
        target_dir = self.active_temp_dir
        self.query_one("#temp-path", Static).update(f"Temp folder: {target_dir}")
        entries = list_temp_files(target_dir)
        table = self.query_one("#temp-table", DataTable)
        table.clear()
        for entry in entries:
            table.add_row(entry.relative_path, format_size(entry.size_bytes))

        total_bytes = sum(entry.size_bytes for entry in entries)
        clear_btn = self.query_one("#temp-clear-btn", Button)
        clear_btn.disabled = len(entries) == 0

        if not entries:
            self.query_one("#temp-summary", Static).update("Temp folder is clean (0 files).")
        else:
            self.query_one("#temp-summary", Static).update(
                f"{len(entries)} file(s) — {format_size(total_bytes)}"
            )

    def _clear_entries(self) -> None:
        removed, freed = clear_temp_download_dir(self.active_temp_dir)
        self.refresh_entries()
        if removed > 0:
            self.query_one("#temp-summary", Static).update(
                f"Deleted {removed} file(s), freed {format_size(freed)}."
            )
