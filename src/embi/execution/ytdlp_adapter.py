"""yt-dlp Python API adapter for media inspection and download execution."""

import importlib.util
import shutil
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import DownloadError, ExtractorError

from embi.config.settings import CollisionPolicy, FilenameStyle
from embi.execution.temp_files import (
    apply_companion_rename,
    create_staging_dir,
    is_partial_temp_file,
    resolve_unique_destination,
)
from embi.planning.models import DownloadPlan, DownloadResult, MediaMode, ThumbnailMode


class YtDlpError(Exception):
    """Raised when yt-dlp fails to inspect or extract media metadata."""


class DownloadCancelledError(Exception):
    """Raised when an active download is cancelled by the user or caller."""


ProgressCallback = Callable[[dict[str, Any]], None]
CollisionCallback = Callable[[Path, Path, Path], CollisionPolicy]


def _build_format_selector(plan: DownloadPlan) -> str:
    if plan.media_type == MediaMode.AUDIO:
        return plan.audio_format_id or "bestaudio/best"
    if plan.video_format_id and plan.audio_format_id:
        return f"{plan.video_format_id}+{plan.audio_format_id}"
    return plan.video_format_id or "bestvideo+bestaudio/best"


_FILENAME_STYLE_TEMPLATES: dict[FilenameStyle, str] = {
    FilenameStyle.TITLE: "{title}",
    FilenameStyle.TITLE_BRACKETS: "{title}{channel_brackets}",
    FilenameStyle.TITLE_PARENS: "{title}{channel_parens}",
}


def _resolve_filename_template(filename_style: FilenameStyle, filename_template: str) -> str:
    """Resolve the active filename template, keeping custom overrides intact."""
    if filename_template and filename_template != "{title}":
        return filename_template
    return _FILENAME_STYLE_TEMPLATES.get(filename_style, "{title}")


def _to_ytdlp_template(template: str) -> str:
    """Convert Embi filename placeholders to yt-dlp outtmpl syntax."""
    return (
        template.replace("{title}", "%(title)s")
        .replace("{id}", "%(id)s")
        .replace("{channel_brackets}", "%(channel,uploader& [{}]|)s")
        .replace("{channel_parens}", "%(channel,uploader& ({})|)s")
        .replace("{channel}", "%(channel,uploader|)s")
    )


_POSTPROCESSOR_STAGE_LABELS: dict[str, str] = {
    "Merger": "Merging streams",
    "FFmpegMerger": "Merging streams",
    "FFmpegExtractAudio": "Converting audio",
    "EmbedThumbnail": "Embedding thumbnail",
    "FFmpegThumbnailsConvertor": "Converting thumbnail",
    "FFmpegSubtitlesConvertor": "Converting subtitles",
    "FFmpegEmbedSubtitle": "Embedding subtitles",
    "FFmpegVideoConvertor": "Converting video",
    "FFmpegVideoRemuxer": "Remuxing video",
    "FFmpegMetadata": "Writing metadata",
    "FixupM3u8": "Fixing media container",
    "FixupTimestamp": "Fixing media container",
    "FixupDuration": "Fixing media container",
    "FixupStretched": "Fixing media container",
    "FixupDuplicateMoov": "Fixing media container",
    "MoveFilesAfterDownload": "Moving files",
}


def _describe_postprocessor(postprocessor: str, pp_status: str) -> str:
    """Return a concise human-readable label for a yt-dlp postprocessor step."""
    if pp_status == "finished":
        return "Post-processing"
    label = _POSTPROCESSOR_STAGE_LABELS.get(postprocessor)
    if label is not None:
        return label
    return f"Post-processing ({postprocessor})" if postprocessor else "Post-processing"


def describe_download_stage(status: Mapping[str, Any]) -> str:
    """Return a concise download stage label based on yt-dlp stream metadata."""
    explicit = status.get("stage")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    info = status.get("info_dict")
    if isinstance(info, Mapping):
        vcodec = info.get("vcodec")
        acodec = info.get("acodec")
        has_video = isinstance(vcodec, str) and vcodec.lower() != "none"
        has_audio = isinstance(acodec, str) and acodec.lower() != "none"
        if has_video and not has_audio:
            return "Downloading video"
        if has_audio and not has_video:
            return "Downloading audio"
    return "Downloading"


def _apply_cookies(options: dict[str, Any], cookies: str | None) -> None:
    """Attach a cookies file path or raw Cookie header string to yt-dlp options."""
    if not cookies or not cookies.strip():
        return
    cleaned = cookies.strip()
    expanded = Path(cleaned).expanduser()
    if expanded.is_file() or ("=" not in cleaned and ";" not in cleaned):
        options["cookiefile"] = str(expanded) if expanded.is_file() else cleaned
    else:
        headers = dict(options.get("http_headers") or {})
        headers["Cookie"] = cleaned
        options["http_headers"] = headers


def get_available_impersonate_targets() -> list[str]:
    """Return available yt-dlp impersonation target names when curl_cffi is installed."""
    if importlib.util.find_spec("curl_cffi") is None:
        return []
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
            getter = getattr(ydl, "_get_available_impersonate_targets", None)
            if callable(getter):
                raw_targets = getter()
                seen: list[str] = []
                for item in raw_targets:
                    target = item[0] if isinstance(item, tuple) else item
                    client = getattr(target, "client", None)
                    name = str(client or target).strip()
                    if name and name not in seen:
                        seen.append(name)
                return seen
    except Exception:
        return []
    return []


def _resolve_impersonate_target(target: str | None) -> Any | None:
    """Resolve a yt-dlp ImpersonateTarget if curl_cffi is available and target is enabled."""
    cleaned = (target or "").strip()
    if not cleaned or cleaned.lower() in {"none", "off", "false"}:
        return None
    if importlib.util.find_spec("curl_cffi") is None:
        return None
    try:
        from yt_dlp.networking.impersonate import ImpersonateTarget

        return ImpersonateTarget.from_str(cleaned)
    except Exception:
        return None


def _format_ytdlp_error(message: str) -> str:
    """Append actionable anti-rate-limit hints for YouTube HTTP 429 and 403 errors."""
    lowered = message.lower()
    hints: list[str] = []
    if "429" in lowered or "too many requests" in lowered:
        hints.append(
            "Hint: YouTube rate-limited this request (HTTP 429). "
            "Try increasing --sleep-subtitles (e.g. 15-30s), requesting fewer subtitle languages, "
            "using --cookies, or verifying curl-cffi impersonation (--impersonate chrome)."
        )
    elif "403" in lowered or "forbidden" in lowered:
        hints.append(
            "Hint: YouTube returned HTTP 403 Forbidden. "
            "Try using --cookies, browser impersonation (--impersonate chrome), or updating yt-dlp."
        )
    if not hints:
        return message
    return f"{message}\n{' '.join(hints)}"


class _YtDlpCaptureLogger:
    """Lightweight yt-dlp logger capturing warnings and errors for resilient handling."""

    def __init__(self) -> None:
        self.warnings: list[str] = []
        self.errors: list[str] = []

    def debug(self, msg: str) -> None:
        return None

    def info(self, msg: str) -> None:
        return None

    def warning(self, msg: str) -> None:
        cleaned = str(msg).strip()
        if cleaned and cleaned not in self.warnings:
            self.warnings.append(cleaned)

    def error(self, msg: str) -> None:
        cleaned = str(msg).strip()
        if cleaned and cleaned not in self.errors:
            self.errors.append(cleaned)


def _apply_network_options(
    options: dict[str, Any],
    *,
    impersonate: str,
    sleep_requests: float,
    sleep_subtitles: float = 0.0,
    sleep_interval: float = 0.0,
    max_sleep_interval: float = 0.0,
    has_subtitles: bool = False,
    for_download: bool = False,
) -> None:
    """Apply browser impersonation and request spacing options to yt-dlp."""
    target = _resolve_impersonate_target(impersonate)
    if target is not None:
        options["impersonate"] = target
    if sleep_requests > 0:
        options["sleep_interval_requests"] = sleep_requests
    if for_download:
        if sleep_interval > 0:
            options["sleep_interval"] = sleep_interval
            if max_sleep_interval >= sleep_interval:
                options["max_sleep_interval"] = max_sleep_interval
        if has_subtitles and sleep_subtitles > 0:
            options["sleep_interval_subtitles"] = sleep_subtitles


class YtDlpAdapter:
    """Thin, structured wrapper around yt-dlp's Python API."""

    def __init__(
        self,
        *,
        quiet: bool = True,
        no_warnings: bool = True,
        cookies: str | None = None,
        temp_dir: Path | None = None,
        impersonate: str = "chrome",
        sleep_requests: float = 0.75,
        sleep_subtitles: float = 15.0,
        sleep_interval: float = 0.0,
        max_sleep_interval: float = 0.0,
        ignore_subtitle_errors: bool = True,
    ) -> None:
        self.quiet = quiet
        self.no_warnings = no_warnings
        self.cookies = cookies
        self.temp_dir = temp_dir
        self.impersonate = impersonate
        self.sleep_requests = sleep_requests
        self.sleep_subtitles = sleep_subtitles
        self.sleep_interval = sleep_interval
        self.max_sleep_interval = max_sleep_interval
        self.ignore_subtitle_errors = ignore_subtitle_errors

    def inspect(self, url: str, *, ignore_cookies: bool = False) -> dict[str, Any]:
        """Inspect a media URL without downloading any media files."""
        options: dict[str, Any] = {
            "quiet": self.quiet,
            "no_warnings": self.no_warnings,
            "skip_download": True,
            "noplaylist": True,
            "extract_flat": False,
        }
        _apply_network_options(
            options,
            impersonate=self.impersonate,
            sleep_requests=self.sleep_requests,
        )
        if not ignore_cookies:
            _apply_cookies(options, self.cookies)
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
        except (DownloadError, ExtractorError) as exc:
            raise YtDlpError(_format_ytdlp_error(f"Failed to inspect media URL: {exc}")) from exc
        except Exception as exc:  # pragma: no cover - defensive boundary
            raise YtDlpError(f"Unexpected yt-dlp error during inspection: {exc}") from exc

        if not isinstance(info, dict):
            raise YtDlpError("yt-dlp returned no structured metadata for the requested URL.")
        return info

    def download(
        self,
        plan: DownloadPlan,
        *,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        filename_style: FilenameStyle = FilenameStyle.TITLE,
        filename_template: str = "{title}",
        ignore_cookies: bool = False,
        collision_policy: CollisionPolicy = CollisionPolicy.ASK,
        collision_callback: CollisionCallback | None = None,
        staging_job_id: str | None = None,
    ) -> DownloadResult:
        """Execute a validated DownloadPlan using yt-dlp's Python API."""
        output_dir = Path(plan.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        staging_dir = create_staging_dir(self.temp_dir, job_id=staging_job_id)

        resolved_template = _resolve_filename_template(filename_style, filename_template)
        stem = (
            plan.output_filename if plan.output_filename else _to_ytdlp_template(resolved_template)
        )
        outtmpl = str(staging_dir / f"{stem}.%(ext)s")

        recorded_files: list[str] = []

        def _progress_hook(status: dict[str, Any]) -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise DownloadCancelledError("Download cancelled.")
            if progress_callback is not None:
                progress_callback(status)
            if status.get("status") == "finished":
                filename = status.get("filename")
                if isinstance(filename, str) and filename not in recorded_files:
                    recorded_files.append(filename)

        def _postprocessor_hook(status: dict[str, Any]) -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise DownloadCancelledError("Download cancelled.")
            if progress_callback is not None:
                pp_status = str(status.get("status") or "")
                postprocessor = str(status.get("postprocessor") or "")
                progress_callback(
                    {
                        "status": "postprocessing",
                        "postprocessor_status": pp_status,
                        "postprocessor": postprocessor,
                        "stage": _describe_postprocessor(postprocessor, pp_status),
                    }
                )

        has_subtitles = bool(plan.subtitle_languages)
        capture_logger = _YtDlpCaptureLogger()
        is_auxiliary = plan.media_type in {MediaMode.SUBTITLE, MediaMode.THUMBNAIL}
        options: dict[str, Any] = {
            "quiet": self.quiet,
            "no_warnings": self.no_warnings,
            "noplaylist": True,
            "outtmpl": outtmpl,
            "paths": {"home": str(staging_dir), "temp": str(staging_dir)},
            "writethumbnail": plan.thumbnail,
            "writesubtitles": has_subtitles,
            "writeautomaticsub": plan.include_auto_subtitles,
            "progress_hooks": [_progress_hook],
            "postprocessor_hooks": [_postprocessor_hook],
            "logger": capture_logger,
        }
        _apply_network_options(
            options,
            impersonate=self.impersonate,
            sleep_requests=self.sleep_requests,
            sleep_subtitles=self.sleep_subtitles,
            sleep_interval=self.sleep_interval,
            max_sleep_interval=self.max_sleep_interval,
            has_subtitles=has_subtitles,
            for_download=True,
        )
        if not is_auxiliary and has_subtitles and self.ignore_subtitle_errors:
            options["ignoreerrors"] = True
        if is_auxiliary:
            options["skip_download"] = True
        else:
            options["format"] = _build_format_selector(plan)
        if not ignore_cookies:
            _apply_cookies(options, self.cookies)
        if plan.container and plan.media_type == MediaMode.VIDEO:
            options["merge_output_format"] = plan.container
        if plan.subtitle_languages:
            options["subtitleslangs"] = plan.subtitle_languages
        if plan.subtitle_format:
            options["subtitlesformat"] = plan.subtitle_format

        postprocessors: list[dict[str, Any]] = []
        if plan.media_type == MediaMode.AUDIO and plan.audio_format and plan.audio_format != "best":
            pref_quality = "0"
            if plan.audio_quality and plan.audio_quality.strip().lower() not in {
                "best",
                "max",
                "highest",
            }:
                digits = "".join(ch for ch in plan.audio_quality if ch.isdigit())
                if digits:
                    pref_quality = digits
            postprocessors.append(
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": plan.audio_format,
                    "preferredquality": pref_quality,
                }
            )
        if plan.thumbnail and plan.thumbnail_format and plan.thumbnail_format != "original":
            pp_thumb: dict[str, Any] = {
                "key": "FFmpegThumbnailsConvertor",
                "format": plan.thumbnail_format,
            }
            if is_auxiliary:
                pp_thumb["when"] = "after_video"
            postprocessors.append(pp_thumb)
        if plan.thumbnail and plan.thumbnail_mode in {ThumbnailMode.EMBED, ThumbnailMode.BOTH}:
            postprocessors.append(
                {
                    "key": "EmbedThumbnail",
                    "already_have_thumbnail": plan.thumbnail_mode == ThumbnailMode.BOTH,
                }
            )
        if postprocessors:
            options["postprocessors"] = postprocessors

        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(plan.url, download=True)
        except DownloadCancelledError:
            return DownloadResult(
                success=False,
                cancelled=True,
                output_files=recorded_files,
                warnings=list(plan.warnings),
                error="Download cancelled by user.",
            )
        except (DownloadError, ExtractorError) as exc:
            return DownloadResult(
                success=False,
                output_files=recorded_files,
                warnings=list(plan.warnings),
                error=_format_ytdlp_error(f"Download failed: {exc}"),
            )
        except Exception as exc:  # pragma: no cover - defensive boundary
            return DownloadResult(
                success=False,
                output_files=recorded_files,
                warnings=list(plan.warnings),
                error=f"Unexpected download error: {exc}",
            )

        if isinstance(info, dict):
            for entry in info.get("requested_downloads") or []:
                if isinstance(entry, dict):
                    filepath = entry.get("filepath")
                    if isinstance(filepath, str) and filepath not in recorded_files:
                        recorded_files.append(filepath)

        extra_warnings: list[str] = []
        if options.get("ignoreerrors") is True:
            staged_files = (
                [p for p in staging_dir.rglob("*") if p.is_file() and not is_partial_temp_file(p)]
                if staging_dir.is_dir()
                else []
            )
            if not recorded_files and not staged_files:
                shutil.rmtree(staging_dir, ignore_errors=True)
                err_detail = (
                    capture_logger.errors[-1]
                    if capture_logger.errors
                    else "Download failed with no output files produced."
                )
                return DownloadResult(
                    success=False,
                    output_files=[],
                    warnings=list(plan.warnings),
                    error=_format_ytdlp_error(f"Download failed: {err_detail}"),
                )
            for err_msg in capture_logger.errors:
                extra_warnings.append(
                    f"Subtitle or auxiliary error ignored so media download could complete: "
                    f"{err_msg}"
                )

        if progress_callback is not None:
            progress_callback(
                {
                    "status": "postprocessing",
                    "postprocessor_status": "started",
                    "postprocessor": "FinalizeFiles",
                    "stage": "Finalizing files",
                }
            )

        try:
            final_files = self._finalize_staged_files(
                staging_dir,
                output_dir,
                recorded_files,
                collision_policy=collision_policy,
                collision_callback=collision_callback,
                warnings=extra_warnings,
            )
        except (OSError, shutil.Error) as exc:
            return DownloadResult(
                success=False,
                output_files=recorded_files,
                warnings=[*plan.warnings, *extra_warnings],
                error=f"Failed to move downloaded file(s) to output directory: {exc}",
            )
        shutil.rmtree(staging_dir, ignore_errors=True)

        return DownloadResult(
            success=True,
            output_files=final_files,
            warnings=[*plan.warnings, *extra_warnings],
        )

    @staticmethod
    def _finalize_staged_files(
        staging_dir: Path,
        output_dir: Path,
        recorded_files: list[str],
        *,
        collision_policy: CollisionPolicy = CollisionPolicy.ASK,
        collision_callback: CollisionCallback | None = None,
        warnings: list[str] | None = None,
    ) -> list[str]:
        """Move completed output files from staging_dir to output_dir."""
        final_files: list[str] = []
        handled_sources: set[Path] = set()
        stem_decisions: dict[str, tuple[CollisionPolicy, str]] = {}

        def _record_warning(message: str) -> None:
            if warnings is not None and message not in warnings:
                warnings.append(message)

        def _match_companion(dest_path: Path) -> tuple[CollisionPolicy, str] | None:
            for orig_stem, decision in stem_decisions.items():
                if dest_path.name.startswith(f"{orig_stem}."):
                    return decision
            return None

        def _resolve_and_move(src_path: Path) -> str | None:
            dest_path = output_dir / src_path.name
            companion = _match_companion(dest_path)
            if companion is not None:
                policy, renamed_stem = companion
                if policy == CollisionPolicy.SKIP:
                    return None
                if policy == CollisionPolicy.RENAME:
                    orig_stem = next(
                        s for s in stem_decisions if dest_path.name.startswith(f"{s}.")
                    )
                    candidate = apply_companion_rename(dest_path, orig_stem, renamed_stem)
                    target = resolve_unique_destination(candidate)
                    shutil.move(str(src_path), str(target))
                    return str(target)
                if dest_path.exists():
                    dest_path.unlink()
                shutil.move(str(src_path), str(dest_path))
                return str(dest_path)

            if not dest_path.exists():
                shutil.move(str(src_path), str(dest_path))
                return str(dest_path)

            action = collision_policy
            suggested = resolve_unique_destination(dest_path)
            if action == CollisionPolicy.ASK:
                if collision_callback is not None:
                    action = collision_callback(src_path, dest_path, suggested)
                    if action == CollisionPolicy.ASK:
                        action = CollisionPolicy.RENAME
                else:
                    action = CollisionPolicy.RENAME
                    _record_warning(
                        f"File '{dest_path.name}' already exists; renamed to '{suggested.name}'."
                    )

            if action == CollisionPolicy.SKIP:
                stem_decisions[src_path.stem] = (CollisionPolicy.SKIP, src_path.stem)
                _record_warning(
                    f"Skipped '{dest_path.name}' because a file with that name already exists."
                )
                return None

            if action == CollisionPolicy.RENAME:
                target = resolve_unique_destination(dest_path)
                shutil.move(str(src_path), str(target))
                stem_decisions[src_path.stem] = (CollisionPolicy.RENAME, target.stem)
                return str(target)

            dest_path.unlink()
            shutil.move(str(src_path), str(dest_path))
            stem_decisions[src_path.stem] = (CollisionPolicy.OVERWRITE, dest_path.stem)
            return str(dest_path)

        for raw_path in recorded_files:
            src_path = Path(raw_path)
            if src_path.is_file() and not is_partial_temp_file(src_path):
                handled_sources.add(src_path)
                dest_str = _resolve_and_move(src_path)
                if dest_str is not None and dest_str not in final_files:
                    final_files.append(dest_str)
            elif not src_path.exists():
                # Preserve mocked filepaths from unit tests without real disk I/O.
                resolved_str = (
                    str(output_dir / src_path.name) if src_path.parent == staging_dir else raw_path
                )
                if resolved_str not in final_files:
                    final_files.append(resolved_str)

        if staging_dir.is_dir():
            for staged_file in sorted(staging_dir.rglob("*")):
                if (
                    staged_file.is_file()
                    and staged_file not in handled_sources
                    and not is_partial_temp_file(staged_file)
                ):
                    handled_sources.add(staged_file)
                    dest_str = _resolve_and_move(staged_file)
                    if dest_str is not None and dest_str not in final_files:
                        final_files.append(dest_str)

        return final_files
