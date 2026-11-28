"""Unit tests for the centralized TOML configuration manager."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from embi.config.manager import ConfigError, ConfigManager, get_default_config_path
from embi.config.settings import EmbiConfig
from embi.planning.models import MediaMode


def test_config_manager_returns_defaults_when_missing(tmp_path: Path) -> None:
    manager = ConfigManager(config_path=tmp_path / "missing.toml")
    assert manager.exists() is False
    cfg = manager.load()
    assert isinstance(cfg, EmbiConfig)
    assert cfg.download.media_type == MediaMode.VIDEO
    assert cfg.interaction.mode == "interactive"


def test_config_manager_save_and_load_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "nested" / "config.toml"
    manager = ConfigManager(config_path=cfg_path)

    cfg = EmbiConfig()
    cfg.download.media_type = MediaMode.AUDIO
    cfg.download.quality = "720p"
    cfg.download.cookies = "cookies.txt"
    cfg.download.max_parallel = 4
    cfg.subtitles.enabled = True
    cfg.subtitles.languages = ["fr", "en"]
    cfg.ai.timeout_seconds = 30

    saved_path = manager.save(cfg)
    assert saved_path == cfg_path
    assert manager.exists() is True

    reloaded = manager.load()
    assert reloaded.download.media_type == MediaMode.AUDIO
    assert reloaded.download.quality == "720p"
    assert reloaded.download.cookies == "cookies.txt"
    assert reloaded.download.max_parallel == 4
    assert reloaded.subtitles.enabled is True
    assert reloaded.subtitles.languages == ["fr", "en"]
    assert reloaded.ai.timeout_seconds == 30


def test_download_config_max_parallel_bounds() -> None:
    assert EmbiConfig().download.max_parallel == 3
    assert EmbiConfig().download.audio_quality == "192kbps"
    with pytest.raises(ValidationError):
        EmbiConfig(download={"max_parallel": 0})
    with pytest.raises(ValidationError):
        EmbiConfig(download={"max_parallel": 6})


def test_config_manager_rejects_invalid_toml(tmp_path: Path) -> None:
    cfg_path = tmp_path / "bad.toml"
    cfg_path.write_text("this is not [valid toml", encoding="utf-8")
    manager = ConfigManager(config_path=cfg_path)
    with pytest.raises(ConfigError):
        manager.load()


def test_config_manager_rejects_invalid_schema(tmp_path: Path) -> None:
    cfg_path = tmp_path / "invalid_schema.toml"
    cfg_path.write_text("[ai]\ntimeout_seconds = 99999\n", encoding="utf-8")
    manager = ConfigManager(config_path=cfg_path)
    with pytest.raises(ConfigError):
        manager.load()


def test_config_manager_reset_restores_defaults(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    manager = ConfigManager(config_path=cfg_path)
    cfg = EmbiConfig()
    cfg.download.quality = "480p"
    manager.save(cfg)

    reset_cfg = manager.reset()
    assert reset_cfg.download.quality == "best-compatible"
    assert manager.load().download.quality == "best-compatible"


def test_get_default_config_path_respects_env_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    override = tmp_path / "custom.toml"
    monkeypatch.setenv("EMBI_CONFIG_PATH", str(override))
    assert get_default_config_path() == override
