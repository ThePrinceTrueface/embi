"""Windows terminal integration for the interactive TUI.

Legacy consoles (conhost) do not render truecolor reliably and mishandle
clipboard paste, which breaks Textual styling and pasting URLs. Windows
Terminal handles both, so the TUI relaunches itself inside it when needed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

_RELAUNCH_ENV = "EMBI_TUI_WT_RELAUNCH"


def _find_windows_terminal() -> str | None:
    """Return the path to Windows Terminal (wt.exe), if available."""
    found = shutil.which("wt.exe")
    if found:
        return found
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        candidate = Path(local_app_data) / "Microsoft" / "WindowsApps" / "wt.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _self_command() -> list[str]:
    """Return the command that re-runs the TUI entry point."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "tui"]
    return [sys.executable, "-m", "embi.main", "tui"]


def relaunch_in_windows_terminal() -> bool:
    """Relaunch the TUI inside Windows Terminal when running in a legacy console.

    Returns True when a new Windows Terminal process was started; the caller
    must then exit the current (legacy console) process.
    """
    if os.name != "nt":
        return False
    if os.environ.get("WT_SESSION") or os.environ.get(_RELAUNCH_ENV):
        return False
    if not sys.stdout.isatty():
        return False

    wt = _find_windows_terminal()
    if wt is None:
        return False

    env = os.environ.copy()
    env[_RELAUNCH_ENV] = "1"
    try:
        subprocess.Popen([wt, *_self_command()], env=env, close_fds=True)
    except OSError:
        return False
    return True
