"""Unit tests for setup, doctor diagnostics, and FFmpeg plan validation."""

from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from embi.cli.app import app
from embi.diagnostics.doctor import run_diagnostics
from embi.execution.process import BinaryValidationResult

runner = CliRunner()


def test_run_diagnostics_reports_healthy_when_config_ok(tmp_path: Path) -> None:
    ok_ff = BinaryValidationResult(
        name="ffmpeg", available=True, path="ffmpeg", version="ffmpeg 7.0"
    )
    ok_fp = BinaryValidationResult(
        name="ffprobe", available=True, path="ffprobe", version="ffprobe 7.0"
    )
    with patch("embi.diagnostics.doctor.validate_binary", side_effect=[ok_ff, ok_fp]):
        report = run_diagnostics(
            config_path=tmp_path / "config.toml",
            config_loaded=False,
            config_error=None,
            ffmpeg_path="",
            ffprobe_path="",
            output_directory=str(tmp_path),
            ai_enabled=False,
            ai_provider="",
            ai_model="",
        )
    assert report.healthy is True
    assert any(item.name == "FFmpeg" and item.status == "OK" for item in report.items)


def test_cli_setup_persists_validated_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))

    ff = tmp_path / "ffmpeg.exe"
    fp = tmp_path / "ffprobe.exe"
    ff.write_text("", encoding="utf-8")
    fp.write_text("", encoding="utf-8")

    ok_ff = BinaryValidationResult(name="ffmpeg", available=True, path=str(ff), version="7.0")
    ok_fp = BinaryValidationResult(name="ffprobe", available=True, path=str(fp), version="7.0")

    with patch("embi.cli.commands.system.validate_binary", side_effect=[ok_ff, ok_fp]):
        res = runner.invoke(
            app,
            ["setup", "--ffmpeg-path", str(ff), "--ffprobe-path", str(fp), "--non-interactive"],
        )

    assert res.exit_code == 0
    assert "Configuration saved" in res.output
    saved_text = cfg_path.read_text(encoding="utf-8")
    assert "ffmpeg.exe" in saved_text
    assert "ffprobe.exe" in saved_text


def test_cli_doctor_runs_cleanly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(tmp_path / "missing.toml"))
    missing = BinaryValidationResult(name="ffmpeg", available=False, error="not found")
    with patch("embi.diagnostics.doctor.validate_binary", return_value=missing):
        res = runner.invoke(app, ["doctor"])
    assert res.exit_code == 0
    assert "Diagnostics" in res.output


def test_cli_setup_configures_download_and_ai_sections(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    res = runner.invoke(
        app,
        [
            "setup",
            "--only",
            "download",
            "--only",
            "ai",
            "-p",
            str(tmp_path / "dl"),
            "-q",
            "1080p",
            "-vf",
            "mkv",
            "-l",
            "fr",
            "-t",
            "--thumbnail-mode",
            "both",
            "-s",
            "-sl",
            "fr",
            "--ai",
            "--ai-provider",
            "gemini",
            "--ai-model",
            "gemini-2.5-flash",
            "--non-interactive",
        ],
    )

    assert res.exit_code == 0
    saved = cfg_path.read_text(encoding="utf-8")
    assert 'quality = "1080p"' in saved
    assert 'container = "mkv"' in saved
    assert 'audio_language = "fr"' in saved
    assert "thumbnail = true" in saved
    assert 'thumbnail_mode = "both"' in saved
    assert "enabled = true" in saved
    assert 'provider = "gemini"' in saved
    assert 'model = "gemini-2.5-flash"' in saved


def test_cli_setup_reset_and_doctor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('[download]\nquality = "480p"\n', encoding="utf-8")
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))

    missing = BinaryValidationResult(name="ffmpeg", available=False, error="not found")
    with (
        patch("embi.cli.commands.system.resolve_binary_path", return_value=None),
        patch("embi.diagnostics.doctor.validate_binary", return_value=missing),
    ):
        res = runner.invoke(app, ["setup", "--reset", "--doctor", "--non-interactive"])

    assert res.exit_code == 0
    assert 'quality = "best-compatible"' in cfg_path.read_text(encoding="utf-8")
    assert "Diagnostics" in res.output


def test_cli_setup_configures_openrouter(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")

    res = runner.invoke(
        app,
        [
            "setup",
            "--only",
            "ai",
            "--ai",
            "--ai-provider",
            "openrouter",
            "--ai-model",
            "openai/gpt-4o",
            "--non-interactive",
        ],
    )
    assert res.exit_code == 0
    saved = cfg_path.read_text(encoding="utf-8")
    assert 'provider = "openrouter"' in saved
    assert 'model = "openai/gpt-4o"' in saved
    assert 'base_url = "https://openrouter.ai/api/v1"' in saved


def test_cli_setup_switching_provider_resets_old_model_and_url(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[ai]\nenabled = true\nprovider = "gemini"\nmodel = "gemini-2.5-flash"\n'
        'base_url = "https://generativelanguage.googleapis.com/v1beta/openai"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(cfg_path))
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")

    res = runner.invoke(
        app,
        ["setup", "--only", "ai", "--ai-provider", "openrouter", "--non-interactive"],
    )
    assert res.exit_code == 0
    saved = cfg_path.read_text(encoding="utf-8")
    assert 'provider = "openrouter"' in saved
    assert 'model = "openai/gpt-4o-mini"' in saved
    assert 'base_url = "https://openrouter.ai/api/v1"' in saved


def test_run_diagnostics_reports_impersonation_available_and_missing(tmp_path: Path) -> None:
    ok_ff = BinaryValidationResult(
        name="ffmpeg", available=True, path="ffmpeg", version="ffmpeg 7.0"
    )
    ok_fp = BinaryValidationResult(
        name="ffprobe", available=True, path="ffprobe", version="ffprobe 7.0"
    )

    with (
        patch("embi.diagnostics.doctor.validate_binary", side_effect=[ok_ff, ok_fp]),
        patch(
            "embi.diagnostics.doctor.get_available_impersonate_targets",
            return_value=["chrome", "safari"],
        ),
    ):
        report_ok = run_diagnostics(
            config_path=tmp_path / "config.toml",
            config_loaded=False,
            config_error=None,
            ffmpeg_path="",
            ffprobe_path="",
            output_directory=str(tmp_path),
            ai_enabled=False,
            ai_provider="",
            ai_model="",
        )
    imp_ok = next(i for i in report_ok.items if i.name == "yt-dlp impersonation (curl-cffi)")
    assert imp_ok.status == "OK"
    assert "chrome, safari" in imp_ok.detail

    with (
        patch("embi.diagnostics.doctor.validate_binary", side_effect=[ok_ff, ok_fp]),
        patch("embi.diagnostics.doctor.get_available_impersonate_targets", return_value=[]),
    ):
        report_warn = run_diagnostics(
            config_path=tmp_path / "config.toml",
            config_loaded=False,
            config_error=None,
            ffmpeg_path="",
            ffprobe_path="",
            output_directory=str(tmp_path),
            ai_enabled=False,
            ai_provider="",
            ai_model="",
        )
    imp_warn = next(i for i in report_warn.items if i.name == "yt-dlp impersonation (curl-cffi)")
    assert imp_warn.status == "WARNING"
    assert "curl-cffi" in imp_warn.detail
