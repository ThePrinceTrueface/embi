"""Unit tests for binary detection, FFmpegAdapter, and FFprobeAdapter."""

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from embi.execution.ffmpeg_adapter import FFmpegAdapter, FFmpegError
from embi.execution.ffprobe_adapter import FFprobeAdapter, FFprobeError
from embi.execution.process import validate_binary


def test_validate_binary_returns_unavailable_when_missing() -> None:
    with (
        patch("embi.execution.process.shutil.which", return_value=None),
        patch("embi.execution.process._windows_candidate_paths", return_value=[]),
    ):
        res = validate_binary("ffmpeg", "")
    assert res.available is False
    assert "not found" in (res.error or "")


def test_validate_binary_executes_version_check(tmp_path: Path) -> None:
    fake_exe = tmp_path / "ffmpeg.exe"
    fake_exe.write_text("", encoding="utf-8")

    proc = MagicMock(returncode=0, stdout="ffmpeg version 7.0\n", stderr="")
    with patch("embi.execution.process.subprocess.run", return_value=proc) as run_mock:
        res = validate_binary("ffmpeg", str(fake_exe))

    assert res.available is True
    assert res.version == "ffmpeg version 7.0"
    assert run_mock.call_args.kwargs["shell"] is False


def test_validate_binary_rejects_nonzero_exit(tmp_path: Path) -> None:
    fake_exe = tmp_path / "ffmpeg.exe"
    fake_exe.write_text("", encoding="utf-8")

    proc = MagicMock(returncode=1, stdout="", stderr="bad binary")
    with patch("embi.execution.process.subprocess.run", return_value=proc):
        res = validate_binary("ffmpeg", str(fake_exe))

    assert res.available is False
    assert "bad binary" in (res.error or "")


def test_ffmpeg_adapter_builds_safe_args_for_extract_audio(tmp_path: Path) -> None:
    src = tmp_path / "input.mp4"
    src.write_bytes(b"data")
    dst = tmp_path / "out" / "audio.mp3"

    ok_status = MagicMock(available=True, path="/usr/bin/ffmpeg", error=None)
    proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    with (
        patch("embi.execution.ffmpeg_adapter.validate_binary", return_value=ok_status),
        patch("embi.execution.ffmpeg_adapter.subprocess.run", return_value=proc) as run_mock,
    ):
        adapter = FFmpegAdapter("/usr/bin/ffmpeg")
        out = adapter.extract_audio(src, dst, audio_codec="libmp3lame", bitrate="192k")

    assert out == dst
    cmd = run_mock.call_args.args[0]
    assert cmd[0] == "/usr/bin/ffmpeg"
    assert "-vn" in cmd
    assert "libmp3lame" in cmd
    assert run_mock.call_args.kwargs["shell"] is False


def test_ffmpeg_adapter_raises_when_input_missing(tmp_path: Path) -> None:
    adapter = FFmpegAdapter()
    with pytest.raises(FFmpegError, match="Input file does not exist"):
        adapter.convert_subtitle(tmp_path / "missing.vtt", tmp_path / "out.srt")


def test_ffprobe_adapter_parses_structured_json(tmp_path: Path) -> None:
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"data")

    ok_status = MagicMock(available=True, path="/usr/bin/ffprobe", error=None)
    payload = {
        "format": {"format_name": "mov,mp4,m4a", "duration": "120.5", "size": "2048"},
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "h264", "width": 1280, "height": 720},
            {"index": 1, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "fr"}},
        ],
    }
    proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=json.dumps(payload), stderr="")

    with (
        patch("embi.execution.ffprobe_adapter.validate_binary", return_value=ok_status),
        patch("embi.execution.ffprobe_adapter.subprocess.run", return_value=proc),
    ):
        probe = FFprobeAdapter("/usr/bin/ffprobe").inspect_file(media)

    assert probe.format_name == "mov,mp4,m4a"
    assert probe.duration_seconds == 120.5
    assert len(probe.streams) == 2
    assert probe.streams[1].language == "fr"


def test_ffprobe_adapter_raises_on_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FFprobeError, match="Media file does not exist"):
        FFprobeAdapter().inspect_file(tmp_path / "missing.mp4")
