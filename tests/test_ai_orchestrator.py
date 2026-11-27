"""Unit tests for AIProvider, ToolRegistry, and AIOrchestrator."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from embi.ai.orchestrator import AIChatSession, AIOrchestrationError, AIOrchestrator
from embi.ai.provider import AIProviderError, AITimeoutError, create_ai_provider
from embi.ai.schemas import AIResponse, ChatMessage, ToolCall, ToolDefinition
from embi.ai.tool_registry import ToolExecutionError, ToolRegistry
from embi.config.settings import AIConfig, EmbiConfig
from embi.execution.executor import DownloadExecutor
from embi.media.inspector import MediaInspector
from embi.media.models import (
    AvailabilityState,
    NormalizedAudioTrack,
    NormalizedFormat,
    NormalizedMedia,
    NormalizedSubtitles,
)
from embi.planning.models import DownloadResult, PlanStatus


def _sample_media() -> NormalizedMedia:
    return NormalizedMedia(
        id="vid1",
        title="Python Tutorial",
        url="https://youtube.com/watch?v=vid1",
        source="Youtube",
        duration_seconds=600,
        thumbnail_available=AvailabilityState.AVAILABLE,
        formats=[
            NormalizedFormat(
                format_id="22",
                container="mp4",
                resolution="720p",
                height=720,
                has_video=True,
                has_audio=True,
            ),
        ],
        audio_tracks=[NormalizedAudioTrack(language="fr", codec="aac", format_ids=["22"])],
        audio_availability=AvailabilityState.AVAILABLE,
        subtitles=NormalizedSubtitles(
            manual={"fr": ["srt"]},
            automatic={"en": ["vtt"]},
            availability=AvailabilityState.AVAILABLE,
        ),
    )


class _StubProvider:
    def __init__(self, responses: list[AIResponse | Exception]) -> None:
        self._responses = list(responses)
        self.recorded_messages: list[list[ChatMessage]] = []

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
    ) -> AIResponse:
        self.recorded_messages.append(list(messages))
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_create_ai_provider_supports_gemini_and_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    gemini = create_ai_provider(AIConfig(enabled=True, provider="gemini", model="gemini-2.5-flash"))
    assert "generativelanguage.googleapis.com" in gemini.base_url
    assert gemini.api_key == "test-gemini-key"

    ollama = create_ai_provider(AIConfig(enabled=True, provider="ollama", model="qwen2.5:7b"))
    assert "localhost:11434" in ollama.base_url


def test_create_ai_provider_rejects_disabled_ai() -> None:
    with pytest.raises(AIProviderError, match="disabled"):
        create_ai_provider(AIConfig(enabled=False))


def test_tool_registry_rejects_unknown_tool_and_bad_url() -> None:
    inspector = MagicMock(spec=MediaInspector)
    registry = ToolRegistry(inspector=inspector, config=EmbiConfig())

    with pytest.raises(ToolExecutionError, match="Unknown or disallowed"):
        registry.execute("run_shell", {"cmd": "rm -rf /"})

    with pytest.raises(ToolExecutionError, match="Unsupported URL scheme"):
        registry.execute("inspect_media", {"url": "file:///etc/passwd"})


def test_orchestrator_runs_tool_loop_and_resolves_plan(tmp_path: Path) -> None:
    media = _sample_media()
    inspector = MagicMock(spec=MediaInspector)
    inspector.inspect.return_value = media

    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)
    registry = ToolRegistry(inspector=inspector, config=cfg)

    plan_json = json.dumps(
        {
            "url": media.url,
            "mode": "video",
            "resolution": "720p",
            "audio_language": "fr",
            "container": "mp4",
            "subtitles_enabled": True,
            "subtitle_languages": ["fr"],
            "subtitle_format": "srt",
            "subtitle_source_policy": "manual-first",
            "thumbnail": True,
        }
    )
    provider = _StubProvider(
        [
            AIResponse(
                tool_calls=[ToolCall(id="tc1", name="inspect_media", arguments={"url": media.url})]
            ),
            AIResponse(content=f"```json\n{plan_json}\n```"),
        ]
    )

    orchestrator = AIOrchestrator(provider=provider, registry=registry, config=cfg)
    outcome = orchestrator.interpret_and_plan("Download in French 720p with French subs")

    assert outcome.plan is not None
    assert outcome.plan.status == PlanStatus.READY
    assert outcome.plan.video_format_id == "22"
    assert outcome.plan.subtitle_languages == ["fr"]
    assert outcome.plan.thumbnail is True
    assert outcome.plan.thumbnail_mode.value == "embed"
    inspector.inspect.assert_called_once()


def test_orchestrator_enforces_deterministic_rejection_when_ai_hallucinates_language(
    tmp_path: Path,
) -> None:
    media = _sample_media()
    inspector = MagicMock(spec=MediaInspector)
    inspector.inspect.return_value = media

    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)
    registry = ToolRegistry(inspector=inspector, config=cfg)

    # AI returns null for optional subtitle fields when subtitles are disabled
    plan_json = json.dumps(
        {
            "url": media.url,
            "mode": "video",
            "resolution": "720p",
            "audio_language": "es",
            "subtitle_format": None,
            "subtitle_source_policy": None,
        }
    )
    provider = _StubProvider([AIResponse(content=plan_json)])
    orchestrator = AIOrchestrator(provider=provider, registry=registry, config=cfg)
    outcome = orchestrator.interpret_and_plan("Download in Spanish")

    assert outcome.plan is not None
    assert outcome.plan.status == PlanStatus.INFEASIBLE


def test_orchestrator_handles_malformed_response_and_timeout(tmp_path: Path) -> None:
    inspector = MagicMock(spec=MediaInspector)
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)
    registry = ToolRegistry(inspector=inspector, config=cfg)

    bad_provider = _StubProvider([AIResponse(content="not valid json")])
    with pytest.raises(AIOrchestrationError, match="Malformed AI plan output"):
        AIOrchestrator(provider=bad_provider, registry=registry, config=cfg).interpret_and_plan(
            "hello"
        )

    timeout_provider = _StubProvider([AITimeoutError("timed out")])
    with pytest.raises(AITimeoutError):
        AIOrchestrator(provider=timeout_provider, registry=registry, config=cfg).interpret_and_plan(
            "hello"
        )


def test_create_ai_provider_supports_openrouter(monkeypatch: pytest.MonkeyPatch) -> None:
    from embi.ai.provider import create_ai_provider
    from embi.config.settings import AIConfig

    monkeypatch.delenv("EMBI_AI_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")

    provider = create_ai_provider(
        AIConfig(enabled=True, provider="openrouter", model="openai/gpt-4o")
    )
    assert provider.base_url == "https://openrouter.ai/api/v1"
    assert provider.model == "openai/gpt-4o"
    assert provider.api_key == "or-test-key"


def test_tool_registry_scopes_execution_tools() -> None:
    inspector = MagicMock(spec=MediaInspector)
    read_only_registry = ToolRegistry(inspector=inspector, config=EmbiConfig())
    read_only_names = {tool.name for tool in read_only_registry.definitions()}
    assert "inspect_media" in read_only_names
    assert "execute_download" not in read_only_names
    assert "plan_download" not in read_only_names
    assert "run_diagnostics" not in read_only_names

    chat_registry = ToolRegistry(inspector=inspector, config=EmbiConfig(), allow_execution=True)
    chat_names = {tool.name for tool in chat_registry.definitions()}
    assert {"plan_download", "execute_download", "run_diagnostics"}.issubset(chat_names)

    with pytest.raises(ToolExecutionError, match="Unknown or disallowed"):
        chat_registry.execute("run_shell", {"cmd": "echo pwned"})


def test_chat_session_retains_history_and_executes_authorized_download(tmp_path: Path) -> None:
    media = _sample_media()
    inspector = MagicMock(spec=MediaInspector)
    inspector.inspect.return_value = media

    executor = MagicMock(spec=DownloadExecutor)
    executor.execute.return_value = DownloadResult(
        success=True,
        output_files=[str(tmp_path / "Python Tutorial.mp4")],
    )

    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)
    registry = ToolRegistry(
        inspector=inspector,
        config=cfg,
        allow_execution=True,
        executor=executor,
        interactive=True,
        auto=True,
    )

    provider = _StubProvider(
        [
            AIResponse(
                tool_calls=[ToolCall(id="tc1", name="inspect_media", arguments={"url": media.url})]
            ),
            AIResponse(content="French audio (fr) and 720p MP4 are available."),
            AIResponse(
                tool_calls=[
                    ToolCall(
                        id="tc2",
                        name="execute_download",
                        arguments={
                            "url": media.url,
                            "mode": "video",
                            "resolution": "720p",
                            "audio_language": "fr",
                            "container": "mp4",
                        },
                    )
                ]
            ),
            AIResponse(content="Download finished successfully."),
        ]
    )

    session = AIChatSession(provider=provider, registry=registry, config=cfg)

    reply1 = session.send(f"Inspect {media.url}")
    assert "720p" in reply1

    reply2 = session.send("Download it in French 720p")
    assert "finished" in reply2.lower()
    executor.execute.assert_called_once()
    # Turn 2 must receive turn 1 history (system, user1, assistant+tc1, tool1, assistant1, user2)
    assert len(provider.recorded_messages[2]) >= 6
    assert any(
        msg.role == "assistant" and "720p MP4" in (msg.content or "")
        for msg in provider.recorded_messages[2]
    )


def test_chat_session_runs_diagnostics_and_rolls_back_failed_turn(tmp_path: Path) -> None:
    inspector = MagicMock(spec=MediaInspector)
    cfg = EmbiConfig()
    cfg.output.directory = str(tmp_path)
    registry = ToolRegistry(
        inspector=inspector,
        config=cfg,
        allow_execution=True,
        config_path=tmp_path / "config.toml",
    )
    provider = _StubProvider(
        [
            AIResponse(tool_calls=[ToolCall(id="tc1", name="run_diagnostics", arguments={})]),
            AIResponse(content="Diagnostics look good."),
            AITimeoutError("timed out"),
        ]
    )

    session = AIChatSession(provider=provider, registry=registry, config=cfg)
    assert session.send("Check system health") == "Diagnostics look good."
    history_len = len(session.messages)

    with pytest.raises(AITimeoutError):
        session.send("This turn fails")
    assert len(session.messages) == history_len
