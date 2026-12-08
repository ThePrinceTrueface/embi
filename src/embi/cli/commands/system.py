"""Setup and diagnostic commands."""

from enum import StrEnum
from typing import Annotated

import typer

from embi import APP_NAME
from embi.ai.provider import check_provider_api_key, get_provider_defaults
from embi.cli.presentation import (
    render_diagnostic_report,
    render_error,
    render_header,
    render_status,
    render_success,
)
from embi.config.manager import ConfigError, ConfigManager
from embi.config.secrets import SecretStorageError, set_api_key
from embi.config.settings import (
    CollisionPolicy,
    DefaultEntrypoint,
    EmbiConfig,
    FilenameStyle,
)
from embi.diagnostics.doctor import run_diagnostics
from embi.execution.process import resolve_binary_path, validate_binary
from embi.planning.models import THUMBNAIL_FORMATS, ThumbnailMode, normalize_thumbnail_format
from embi.planning.validation import ValidationErrorDetail, validate_output_directory


class SetupSection(StrEnum):
    """Selectable configuration sections for the setup wizard."""

    TOOLS = "tools"
    DOWNLOAD = "download"
    AI = "ai"


def _configure_tools(
    config: EmbiConfig,
    *,
    ffmpeg_path: str | None,
    ffprobe_path: str | None,
    non_interactive: bool,
) -> None:
    """Configure and validate external FFmpeg/FFprobe binaries."""
    detected_ffmpeg = ffmpeg_path or config.tools.ffmpeg_path or resolve_binary_path("ffmpeg") or ""
    detected_ffprobe = (
        ffprobe_path or config.tools.ffprobe_path or resolve_binary_path("ffprobe") or ""
    )

    if not non_interactive and ffmpeg_path is None:
        detected_ffmpeg = typer.prompt(
            "FFmpeg executable path (leave blank to skip)",
            default=detected_ffmpeg,
            show_default=bool(detected_ffmpeg),
        )
    if not non_interactive and ffprobe_path is None:
        detected_ffprobe = typer.prompt(
            "FFprobe executable path (leave blank to skip)",
            default=detected_ffprobe,
            show_default=bool(detected_ffprobe),
        )

    if detected_ffmpeg.strip():
        ff_res = validate_binary("ffmpeg", detected_ffmpeg)
        if not ff_res.available:
            render_error("FFmpeg validation failed.", ff_res.error)
            raise typer.Exit(code=1)
        render_status("SUCCESS", f"FFmpeg: Valid ({ff_res.version})")
        config.tools.ffmpeg_path = ff_res.path or detected_ffmpeg.strip()
    else:
        render_status("WARNING", "FFmpeg not configured; stream merging/conversion unavailable.")

    if detected_ffprobe.strip():
        fp_res = validate_binary("ffprobe", detected_ffprobe)
        if not fp_res.available:
            render_error("FFprobe validation failed.", fp_res.error)
            raise typer.Exit(code=1)
        render_status("SUCCESS", f"FFprobe: Valid ({fp_res.version})")
        config.tools.ffprobe_path = fp_res.path or detected_ffprobe.strip()
    else:
        render_status("WARNING", "FFprobe not configured; stream inspection unavailable.")


def _configure_download(
    config: EmbiConfig,
    *,
    output_dir: str | None,
    filename_style: FilenameStyle | None,
    collision_policy: CollisionPolicy | None,
    quality: str | None,
    audio_quality: str | None,
    container: str | None,
    audio_format: str | None,
    audio_language: str | None,
    fallback_language_enabled: bool | None,
    fallback_language: str | None,
    thumbnail: bool | None,
    thumbnail_mode: ThumbnailMode | None,
    thumbnail_format: str | None,
    subtitles: bool | None,
    subtitle_languages: list[str] | None,
    cookies: str | None,
    impersonate: str | None,
    sleep_subtitles: float | None,
    sleep_interval: float | None,
    ignore_subtitle_errors: bool | None,
    max_parallel: int | None,
    non_interactive: bool,
) -> None:
    """Configure default output directory, media preferences, and subtitle/thumbnail defaults."""
    resolved_output = output_dir if output_dir is not None else config.output.directory
    resolved_filename_style = (
        filename_style if filename_style is not None else config.output.filename_style
    )
    resolved_collision_policy = (
        collision_policy if collision_policy is not None else config.output.collision_policy
    )
    resolved_quality = quality if quality is not None else config.download.quality
    resolved_audio_quality = (
        audio_quality if audio_quality is not None else config.download.audio_quality
    )
    resolved_container = container if container is not None else config.download.container
    resolved_audio_fmt = audio_format if audio_format is not None else config.download.audio_format
    resolved_audio_lang = (
        audio_language if audio_language is not None else config.download.audio_language
    )
    resolved_fallback_enabled = (
        fallback_language_enabled
        if fallback_language_enabled is not None
        else config.download.fallback_language_enabled
    )
    resolved_fallback_lang = (
        fallback_language if fallback_language is not None else config.download.fallback_language
    )
    resolved_thumb = thumbnail if thumbnail is not None else config.download.thumbnail
    resolved_thumb_mode = (
        thumbnail_mode if thumbnail_mode is not None else config.download.thumbnail_mode
    )
    resolved_thumb_format = normalize_thumbnail_format(
        thumbnail_format if thumbnail_format is not None else config.download.thumbnail_format
    )
    resolved_subs = subtitles if subtitles is not None else config.subtitles.enabled
    resolved_sub_langs = (
        subtitle_languages if subtitle_languages is not None else list(config.subtitles.languages)
    )
    resolved_cookies = cookies if cookies is not None else config.download.cookies
    resolved_impersonate = impersonate if impersonate is not None else config.download.impersonate
    resolved_sleep_subtitles = (
        sleep_subtitles if sleep_subtitles is not None else config.download.sleep_subtitles
    )
    resolved_sleep_interval = (
        sleep_interval if sleep_interval is not None else config.download.sleep_interval
    )
    resolved_ignore_sub_errors = (
        ignore_subtitle_errors
        if ignore_subtitle_errors is not None
        else config.download.ignore_subtitle_errors
    )
    resolved_max_parallel = (
        max_parallel if max_parallel is not None else config.download.max_parallel
    )

    if not non_interactive:
        if output_dir is None:
            resolved_output = typer.prompt("Default output directory", default=resolved_output)
        if filename_style is None:
            style_str = typer.prompt(
                "Default filename style (title, title_brackets, title_parens)",
                default=resolved_filename_style.value,
            )
            try:
                resolved_filename_style = FilenameStyle(style_str.strip().lower())
            except ValueError as exc:
                render_error(
                    "Invalid filename style.",
                    "Expected one of: title, title_brackets, title_parens.",
                )
                raise typer.Exit(code=1) from exc
        if collision_policy is None:
            policy_str = typer.prompt(
                "On file exists (ask, rename, overwrite, skip)",
                default=resolved_collision_policy.value,
            )
            try:
                resolved_collision_policy = CollisionPolicy(policy_str.strip().lower())
            except ValueError as exc:
                render_error(
                    "Invalid collision policy.",
                    "Expected one of: ask, rename, overwrite, skip.",
                )
                raise typer.Exit(code=1) from exc
        if quality is None:
            resolved_quality = typer.prompt(
                "Default video quality (e.g. best-compatible, 1080p, 720p)",
                default=resolved_quality,
            )
        if audio_quality is None:
            resolved_audio_quality = typer.prompt(
                "Default audio quality (e.g. 192kbps, 182kbps, best)",
                default=resolved_audio_quality,
            )
        if container is None:
            resolved_container = typer.prompt(
                "Default container (mp4, mkv, webm)", default=resolved_container
            )
        if audio_format is None:
            resolved_audio_fmt = typer.prompt(
                "Default audio format (m4a, mp3, opus, flac)", default=resolved_audio_fmt
            )
        if audio_language is None:
            resolved_audio_lang = typer.prompt(
                "Default audio language (e.g. original, fr, en)",
                default=resolved_audio_lang,
            )
        if fallback_language_enabled is None:
            resolved_fallback_enabled = typer.confirm(
                "Enable fallback language when primary language is unavailable?",
                default=resolved_fallback_enabled,
            )
        if resolved_fallback_enabled and fallback_language is None:
            resolved_fallback_lang = typer.prompt(
                "Default fallback language (e.g. original, en, fr)",
                default=resolved_fallback_lang,
            )
        if thumbnail is None:
            resolved_thumb = typer.confirm(
                "Download thumbnails by default?", default=resolved_thumb
            )
        if resolved_thumb and thumbnail_mode is None:
            mode_str = typer.prompt(
                "Default thumbnail mode (embed, sidecar, both)",
                default=resolved_thumb_mode.value,
            )
            try:
                resolved_thumb_mode = ThumbnailMode(mode_str.strip().lower())
            except ValueError as exc:
                render_error(
                    "Invalid thumbnail mode.",
                    "Expected one of: embed, sidecar, both.",
                )
                raise typer.Exit(code=1) from exc
        if resolved_thumb and thumbnail_format is None:
            fmt_str = typer.prompt(
                f"Default thumbnail format ({', '.join(THUMBNAIL_FORMATS)})",
                default=resolved_thumb_format,
            )
            resolved_thumb_format = normalize_thumbnail_format(fmt_str)
        if subtitles is None:
            resolved_subs = typer.confirm("Enable subtitles by default?", default=resolved_subs)
        if resolved_subs and subtitle_languages is None:
            langs_raw = typer.prompt(
                "Default subtitle languages (comma-separated, e.g. fr,en)",
                default=",".join(resolved_sub_langs),
                show_default=bool(resolved_sub_langs),
            )
            resolved_sub_langs = [part.strip() for part in langs_raw.split(",") if part.strip()]
        if cookies is None:
            resolved_cookies = typer.prompt(
                "Optional yt-dlp cookies (file path or Cookie header, leave blank to skip)",
                default=resolved_cookies,
                show_default=bool(resolved_cookies),
            )
        if impersonate is None:
            resolved_impersonate = typer.prompt(
                "Browser impersonation target for yt-dlp (e.g. chrome, or 'none' to disable)",
                default=resolved_impersonate or "none",
            )
        if sleep_subtitles is None:
            resolved_sleep_subtitles = typer.prompt(
                "Seconds to wait before each subtitle request (0-120)",
                default=resolved_sleep_subtitles,
                type=float,
            )
        if sleep_interval is None:
            resolved_sleep_interval = typer.prompt(
                "Seconds to wait before each media download (0-120)",
                default=resolved_sleep_interval,
                type=float,
            )
        if ignore_subtitle_errors is None:
            resolved_ignore_sub_errors = typer.confirm(
                "Keep main video/audio if subtitle retrieval fails (e.g. HTTP 429)?",
                default=resolved_ignore_sub_errors,
            )
        if max_parallel is None:
            resolved_max_parallel = typer.prompt(
                "Max parallel TUI downloads (1-5)",
                default=resolved_max_parallel,
                type=int,
            )

    if not 0.0 <= float(resolved_sleep_subtitles) <= 120.0:
        render_error(
            "Invalid sleep_subtitles value.", "Expected a number between 0 and 120 seconds."
        )
        raise typer.Exit(code=1)
    if not 0.0 <= float(resolved_sleep_interval) <= 120.0:
        render_error(
            "Invalid sleep_interval value.", "Expected a number between 0 and 120 seconds."
        )
        raise typer.Exit(code=1)
    if resolved_thumb_format not in THUMBNAIL_FORMATS:
        render_error(
            "Invalid thumbnail format.",
            f"Expected one of: {', '.join(THUMBNAIL_FORMATS)}.",
        )
        raise typer.Exit(code=1)
    if not 1 <= int(resolved_max_parallel) <= 5:
        render_error("Invalid max parallel value.", "Expected an integer between 1 and 5.")
        raise typer.Exit(code=1)

    try:
        validated_dir = validate_output_directory(resolved_output)
    except ValidationErrorDetail as exc:
        render_error("Invalid output directory.", str(exc))
        raise typer.Exit(code=1) from exc

    config.output.directory = resolved_output.strip() or str(validated_dir)
    config.output.filename_style = resolved_filename_style
    config.output.collision_policy = resolved_collision_policy
    config.download.quality = resolved_quality.strip() or "best-compatible"
    config.download.audio_quality = resolved_audio_quality.strip() or "192kbps"
    config.download.container = resolved_container.strip() or "mp4"
    config.download.audio_format = resolved_audio_fmt.strip().lower() or "m4a"
    config.download.audio_language = resolved_audio_lang.strip() or "original"
    config.download.fallback_language_enabled = resolved_fallback_enabled
    config.download.fallback_language = resolved_fallback_lang.strip() or "original"
    config.download.thumbnail = resolved_thumb
    config.download.thumbnail_mode = resolved_thumb_mode
    config.download.thumbnail_format = resolved_thumb_format
    config.subtitles.enabled = resolved_subs
    config.subtitles.languages = resolved_sub_langs
    clean_impersonate = resolved_impersonate.strip()
    config.download.cookies = resolved_cookies.strip()
    config.download.impersonate = (
        "" if clean_impersonate.lower() in {"none", "off", "false"} else clean_impersonate
    )
    config.download.sleep_subtitles = float(resolved_sleep_subtitles)
    config.download.sleep_interval = float(resolved_sleep_interval)
    config.download.ignore_subtitle_errors = resolved_ignore_sub_errors
    config.download.max_parallel = int(resolved_max_parallel)

    render_status(
        "SUCCESS",
        f"Download defaults: dir={config.output.directory}, quality={config.download.quality}, "
        f"container={config.download.container}, audio={config.download.audio_language}, "
        f"max_parallel={config.download.max_parallel}",
    )


def _configure_ai(
    config: EmbiConfig,
    *,
    ai_enabled: bool | None,
    ai_provider: str | None,
    ai_model: str | None,
    ai_base_url: str | None,
    ai_api_key: str | None,
    non_interactive: bool,
) -> None:
    """Configure AI assistant provider, model, endpoint, and API key in OS keyring."""
    enabled = ai_enabled if ai_enabled is not None else config.ai.enabled
    provider = ai_provider if ai_provider is not None else config.ai.provider
    model = ai_model if ai_model is not None else config.ai.model
    base_url = ai_base_url if ai_base_url is not None else config.ai.base_url
    api_key_value = ai_api_key

    if not non_interactive:
        if ai_enabled is None:
            enabled = typer.confirm(
                "Enable AI natural-language planning ('embi ask')?",
                default=enabled or bool(ai_provider or ai_model or ai_api_key),
            )
        if enabled:
            if ai_provider is None:
                provider = typer.prompt(
                    "AI provider (gemini, openai, openrouter, ollama, custom)",
                    default=provider or "gemini",
                )
            provider_changed = provider.strip().lower() != config.ai.provider.strip().lower()
            if provider_changed:
                if ai_model is None:
                    model = ""
                if ai_base_url is None:
                    base_url = ""
            default_url, default_model = get_provider_defaults(provider)
            if ai_model is None:
                model = typer.prompt(
                    "AI model name",
                    default=model or default_model,
                    show_default=bool(model or default_model),
                )
            if ai_base_url is None:
                base_url = typer.prompt(
                    "AI base URL (leave blank for provider default)",
                    default=base_url or default_url,
                    show_default=bool(base_url or default_url),
                )
            if api_key_value is None and (provider.strip().lower() or "gemini") != "ollama":
                api_key_value = typer.prompt(
                    "AI API key (stored in OS keyring, leave blank to keep/skip)",
                    default="",
                    hide_input=True,
                    show_default=False,
                )
    elif (ai_provider or ai_model or ai_base_url or ai_api_key) and ai_enabled is None:
        enabled = True

    if enabled:
        clean_provider = provider.strip().lower() or "gemini"
        provider_changed = clean_provider != config.ai.provider.strip().lower()
        if provider_changed:
            if ai_model is None and non_interactive:
                model = ""
            if ai_base_url is None and non_interactive:
                base_url = ""
        default_url, default_model = get_provider_defaults(clean_provider)
        config.ai.enabled = True
        config.ai.provider = clean_provider
        config.ai.model = model.strip() or default_model
        config.ai.base_url = base_url.strip() or default_url

        if api_key_value and api_key_value.strip():
            try:
                set_api_key(clean_provider, api_key_value.strip())
            except SecretStorageError as exc:
                render_error("Failed to store AI API key in OS keyring.", str(exc))
                raise typer.Exit(code=1) from exc

        has_key, env_names = check_provider_api_key(clean_provider)
        if has_key:
            render_status(
                "SUCCESS",
                f"AI configured: provider={config.ai.provider}, model={config.ai.model}",
            )
        else:
            render_status(
                "WARNING",
                f"AI configured ({config.ai.provider}/{config.ai.model}), but no API key "
                f"is stored in OS keyring or env ({', '.join(env_names)}).",
            )
    else:
        config.ai.enabled = False
        render_status("INFO", "AI assistant disabled.")


def setup_command(
    ffmpeg_path: str | None = typer.Option(
        None, "--ffmpeg-path", help="Explicit path to FFmpeg executable."
    ),
    ffprobe_path: str | None = typer.Option(
        None, "--ffprobe-path", help="Explicit path to FFprobe executable."
    ),
    output_dir: str | None = typer.Option(
        None, "--output-dir", "-p", help="Default download output directory."
    ),
    filename_style: Annotated[
        FilenameStyle | None,
        typer.Option(
            "--filename-style",
            help="Default filename style: title, title_brackets, or title_parens.",
        ),
    ] = None,
    collision_policy: Annotated[
        CollisionPolicy | None,
        typer.Option(
            "--collision-policy",
            help="When output file already exists: ask, rename, overwrite, or skip.",
        ),
    ] = None,
    quality: str | None = typer.Option(
        None, "--quality", "-q", help="Default video resolution (e.g. best-compatible, 1080p)."
    ),
    audio_quality: str | None = typer.Option(
        None,
        "--audio-quality",
        "-aq",
        help="Default audio quality/bitrate (e.g. 192kbps, 182kbps, best).",
    ),
    container: str | None = typer.Option(
        None, "--container", "-vf", help="Default media container format (e.g. mp4, mkv)."
    ),
    audio_format: str | None = typer.Option(
        None, "--audio-format", "-af", help="Default audio format (e.g. m4a, mp3, opus)."
    ),
    audio_language: str | None = typer.Option(
        None, "--audio-language", "-l", help="Default audio language (e.g. original, fr, en)."
    ),
    fallback_language_enabled: bool | None = typer.Option(
        None,
        "--fallback-language-enabled/--no-fallback-language",
        help="Enable fallback language when requested language is unavailable.",
    ),
    fallback_language: str | None = typer.Option(
        None,
        "--fallback-language",
        help="Default fallback language (e.g. original, en, fr).",
    ),
    thumbnail: bool | None = typer.Option(
        None, "--thumbnail/--no-thumbnail", "-t", help="Enable thumbnail download by default."
    ),
    thumbnail_mode: Annotated[
        ThumbnailMode | None,
        typer.Option(
            "--thumbnail-mode",
            help="Default thumbnail handling: embed, sidecar, or both.",
        ),
    ] = None,
    thumbnail_format: Annotated[
        str | None,
        typer.Option(
            "--thumbnail-format",
            "-tf",
            help="Default thumbnail format: original, jpg, png, or webp.",
        ),
    ] = None,
    subtitles: bool | None = typer.Option(
        None, "--subtitles/--no-subtitles", "-s", help="Enable subtitle retrieval by default."
    ),
    subtitle_languages: Annotated[
        list[str] | None,
        typer.Option("--subtitle-language", "-sl", help="Default subtitle language(s)."),
    ] = None,
    cookies: str | None = typer.Option(
        None,
        "--cookies",
        help="Optional yt-dlp cookies (path to cookies.txt or raw Cookie header string).",
    ),
    impersonate: str | None = typer.Option(
        None,
        "--impersonate",
        help="Default yt-dlp browser impersonation target (e.g. chrome, or 'none' to disable).",
    ),
    sleep_subtitles: Annotated[
        float | None,
        typer.Option(
            "--sleep-subtitles",
            min=0.0,
            max=120.0,
            help="Default seconds to wait before each subtitle request (0-120).",
        ),
    ] = None,
    sleep_interval: Annotated[
        float | None,
        typer.Option(
            "--sleep-interval",
            min=0.0,
            max=120.0,
            help="Default seconds to wait before each media download (0-120).",
        ),
    ] = None,
    ignore_subtitle_errors: bool | None = typer.Option(
        None,
        "--ignore-subtitle-errors/--no-ignore-subtitle-errors",
        help="Keep main video/audio when subtitle retrieval fails.",
    ),
    max_parallel: Annotated[
        int | None,
        typer.Option(
            "--max-parallel",
            "-j",
            help="Max parallel TUI downloads (1-5, default 3).",
            min=1,
            max=5,
        ),
    ] = None,
    ai: bool | None = typer.Option(
        None, "--ai/--no-ai", help="Enable or disable AI planning ('embi ask')."
    ),
    ai_provider: str | None = typer.Option(
        None, "--ai-provider", help="AI provider (gemini, openai, openrouter, ollama, custom)."
    ),
    ai_model: str | None = typer.Option(None, "--ai-model", help="AI model identifier."),
    ai_base_url: str | None = typer.Option(
        None, "--ai-base-url", help="Custom OpenAI-compatible base URL."
    ),
    ai_api_key: str | None = typer.Option(
        None, "--ai-api-key", help="AI API key stored securely in the OS keyring."
    ),
    default_entrypoint: Annotated[
        DefaultEntrypoint | None,
        typer.Option(
            "--default-entrypoint",
            help="Default action when 'embi' is run without arguments: tui, help, or chat.",
        ),
    ] = None,
    only: Annotated[
        list[SetupSection] | None,
        typer.Option("--only", help="Configure only specific section(s): tools, download, ai."),
    ] = None,
    reset: bool = typer.Option(
        False, "--reset", help="Start from factory default settings before applying options."
    ),
    doctor: bool = typer.Option(
        False, "--doctor", help="Run full diagnostics after saving configuration."
    ),
    non_interactive: bool = typer.Option(
        False, "--non-interactive", "-n", help="Do not prompt for missing values."
    ),
) -> None:
    """Run guided or scripted setup for tools, download defaults, and AI configuration."""
    render_header(APP_NAME, "Setup")

    manager = ConfigManager()
    if reset:
        config = EmbiConfig()
        render_status("INFO", "Starting from default configuration (--reset).")
    else:
        try:
            config = manager.load()
        except ConfigError as exc:
            render_error("Existing configuration is invalid.", str(exc))
            raise typer.Exit(code=1) from exc

    selected = set(only) if only else {SetupSection.TOOLS, SetupSection.DOWNLOAD, SetupSection.AI}

    if SetupSection.TOOLS in selected:
        _configure_tools(
            config,
            ffmpeg_path=ffmpeg_path,
            ffprobe_path=ffprobe_path,
            non_interactive=non_interactive,
        )

    if SetupSection.DOWNLOAD in selected:
        _configure_download(
            config,
            output_dir=output_dir,
            filename_style=filename_style,
            collision_policy=collision_policy,
            quality=quality,
            audio_quality=audio_quality,
            container=container,
            audio_format=audio_format,
            audio_language=audio_language,
            fallback_language_enabled=fallback_language_enabled,
            fallback_language=fallback_language,
            thumbnail=thumbnail,
            thumbnail_mode=thumbnail_mode,
            thumbnail_format=thumbnail_format,
            subtitles=subtitles,
            subtitle_languages=subtitle_languages,
            cookies=cookies,
            impersonate=impersonate,
            sleep_subtitles=sleep_subtitles,
            sleep_interval=sleep_interval,
            ignore_subtitle_errors=ignore_subtitle_errors,
            max_parallel=max_parallel,
            non_interactive=non_interactive,
        )

    if SetupSection.AI in selected:
        _configure_ai(
            config,
            ai_enabled=ai,
            ai_provider=ai_provider,
            ai_model=ai_model,
            ai_base_url=ai_base_url,
            ai_api_key=ai_api_key,
            non_interactive=non_interactive,
        )

    if default_entrypoint is not None:
        config.interaction.default_entrypoint = default_entrypoint
        render_status(
            "SUCCESS",
            f"Default entrypoint: {config.interaction.default_entrypoint.value}",
        )
    elif not non_interactive and (only is None or SetupSection.DOWNLOAD in selected):
        ep_raw = typer.prompt(
            "Default entrypoint when running 'embi' without arguments (tui, help, chat)",
            default=config.interaction.default_entrypoint.value,
        )
        try:
            config.interaction.default_entrypoint = DefaultEntrypoint(ep_raw.strip().lower())
        except ValueError as exc:
            render_error(
                "Invalid default entrypoint.",
                "Expected one of: tui, help, chat.",
            )
            raise typer.Exit(code=1) from exc

    saved_path = manager.save(config)
    render_success(f"Configuration saved to '{saved_path}'.")

    if doctor:
        doctor_command()


def doctor_command() -> None:
    """Diagnose Embi AI runtime, configuration, and external tool availability."""
    render_header(APP_NAME, "Doctor")

    manager = ConfigManager()
    config_error: str | None = None
    config_loaded = manager.exists()
    try:
        cfg = manager.load()
    except ConfigError as exc:
        config_error = str(exc)
        cfg = EmbiConfig()

    report = run_diagnostics(
        config_path=manager.config_path,
        config_loaded=config_loaded,
        config_error=config_error,
        ffmpeg_path=cfg.tools.ffmpeg_path,
        ffprobe_path=cfg.tools.ffprobe_path,
        output_directory=cfg.output.directory,
        ai_enabled=cfg.ai.enabled,
        ai_provider=cfg.ai.provider,
        ai_model=cfg.ai.model,
    )
    render_diagnostic_report(report)
    if not report.healthy:
        raise typer.Exit(code=1)
