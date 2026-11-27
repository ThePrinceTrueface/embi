"""Typed Pydantic schemas for AI messages, tool calls, and intent outputs."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from embi.planning.models import MediaMode, SubtitleSourcePolicy, ThumbnailMode


class ChatMessage(BaseModel):
    """Single message in an AI conversation."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_call_id: str | None = None
    name: str | None = None
    tool_calls: list["ToolCall"] = Field(default_factory=list)


class ToolCall(BaseModel):
    """Structured tool call requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolDefinition(BaseModel):
    """JSON-schema description of an approved tool."""

    name: str
    description: str
    parameters: dict[str, Any]


class AIResponse(BaseModel):
    """Normalized response returned by an AIProvider."""

    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)


class AIPlanProposal(BaseModel):
    """Structured intent and planning output returned by the AI model."""

    url: str = Field(min_length=1)
    mode: MediaMode = MediaMode.VIDEO
    resolution: str | None = None
    audio_language: str | None = None
    container: str | None = None
    subtitles_enabled: bool = False
    subtitle_languages: list[str] = Field(default_factory=list)
    subtitle_format: str | None = "srt"
    subtitle_source_policy: SubtitleSourcePolicy | None = SubtitleSourcePolicy.MANUAL_FIRST
    thumbnail: bool = False
    thumbnail_mode: ThumbnailMode | None = None
    embed_metadata: bool = False
    clarification_question: str | None = None
    explanation: str | None = None
