"""Diagnostic checks for runtime, yt-dlp, FFmpeg, FFprobe, and configuration."""

import os
import platform
from pathlib import Path

import yt_dlp.version
from pydantic import BaseModel, Field

from embi import __version__
from embi.execution.process import validate_binary
from embi.execution.ytdlp_adapter import get_available_impersonate_targets
from embi.planning.validation import ValidationErrorDetail, validate_output_directory


class DiagnosticItem(BaseModel):
    """Single diagnostic check result."""

    name: str
    status: str  # "OK", "WARNING", "ERROR", "INFO"
    detail: str


class DiagnosticReport(BaseModel):
    """Aggregated system and configuration diagnostic report."""

    items: list[DiagnosticItem] = Field(default_factory=list)
    healthy: bool = True


def run_diagnostics(
    *,
    config_path: Path,
    config_loaded: bool,
    config_error: str | None,
    ffmpeg_path: str,
    ffprobe_path: str,
    output_directory: str,
    ai_enabled: bool,
    ai_provider: str,
    ai_model: str,
) -> DiagnosticReport:
    """Run non-destructive diagnostics across Embi AI dependencies and config."""
    items: list[DiagnosticItem] = [
        DiagnosticItem(name="Embi AI", status="OK", detail=f"v{__version__}"),
        DiagnosticItem(name="Python", status="OK", detail=platform.python_version()),
        DiagnosticItem(name="yt-dlp", status="OK", detail=yt_dlp.version.__version__),
    ]

    impersonate_targets = get_available_impersonate_targets()
    if impersonate_targets:
        preview = ", ".join(impersonate_targets[:6])
        items.append(
            DiagnosticItem(
                name="yt-dlp impersonation (curl-cffi)",
                status="OK",
                detail=f"Available ({preview})",
            )
        )
    else:
        items.append(
            DiagnosticItem(
                name="yt-dlp impersonation (curl-cffi)",
                status="WARNING",
                detail=(
                    "curl-cffi unavailable; install yt-dlp[default,curl-cffi] "
                    "to reduce YouTube 429/403 errors."
                ),
            )
        )

    healthy = True

    if config_error:
        items.append(DiagnosticItem(name="Config", status="ERROR", detail=config_error))
        healthy = False
    elif config_loaded:
        items.append(DiagnosticItem(name="Config", status="OK", detail=str(config_path)))
    else:
        items.append(
            DiagnosticItem(
                name="Config",
                status="INFO",
                detail=f"Using defaults (no file at {config_path})",
            )
        )

    ffmpeg_res = validate_binary("ffmpeg", ffmpeg_path)
    if ffmpeg_res.available:
        items.append(
            DiagnosticItem(
                name="FFmpeg",
                status="OK",
                detail=f"{ffmpeg_res.path} ({ffmpeg_res.version})",
            )
        )
    else:
        items.append(
            DiagnosticItem(
                name="FFmpeg",
                status="WARNING",
                detail=ffmpeg_res.error or "Not found",
            )
        )

    ffprobe_res = validate_binary("ffprobe", ffprobe_path)
    if ffprobe_res.available:
        items.append(
            DiagnosticItem(
                name="FFprobe",
                status="OK",
                detail=f"{ffprobe_res.path} ({ffprobe_res.version})",
            )
        )
    else:
        items.append(
            DiagnosticItem(
                name="FFprobe",
                status="WARNING",
                detail=ffprobe_res.error or "Not found",
            )
        )

    try:
        resolved_dir = validate_output_directory(output_directory)
        writable = os.access(resolved_dir, os.W_OK) if resolved_dir.exists() else True
        if writable:
            items.append(
                DiagnosticItem(name="Output directory", status="OK", detail=str(resolved_dir))
            )
        else:
            items.append(
                DiagnosticItem(
                    name="Output directory",
                    status="WARNING",
                    detail=f"Directory may not be writable: {resolved_dir}",
                )
            )
    except ValidationErrorDetail as exc:
        items.append(DiagnosticItem(name="Output directory", status="ERROR", detail=str(exc)))
        healthy = False

    if ai_enabled:
        provider_label = ai_provider or "unconfigured"
        model_label = ai_model or "unconfigured"
        items.append(
            DiagnosticItem(
                name="AI",
                status="INFO",
                detail=f"enabled (provider={provider_label}, model={model_label})",
            )
        )
    else:
        items.append(DiagnosticItem(name="AI", status="INFO", detail="disabled"))

    return DiagnosticReport(items=items, healthy=healthy)
