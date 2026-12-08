"""Default configuration factory and TOML serialization helpers."""

from typing import Any

from embi.config.settings import EmbiConfig


def create_default_config() -> EmbiConfig:
    """Return a fresh EmbiConfig instance with default values."""
    return EmbiConfig()


def _format_toml_value(value: Any) -> str:
    """Format a Python scalar or list into a valid TOML literal."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        items = ", ".join(_format_toml_value(item) for item in value)
        return f"[{items}]"
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def serialize_config_to_toml(config: EmbiConfig) -> str:
    """Serialize an EmbiConfig instance into a clean TOML document."""
    data = config.model_dump(mode="json")
    lines: list[str] = []
    for section_name, section_values in data.items():
        lines.append(f"[{section_name}]")
        for key, value in section_values.items():
            lines.append(f"{key} = {_format_toml_value(value)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
