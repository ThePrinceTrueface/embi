"""Safe subprocess execution and external binary detection/validation."""

import os
import shutil
import subprocess
from pathlib import Path

from pydantic import BaseModel


class BinaryValidationResult(BaseModel):
    """Result of probing an external executable."""

    name: str
    available: bool
    path: str | None = None
    version: str | None = None
    error: str | None = None


def _windows_candidate_paths(name: str) -> list[Path]:
    """Return common Windows installation paths for tools like ffmpeg/ffprobe."""
    exe = name if name.lower().endswith(".exe") else f"{name}.exe"
    home = Path.home()
    candidates = [
        Path("C:/ffmpeg/bin") / exe,
        home / "scoop" / "shims" / exe,
        home / "scoop" / "apps" / "ffmpeg" / "current" / "bin" / exe,
        Path("C:/ProgramData/chocolatey/bin") / exe,
    ]
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        winget_root = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.is_dir():
            candidates.extend(winget_root.glob(f"*FFmpeg*/**/bin/{exe}"))
    return candidates


def resolve_binary_path(name: str, configured_path: str = "") -> str | None:
    """Resolve an executable from explicit config, system PATH, or common install locations."""
    cleaned = configured_path.strip()
    if cleaned:
        return cleaned
    from_path = shutil.which(name)
    if from_path:
        return from_path
    if os.name == "nt":
        for candidate in _windows_candidate_paths(name):
            if candidate.is_file():
                return str(candidate)
    return None


def validate_binary(
    name: str,
    configured_path: str = "",
    *,
    version_arg: str = "-version",
    timeout_seconds: float = 5.0,
) -> BinaryValidationResult:
    """Validate an executable by running it with a version flag (never shell=True)."""
    resolved = resolve_binary_path(name, configured_path)
    if not resolved:
        return BinaryValidationResult(
            name=name,
            available=False,
            error=f"{name} executable not found in configuration or PATH.",
        )

    candidate = Path(resolved)
    if configured_path.strip() and not candidate.is_file():
        return BinaryValidationResult(
            name=name,
            available=False,
            path=resolved,
            error=f"Configured {name} path does not exist: {resolved}",
        )

    try:
        proc = subprocess.run(
            [resolved, version_arg],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            shell=False,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return BinaryValidationResult(
            name=name,
            available=False,
            path=resolved,
            error=f"Failed to execute {name}: {exc}",
        )

    if proc.returncode != 0:
        stderr = proc.stderr.strip() or f"exit code {proc.returncode}"
        return BinaryValidationResult(
            name=name,
            available=False,
            path=resolved,
            error=f"{name} returned an error: {stderr}",
        )

    first_line = (
        (proc.stdout or proc.stderr).splitlines()[0].strip() if (proc.stdout or proc.stderr) else ""
    )
    return BinaryValidationResult(
        name=name,
        available=True,
        path=resolved,
        version=first_line or "detected",
    )
