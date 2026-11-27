"""Configuration subcommands: show, edit, reset."""

import typer

from embi import APP_NAME
from embi.cli.presentation import (
    console,
    render_error,
    render_header,
    render_key_value_table,
    render_status,
    render_success,
)
from embi.config.manager import ConfigError, ConfigManager

config_app = typer.Typer(
    name="config",
    help="Inspect, edit, or reset Embi AI configuration.",
    no_args_is_help=True,
)


@config_app.command("show")
def config_show() -> None:
    """Display the active Embi AI configuration."""
    manager = ConfigManager()
    try:
        cfg = manager.load()
    except ConfigError as exc:
        render_error("Configuration load failed.", str(exc))
        raise typer.Exit(code=1) from exc

    render_header(APP_NAME, f"Configuration ({manager.config_path})")
    if not manager.exists():
        render_status("INFO", "No config file on disk yet; showing built-in defaults.")

    data = cfg.model_dump(mode="json")
    for section, values in data.items():
        rows = [(key, str(val)) for key, val in values.items()]
        render_key_value_table(f"[{section}]", rows)
        console.print()


@config_app.command("edit")
def config_edit() -> None:
    """Open the configuration file in the default system editor."""
    manager = ConfigManager()
    path = manager.ensure_exists()
    render_status("INFO", f"Opening configuration file: {path}")
    exit_code = typer.launch(str(path))
    if exit_code != 0:
        render_error(f"Could not launch editor for '{path}' (exit code {exit_code}).")
        raise typer.Exit(code=1)


@config_app.command("reset")
def config_reset(
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Reset configuration without prompting for confirmation.",
    ),
) -> None:
    """Reset the configuration file to built-in defaults."""
    manager = ConfigManager()
    if manager.exists() and not yes:
        confirmed = typer.confirm(
            f"Overwrite existing configuration at '{manager.config_path}' with defaults?",
            default=False,
        )
        if not confirmed:
            render_status("CANCELLED", "Configuration reset aborted.")
            raise typer.Exit(code=0)

    manager.reset()
    render_success(f"Configuration reset to defaults at '{manager.config_path}'.")
