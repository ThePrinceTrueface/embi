# Embi AI — Architecture Overview

## Core Principle

**The user expresses the desired outcome. Embi determines a safe and feasible way to achieve it.**

Deterministic inspection, preference resolution, plan validation, and execution are strictly separated from AI intent interpretation. The CLI remains fully functional when `[ai] enabled = false`.

## Implemented Package Structure

```text
src/embi/
├── __init__.py              # Package metadata (APP_NAME, __version__)
├── main.py                  # Executable CLI entry point
├── cli/
│   ├── app.py               # Typer application and command registration
│   ├── arguments.py         # CLI flag normalization into MediaRequest
│   ├── presentation.py      # Centralized Rich theme tokens and renderers
│   └── commands/
│       ├── config.py        # config show / edit / reset
│       ├── media.py         # inspect / download / ask
│       └── system.py        # setup / doctor
├── config/
│   ├── defaults.py          # Default factory and TOML serializer
│   ├── manager.py           # Centralized ConfigManager (tomllib + Pydantic)
│   └── settings.py          # Typed configuration schemas
├── media/
│   ├── inspector.py         # MediaInspector orchestrating yt-dlp inspection
│   ├── models.py            # NormalizedMedia, AvailabilityState (available/unavailable/unknown)
│   └── normalizer.py        # Bounded extractor JSON normalization
├── planning/
│   ├── fallback.py          # Video resolution & subtitle fallback policies
│   ├── language.py          # Hierarchical BCP-47 language matching (fr <-> fr-FR)
│   ├── models.py            # MediaRequest, DownloadPlan, DownloadResult, ResolutionLevel
│   ├── planner.py           # Deterministic plan builder
│   ├── resolver.py          # 4-level deterministic preference resolver
│   └── validation.py        # URL, path, filename, and independent plan validation
├── execution/
│   ├── executor.py          # DownloadExecutor (validates plan before execution)
│   ├── ffmpeg_adapter.py    # Argument-array FFmpeg subprocess adapter
│   ├── ffprobe_adapter.py   # Structured JSON FFprobe adapter
│   ├── process.py           # Safe binary detection (PATH + Windows install dirs) and validation
│   └── ytdlp_adapter.py     # yt-dlp Python API adapter with progress & cancellation
├── diagnostics/
│   └── doctor.py            # Non-destructive runtime, binary, and config diagnostics
└── ai/
    ├── orchestrator.py      # Bounded tool-call loop + deterministic plan resolution
    ├── prompts.py           # Strict system prompt policy
    ├── provider.py          # AIProvider protocol + OpenAICompatibleProvider (OpenAI/Gemini/Ollama)
    ├── schemas.py           # ChatMessage, ToolCall, AIPlanProposal
    └── tool_registry.py     # Narrowly scoped, Pydantic-validated tool registry
```
