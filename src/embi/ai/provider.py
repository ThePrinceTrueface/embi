"""Provider-independent AI adapter interface and OpenAI/Gemini/Ollama implementation."""

import json
import os
from typing import Any, Protocol

import httpx

from embi.ai.schemas import AIResponse, ChatMessage, ToolCall, ToolDefinition
from embi.config.secrets import get_api_key
from embi.config.settings import AIConfig


class AIProviderError(Exception):
    """Raised when an AI provider call fails or returns an invalid payload."""


class AITimeoutError(AIProviderError):
    """Raised when an AI provider call exceeds its configured timeout."""


class AIProvider(Protocol):
    """Abstract interface for AI model providers supporting tool calling."""

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
    ) -> AIResponse:
        """Send messages and optional tool definitions, returning a normalized AIResponse."""


_PROVIDER_DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "ollama": "http://localhost:11434/v1",
}

_PROVIDER_DEFAULT_MODELS: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "openrouter": "openai/gpt-4o-mini",
    "gemini": "gemini-2.5-flash",
    "ollama": "llama3.2",
}

_PROVIDER_API_KEY_ENVS: dict[str, tuple[str, ...]] = {
    "gemini": ("EMBI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openai": ("EMBI_API_KEY", "OPENAI_API_KEY"),
    "openrouter": ("EMBI_API_KEY", "OPENROUTER_API_KEY"),
    "ollama": ("EMBI_API_KEY",),
}


def get_provider_defaults(provider_name: str) -> tuple[str, str]:
    """Return default (base_url, model) for a known AI provider."""
    key = provider_name.strip().lower()
    return _PROVIDER_DEFAULT_BASE_URLS.get(key, ""), _PROVIDER_DEFAULT_MODELS.get(key, "")


def get_api_key_source(provider_name: str) -> str | None:
    """Return where the API key for *provider_name* is configured ('env', 'keyring', or None)."""
    key = provider_name.strip().lower()
    if not key:
        return None
    env_names = _PROVIDER_API_KEY_ENVS.get(key, ("EMBI_API_KEY", "OPENAI_API_KEY"))
    if any(bool(os.environ.get(name, "").strip()) for name in env_names):
        return "env"
    if get_api_key(key):
        return "keyring"
    return None


def check_provider_api_key(provider_name: str) -> tuple[bool, tuple[str, ...]]:
    """Return whether an API key is available (env or keyring), and accepted env var names."""
    key = provider_name.strip().lower()
    env_names = _PROVIDER_API_KEY_ENVS.get(key, ("EMBI_API_KEY", "OPENAI_API_KEY"))
    if key == "ollama":
        return True, env_names
    found = get_api_key_source(key) is not None
    return found, env_names


def _resolve_api_key(provider_name: str) -> str:
    env_names = _PROVIDER_API_KEY_ENVS.get(provider_name, ("EMBI_API_KEY", "OPENAI_API_KEY"))
    for env_name in env_names:
        value = os.environ.get(env_name, "").strip()
        if value:
            return value
    stored = get_api_key(provider_name)
    if stored:
        return stored
    if provider_name == "ollama":
        return "ollama"
    raise AIProviderError(
        f"Missing API key for provider '{provider_name}'. "
        f"Set one in Config (OS keyring) or via env: {', '.join(env_names)}."
    )


class OpenAICompatibleProvider:
    """Adapter for OpenAI-compatible chat completions APIs (OpenAI, Gemini, Ollama, etc.)."""

    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _serialize_message(msg: ChatMessage) -> dict[str, Any]:
        payload: dict[str, Any] = {"role": msg.role}
        if msg.content is not None:
            payload["content"] = msg.content
        if msg.tool_call_id is not None:
            payload["tool_call_id"] = msg.tool_call_id
        if msg.name is not None:
            payload["name"] = msg.name
        if msg.tool_calls:
            payload["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments),
                    },
                }
                for tc in msg.tool_calls
            ]
        return payload

    @staticmethod
    def _serialize_tool(tool: ToolDefinition) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
    ) -> AIResponse:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [self._serialize_message(m) for m in messages],
            "temperature": 0.0,
        }
        if tools:
            body["tools"] = [self._serialize_tool(t) for t in tools]

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=body,
                )
            response.raise_for_status()
            data = response.json()
        except httpx.TimeoutException as exc:
            raise AITimeoutError(f"AI provider timed out after {self.timeout_seconds}s.") from exc
        except httpx.HTTPStatusError as exc:
            raise AIProviderError(f"AI provider returned HTTP {exc.response.status_code}.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise AIProviderError(f"AI provider request failed: {exc}") from exc

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AIProviderError("AI provider returned no choices.")

        message = choices[0].get("message")
        if not isinstance(message, dict):
            raise AIProviderError("AI provider returned malformed message payload.")

        parsed_tool_calls: list[ToolCall] = []
        for raw_tc in message.get("tool_calls") or []:
            if not isinstance(raw_tc, dict):
                continue
            fn = raw_tc.get("function") or {}
            raw_args = fn.get("arguments", "{}")
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except (json.JSONDecodeError, TypeError) as exc:
                raise AIProviderError(f"Malformed tool arguments from AI: {exc}") from exc
            if not isinstance(args, dict):
                raise AIProviderError("Tool arguments from AI must be a JSON object.")
            parsed_tool_calls.append(
                ToolCall(
                    id=str(raw_tc.get("id", "")),
                    name=str(fn.get("name", "")),
                    arguments=args,
                )
            )

        content = message.get("content")
        return AIResponse(
            content=content if isinstance(content, str) else None,
            tool_calls=parsed_tool_calls,
        )


def create_ai_provider(config: AIConfig) -> OpenAICompatibleProvider:
    """Instantiate an AIProvider from AIConfig without hard-coding a single vendor."""
    if not config.enabled:
        raise AIProviderError("AI is disabled in configuration ([ai] enabled = false).")

    provider_name = config.provider.strip().lower()
    if not provider_name:
        raise AIProviderError("No AI provider configured ([ai] provider).")
    if not config.model.strip():
        raise AIProviderError("No AI model configured ([ai] model).")

    base_url = config.base_url.strip() or _PROVIDER_DEFAULT_BASE_URLS.get(provider_name, "")
    if not base_url:
        raise AIProviderError(
            f"Unsupported provider '{provider_name}' without explicit [ai] base_url."
        )

    api_key = _resolve_api_key(provider_name)
    return OpenAICompatibleProvider(
        model=config.model.strip(),
        base_url=base_url,
        api_key=api_key,
        timeout_seconds=float(config.timeout_seconds),
    )
