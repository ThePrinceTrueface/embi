"""AI orchestrator managing tool-call loops and deterministic plan resolution."""

import json
import re
from dataclasses import dataclass

from pydantic import ValidationError

from embi.ai.prompts import CHAT_SYSTEM_PROMPT, SYSTEM_PROMPT
from embi.ai.provider import AIProvider, AIProviderError
from embi.ai.schemas import AIPlanProposal, ChatMessage
from embi.ai.tool_registry import ToolExecutionError, ToolRegistry
from embi.config.settings import EmbiConfig
from embi.media.models import NormalizedMedia
from embi.planning.models import (
    DownloadPlan,
    MediaRequest,
    SubtitlePreferences,
)
from embi.planning.resolver import resolve_plan
from embi.planning.validation import (
    ValidationErrorDetail,
    validate_media_url,
    validate_output_directory,
)


class AIOrchestrationError(Exception):
    """Raised when AI orchestration fails or produces invalid output."""


@dataclass
class OrchestratorOutcome:
    """Result of interpreting a natural-language request."""

    request: MediaRequest | None = None
    media: NormalizedMedia | None = None
    plan: DownloadPlan | None = None
    proposal: AIPlanProposal | None = None
    needs_clarification: bool = False
    clarification_question: str | None = None


def _extract_json_object(raw_text: str) -> str:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        return fence_match.group(1)
    return cleaned


class AIOrchestrator:
    """Coordinates AI intent interpretation, bounded tool calls, and deterministic planning."""

    def __init__(
        self,
        *,
        provider: AIProvider,
        registry: ToolRegistry,
        config: EmbiConfig,
    ) -> None:
        self.provider = provider
        self.registry = registry
        self.config = config

    def interpret_and_plan(
        self,
        user_prompt: str,
        *,
        max_steps: int = 6,
        interactive: bool = True,
        auto: bool = False,
    ) -> OrchestratorOutcome:
        """Interpret a natural-language request and build a deterministically resolved plan."""
        messages: list[ChatMessage] = [
            ChatMessage(role="system", content=SYSTEM_PROMPT),
            ChatMessage(role="user", content=user_prompt),
        ]
        tools = self.registry.definitions()

        final_content: str | None = None
        for _ in range(max_steps):
            response = self.provider.chat(messages, tools=tools)
            if response.tool_calls:
                messages.append(
                    ChatMessage(
                        role="assistant",
                        content=response.content,
                        tool_calls=response.tool_calls,
                    )
                )
                for call in response.tool_calls:
                    try:
                        tool_output = self.registry.execute(call.name, call.arguments)
                    except ToolExecutionError as exc:
                        tool_output = {"error": str(exc)}
                    messages.append(
                        ChatMessage(
                            role="tool",
                            tool_call_id=call.id,
                            name=call.name,
                            content=json.dumps(tool_output),
                        )
                    )
                continue

            if response.content:
                final_content = response.content
                break
            raise AIProviderError("AI returned an empty response with no tool calls.")

        if final_content is None:
            raise AIOrchestrationError(
                f"AI did not produce a final plan within {max_steps} tool-call steps."
            )

        json_payload = _extract_json_object(final_content)
        try:
            proposal = AIPlanProposal.model_validate_json(json_payload)
        except ValidationError as exc:
            raise AIOrchestrationError(f"Malformed AI plan output: {exc}") from exc

        if proposal.clarification_question:
            return OrchestratorOutcome(
                proposal=proposal,
                needs_clarification=True,
                clarification_question=proposal.clarification_question,
            )

        try:
            validated_url = validate_media_url(proposal.url)
            resolved_dir = str(validate_output_directory(self.config.output.directory))
        except ValidationErrorDetail as exc:
            raise AIOrchestrationError(f"AI proposal failed validation: {exc}") from exc

        request = MediaRequest(
            url=validated_url,
            mode=proposal.mode,
            resolution=proposal.resolution or self.config.download.quality,
            audio_language=proposal.audio_language or self.config.download.audio_language,
            container=proposal.container or self.config.download.container,
            subtitles=SubtitlePreferences(
                enabled=proposal.subtitles_enabled,
                languages=proposal.subtitle_languages,
                format=proposal.subtitle_format or self.config.subtitles.format,
                source_policy=(
                    proposal.subtitle_source_policy or self.config.subtitles.source_policy
                ),
            ),
            thumbnail=proposal.thumbnail,
            thumbnail_mode=proposal.thumbnail_mode or self.config.download.thumbnail_mode,
            embed_metadata=proposal.embed_metadata,
            output_dir=resolved_dir,
            auto=auto,
            interactive=interactive,
        )

        media = self.registry.get_cached_media(validated_url)
        if media is None:
            media = self.registry.inspector.inspect(validated_url)

        plan = resolve_plan(request, media, config=self.config)
        return OrchestratorOutcome(
            request=request,
            media=media,
            plan=plan,
            proposal=proposal,
        )


class AIChatSession:
    """Stateful multi-turn AI chat session retaining conversation history for authorized tasks."""

    def __init__(
        self,
        *,
        provider: AIProvider,
        registry: ToolRegistry,
        config: EmbiConfig,
        system_prompt: str = CHAT_SYSTEM_PROMPT,
    ) -> None:
        self.provider = provider
        self.registry = registry
        self.config = config
        self.messages: list[ChatMessage] = [
            ChatMessage(role="system", content=system_prompt),
        ]

    def send(self, user_message: str, *, max_steps: int = 8) -> str:
        """Send a user message, execute bounded tool calls, and retain session history."""
        turn_start_len = len(self.messages)
        self.messages.append(ChatMessage(role="user", content=user_message))
        tools = self.registry.definitions()

        try:
            for _ in range(max_steps):
                response = self.provider.chat(self.messages, tools=tools)
                if response.tool_calls:
                    self.messages.append(
                        ChatMessage(
                            role="assistant",
                            content=response.content,
                            tool_calls=response.tool_calls,
                        )
                    )
                    for call in response.tool_calls:
                        try:
                            tool_output = self.registry.execute(call.name, call.arguments)
                        except ToolExecutionError as exc:
                            tool_output = {"error": str(exc)}
                        self.messages.append(
                            ChatMessage(
                                role="tool",
                                tool_call_id=call.id,
                                name=call.name,
                                content=json.dumps(tool_output),
                            )
                        )
                    continue

                if response.content and response.content.strip():
                    self.messages.append(ChatMessage(role="assistant", content=response.content))
                    return response.content

                raise AIProviderError("AI returned an empty response with no tool calls.")

            raise AIOrchestrationError(
                f"AI did not complete response within {max_steps} tool-call steps."
            )
        except Exception:
            del self.messages[turn_start_len:]
            raise
