"""Narrowly scoped, typed tool registry exposed to the AI orchestrator."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from embi.ai.schemas import ToolDefinition
from embi.config.manager import ConfigManager
from embi.config.settings import EmbiConfig
from embi.diagnostics.doctor import run_diagnostics
from embi.execution.executor import DownloadExecutor
from embi.execution.process import validate_binary
from embi.execution.ytdlp_adapter import YtDlpError
from embi.media.inspector import MediaInspector
from embi.media.models import NormalizedMedia
from embi.planning.models import (
    DownloadPlan,
    DownloadResult,
    MediaMode,
    MediaRequest,
    PlanStatus,
    SubtitlePreferences,
    SubtitleSourcePolicy,
    ThumbnailMode,
)
from embi.planning.resolver import resolve_plan
from embi.planning.validation import (
    ValidationErrorDetail,
    validate_media_url,
    validate_output_directory,
    validate_output_filename,
)


class ToolExecutionError(Exception):
    """Raised when a tool call fails argument validation or execution."""


class _UrlArg(BaseModel):
    url: str = Field(min_length=1)


class _EmptyArg(BaseModel):
    pass


class _CheckConversionArg(BaseModel):
    operation: str = Field(min_length=1)


class _DownloadTaskArg(BaseModel):
    url: str = Field(min_length=1)
    mode: MediaMode = MediaMode.VIDEO
    resolution: str | None = None
    audio_language: str | None = None
    container: str | None = None
    subtitles_enabled: bool = False
    subtitle_languages: list[str] = Field(default_factory=list)
    subtitle_format: str | None = None
    subtitle_source_policy: SubtitleSourcePolicy | None = None
    thumbnail: bool = False
    thumbnail_mode: ThumbnailMode | None = None
    embed_metadata: bool = False
    output_filename: str | None = None
    output_dir: str | None = None
    auto: bool | None = None


class _RegisteredTool:
    def __init__(
        self,
        *,
        name: str,
        description: str,
        arg_model: type[BaseModel],
        handler: Callable[[BaseModel], dict[str, Any]],
    ) -> None:
        self.name = name
        self.description = description
        self.arg_model = arg_model
        self.handler = handler

    def to_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            parameters=self.arg_model.model_json_schema(),
        )


class ToolRegistry:
    """Registry of approved, bounded tools for AI planning and authorized chat execution."""

    def __init__(
        self,
        inspector: MediaInspector,
        config: EmbiConfig,
        *,
        allow_execution: bool = False,
        executor: DownloadExecutor | None = None,
        interactive: bool = True,
        auto: bool = False,
        config_path: Path | None = None,
        on_plan: Callable[[DownloadPlan], None] | None = None,
        confirm_callback: Callable[[DownloadPlan, bool], bool] | None = None,
        on_result: Callable[[DownloadResult], None] | None = None,
    ) -> None:
        self.inspector = inspector
        self.config = config
        self.allow_execution = allow_execution
        self.executor = executor or DownloadExecutor()
        self.interactive = interactive
        self.auto = auto
        self.config_path = config_path
        self.on_plan = on_plan
        self.confirm_callback = confirm_callback
        self.on_result = on_result
        self._media_cache: dict[str, NormalizedMedia] = {}
        self._tools: dict[str, _RegisteredTool] = {}
        self._register_defaults()
        if self.allow_execution:
            self._register_execution_tools()

    def _get_or_inspect(self, url: str) -> NormalizedMedia:
        try:
            validated_url = validate_media_url(url)
        except ValidationErrorDetail as exc:
            raise ToolExecutionError(str(exc)) from exc

        if validated_url not in self._media_cache:
            try:
                self._media_cache[validated_url] = self.inspector.inspect(validated_url)
            except YtDlpError as exc:
                raise ToolExecutionError(str(exc)) from exc
        return self._media_cache[validated_url]

    def get_cached_media(self, url: str) -> NormalizedMedia | None:
        """Return cached NormalizedMedia for a URL if already inspected."""
        return self._media_cache.get(url.strip())

    def _register_defaults(self) -> None:
        self._register(
            name="inspect_media",
            description="Inspect a media URL and return compact normalized metadata.",
            arg_model=_UrlArg,
            handler=self._tool_inspect_media,
        )
        self._register(
            name="get_available_formats",
            description="Return available video/audio formats for a URL.",
            arg_model=_UrlArg,
            handler=self._tool_get_formats,
        )
        self._register(
            name="get_audio_languages",
            description="Return detected audio languages for a URL.",
            arg_model=_UrlArg,
            handler=self._tool_get_audio_languages,
        )
        self._register(
            name="get_subtitles",
            description="Return manual and automatic subtitle languages for a URL.",
            arg_model=_UrlArg,
            handler=self._tool_get_subtitles,
        )
        self._register(
            name="get_default_config",
            description="Return current default download, resolution, and subtitle policies.",
            arg_model=_EmptyArg,
            handler=self._tool_get_default_config,
        )
        self._register(
            name="check_conversion",
            description="Check whether FFmpeg/FFprobe are available for conversion operations.",
            arg_model=_CheckConversionArg,
            handler=self._tool_check_conversion,
        )

    def _register(
        self,
        *,
        name: str,
        description: str,
        arg_model: type[BaseModel],
        handler: Callable[[Any], dict[str, Any]],
    ) -> None:
        self._tools[name] = _RegisteredTool(
            name=name,
            description=description,
            arg_model=arg_model,
            handler=handler,
        )

    def definitions(self) -> list[ToolDefinition]:
        """Return JSON-schema definitions for all registered tools."""
        return [tool.to_definition() for tool in self._tools.values()]

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Validate arguments and execute an approved tool."""
        tool = self._tools.get(name)
        if tool is None:
            raise ToolExecutionError(f"Unknown or disallowed tool '{name}'.")
        try:
            validated_args = tool.arg_model.model_validate(arguments)
        except ValidationError as exc:
            raise ToolExecutionError(f"Invalid arguments for '{name}': {exc}") from exc
        return tool.handler(validated_args)

    def _tool_inspect_media(self, args: _UrlArg) -> dict[str, Any]:
        media = self._get_or_inspect(args.url)
        return {
            "id": media.id,
            "title": media.title,
            "url": media.url,
            "source": media.source,
            "duration_seconds": media.duration_seconds,
            "thumbnail_available": media.thumbnail_available.value,
            "audio_availability": media.audio_availability.value,
            "subtitles_availability": media.subtitles.availability.value,
            "format_count": len(media.formats),
        }

    def _tool_get_formats(self, args: _UrlArg) -> dict[str, Any]:
        media = self._get_or_inspect(args.url)
        compact = [
            {
                "format_id": fmt.format_id,
                "resolution": fmt.resolution,
                "container": fmt.container,
                "has_video": fmt.has_video,
                "has_audio": fmt.has_audio,
            }
            for fmt in media.formats[:20]
        ]
        return {"formats": compact}

    def _tool_get_audio_languages(self, args: _UrlArg) -> dict[str, Any]:
        media = self._get_or_inspect(args.url)
        langs = sorted({t.language for t in media.audio_tracks if t.language is not None})
        return {
            "audio_availability": media.audio_availability.value,
            "languages": langs,
        }

    def _tool_get_subtitles(self, args: _UrlArg) -> dict[str, Any]:
        media = self._get_or_inspect(args.url)
        return {
            "availability": media.subtitles.availability.value,
            "manual": media.subtitles.manual,
            "automatic": media.subtitles.automatic,
        }

    def _tool_get_default_config(self, _args: _EmptyArg) -> dict[str, Any]:
        return {
            "download": self.config.download.model_dump(mode="json"),
            "resolution": self.config.resolution.model_dump(mode="json"),
            "subtitles": self.config.subtitles.model_dump(mode="json"),
        }

    def _tool_check_conversion(self, args: _CheckConversionArg) -> dict[str, Any]:
        ff = validate_binary("ffmpeg", self.config.tools.ffmpeg_path)
        return {
            "operation": args.operation,
            "ffmpeg_available": ff.available,
        }

    def _register_execution_tools(self) -> None:
        self._register(
            name="run_diagnostics",
            description=(
                "Run Embi AI diagnostics for FFmpeg, FFprobe, yt-dlp, output dir, and AI config."
            ),
            arg_model=_EmptyArg,
            handler=self._tool_run_diagnostics,
        )
        self._register(
            name="plan_download",
            description=(
                "Deterministically resolve and validate a download plan without executing it."
            ),
            arg_model=_DownloadTaskArg,
            handler=self._tool_plan_download,
        )
        self._register(
            name="execute_download",
            description=(
                "Validate, resolve, and execute an authorized media download using Embi's "
                "deterministic executor."
            ),
            arg_model=_DownloadTaskArg,
            handler=self._tool_execute_download,
        )

    def _build_plan_from_args(self, args: _DownloadTaskArg) -> tuple[NormalizedMedia, DownloadPlan]:
        try:
            validated_url = validate_media_url(args.url)
            resolved_dir = str(
                validate_output_directory(args.output_dir or self.config.output.directory)
            )
            output_filename = (
                validate_output_filename(args.output_filename)
                if args.output_filename is not None
                else None
            )
        except ValidationErrorDetail as exc:
            raise ToolExecutionError(str(exc)) from exc

        media = self._get_or_inspect(validated_url)
        use_auto = self.auto if args.auto is None else args.auto
        request = MediaRequest(
            url=validated_url,
            mode=args.mode,
            resolution=args.resolution or self.config.download.quality,
            audio_language=args.audio_language or self.config.download.audio_language,
            container=args.container or self.config.download.container,
            subtitles=SubtitlePreferences(
                enabled=args.subtitles_enabled,
                languages=args.subtitle_languages,
                format=args.subtitle_format or self.config.subtitles.format,
                source_policy=args.subtitle_source_policy or self.config.subtitles.source_policy,
            ),
            thumbnail=args.thumbnail,
            thumbnail_mode=args.thumbnail_mode or self.config.download.thumbnail_mode,
            embed_metadata=args.embed_metadata,
            output_filename=output_filename,
            output_dir=resolved_dir,
            auto=use_auto,
            interactive=self.interactive,
        )
        plan = resolve_plan(request, media, config=self.config)
        return media, plan

    @staticmethod
    def _serialize_plan(plan: DownloadPlan) -> dict[str, Any]:
        return {
            "status": plan.status.value,
            "media_type": plan.media_type.value,
            "video_format_id": plan.video_format_id,
            "audio_format_id": plan.audio_format_id,
            "container": plan.container,
            "subtitle_languages": plan.subtitle_languages,
            "thumbnail": plan.thumbnail,
            "thumbnail_mode": plan.thumbnail_mode.value,
            "output_dir": plan.output_dir,
            "deviations": plan.deviations,
            "warnings": plan.warnings,
            "reason": plan.reason,
        }

    def _tool_run_diagnostics(self, _args: _EmptyArg) -> dict[str, Any]:
        cfg_path = self.config_path or ConfigManager().config_path
        report = run_diagnostics(
            config_path=cfg_path,
            config_loaded=cfg_path.exists(),
            config_error=None,
            ffmpeg_path=self.config.tools.ffmpeg_path,
            ffprobe_path=self.config.tools.ffprobe_path,
            output_directory=self.config.output.directory,
            ai_enabled=self.config.ai.enabled,
            ai_provider=self.config.ai.provider,
            ai_model=self.config.ai.model,
        )
        return {
            "healthy": report.healthy,
            "items": [item.model_dump() for item in report.items],
        }

    def _tool_plan_download(self, args: _DownloadTaskArg) -> dict[str, Any]:
        _media, plan = self._build_plan_from_args(args)
        return self._serialize_plan(plan)

    def _tool_execute_download(self, args: _DownloadTaskArg) -> dict[str, Any]:
        media, plan = self._build_plan_from_args(args)
        if self.on_plan is not None:
            self.on_plan(plan)

        if plan.status == PlanStatus.INFEASIBLE:
            return {
                "executed": False,
                "status": plan.status.value,
                "reason": plan.reason,
                "warnings": plan.warnings,
            }

        use_auto = self.auto if args.auto is None else args.auto
        if plan.status == PlanStatus.NEEDS_CONFIRMATION:
            if not self.interactive:
                return {
                    "executed": False,
                    "status": plan.status.value,
                    "error": "Confirmation required, but non-interactive mode is active.",
                }
            if self.confirm_callback is not None and not self.confirm_callback(plan, True):
                return {
                    "executed": False,
                    "cancelled": True,
                    "reason": "Download cancelled by user.",
                }
            plan.status = PlanStatus.READY
        elif (
            self.interactive
            and not use_auto
            and self.confirm_callback is not None
            and not self.confirm_callback(plan, False)
        ):
            return {
                "executed": False,
                "cancelled": True,
                "reason": "Download cancelled by user.",
            }

        ffmpeg_ok = validate_binary("ffmpeg", self.config.tools.ffmpeg_path).available
        try:
            result = self.executor.execute(
                plan,
                media,
                ffmpeg_available=ffmpeg_ok,
                filename_style=self.config.output.filename_style,
                filename_template=self.config.output.filename_template,
                collision_policy=self.config.output.collision_policy,
            )
        except ValidationErrorDetail as exc:
            raise ToolExecutionError(str(exc)) from exc

        if self.on_result is not None:
            self.on_result(result)

        return {
            "executed": result.success,
            "cancelled": result.cancelled,
            "output_files": result.output_files,
            "warnings": result.warnings,
            "error": result.error,
        }
