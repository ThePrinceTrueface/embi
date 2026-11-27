"""FFprobe subprocess adapter returning structured JSON stream metadata."""

import json
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from embi.execution.process import validate_binary


class FFprobeError(Exception):
    """Raised when FFprobe is unavailable or fails to inspect a media file."""


class ProbeStream(BaseModel):
    """Compact representation of a media stream reported by FFprobe."""

    index: int
    codec_type: str | None = None
    codec_name: str | None = None
    width: int | None = None
    height: int | None = None
    language: str | None = None


class ProbeResult(BaseModel):
    """Structured FFprobe inspection result."""

    format_name: str | None = None
    duration_seconds: float | None = None
    size_bytes: int | None = None
    streams: list[ProbeStream] = Field(default_factory=list)


class FFprobeAdapter:
    """Safe wrapper around the FFprobe CLI executable."""

    def __init__(self, executable_path: str = "") -> None:
        self.executable_path = executable_path

    def _require_binary(self) -> str:
        status = validate_binary("ffprobe", self.executable_path)
        if not status.available or not status.path:
            raise FFprobeError(status.error or "FFprobe executable is unavailable.")
        return status.path

    def inspect_file(self, media_path: Path, *, timeout_seconds: float = 30.0) -> ProbeResult:
        """Inspect a local media file using FFprobe JSON output."""
        if not media_path.is_file():
            raise FFprobeError(f"Media file does not exist: {media_path}")

        binary = self._require_binary()
        args = [
            binary,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(media_path),
        ]
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                shell=False,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise FFprobeError(f"Failed to execute FFprobe: {exc}") from exc

        if proc.returncode != 0:
            raise FFprobeError(f"FFprobe failed with exit code {proc.returncode}.")

        try:
            payload: dict[str, Any] = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise FFprobeError(f"Invalid JSON returned by FFprobe: {exc}") from exc

        fmt = payload.get("format") or {}
        dur_raw = fmt.get("duration")
        size_raw = fmt.get("size")

        streams: list[ProbeStream] = []
        for raw_stream in payload.get("streams") or []:
            if not isinstance(raw_stream, dict):
                continue
            tags = raw_stream.get("tags") or {}
            streams.append(
                ProbeStream(
                    index=int(raw_stream.get("index", 0)),
                    codec_type=raw_stream.get("codec_type"),
                    codec_name=raw_stream.get("codec_name"),
                    width=raw_stream.get("width"),
                    height=raw_stream.get("height"),
                    language=tags.get("language") if isinstance(tags, dict) else None,
                )
            )

        return ProbeResult(
            format_name=fmt.get("format_name"),
            duration_seconds=float(dur_raw) if dur_raw is not None else None,
            size_bytes=int(size_raw) if size_raw is not None else None,
            streams=streams,
        )
