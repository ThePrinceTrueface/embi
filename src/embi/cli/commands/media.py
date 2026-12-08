"""Media acquisition and inspection commands."""

from pathlib import Path
from typing import Annotated

import typer
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TransferSpeedColumn

from embi import APP_NAME
from embi.ai.orchestrator import AIChatSession, AIOrchestrationError, AIOrchestrator
from embi.ai.provider import AIProviderError, create_ai_provider
from embi.ai.tool_registry import ToolRegistry
from embi.cli.arguments import build_media_request
from embi.cli.presentation import (
    console,
    render_chat_reply,
    render_download_media_info,
    render_download_result,
    render_error,
    render_format_table,
    render_header,
    render_metadata,
    render_plan,
    render_status,
)
from embi.config.manager import ConfigError, ConfigManager
from embi.config.settings import CollisionPolicy, DownloadConfig, EmbiConfig
from embi.execution.executor import DownloadExecutor
from embi.execution.process import validate_binary
from embi.execution.ytdlp_adapter import YtDlpError, describe_download_stage
from embi.media.inspector import MediaInspector
from embi.planning.models import DownloadPlan, MediaRequest, PlanStatus, ThumbnailMode
from embi.planning.planner import build_download_plan
from embi.planning.validation import ValidationErrorDetail, validate_media_url


def download_command(
    url: str = typer.Argument(..., help="Media URL to download."),
    audio_language: str | None = typer.Option(
        None, "--audio-language", "-l", help="Requested audio language code (e.g. fr, en)."
    ),
    video_format: str | None = typer.Option(
        None, "--video-format", "-vf", help="Preferred video/container format (e.g. mp4)."
    ),
    audio_format: str | None = typer.Option(
        None,
        "--audio-format",
        "-af",
        help="Preferred audio format in audio-only mode (e.g. m4a, mp3, opus, flac).",
    ),
    thumbnail: bool | None = typer.Option(
        None, "--thumbnail/--no-thumbnail", "-t", help="Retrieve thumbnail image."
    ),
    thumbnail_mode: Annotated[
        ThumbnailMode | None,
        typer.Option(
            "--thumbnail-mode",
            help="How to handle thumbnail: embed into media (default), sidecar file, or both.",
        ),
    ] = None,
    thumbnail_format: str | None = typer.Option(
        None,
        "--thumbnail-format",
        "-tf",
        help="Thumbnail format conversion: original (best native), jpg, png, or webp.",
    ),
    quality: str | None = typer.Option(
        None, "--quality", "-q", help="Requested video resolution (e.g. 720p, 1080p)."
    ),
    subtitles: bool | None = typer.Option(
        None, "--subtitles/--no-subtitles", "-s", help="Enable subtitle retrieval."
    ),
    subtitle_format: str | None = typer.Option(
        None, "--subtitle-format", "-sf", help="Subtitle output format (e.g. srt, vtt)."
    ),
    audio_only: bool = typer.Option(
        False, "--audio-only", "-a", help="Download audio stream only."
    ),
    video_only: bool = typer.Option(False, "--video", "-v", help="Download video mode."),
    subtitles_only: bool = typer.Option(
        False,
        "--subtitles-only",
        "-so",
        help="Download subtitles only (enables subtitles without requiring -s).",
    ),
    thumbnail_only: bool = typer.Option(
        False,
        "--thumbnail-only",
        "-to",
        help="Download best-quality thumbnail only.",
    ),
    subtitle_languages: Annotated[
        list[str] | None,
        typer.Option("--subtitle-language", "-sl", help="Requested subtitle language(s)."),
    ] = None,
    subtitles_auto: bool | None = typer.Option(
        None, "--subtitles-auto/--no-subtitles-auto", "-sa", help="Permit automatic subtitles."
    ),
    output_filename: str | None = typer.Option(
        None, "--output", "-o", help="Output filename (without path separators)."
    ),
    output_dir: str | None = typer.Option(None, "--path", "-p", help="Destination directory."),
    embed_metadata: bool = typer.Option(
        False, "--embed-metadata", "-c", help="Preserve or embed metadata where supported."
    ),
    non_interactive: bool = typer.Option(
        False, "--non-interactive", "-n", help="Disable interactive prompts."
    ),
    auto: bool = typer.Option(
        False, "--auto", help="Apply configured fallback policies without prompting."
    ),
    ignore_cookies: bool = typer.Option(
        False, "--ignore-cookies", help="Ignore configured yt-dlp cookies for this request."
    ),
    impersonate: str | None = typer.Option(
        None,
        "--impersonate",
        help="Browser impersonation target (e.g. chrome, or 'none' to disable).",
    ),
    sleep_subtitles: Annotated[
        float | None,
        typer.Option(
            "--sleep-subtitles",
            min=0.0,
            max=120.0,
            help="Seconds to wait before each subtitle download.",
        ),
    ] = None,
    sleep_interval: Annotated[
        float | None,
        typer.Option(
            "--sleep-interval",
            min=0.0,
            max=120.0,
            help="Seconds to wait before each media download.",
        ),
    ] = None,
    ignore_subtitle_errors: bool | None = typer.Option(
        None,
        "--ignore-subtitle-errors/--no-ignore-subtitle-errors",
        help="Keep main video/audio if subtitle retrieval fails (e.g. HTTP 429).",
    ),
    debug: bool = typer.Option(False, "--debug", "-d", help="Enable diagnostic/debug output."),
) -> None:
    """Download media from a supported URL."""
    try:
        config = ConfigManager().load()
        request = build_media_request(
            url=url,
            config=config,
            audio_language=audio_language,
            video_format=video_format,
            audio_format=audio_format,
            thumbnail=thumbnail,
            thumbnail_mode=thumbnail_mode,
            thumbnail_format=thumbnail_format,
            quality=quality,
            subtitles=subtitles,
            subtitle_format=subtitle_format,
            audio_only=audio_only,
            video_only=video_only,
            subtitles_only=subtitles_only,
            thumbnail_only=thumbnail_only,
            subtitle_languages=subtitle_languages,
            subtitles_auto=subtitles_auto,
            output_filename=output_filename,
            output_dir=output_dir,
            embed_metadata=embed_metadata,
            non_interactive=non_interactive,
            auto=auto,
            debug=debug,
            ignore_cookies=ignore_cookies,
        )
    except (ConfigError, ValidationErrorDetail) as exc:
        render_error("Invalid download request.", str(exc))
        raise typer.Exit(code=1) from exc

    effective_download = _resolve_download_config(
        config,
        impersonate=impersonate,
        sleep_subtitles=sleep_subtitles,
        sleep_interval=sleep_interval,
        ignore_subtitle_errors=ignore_subtitle_errors,
    )
    _execute_media_request(request, config, download_config=effective_download)


def audio_command(
    url: str = typer.Argument(..., help="Media URL to download as audio."),
    audio_format: str | None = typer.Option(
        None,
        "--audio-format",
        "-af",
        help="Target audio format (default: m4a, e.g. mp3, opus, flac).",
    ),
    audio_language: str | None = typer.Option(
        None,
        "--audio-language",
        "-l",
        help="Requested audio language code (defaults to 'original').",
    ),
    thumbnail: bool | None = typer.Option(
        None,
        "--thumbnail/--no-thumbnail",
        "-t",
        help="Embed thumbnail cover art (enabled by default in audio mode).",
    ),
    thumbnail_mode: Annotated[
        ThumbnailMode | None,
        typer.Option(
            "--thumbnail-mode",
            help="How to handle thumbnail: embed into media (default), sidecar file, or both.",
        ),
    ] = None,
    thumbnail_format: str | None = typer.Option(
        None,
        "--thumbnail-format",
        "-tf",
        help="Thumbnail format conversion: original (best native), jpg, png, or webp.",
    ),
    output_filename: str | None = typer.Option(
        None, "--output", "-o", help="Output filename (without path separators)."
    ),
    output_dir: str | None = typer.Option(None, "--path", "-p", help="Destination directory."),
    embed_metadata: bool = typer.Option(
        False, "--embed-metadata", "-c", help="Preserve or embed metadata where supported."
    ),
    non_interactive: bool = typer.Option(
        False, "--non-interactive", "-n", help="Disable interactive prompts."
    ),
    auto: bool = typer.Option(
        False, "--auto", help="Apply configured fallback policies without prompting."
    ),
    ignore_cookies: bool = typer.Option(
        False, "--ignore-cookies", help="Ignore configured yt-dlp cookies for this request."
    ),
    impersonate: str | None = typer.Option(
        None,
        "--impersonate",
        help="Browser impersonation target (e.g. chrome, or 'none' to disable).",
    ),
    sleep_interval: Annotated[
        float | None,
        typer.Option(
            "--sleep-interval",
            min=0.0,
            max=120.0,
            help="Seconds to wait before each media download.",
        ),
    ] = None,
    debug: bool = typer.Option(False, "--debug", "-d", help="Enable diagnostic/debug output."),
) -> None:
    """Download audio only (defaults to original track, m4a format, and embedded thumbnail)."""
    try:
        config = ConfigManager().load()
        request = build_media_request(
            url=url,
            config=config,
            audio_language=audio_language or "original",
            audio_format=audio_format,
            thumbnail=True if thumbnail is None else thumbnail,
            thumbnail_mode=thumbnail_mode,
            thumbnail_format=thumbnail_format,
            audio_only=True,
            output_filename=output_filename,
            output_dir=output_dir,
            embed_metadata=embed_metadata,
            non_interactive=non_interactive,
            auto=auto,
            debug=debug,
            ignore_cookies=ignore_cookies,
        )
    except (ConfigError, ValidationErrorDetail) as exc:
        render_error("Invalid audio request.", str(exc))
        raise typer.Exit(code=1) from exc

    effective_download = _resolve_download_config(
        config,
        impersonate=impersonate,
        sleep_interval=sleep_interval,
    )
    _execute_media_request(request, config, download_config=effective_download)


def _resolve_download_config(
    config: EmbiConfig,
    *,
    impersonate: str | None = None,
    sleep_subtitles: float | None = None,
    sleep_interval: float | None = None,
    ignore_subtitle_errors: bool | None = None,
) -> DownloadConfig:
    """Return a DownloadConfig with any CLI network/resilience overrides applied."""
    updates: dict[str, object] = {}
    if impersonate is not None:
        cleaned = impersonate.strip()
        updates["impersonate"] = "" if cleaned.lower() in {"none", "off", "false"} else cleaned
    if sleep_subtitles is not None:
        updates["sleep_subtitles"] = sleep_subtitles
    if sleep_interval is not None:
        updates["sleep_interval"] = sleep_interval
    if ignore_subtitle_errors is not None:
        updates["ignore_subtitle_errors"] = ignore_subtitle_errors
    return config.download.model_copy(update=updates) if updates else config.download


def subtitles_command(
    url: str = typer.Argument(..., help="Media URL to download subtitles from."),
    subtitle_languages: Annotated[
        list[str] | None,
        typer.Option("--subtitle-language", "-sl", help="Requested subtitle language(s)."),
    ] = None,
    subtitle_format: str | None = typer.Option(
        None, "--subtitle-format", "-sf", help="Subtitle output format (e.g. srt, vtt)."
    ),
    subtitles_auto: bool | None = typer.Option(
        None, "--subtitles-auto/--no-subtitles-auto", "-sa", help="Permit automatic subtitles."
    ),
    output_filename: str | None = typer.Option(
        None, "--output", "-o", help="Output filename (without path separators)."
    ),
    output_dir: str | None = typer.Option(None, "--path", "-p", help="Destination directory."),
    non_interactive: bool = typer.Option(
        False, "--non-interactive", "-n", help="Disable interactive prompts."
    ),
    auto: bool = typer.Option(
        False, "--auto", help="Apply configured fallback policies without prompting."
    ),
    ignore_cookies: bool = typer.Option(
        False, "--ignore-cookies", help="Ignore configured yt-dlp cookies for this request."
    ),
    impersonate: str | None = typer.Option(
        None,
        "--impersonate",
        help="Browser impersonation target (e.g. chrome, or 'none' to disable).",
    ),
    sleep_subtitles: Annotated[
        float | None,
        typer.Option(
            "--sleep-subtitles",
            min=0.0,
            max=120.0,
            help="Seconds to wait before each subtitle download.",
        ),
    ] = None,
    sleep_interval: Annotated[
        float | None,
        typer.Option(
            "--sleep-interval",
            min=0.0,
            max=120.0,
            help="Seconds to wait before each media download.",
        ),
    ] = None,
    debug: bool = typer.Option(False, "--debug", "-d", help="Enable diagnostic/debug output."),
) -> None:
    """Download subtitles only (subtitles are enabled automatically)."""
    try:
        config = ConfigManager().load()
        request = build_media_request(
            url=url,
            config=config,
            subtitles=True,
            subtitles_only=True,
            subtitle_languages=subtitle_languages,
            subtitle_format=subtitle_format,
            subtitles_auto=subtitles_auto,
            output_filename=output_filename,
            output_dir=output_dir,
            non_interactive=non_interactive,
            auto=auto,
            debug=debug,
            ignore_cookies=ignore_cookies,
        )
    except (ConfigError, ValidationErrorDetail) as exc:
        render_error("Invalid subtitles request.", str(exc))
        raise typer.Exit(code=1) from exc

    effective_download = _resolve_download_config(
        config,
        impersonate=impersonate,
        sleep_subtitles=sleep_subtitles,
        sleep_interval=sleep_interval,
    )
    _execute_media_request(request, config, download_config=effective_download)


def thumbnail_command(
    url: str = typer.Argument(..., help="Media URL to download the best thumbnail from."),
    thumbnail_format: str | None = typer.Option(
        None,
        "--thumbnail-format",
        "-tf",
        help="Thumbnail format conversion: original (best native), jpg, png, or webp.",
    ),
    output_filename: str | None = typer.Option(
        None, "--output", "-o", help="Output filename (without path separators)."
    ),
    output_dir: str | None = typer.Option(None, "--path", "-p", help="Destination directory."),
    non_interactive: bool = typer.Option(
        False, "--non-interactive", "-n", help="Disable interactive prompts."
    ),
    auto: bool = typer.Option(
        False, "--auto", help="Apply configured fallback policies without prompting."
    ),
    ignore_cookies: bool = typer.Option(
        False, "--ignore-cookies", help="Ignore configured yt-dlp cookies for this request."
    ),
    impersonate: str | None = typer.Option(
        None,
        "--impersonate",
        help="Browser impersonation target (e.g. chrome, or 'none' to disable).",
    ),
    sleep_interval: Annotated[
        float | None,
        typer.Option(
            "--sleep-interval",
            min=0.0,
            max=120.0,
            help="Seconds to wait before each media download.",
        ),
    ] = None,
    debug: bool = typer.Option(False, "--debug", "-d", help="Enable diagnostic/debug output."),
) -> None:
    """Download the best-quality thumbnail only, with optional format conversion."""
    try:
        config = ConfigManager().load()
        request = build_media_request(
            url=url,
            config=config,
            thumbnail=True,
            thumbnail_only=True,
            thumbnail_format=thumbnail_format,
            output_filename=output_filename,
            output_dir=output_dir,
            non_interactive=non_interactive,
            auto=auto,
            debug=debug,
            ignore_cookies=ignore_cookies,
        )
    except (ConfigError, ValidationErrorDetail) as exc:
        render_error("Invalid thumbnail request.", str(exc))
        raise typer.Exit(code=1) from exc

    effective_download = _resolve_download_config(
        config,
        impersonate=impersonate,
        sleep_interval=sleep_interval,
    )
    _execute_media_request(request, config, download_config=effective_download)


def _execute_media_request(
    request: MediaRequest,
    config: EmbiConfig,
    *,
    download_config: DownloadConfig | None = None,
) -> None:
    """Inspect media, build/confirm a plan, and execute the download."""
    render_header(APP_NAME, "Media inspection & planning")
    render_status("CHECK", f"Inspecting {request.url}")

    effective_download = download_config or config.download
    active_cookies = "" if request.ignore_cookies else effective_download.cookies
    inspector = MediaInspector(cookies=active_cookies, download_config=effective_download)
    try:
        media = inspector.inspect(request.url)
    except YtDlpError as exc:
        render_error("Media inspection failed.", str(exc))
        raise typer.Exit(code=1) from exc

    plan = build_download_plan(request, media, config=config)
    render_plan(plan)

    if plan.status == PlanStatus.INFEASIBLE:
        raise typer.Exit(code=1)

    if plan.status == PlanStatus.NEEDS_CONFIRMATION:
        if not request.interactive:
            render_error("Confirmation required, but non-interactive mode is active.")
            raise typer.Exit(code=1)
        if not typer.confirm("Accept fallback plan and proceed?", default=False):
            render_status("CANCELLED", "Download cancelled by user.")
            raise typer.Exit(code=0)
        plan.status = PlanStatus.READY

    render_download_media_info(media, plan)
    executor = DownloadExecutor(cookies=active_cookies, download_config=effective_download)
    with Progress(
        TextColumn("[bold primary]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        console=console,
        transient=True,
    ) as progress:
        task_id = progress.add_task("Downloading", total=None)

        def _on_progress(status: dict[str, object]) -> None:
            hook_status = status.get("status")
            if hook_status == "postprocessing":
                stage = status.get("stage")
                label = stage if isinstance(stage, str) and stage else "Post-processing"
                progress.update(task_id, description=label)
                return
            if hook_status == "finished":
                progress.update(task_id, description="Processing")
                return
            total = status.get("total_bytes") or status.get("total_bytes_estimate")
            downloaded = status.get("downloaded_bytes")
            if isinstance(total, (int, float)) and total > 0:
                progress.update(
                    task_id,
                    description=describe_download_stage(status),
                    total=float(total),
                    completed=float(downloaded) if isinstance(downloaded, (int, float)) else 0.0,
                )

        try:
            ffmpeg_ok = validate_binary("ffmpeg", config.tools.ffmpeg_path).available
            result = executor.execute(
                plan,
                media,
                ffmpeg_available=ffmpeg_ok,
                progress_callback=_on_progress,
                filename_style=config.output.filename_style,
                filename_template=config.output.filename_template,
                collision_policy=config.output.collision_policy,
                collision_callback=(
                    _prompt_cli_collision
                    if config.interaction.mode == "interactive" and request.interactive
                    else None
                ),
            )
        except ValidationErrorDetail as exc:
            render_error("Plan validation failed.", str(exc))
            raise typer.Exit(code=1) from exc

    render_download_result(result)
    if not result.success:
        raise typer.Exit(code=1)


def inspect_command(
    url: str = typer.Argument(..., help="Media URL to inspect."),
    ignore_cookies: bool = typer.Option(
        False, "--ignore-cookies", help="Ignore configured yt-dlp cookies for this request."
    ),
    impersonate: str | None = typer.Option(
        None,
        "--impersonate",
        help="Browser impersonation target (e.g. chrome, or 'none' to disable).",
    ),
    debug: bool = typer.Option(False, "--debug", "-d", help="Enable diagnostic/debug output."),
) -> None:
    """Inspect available formats, audio tracks, and subtitles for a URL."""
    try:
        config = ConfigManager().load()
        validated_url = validate_media_url(url)
    except (ConfigError, ValidationErrorDetail) as exc:
        render_error("Invalid URL.", str(exc))
        raise typer.Exit(code=1) from exc

    render_header(APP_NAME, "Media inspection")
    render_status("CHECK", f"Inspecting {validated_url}")

    effective_download = _resolve_download_config(config, impersonate=impersonate)
    active_cookies = "" if ignore_cookies else effective_download.cookies
    inspector = MediaInspector(cookies=active_cookies, download_config=effective_download)
    try:
        media = inspector.inspect(validated_url)
    except YtDlpError as exc:
        render_error("Media inspection failed.", str(exc) if debug else str(exc))
        raise typer.Exit(code=1) from exc

    render_metadata(media)
    render_format_table(media)
    render_status("SUCCESS", "Inspection complete.")


def ask_command(
    prompt: str = typer.Argument(..., help="Natural-language media acquisition request."),
    non_interactive: bool = typer.Option(
        False, "--non-interactive", "-n", help="Disable interactive prompts."
    ),
    auto: bool = typer.Option(
        False, "--auto", help="Apply configured fallback policies without prompting."
    ),
    ignore_cookies: bool = typer.Option(
        False, "--ignore-cookies", help="Ignore configured yt-dlp cookies for this request."
    ),
) -> None:
    """Interpret a natural-language request using AI and execute a validated plan."""
    try:
        config = ConfigManager().load()
        provider = create_ai_provider(config.ai)
    except (ConfigError, AIProviderError) as exc:
        render_error("AI request cannot start.", str(exc))
        raise typer.Exit(code=1) from exc

    render_header(APP_NAME, "AI planning")
    render_status("CHECK", "Interpreting request and inspecting media...")

    active_cookies = "" if ignore_cookies else config.download.cookies
    inspector = MediaInspector(cookies=active_cookies, download_config=config.download)
    registry = ToolRegistry(inspector=inspector, config=config)
    orchestrator = AIOrchestrator(provider=provider, registry=registry, config=config)

    interactive = not non_interactive and config.interaction.mode == "interactive"
    try:
        outcome = orchestrator.interpret_and_plan(
            prompt,
            interactive=interactive,
            auto=auto,
        )
    except (AIProviderError, AIOrchestrationError, YtDlpError) as exc:
        render_error("AI planning failed.", str(exc))
        raise typer.Exit(code=1) from exc

    if outcome.needs_clarification:
        render_status("WARNING", outcome.clarification_question or "Clarification required.")
        raise typer.Exit(code=0)

    if outcome.plan is None or outcome.media is None:
        render_error("AI planning produced no executable plan.")
        raise typer.Exit(code=1)

    plan = outcome.plan
    render_plan(plan)

    if plan.status == PlanStatus.INFEASIBLE:
        raise typer.Exit(code=1)

    if plan.status == PlanStatus.NEEDS_CONFIRMATION:
        if not interactive:
            render_error("Confirmation required, but non-interactive mode is active.")
            raise typer.Exit(code=1)
        if not typer.confirm("Accept fallback plan and proceed?", default=False):
            render_status("CANCELLED", "Download cancelled by user.")
            raise typer.Exit(code=0)
        plan.status = PlanStatus.READY

    if (
        interactive
        and not auto
        and not typer.confirm("Execute this AI-planned download?", default=True)
    ):
        render_status("CANCELLED", "Download cancelled by user.")
        raise typer.Exit(code=0)

    render_download_media_info(outcome.media, plan)
    executor = DownloadExecutor(cookies=active_cookies, download_config=config.download)
    try:
        ffmpeg_ok = validate_binary("ffmpeg", config.tools.ffmpeg_path).available
        result = executor.execute(
            plan,
            outcome.media,
            ffmpeg_available=ffmpeg_ok,
            filename_style=config.output.filename_style,
            filename_template=config.output.filename_template,
            collision_policy=config.output.collision_policy,
            collision_callback=(
                _prompt_cli_collision
                if config.interaction.mode == "interactive" and not non_interactive
                else None
            ),
        )
    except ValidationErrorDetail as exc:
        render_error("Plan validation failed.", str(exc))
        raise typer.Exit(code=1) from exc

    render_download_result(result)
    if not result.success:
        raise typer.Exit(code=1)


def _prompt_cli_collision(
    _src_path: Path,
    existing_dest: Path,
    suggested_rename: Path,
) -> CollisionPolicy:
    answer = (
        typer.prompt(
            f"'{existing_dest.name}' already exists: [r] Rename to '{suggested_rename.name}', "
            "[o] Overwrite, [s] Skip",
            default="r",
        )
        .strip()
        .lower()
    )
    if answer.startswith("o"):
        return CollisionPolicy.OVERWRITE
    if answer.startswith("s"):
        return CollisionPolicy.SKIP
    return CollisionPolicy.RENAME


def _confirm_chat_download(_plan: DownloadPlan, needs_fallback_confirm: bool) -> bool:
    question = (
        "Accept fallback plan and proceed?"
        if needs_fallback_confirm
        else "Execute this AI-planned download?"
    )
    return typer.confirm(question, default=not needs_fallback_confirm)


def chat_command(
    prompt: str | None = typer.Argument(
        None, help="Optional initial message to start the chat session."
    ),
    non_interactive: bool = typer.Option(
        False,
        "--non-interactive",
        "-n",
        help="Run a single prompt without entering interactive chat.",
    ),
    auto: bool = typer.Option(
        False,
        "--auto",
        help="Apply configured fallback policies and execute without confirmation.",
    ),
    ignore_cookies: bool = typer.Option(
        False, "--ignore-cookies", help="Ignore configured yt-dlp cookies for this session."
    ),
) -> None:
    """Start an interactive AI chat session retaining conversation history for authorized tasks."""
    if non_interactive and not (prompt and prompt.strip()):
        render_error("A prompt is required when using --non-interactive.")
        raise typer.Exit(code=1)

    try:
        config_manager = ConfigManager()
        config = config_manager.load()
        provider = create_ai_provider(config.ai)
    except (ConfigError, AIProviderError) as exc:
        render_error("AI chat cannot start.", str(exc))
        raise typer.Exit(code=1) from exc

    interactive = not non_interactive and config.interaction.mode == "interactive"
    active_cookies = "" if ignore_cookies else config.download.cookies
    inspector = MediaInspector(cookies=active_cookies, download_config=config.download)
    executor = DownloadExecutor(cookies=active_cookies, download_config=config.download)
    registry = ToolRegistry(
        inspector=inspector,
        config=config,
        allow_execution=True,
        executor=executor,
        interactive=interactive,
        auto=auto,
        config_path=config_manager.config_path,
        on_plan=render_plan,
        confirm_callback=_confirm_chat_download,
        on_result=render_download_result,
    )
    session = AIChatSession(provider=provider, registry=registry, config=config)

    render_header(APP_NAME, "Interactive AI chat (type 'exit' or 'quit' to leave)")

    def _run_turn(message: str) -> bool:
        try:
            reply = session.send(message)
        except (AIProviderError, AIOrchestrationError, YtDlpError) as exc:
            render_error("AI chat turn failed.", str(exc))
            return False
        render_chat_reply(reply)
        return True

    if prompt and prompt.strip():
        ok = _run_turn(prompt.strip())
        if non_interactive or not interactive:
            if not ok:
                raise typer.Exit(code=1)
            return

    while True:
        try:
            user_input = typer.prompt("You", prompt_suffix=" > ")
        except (typer.Abort, EOFError, KeyboardInterrupt):
            console.print()
            render_status("INFO", "Chat session ended.")
            break

        cleaned = user_input.strip()
        if not cleaned:
            continue
        if cleaned.lower() in {"exit", "quit", "/exit", "/quit", ":q"}:
            render_status("INFO", "Chat session ended.")
            break

        _run_turn(cleaned)
