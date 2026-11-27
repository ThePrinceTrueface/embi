"""FFmpeg subprocess adapter using explicit argument arrays."""

import subprocess
from pathlib import Path

from embi.execution.process import validate_binary


class FFmpegError(Exception):
    """Raised when FFmpeg is unavailable, arguments are invalid, or execution fails."""


class FFmpegAdapter:
    """Safe wrapper around the FFmpeg CLI executable."""

    def __init__(self, executable_path: str = "") -> None:
        self.executable_path = executable_path

    def _require_binary(self) -> str:
        status = validate_binary("ffmpeg", self.executable_path)
        if not status.available or not status.path:
            raise FFmpegError(status.error or "FFmpeg executable is unavailable.")
        return status.path

    def _run(self, args: list[str], *, timeout_seconds: float = 300.0) -> None:
        binary = self._require_binary()
        try:
            proc = subprocess.run(
                [binary, *args],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                shell=False,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise FFmpegError(f"FFmpeg timed out after {timeout_seconds}s.") from exc
        except OSError as exc:
            raise FFmpegError(f"Failed to start FFmpeg: {exc}") from exc

        if proc.returncode != 0:
            err_tail = (
                proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "unknown error"
            )
            raise FFmpegError(f"FFmpeg failed (code {proc.returncode}): {err_tail}")

    @staticmethod
    def _validate_io(input_path: Path, output_path: Path) -> None:
        if not input_path.is_file():
            raise FFmpegError(f"Input file does not exist: {input_path}")
        output_path.parent.mkdir(parents=True, exist_ok=True)

    def extract_audio(
        self,
        input_path: Path,
        output_path: Path,
        *,
        audio_codec: str | None = None,
        bitrate: str | None = None,
    ) -> Path:
        """Extract audio from a media file."""
        self._validate_io(input_path, output_path)
        args = ["-y", "-i", str(input_path), "-vn"]
        if audio_codec:
            args.extend(["-c:a", audio_codec])
        if bitrate:
            args.extend(["-b:a", bitrate])
        args.append(str(output_path))
        self._run(args)
        return output_path

    def convert_video(
        self,
        input_path: Path,
        output_path: Path,
        *,
        video_codec: str = "copy",
        audio_codec: str = "copy",
    ) -> Path:
        """Convert or remux a video file."""
        self._validate_io(input_path, output_path)
        args = [
            "-y",
            "-i",
            str(input_path),
            "-c:v",
            video_codec,
            "-c:a",
            audio_codec,
            str(output_path),
        ]
        self._run(args)
        return output_path

    def convert_subtitle(self, input_path: Path, output_path: Path) -> Path:
        """Convert a subtitle file to another format (e.g. vtt -> srt)."""
        self._validate_io(input_path, output_path)
        args = ["-y", "-i", str(input_path), str(output_path)]
        self._run(args)
        return output_path

    def merge_streams(
        self,
        video_path: Path,
        audio_path: Path,
        output_path: Path,
    ) -> Path:
        """Merge separate video and audio files without re-encoding."""
        if not video_path.is_file():
            raise FFmpegError(f"Video input does not exist: {video_path}")
        if not audio_path.is_file():
            raise FFmpegError(f"Audio input does not exist: {audio_path}")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        args = [
            "-y",
            "-i",
            str(video_path),
            "-i",
            str(audio_path),
            "-c",
            "copy",
            str(output_path),
        ]
        self._run(args)
        return output_path
