"""Shared Select option catalogs and helpers for the Embi TUI."""

from textual.widgets import Select

VIDEO_QUALITY_OPTIONS: list[tuple[str, str]] = [
    ("best-compatible (Best available)", "best-compatible"),
    ("2160p (4K)", "2160p"),
    ("1440p (2K)", "1440p"),
    ("1080p (Full HD)", "1080p"),
    ("720p (HD)", "720p"),
    ("480p (SD)", "480p"),
    ("360p", "360p"),
    ("240p", "240p"),
    ("144p", "144p"),
]

VIDEO_CONTAINER_OPTIONS: list[tuple[str, str]] = [
    ("mp4", "mp4"),
    ("mkv", "mkv"),
    ("webm", "webm"),
    ("mov", "mov"),
    ("avi", "avi"),
]

AUDIO_QUALITY_OPTIONS: list[tuple[str, str]] = [
    ("best (Original / Max)", "best"),
    ("320kbps (Ultra)", "320kbps"),
    ("256kbps (High)", "256kbps"),
    ("192kbps (Standard)", "192kbps"),
    ("128kbps (Compact)", "128kbps"),
]

AUDIO_FORMAT_OPTIONS: list[tuple[str, str]] = [
    ("m4a", "m4a"),
    ("mp3", "mp3"),
    ("aac", "aac"),
    ("opus", "opus"),
    ("flac", "flac"),
    ("wav", "wav"),
    ("ogg", "ogg"),
]

LANGUAGE_OPTIONS: list[tuple[str, str]] = [
    ("original (Source default)", "original"),
    ("fr (Français)", "fr"),
    ("en (English)", "en"),
    ("es (Español)", "es"),
    ("de (Deutsch)", "de"),
    ("it (Italiano)", "it"),
    ("pt (Português)", "pt"),
    ("ja (日本語)", "ja"),
    ("ko (한국어)", "ko"),
    ("zh (中文)", "zh"),
    ("ar (العربية)", "ar"),
    ("ru (Русский)", "ru"),
]

SUBTITLE_LANGUAGE_OPTIONS: list[tuple[str, str]] = [
    ("(none)", ""),
    ("fr (Français)", "fr"),
    ("en (English)", "en"),
    ("fr,en (Français + English)", "fr,en"),
    ("en,fr (English + Français)", "en,fr"),
    ("es (Español)", "es"),
    ("de (Deutsch)", "de"),
    ("it (Italiano)", "it"),
    ("pt (Português)", "pt"),
    ("ja (日本語)", "ja"),
    ("ko (한국어)", "ko"),
    ("zh (中文)", "zh"),
    ("ar (العربية)", "ar"),
    ("ru (Русский)", "ru"),
]

SUBTITLE_FORMAT_OPTIONS: list[tuple[str, str]] = [
    ("srt", "srt"),
    ("vtt", "vtt"),
    ("ass", "ass"),
    ("ttml", "ttml"),
]

THUMBNAIL_FORMAT_OPTIONS: list[tuple[str, str]] = [
    ("original (Best native)", "original"),
    ("jpg", "jpg"),
    ("png", "png"),
    ("webp", "webp"),
]

FILENAME_STYLE_OPTIONS: list[tuple[str, str]] = [
    ("title", "title"),
    ("title_brackets", "title_brackets"),
    ("title_parens", "title_parens"),
]

COLLISION_POLICY_OPTIONS: list[tuple[str, str]] = [
    ("ask (Prompt on collision)", "ask"),
    ("rename (Auto: Title (1).ext)", "rename"),
    ("overwrite (Replace existing)", "overwrite"),
    ("skip (Keep existing)", "skip"),
]

AI_PROVIDER_OPTIONS: list[tuple[str, str]] = [
    ("(none)", ""),
    ("gemini", "gemini"),
    ("openai", "openai"),
    ("openrouter", "openrouter"),
    ("ollama", "ollama"),
]


def options_with_value(
    base_options: list[tuple[str, str]],
    value: str | None,
) -> list[tuple[str, str]]:
    """Return base_options, prepending value if it is non-empty and not yet present."""
    if value is None:
        return list(base_options)
    known = {opt_val for _, opt_val in base_options}
    if value in known:
        return list(base_options)
    label = value or "(none)"
    return [(label, value), *base_options]


def set_select_value(
    select: Select[str],
    base_options: list[tuple[str, str]],
    value: str | None,
    *,
    default: str,
) -> None:
    """Safely assign value to a Select, preserving custom config values if present."""
    target = default if value is None else value
    resolved_options = options_with_value(base_options, target)
    if len(resolved_options) != len(base_options):
        select.set_options(resolved_options)
    select.value = target
