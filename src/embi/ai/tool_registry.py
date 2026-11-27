"""Narrowly scoped, typed tool registry exposed to the AI orchestrator."""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from embi.ai.schemas import ToolDefinition
from embi.config.settings import EmbiConfig
from embi.execution.process import validate_binary
from embi.execution.ytdlp_adapter import YtDlpError
from embi.media.inspector import MediaInspector
from embi.media.models import NormalizedMedia
from embi.planning.validation import ValidationErrorDetail, validate_media_url


class ToolExecutionError(Exception):
    """Raised when a tool call fails argument validation or execution."""


class _UrlArg(BaseModel):
    url: str = Field(min_length=1)


class _EmptyArg(BaseModel):
    pass


class _CheckConversionArg(BaseModel):
    operation: str = Field(min_length=1)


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
    """Registry of approved, bounded tools for AI planning."""

    def __init__(self, inspector: MediaInspector, config: EmbiConfig) -> None:
        self.inspector = inspector
        self.config = config
        self._media_cache: dict[str, NormalizedMedia] = {}
        self._tools: dict[str, _RegisteredTool] = {}
        self._register_defaults()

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
