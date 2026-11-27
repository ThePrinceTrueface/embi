"""Media acquisition and inspection commands."""

from typing import Annotated

import typer
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TransferSpeedColumn

from embi import APP_NAME
from embi.ai.orchestrator import AIOrchestrationError, AIOrchestrator
from embi.ai.provider import AIProviderError, create_ai_provider
from embi.ai.tool_registry import ToolRegistry
from embi.cli.arguments import build_media_request
from embi.cli.presentation import (
    console,
    render_download_result,
    render_error,
    render_format_table,
    render_header,
    render_metadata,
    render_plan,
    render_status,
)
from embi.config.manager import ConfigError, ConfigManager
from embi.execution.executor import DownloadExecutor
from embi.execution.process import validate_binary
from embi.execution.ytdlp_adapter import YtDlpError
from embi.media.inspector import MediaInspector
from embi.planning.models import PlanStatus, ThumbnailMode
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
            thumbnail=thumbnail,
            thumbnail_mode=thumbnail_mode,
            quality=quality,
            subtitles=subtitles,
            subtitle_format=subtitle_format,
            audio_only=audio_only,
            video_only=video_only,
            subtitle_languages=subtitle_languages,
            subtitles_auto=subtitles_auto,
            output_filename=output_filename,
            output_dir=output_dir,
            embed_metadata=embed_metadata,
            non_interactive=non_interactive,
            auto=auto,
            debug=debug,
        )
    except (ConfigError, ValidationErrorDetail) as exc:
        render_error("Invalid download request.", str(exc))
        raise typer.Exit(code=1) from exc

    render_header(APP_NAME, "Media inspection & planning")
    render_status("CHECK", f"Inspecting {request.url}")

    inspector = MediaInspector()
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

    executor = DownloadExecutor()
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
            total = status.get("total_bytes") or status.get("total_bytes_estimate")
            downloaded = status.get("downloaded_bytes")
            if isinstance(total, (int, float)) and total > 0:
                progress.update(
                    task_id,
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
                filename_template=config.output.filename_template,
            )
        except ValidationErrorDetail as exc:
            render_error("Plan validation failed.", str(exc))
            raise typer.Exit(code=1) from exc

    render_download_result(result)
    if not result.success:
        raise typer.Exit(code=1)


def inspect_command(
    url: str = typer.Argument(..., help="Media URL to inspect."),
    debug: bool = typer.Option(False, "--debug", "-d", help="Enable diagnostic/debug output."),
) -> None:
    """Inspect available formats, audio tracks, and subtitles for a URL."""
    try:
        validated_url = validate_media_url(url)
    except ValidationErrorDetail as exc:
        render_error("Invalid URL.", str(exc))
        raise typer.Exit(code=1) from exc

    render_header(APP_NAME, "Media inspection")
    render_status("CHECK", f"Inspecting {validated_url}")

    inspector = MediaInspector()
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

    inspector = MediaInspector()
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

    executor = DownloadExecutor()
    try:
        ffmpeg_ok = validate_binary("ffmpeg", config.tools.ffmpeg_path).available
        result = executor.execute(
            plan,
            outcome.media,
            ffmpeg_available=ffmpeg_ok,
            filename_template=config.output.filename_template,
        )
    except ValidationErrorDetail as exc:
        render_error("Plan validation failed.", str(exc))
        raise typer.Exit(code=1) from exc

    render_download_result(result)
    if not result.success:
        raise typer.Exit(code=1)
