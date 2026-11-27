"""Setup and diagnostic commands."""

import typer

from embi import APP_NAME
from embi.cli.presentation import (
    render_diagnostic_report,
    render_error,
    render_header,
    render_status,
    render_success,
)
from embi.config.manager import ConfigError, ConfigManager
from embi.config.settings import EmbiConfig
from embi.diagnostics.doctor import run_diagnostics
from embi.execution.process import resolve_binary_path, validate_binary


def setup_command(
    ffmpeg_path: str | None = typer.Option(
        None, "--ffmpeg-path", help="Explicit path to FFmpeg executable."
    ),
    ffprobe_path: str | None = typer.Option(
        None, "--ffprobe-path", help="Explicit path to FFprobe executable."
    ),
    non_interactive: bool = typer.Option(
        False, "--non-interactive", "-n", help="Do not prompt for missing values."
    ),
) -> None:
    """Run first-time setup for Embi AI dependencies and configuration."""
    render_header(APP_NAME, "Setup")

    manager = ConfigManager()
    try:
        config = manager.load()
    except ConfigError as exc:
        render_error("Existing configuration is invalid.", str(exc))
        raise typer.Exit(code=1) from exc

    detected_ffmpeg = ffmpeg_path or config.tools.ffmpeg_path or resolve_binary_path("ffmpeg") or ""
    detected_ffprobe = (
        ffprobe_path or config.tools.ffprobe_path or resolve_binary_path("ffprobe") or ""
    )

    if not non_interactive and ffmpeg_path is None:
        detected_ffmpeg = typer.prompt(
            "FFmpeg executable path (leave blank to skip)",
            default=detected_ffmpeg,
            show_default=bool(detected_ffmpeg),
        )
    if not non_interactive and ffprobe_path is None:
        detected_ffprobe = typer.prompt(
            "FFprobe executable path (leave blank to skip)",
            default=detected_ffprobe,
            show_default=bool(detected_ffprobe),
        )

    if detected_ffmpeg.strip():
        ff_res = validate_binary("ffmpeg", detected_ffmpeg)
        if not ff_res.available:
            render_error("FFmpeg validation failed.", ff_res.error)
            raise typer.Exit(code=1)
        render_status("SUCCESS", f"FFmpeg: Valid ({ff_res.version})")
        config.tools.ffmpeg_path = ff_res.path or detected_ffmpeg.strip()
    else:
        render_status("WARNING", "FFmpeg not configured; stream merging/conversion unavailable.")

    if detected_ffprobe.strip():
        fp_res = validate_binary("ffprobe", detected_ffprobe)
        if not fp_res.available:
            render_error("FFprobe validation failed.", fp_res.error)
            raise typer.Exit(code=1)
        render_status("SUCCESS", f"FFprobe: Valid ({fp_res.version})")
        config.tools.ffprobe_path = fp_res.path or detected_ffprobe.strip()
    else:
        render_status("WARNING", "FFprobe not configured; stream inspection unavailable.")

    saved_path = manager.save(config)
    render_success(f"Configuration saved to '{saved_path}'.")


def doctor_command() -> None:
    """Diagnose Embi AI runtime, configuration, and external tool availability."""
    render_header(APP_NAME, "Doctor")

    manager = ConfigManager()
    config_error: str | None = None
    config_loaded = manager.exists()
    try:
        cfg = manager.load()
    except ConfigError as exc:
        config_error = str(exc)
        cfg = EmbiConfig()

    report = run_diagnostics(
        config_path=manager.config_path,
        config_loaded=config_loaded,
        config_error=config_error,
        ffmpeg_path=cfg.tools.ffmpeg_path,
        ffprobe_path=cfg.tools.ffprobe_path,
        output_directory=cfg.output.directory,
        ai_enabled=cfg.ai.enabled,
        ai_provider=cfg.ai.provider,
        ai_model=cfg.ai.model,
    )
    render_diagnostic_report(report)
    if not report.healthy:
        raise typer.Exit(code=1)
