"""System diagnostics tab view for the Embi AI TUI."""

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Static

from embi.diagnostics.doctor import DiagnosticReport, run_diagnostics


class DoctorView(Vertical):
    """Wrapper view around Embi AI diagnostics."""

    def compose(self) -> ComposeResult:
        with Horizontal(classes="panel"):
            yield Button("Run Diagnostics", variant="primary", id="doc-run-btn")
            yield Static("Press Run Diagnostics to check tools and AI setup.", id="doc-summary")
        yield DataTable(id="doc-table")

    def on_mount(self) -> None:
        table = self.query_one("#doc-table", DataTable)
        table.add_columns("Component", "Status", "Detail")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "doc-run-btn":
            self._execute_diagnostics()

    def _render_report(self, report: DiagnosticReport) -> None:
        table = self.query_one("#doc-table", DataTable)
        table.clear()
        for item in report.items:
            table.add_row(item.name, item.status, item.detail)
        summary = "All checks OK." if report.healthy else "Issues detected."
        self.query_one("#doc-summary", Static).update(summary)

    @work(thread=True)
    def _execute_diagnostics(self) -> None:
        self.app.call_from_thread(
            self.query_one("#doc-summary", Static).update,
            "Running diagnostics...",
        )
        cfg = self.app.embi_config  # type: ignore[attr-defined]
        report = run_diagnostics(cfg)
        self.app.call_from_thread(self._render_report, report)
