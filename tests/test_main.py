"""Unit tests for the CLI entry point."""

import os

import pytest

from embi import main as embi_main


def test_configure_frozen_path_prepends_meipass(monkeypatch: pytest.MonkeyPatch) -> None:
    """When frozen by PyInstaller, sys._MEIPASS must be prepended to PATH."""
    monkeypatch.setattr(embi_main.sys, "frozen", True, raising=False)
    monkeypatch.setattr(embi_main.sys, "_MEIPASS", "C:\\bundle\\_internal", raising=False)
    monkeypatch.setenv("PATH", "C:\\Windows\\System32")

    embi_main._configure_frozen_path()

    assert os.environ["PATH"].startswith(f"C:\\bundle\\_internal{os.pathsep}")
