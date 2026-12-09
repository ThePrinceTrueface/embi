"""Tests for Windows Terminal relaunch used by the interactive TUI."""

import os
from unittest.mock import patch

import pytest

from embi.tui import terminal


@pytest.fixture(autouse=True)
def _clear_relaunch_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WT_SESSION", raising=False)
    monkeypatch.delenv(terminal._RELAUNCH_ENV, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)


def test_no_relaunch_on_non_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "name", "posix")
    with patch("subprocess.Popen") as popen:
        assert terminal.relaunch_in_windows_terminal() is False
        popen.assert_not_called()


def test_no_relaunch_inside_windows_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setenv("WT_SESSION", "some-session")
    with (
        patch("shutil.which", return_value="C:/wt.exe"),
        patch("subprocess.Popen") as popen,
    ):
        assert terminal.relaunch_in_windows_terminal() is False
        popen.assert_not_called()


def test_no_relaunch_when_guard_env_present(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setenv(terminal._RELAUNCH_ENV, "1")
    with (
        patch("shutil.which", return_value="C:/wt.exe"),
        patch("subprocess.Popen") as popen,
    ):
        assert terminal.relaunch_in_windows_terminal() is False
        popen.assert_not_called()


def test_no_relaunch_when_not_a_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr("sys.stdout.isatty", lambda: False)
    with (
        patch("shutil.which", return_value="C:/wt.exe"),
        patch("subprocess.Popen") as popen,
    ):
        assert terminal.relaunch_in_windows_terminal() is False
        popen.assert_not_called()


def test_no_relaunch_when_windows_terminal_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    with (
        patch("shutil.which", return_value=None),
        patch("subprocess.Popen") as popen,
    ):
        assert terminal.relaunch_in_windows_terminal() is False
        popen.assert_not_called()


def test_relaunch_starts_windows_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(terminal.sys, "frozen", False, raising=False)
    with (
        patch("shutil.which", return_value="C:/wt.exe"),
        patch("subprocess.Popen") as popen,
    ):
        assert terminal.relaunch_in_windows_terminal() is True

    args, kwargs = popen.call_args
    command = args[0]
    assert command[0] == "C:/wt.exe"
    assert command[-1] == "tui"
    assert kwargs["env"][terminal._RELAUNCH_ENV] == "1"
