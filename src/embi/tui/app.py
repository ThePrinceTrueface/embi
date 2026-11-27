"""Main Textual application for the Embi AI TUI."""

from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Horizontal
from textual.widgets import Footer, Label, TabbedContent, TabPane

from embi import APP_NAME, __version__
from embi.config.manager import ConfigManager
from embi.config.settings import EmbiConfig
from embi.tui.views.chat import ChatView
from embi.tui.views.config import ConfigView
from embi.tui.views.doctor import DoctorView
from embi.tui.views.download import DownloadView
from embi.tui.views.inspect import InspectView


class EmbiTuiApp(App[None]):
    """Sober, opencode-inspired TUI wrapper around Embi AI."""

    CSS_PATH = Path(__file__).parent / "styles.tcss"
    TITLE = f"{APP_NAME} {__version__}"
    BINDINGS = [
        ("1", "switch_tab('tab-download')", "Download"),
        ("2", "switch_tab('tab-inspect')", "Inspect"),
        ("3", "switch_tab('tab-chat')", "Chat"),
        ("4", "switch_tab('tab-config')", "Config"),
        ("5", "switch_tab('tab-doctor')", "Doctor"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, config: EmbiConfig | None = None) -> None:
        super().__init__()
        self.embi_config = config if config is not None else ConfigManager().load()

    def compose(self) -> ComposeResult:
        with Horizontal(id="top-bar"):
            yield Label(f"{APP_NAME}  v{__version__}", id="top-title")
            yield Label(self._format_ai_badge(self.embi_config), id="top-ai-badge")

        with TabbedContent(initial="tab-download", id="main-tabs"):
            with TabPane("Download", id="tab-download"):
                yield DownloadView(id="view-download")
            with TabPane("Inspect", id="tab-inspect"):
                yield InspectView(id="view-inspect")
            with TabPane("Chat", id="tab-chat"):
                yield ChatView(id="view-chat")
            with TabPane("Config", id="tab-config"):
                yield ConfigView(id="view-config")
            with TabPane("Doctor", id="tab-doctor"):
                yield DoctorView(id="view-doctor")

        yield Footer()

    @staticmethod
    def _format_ai_badge(config: EmbiConfig) -> str:
        if not config.ai.enabled:
            return "ai: disabled"
        provider = config.ai.provider or "unset"
        model = config.ai.model or "unset"
        return f"ai: {provider}/{model}"

    def action_switch_tab(self, tab_id: str) -> None:
        """Switch the active TabbedContent pane."""
        self.set_focus(None)
        tabs = self.query_one("#main-tabs", TabbedContent)
        tabs.active = tab_id

    def send_url_to_download(self, url: str) -> None:
        """Pre-fill the Download tab URL and switch to it."""
        self.query_one("#view-download", DownloadView).set_url(url)
        self.action_switch_tab("tab-download")

    def refresh_config(self, config: EmbiConfig) -> None:
        """Propagate an updated EmbiConfig across all TUI views."""
        self.embi_config = config
        self.query_one("#top-ai-badge", Label).update(self._format_ai_badge(config))
        self.query_one("#view-download", DownloadView).sync_from_config()
        self.query_one("#view-chat", ChatView).reset_session()
