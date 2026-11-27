"""Configuration management package for Embi AI."""

from embi.config.manager import ConfigManager, get_default_config_path
from embi.config.settings import EmbiConfig

__all__ = ["ConfigManager", "EmbiConfig", "get_default_config_path"]
