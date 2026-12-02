"""Unit tests for the centralized TOML configuration manager."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from embi.ai.provider import _resolve_api_key, get_api_key_source
from embi.config.manager import ConfigError, ConfigManager, get_default_config_path
from embi.config.secrets import (
    SecretStorageError,
    delete_api_key,
    get_api_key,
    set_api_key,
)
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


def test_secrets_keyring_roundtrip_and_env_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    store: dict[tuple[str, str], str] = {}

    def _get(service: str, account: str) -> str | None:
        return store.get((service, account))

    def _set(service: str, account: str, secret: str) -> None:
        store[(service, account)] = secret

    def _delete(service: str, account: str) -> None:
        if (service, account) not in store:
            from keyring.errors import PasswordDeleteError

            raise PasswordDeleteError("missing")
        del store[(service, account)]

    monkeypatch.setattr("embi.config.secrets.keyring.get_password", _get)
    monkeypatch.setattr("embi.config.secrets.keyring.set_password", _set)
    monkeypatch.setattr("embi.config.secrets.keyring.delete_password", _delete)
    monkeypatch.delenv("EMBI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    assert get_api_key("gemini") is None
    assert get_api_key_source("gemini") is None

    set_api_key("gemini", "keyring-secret")
    assert get_api_key("gemini") == "keyring-secret"
    assert get_api_key_source("gemini") == "keyring"
    assert _resolve_api_key("gemini") == "keyring-secret"

    monkeypatch.setenv("GEMINI_API_KEY", "env-secret")
    assert get_api_key_source("gemini") == "env"
    assert _resolve_api_key("gemini") == "env-secret"

    assert delete_api_key("gemini") is True
    assert delete_api_key("gemini") is False
    assert get_api_key("gemini") is None


def test_set_api_key_requires_provider() -> None:
    with pytest.raises(SecretStorageError, match="Select an AI provider"):
        set_api_key("", "secret")
