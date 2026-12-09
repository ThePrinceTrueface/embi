"""Interactive Textual TUI command."""

import typer

from embi.cli.presentation import render_error
from embi.config.manager import ConfigError, ConfigManager
from embi.tui.app import EmbiTuiApp
from embi.tui.terminal import relaunch_in_windows_terminal


def tui_command() -> None:
    """Launch the interactive Embi AI terminal user interface."""
    if relaunch_in_windows_terminal():
        return
    try:
        config = ConfigManager().load()
    except ConfigError as exc:
        render_error("Cannot start TUI: invalid configuration.", str(exc))
        raise typer.Exit(code=1) from exc

    EmbiTuiApp(config=config).run()
