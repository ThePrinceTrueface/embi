"""Centralized TOML configuration manager for Embi AI."""

import os
import tomllib
from pathlib import Path

from pydantic import ValidationError

from embi.config.defaults import create_default_config, serialize_config_to_toml
from embi.config.settings import EmbiConfig


class ConfigError(Exception):
    """Raised when configuration loading, parsing, or validation fails."""


def get_default_config_path() -> Path:
    """Return the OS-appropriate default configuration file path."""
    env_override = os.environ.get("EMBI_CONFIG_PATH")
    if env_override:
        return Path(env_override).expanduser()

    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base_dir = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base_dir / "embi-ai" / "config.toml"

    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base_dir = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base_dir / "embi-ai" / "config.toml"


class ConfigManager:
    """Loads, validates, saves, and resets the centralized TOML configuration."""

    def __init__(self, config_path: Path | None = None) -> None:
        self.config_path = config_path if config_path is not None else get_default_config_path()

    def exists(self) -> bool:
        """Return whether the configuration file exists on disk."""
        return self.config_path.is_file()

    def load(self) -> EmbiConfig:
        """Load and validate configuration from disk, or return defaults if absent."""
        if not self.exists():
            return create_default_config()

        try:
            raw_bytes = self.config_path.read_bytes()
            parsed = tomllib.loads(raw_bytes.decode("utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(
                f"Failed to read configuration file '{self.config_path}': {exc}"
            ) from exc

        try:
            return EmbiConfig.model_validate(parsed)
        except ValidationError as exc:
            raise ConfigError(f"Invalid configuration in '{self.config_path}': {exc}") from exc

    def save(self, config: EmbiConfig) -> Path:
        """Validate and persist configuration to disk as TOML."""
        validated = EmbiConfig.model_validate(config.model_dump())
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(serialize_config_to_toml(validated), encoding="utf-8")
        return self.config_path

    def reset(self) -> EmbiConfig:
        """Reset configuration on disk to defaults and return the new config."""
        default_config = create_default_config()
        self.save(default_config)
        return default_config

    def ensure_exists(self) -> Path:
        """Create a default configuration file if none exists yet."""
        if not self.exists():
            self.save(create_default_config())
        return self.config_path
