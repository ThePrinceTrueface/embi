"""Typer CLI application definition for Embi AI."""

import platform

import typer

from embi import APP_NAME, __version__
from embi.cli.commands.config import config_app
from embi.cli.commands.media import (
    ask_command,
    audio_command,
    chat_command,
    download_command,
    inspect_command,
    subtitles_command,
    thumbnail_command,
)
from embi.cli.commands.system import doctor_command, setup_command
from embi.cli.commands.tui import tui_command
from embi.cli.presentation import console, render_header, render_status
from embi.config.manager import ConfigError, ConfigManager
from embi.config.settings import DefaultEntrypoint, EmbiConfig

app = typer.Typer(
    name="embi",
    help="Intelligent media acquisition CLI and media-processing orchestrator.",
    no_args_is_help=False,
    add_completion=False,
)

app.add_typer(config_app, name="config")
app.command(name="download")(download_command)
app.command(name="audio")(audio_command)
app.command(name="subtitles")(subtitles_command)
app.command(name="thumbnail")(thumbnail_command)
app.command(name="inspect")(inspect_command)
app.command(name="ask")(ask_command)
app.command(name="chat")(chat_command)
app.command(name="setup")(setup_command)
app.command(name="doctor")(doctor_command)
app.command(name="tui")(tui_command)


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"{APP_NAME} {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show the Embi AI version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """Embi AI — Intelligent media acquisition and processing orchestrator."""
    if ctx.invoked_subcommand is not None:
        return

    try:
        config = ConfigManager().load()
    except ConfigError:
        config = EmbiConfig()

    entrypoint = config.interaction.default_entrypoint
    if entrypoint == DefaultEntrypoint.TUI:
        tui_command()
        return
    if entrypoint == DefaultEntrypoint.CHAT:
        chat_command(prompt=None, non_interactive=False, auto=False, ignore_cookies=False)
        return
    console.print(ctx.get_help())


@app.command()
def version() -> None:
    """Display Embi AI and runtime version information."""
    render_header(APP_NAME)
    render_status("INFO", f"Version: {__version__}")
    console.print(f"[muted]Python: {platform.python_version()}[/muted]")


@app.command(name="help")
def help_command(ctx: typer.Context) -> None:
    """Show this help message and exit."""
    if ctx.parent is not None:
        console.print(ctx.parent.get_help())
    else:
        console.print(ctx.get_help())
