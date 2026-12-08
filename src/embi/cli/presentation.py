"""Centralized Rich console, theme tokens, and terminal rendering helpers."""

from typing import Literal

from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table
from rich.theme import Theme

from embi.diagnostics.doctor import DiagnosticReport
from embi.media.models import NormalizedFormat, NormalizedMedia
from embi.planning.models import DownloadPlan, DownloadResult, MediaMode

StatusKind = Literal["INFO", "CHECK", "READY", "WARNING", "ERROR", "SUCCESS", "CANCELLED"]

EMBI_THEME = Theme(
    {
        "primary": "#7C3AED",
        "secondary": "#64748B",
        "success": "#16A34A",
        "warning": "#D97706",
        "error": "#DC2626",
        "info": "#0284C7",
        "muted": "#94A3B8",
    }
)

_STATUS_STYLE: dict[StatusKind, str] = {
    "INFO": "info",
    "CHECK": "secondary",
    "READY": "primary",
    "WARNING": "warning",
    "ERROR": "error",
    "SUCCESS": "success",
    "CANCELLED": "muted",
}

console = Console(theme=EMBI_THEME)


def render_header(title: str, subtitle: str | None = None) -> None:
    """Render the standard Embi AI terminal header."""
    console.print(f"[bold primary]{title}[/bold primary]")
    if subtitle:
        console.print(f"[muted]{subtitle}[/muted]")
    console.rule(style="secondary")


def render_section(title: str) -> None:
    """Render a section heading."""
    console.print(f"\n[bold]{title}[/bold]")


def render_status(kind: StatusKind, message: str) -> None:
    """Render a standardized status line."""
    style = _STATUS_STYLE[kind]
    console.print(f"[bold {style}]{kind}[/bold {style}] — {message}")


def render_error(message: str, detail: str | None = None) -> None:
    """Render an error status with optional detail."""
    render_status("ERROR", message)
    if detail:
        console.print(f"[muted]{detail}[/muted]")


def render_success(message: str) -> None:
    """Render a success status line."""
    render_status("SUCCESS", message)


def render_key_value_table(title: str, rows: list[tuple[str, str]]) -> None:
    """Render a compact two-column key/value table."""
    table = Table(title=title, show_header=False, box=None, padding=(0, 2, 0, 0))
    table.add_column("Key", style="secondary", no_wrap=True)
    table.add_column("Value")
    for key, value in rows:
        table.add_row(key, value)
    console.print(table)


def _format_duration(seconds: int | None) -> str:
    if seconds is None:
        return "Unknown"
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_size_bytes(num_bytes: int | float | None) -> str:
    """Format a byte count into a human-readable string."""
    if num_bytes is None or num_bytes < 0:
        return "Unknown"
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{value:.1f} GB"


def estimate_format_size_bytes(fmt: NormalizedFormat | None) -> int | None:
    """Return a source-provided format size; bitrates are too imprecise for size previews."""
    if fmt is None:
        return None
    filesize = getattr(fmt, "filesize_bytes", None)
    if isinstance(filesize, int) and filesize >= 0:
        return filesize
    return None


def estimate_plan_size_bytes(media: NormalizedMedia, plan: DownloadPlan) -> int | None:
    """Estimate total size in bytes from the selected format IDs in NormalizedMedia."""
    selected_ids = {
        fmt_id for fmt_id in (plan.video_format_id, plan.audio_format_id) if fmt_id is not None
    }
    if not selected_ids:
        return None
    formats_by_id = {fmt.format_id: fmt for fmt in media.formats}
    sizes = [estimate_format_size_bytes(formats_by_id.get(fmt_id)) for fmt_id in selected_ids]
    sizes = [size for size in sizes if size is not None]
    return sum(sizes) if sizes else None


def format_plan_size_preview(media: NormalizedMedia, plan: DownloadPlan) -> str:
    """Format a compact video/audio/total size preview for a download plan."""
    formats_by_id = {fmt.format_id: fmt for fmt in media.formats}

    if plan.media_type == MediaMode.AUDIO:
        audio = formats_by_id.get(plan.audio_format_id) if plan.audio_format_id else None
        audio_size = estimate_format_size_bytes(audio)
        if audio_size is None:
            return "Audio: Unknown · Total: Unknown"
        prefix = "≈" if audio.filesize_is_approximate else ""
        formatted = f"{prefix}{format_size_bytes(audio_size)}"
        return f"Audio: {formatted} · Total: {formatted}"

    video = formats_by_id.get(plan.video_format_id) if plan.video_format_id else None
    video_size = estimate_format_size_bytes(video)

    if plan.audio_format_id is None:
        if video_size is None:
            return "Muxée: Unknown"
        prefix = "≈" if video.filesize_is_approximate else ""
        return f"Muxée: {prefix}{format_size_bytes(video_size)}"

    audio = formats_by_id.get(plan.audio_format_id)
    audio_size = estimate_format_size_bytes(audio)
    video_prefix = "≈" if video is not None and video.filesize_is_approximate else ""
    audio_prefix = "≈" if audio is not None and audio.filesize_is_approximate else ""
    video_text = f"{video_prefix}{format_size_bytes(video_size)}"
    audio_text = f"{audio_prefix}{format_size_bytes(audio_size)}"

    if video_size is not None and audio_size is not None:
        total = format_size_bytes(video_size + audio_size)
        if video_prefix or audio_prefix:
            total = f"≈{total}"
        return f"Vidéo: {video_text} · Audio: {audio_text} · Total: {total}"
    return f"Vidéo: {video_text} · Audio: {audio_text} · Total: Unknown"


def format_download_media_summary(
    media: NormalizedMedia,
    plan: DownloadPlan,
    *,
    downloaded_bytes: int | float | None = None,
    total_bytes: int | float | None = None,
) -> str:
    """Build a compact single-line summary of the media being downloaded."""
    parts = [media.title or "Unknown"]
    if media.channel:
        parts.append(media.channel)
    effective_total = (
        total_bytes if total_bytes is not None else estimate_plan_size_bytes(media, plan)
    )
    if downloaded_bytes is not None and effective_total is not None:
        parts.append(
            f"{format_size_bytes(downloaded_bytes)} / {format_size_bytes(effective_total)}"
        )
    elif effective_total is not None:
        parts.append(format_size_bytes(effective_total))
    return "  |  ".join(parts)


def render_download_media_info(media: NormalizedMedia, plan: DownloadPlan) -> None:
    """Render basic media details (title, optional channel, estimated size) before download."""
    rows: list[tuple[str, str]] = [("Title", media.title or "Unknown")]
    if media.channel:
        rows.append(("Channel", media.channel))
    size_bytes = estimate_plan_size_bytes(media, plan)
    if size_bytes is not None:
        rows.append(("Estimated size", format_size_bytes(size_bytes)))
    render_key_value_table("Media", rows)


def render_metadata(media: NormalizedMedia) -> None:
    """Render normalized media metadata, audio tracks, and subtitles."""
    rows: list[tuple[str, str]] = [("Title", media.title or "Unknown")]
    if media.channel:
        rows.append(("Channel", media.channel))
    rows.extend(
        [
            ("Duration", _format_duration(media.duration_seconds)),
            ("Source", media.source or "Unknown"),
            ("Thumbnail", media.thumbnail_available.value),
        ]
    )
    render_key_value_table("Summary", rows)

    render_section("Audio")
    if not media.audio_tracks:
        console.print("  [muted]Unknown or none detected[/muted]")
    else:
        seen_langs: list[str] = []
        for track in media.audio_tracks:
            label = track.language or "unknown"
            if label not in seen_langs:
                seen_langs.append(label)
        for lang in seen_langs:
            console.print(f"  {lang}")

    render_section("Subtitles")
    manual_langs = ", ".join(sorted(media.subtitles.manual)) or "None"
    auto_langs = ", ".join(sorted(media.subtitles.automatic)) or "None"
    console.print(f"  Manual     {manual_langs}")
    console.print(f"  Automatic  {auto_langs}")


def render_format_table(media: NormalizedMedia) -> None:
    """Render a compact table of available video formats."""
    video_formats = [fmt for fmt in media.formats if fmt.has_video]
    render_section("Available video")
    if not video_formats:
        console.print("  [muted]No video formats detected[/muted]")
        return

    table = Table(show_header=True, box=None, padding=(0, 2, 0, 0))
    table.add_column("ID", style="secondary", no_wrap=True)
    table.add_column("Resolution", no_wrap=True)
    table.add_column("Container", no_wrap=True)
    table.add_column("Video Codec", no_wrap=True)
    table.add_column("Audio", no_wrap=True)
    for fmt in video_formats[:15]:
        table.add_row(
            fmt.format_id,
            fmt.resolution or "unknown",
            fmt.container or "unknown",
            fmt.video_codec or "unknown",
            "yes" if fmt.has_audio else "video-only",
        )
    console.print(table)


def render_plan(plan: DownloadPlan) -> None:
    """Render a structured DownloadPlan summary."""
    thumb_summary = (
        f"yes ({plan.thumbnail_mode.value}, {plan.thumbnail_format})" if plan.thumbnail else "no"
    )
    rows: list[tuple[str, str]] = [
        ("Mode", plan.media_type.value),
        *(
            [
                ("Video format", plan.video_format_id or "none"),
                ("Audio format", plan.audio_format_id or "embedded/default"),
                ("Container", plan.container or "default"),
            ]
            if plan.media_type not in {MediaMode.SUBTITLE, MediaMode.THUMBNAIL}
            else []
        ),
        *(
            [("Audio format", plan.audio_format or "m4a")]
            if plan.media_type == MediaMode.AUDIO
            else []
        ),
        (
            "Subtitles",
            ", ".join(plan.subtitle_languages) if plan.subtitle_languages else "no",
        ),
        ("Thumbnail", thumb_summary),
        ("Output dir", plan.output_dir),
        ("Resolution level", plan.resolution_level.value),
        ("Status", plan.status.value.upper()),
    ]
    render_key_value_table("Download plan", rows)
    for deviation in plan.deviations:
        render_status("WARNING", deviation)
    for warning in plan.warnings:
        render_status("WARNING", warning)
    if plan.reason:
        render_status("ERROR", plan.reason)


def render_download_result(result: DownloadResult) -> None:
    """Render the final download completion or failure report."""
    if result.cancelled:
        render_status("CANCELLED", result.error or "Download cancelled.")
        return
    if not result.success:
        render_error("Download failed.", result.error)
        return

    render_success("Download complete")
    if result.output_files:
        rows = [("File", path) for path in result.output_files]
        render_key_value_table("Outputs", rows)
    for warning in result.warnings:
        render_status("WARNING", warning)


def render_diagnostic_report(report: DiagnosticReport) -> None:
    """Render a diagnostic report table."""
    table = Table(title="Diagnostics", show_header=True, box=None, padding=(0, 2, 0, 0))
    table.add_column("Component", style="secondary", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Detail")

    style_map = {
        "OK": "success",
        "WARNING": "warning",
        "ERROR": "error",
        "INFO": "info",
    }
    for item in report.items:
        style = style_map.get(item.status, "secondary")
        table.add_row(item.name, f"[bold {style}]{item.status}[/bold {style}]", item.detail)
    console.print(table)


def render_chat_reply(reply: str) -> None:
    """Render an AI chat reply as styled Markdown in the terminal."""
    console.print("\n[bold info]Embi >[/bold info]")
    console.print(Markdown(reply))
    console.print()
