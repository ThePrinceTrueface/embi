"""Main Textual application for the Embi AI TUI."""

import os
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Horizontal
from textual.widgets import Footer, Label, TabbedContent, TabPane

from embi import APP_NAME, __version__
from embi.config.manager import ConfigManager
from embi.config.settings import EmbiConfig
from embi.execution.temp_files import (
    clear_temp_download_dir,
    format_size,
    get_temp_download_dir,
)
from embi.tui.clipboard import get_clipboard_text, set_clipboard_text
from embi.tui.splash import SplashScreen
from embi.tui.views.chat import ChatView
from embi.tui.views.config import ConfigView
from embi.tui.views.doctor import DoctorView
from embi.tui.views.download import DownloadView
from embi.tui.views.inspect import InspectView
from embi.tui.views.temp import TempView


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
        ("6", "switch_tab('tab-temp')", "Temp"),
        ("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        config: EmbiConfig | None = None,
        show_splash: bool | None = None,
        *,
        temp_dir: Path | None = None,
        auto_clean_temp: bool | None = None,
        queue_cache_path: Path | None = None,
        persist_queue: bool | None = None,
    ) -> None:
        super().__init__()
        self.embi_config = config if config is not None else ConfigManager().load()
        in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
        self._show_splash = not in_pytest if show_splash is None else show_splash
        self._temp_dir = temp_dir
        self._auto_clean_temp = not in_pytest if auto_clean_temp is None else auto_clean_temp
        self._queue_cache_path = queue_cache_path
        if persist_queue is None:
            self._persist_queue = queue_cache_path is not None or not in_pytest
        else:
            self._persist_queue = persist_queue
        self._startup_cleanup_result: tuple[int, int] = (0, 0)

    @property
    def clipboard(self) -> str:
        """Prefer the OS clipboard so Ctrl+V pastes text copied elsewhere."""
        os_text = get_clipboard_text()
        return os_text if os_text else self._clipboard

    def copy_to_clipboard(self, text: str) -> None:
        """Copy text to the OS clipboard in addition to the internal one."""
        super().copy_to_clipboard(text)
        set_clipboard_text(text)

    def on_mount(self) -> None:
        """Clean up previous-session temp files and show startup splash if enabled."""
        if self._auto_clean_temp:
            self._cleanup_previous_session_temp_files()

        if self._show_splash:
            self.push_screen(
                SplashScreen(),
                callback=lambda _: self._show_startup_cleanup_toast(),
            )
        else:
            self._show_startup_cleanup_toast()

    def _cleanup_previous_session_temp_files(self) -> None:
        target_dir = self._temp_dir if self._temp_dir is not None else get_temp_download_dir()
        removed, freed = clear_temp_download_dir(target_dir)
        self._startup_cleanup_result = (removed, freed)
        if removed > 0:
            self.query_one("#view-temp", TempView).refresh_entries()

    def _show_startup_cleanup_toast(self) -> None:
        removed, freed = self._startup_cleanup_result
        if removed <= 0:
            return
        self._startup_cleanup_result = (0, 0)
        self.notify(
            f"Cleaned {removed} temporary file(s) from previous session ({format_size(freed)}).",
            title="Temp cleanup",
            timeout=5,
        )

    def compose(self) -> ComposeResult:
        with Horizontal(id="top-bar"):
            yield Label(f"{APP_NAME}  v{__version__}", id="top-title")
            yield Label(self._format_ai_badge(self.embi_config), id="top-ai-badge")

        with TabbedContent(initial="tab-download", id="main-tabs"):
            with TabPane("Download", id="tab-download"):
                yield DownloadView(
                    queue_cache_path=self._queue_cache_path,
                    persist_queue=self._persist_queue,
                    id="view-download",
                )
            with TabPane("Inspect", id="tab-inspect"):
                yield InspectView(id="view-inspect")
            with TabPane("Chat", id="tab-chat"):
                yield ChatView(id="view-chat")
            with TabPane("Config", id="tab-config"):
                yield ConfigView(id="view-config")
            with TabPane("Doctor", id="tab-doctor"):
                yield DoctorView(id="view-doctor")
            with TabPane("Temp", id="tab-temp"):
                yield TempView(temp_dir=self._temp_dir, id="view-temp")

        yield Footer()

    @staticmethod
    def _format_ai_badge(config: EmbiConfig) -> str:
        if not config.ai.enabled:
            return "ai: disabled"
        provider = config.ai.provider or "unset"
        model = config.ai.model or "unset"
        return f"ai: {provider}/{model}"

    def on_tabbed_content_tab_activated(
        self,
        event: TabbedContent.TabActivated,
    ) -> None:
        """Refresh temp file listing whenever the user opens the Temp tab."""
        if event.pane.id == "tab-temp":
            self.query_one("#view-temp", TempView).refresh_entries()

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
