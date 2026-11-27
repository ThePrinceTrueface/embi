# Embi AI

Intelligent media acquisition CLI and media-processing orchestrator.

Embi AI combines a deterministic `yt-dlp` + `FFmpeg`/`FFprobe` execution core with an optional, provider-independent AI planning assistant (`Gemini`, `OpenAI`, `Ollama`, or any OpenAI-compatible endpoint).

## Prerequisites

- Python 3.12+ (tested on Python 3.14.7)
- [uv](https://docs.astral.sh/uv/)
- `FFmpeg` and `FFprobe` (optional for basic single-stream downloads; required for merging separate streams or media conversion)

## Installation

```powershell
uv sync
```

Verify the installation and system dependencies:

```powershell
uv run embi-ai setup
uv run embi-ai doctor
```

## Usage

### Inspect media before downloading

```powershell
uv run embi-ai inspect "https://youtube.com/watch?v=xxxx"
```

### Deterministic download with Embi flags

```powershell
uv run embi-ai download "https://youtube.com/watch?v=xxxx" -l fr -vf mp4 -t -q 720p -s -sf srt -sl fr
```

Automatic mode (applies configured fallback policies without interactive prompts):

```powershell
uv run embi-ai download "https://youtube.com/watch?v=xxxx" -q 720p --auto
```

### AI-assisted natural-language planning (`ask`)

Configure `[ai]` in your `config.toml` (view path via `uv run embi-ai config show`), for example with **Gemini**:

```toml
[ai]
enabled = true
provider = "gemini"
model = "gemini-2.5-flash"
timeout_seconds = 60
```

Set your API key in the environment and run:

```powershell
$env:GEMINI_API_KEY="your-api-key"
uv run embi-ai ask "Download https://youtube.com/watch?v=xxxx in French, 720p, with French subtitles and thumbnail"
```

Supported providers out of the box:
- `gemini` (`GEMINI_API_KEY` or `EMBI_AI_API_KEY`)
- `openai` (`OPENAI_API_KEY` or `EMBI_AI_API_KEY`)
- `ollama` (local `http://localhost:11434/v1`, no API key required)
- Any OpenAI-compatible endpoint via `[ai] base_url`

### Configuration management

```powershell
uv run embi-ai config show
uv run embi-ai config edit
uv run embi-ai config reset
```

## Testing & Packaging

```powershell
uv run pytest
uv run ruff check src tests
uv run ruff format --check src tests
uv build
```
