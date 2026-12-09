"""Tests for OS clipboard integration used by the TUI."""

import pytest

from embi.config.settings import EmbiConfig
from embi.tui import clipboard
from embi.tui.app import EmbiTuiApp


def test_clipboard_noop_on_non_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clipboard, "_IS_WINDOWS", False)
    assert clipboard.get_clipboard_text() == ""
    assert clipboard.set_clipboard_text("hello") is False


def test_app_clipboard_prefers_os_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("embi.tui.app.get_clipboard_text", lambda: "https://youtu.be/abc")
    app = EmbiTuiApp(config=EmbiConfig(), show_splash=False)
    assert app.clipboard == "https://youtu.be/abc"


def test_app_clipboard_falls_back_to_internal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("embi.tui.app.get_clipboard_text", lambda: "")
    app = EmbiTuiApp(config=EmbiConfig(), show_splash=False)
    app._clipboard = "internal-value"
    assert app.clipboard == "internal-value"


def test_copy_to_clipboard_writes_os_clipboard(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[str] = []
    monkeypatch.setattr("embi.tui.app.set_clipboard_text", recorded.append)
    app = EmbiTuiApp(config=EmbiConfig(), show_splash=False)

    app.copy_to_clipboard("https://youtu.be/xyz")

    assert app._clipboard == "https://youtu.be/xyz"
    assert recorded == ["https://youtu.be/xyz"]
