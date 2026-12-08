# Embi

**Embi** (by Ebinasoft) is an intelligent YouTube & media scraper CLI and TUI built for extracting videos and media assets with precision.

Designed primarily around YouTube scraping and downloading, Embi lets you download videos, audio-only streams, subtitles, and thumbnails—including **multi-language audio track selection** for dubbed/localized YouTube videos—through a deterministic `yt-dlp` + `FFmpeg`/`FFprobe` execution core, optionally assisted by an AI planning layer (`Gemini`, `OpenAI`, `Ollama`, or any OpenAI-compatible endpoint).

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
uv run embi setup
uv run embi doctor
```

## Usage

### Guided & Scripted Setup (`setup`)

Run the interactive setup wizard to configure external tools, download defaults, and AI planning in one pass:

```powershell
uv run embi setup
```

On Windows, `embi setup` automatically searches both `PATH` and common installation folders (`C:\ffmpeg\bin`, Scoop, Chocolatey, and WinGet packages) for `ffmpeg` and `ffprobe`.

#### Setup sections & workflow flags

- `--only tools|download|ai` : Configure only specific section(s) (can be repeated, e.g. `--only ai --only download`).
- `--reset` : Reset configuration to factory defaults before applying options.
- `--doctor` : Run `embi doctor` immediately after saving the configuration.
- `-n`, `--non-interactive` : Apply provided flags and auto-detected defaults without prompting.

#### Available `setup` options

| Section | Option | Description |
| :--- | :--- | :--- |
| **Tools** | `--ffmpeg-path PATH` | Explicit path to `ffmpeg` executable |
| **Tools** | `--ffprobe-path PATH` | Explicit path to `ffprobe` executable |
| **Download** | `-p`, `--output-dir DIR` | Default download output directory |
| **Download** | `-q`, `--quality TEXT` | Default resolution (`best-compatible`, `1080p`, `720p`, …) |
| **Download** | `-vf`, `--container TEXT` | Default container (`mp4`, `mkv`, `webm`) |
| **Download** | `-af`, `--audio-format TEXT` | Default audio format (`m4a`, `mp3`, `opus`, `flac`) |
| **Download** | `-l`, `--audio-language TEXT` | Default audio language (`original`, `fr`, `en`, …) |
| **Download** | `--fallback-language-enabled` / `--no-fallback-language` | Enable or disable automatic fallback language |
| **Download** | `--fallback-language TEXT` | Fallback language when requested language is unavailable |
| **Download** | `-t`, `--thumbnail / --no-thumbnail` | Enable or disable thumbnails by default |
| **Download** | `--thumbnail-mode embed\|sidecar\|both` | Embed in media (default), save next to media, or both |
| **Download** | `-tf`, `--thumbnail-format original\|jpg\|png\|webp` | Default thumbnail conversion format (`original` keeps best native) |
| **Download** | `-s`, `--subtitles / --no-subtitles` | Enable or disable subtitles by default |
| **Download** | `-sl`, `--subtitle-language TEXT` | Default subtitle language(s) (repeatable) |
| **Download** | `--cookies TEXT` | Optional `yt-dlp` cookies (`cookies.txt` path or `Cookie` header) |
| **Download** | `--impersonate TEXT` | Browser impersonation target (`chrome`, or `none` to disable) |
| **Download** | `--sleep-subtitles FLOAT` | Seconds to wait before each subtitle request (`0`–`120`, default `15.0`) |
| **Download** | `--sleep-interval FLOAT` | Seconds to wait before each media download (`0`–`120`, default `0.0`) |
| **Download** | `--ignore-subtitle-errors` / `--no-ignore-subtitle-errors` | Keep video/audio if subtitle retrieval fails (default enabled) |
| **Download** | `-j`, `--max-parallel INT` | Max parallel TUI downloads (`1`–`5`, default `3`) |
| **AI** | `--ai / --no-ai` | Enable or disable `embi ask` |
| **AI** | `--ai-provider TEXT` | Provider (`gemini`, `openai`, `openrouter`, `ollama`, `custom`) |
| **AI** | `--ai-model TEXT` | Model identifier (auto-suggested per provider) |
| **AI** | `--ai-base-url URL` | Custom OpenAI-compatible base URL |
| **AI** | `--ai-api-key TEXT` | AI API key stored securely in the OS keyring |
| **Interaction** | `--default-entrypoint tui\|help\|chat` | Default action when running `embi` without arguments (default `tui`) |

#### Setup examples

```powershell
# Configure Gemini AI + French 1080p defaults with embedded thumbnails, then run doctor
uv run embi setup --only download --only ai `
  -q 1080p -l fr -t --thumbnail-mode embed `
  --ai --ai-provider gemini --ai-model gemini-2.5-flash `
  --doctor -n

# Reconfigure only FFmpeg/FFprobe paths without prompts
uv run embi setup --only tools -n

# Start fresh from factory defaults
uv run embi setup --reset
```

### Inspect media before downloading

```powershell
uv run embi inspect "https://youtube.com/watch?v=xxxx"
```

### Deterministic download with Embi flags

```powershell
uv run embi download "https://youtube.com/watch?v=xxxx" -l fr -vf mp4 -t -q 720p -s -sf srt -sl fr
```

By default, `-t` / `--thumbnail` embeds the thumbnail directly inside the media file (`--thumbnail-mode embed`) and keeps `yt-dlp`'s best native thumbnail quality (`--thumbnail-format original`). Use `--thumbnail-mode sidecar` to save only a separate image file, `--thumbnail-mode both` to do both, or `-tf` / `--thumbnail-format jpg|png|webp` to convert the thumbnail format via FFmpeg. Language matching is hierarchical (`fr` matches `fr-FR`, `en` matches `en-US`, etc., when the exact tag is unavailable).

Automatic mode (applies configured fallback policies without interactive prompts):

```powershell
uv run embi download "https://youtube.com/watch?v=xxxx" -q 720p --auto
```

If `[download] cookies` is configured in `config.toml` (via `embi setup --cookies ...` or `embi config edit`), `embi` attaches it to every `yt-dlp` request. Pass `--ignore-cookies` to `download`, `audio`, `inspect`, `ask`, or `chat` to perform a request without cookies.

#### YouTube HTTP 429 / 403 Mitigation

`embi` includes built-in rate-limit and TLS-fingerprint protections via `yt-dlp[default,curl-cffi]`:

- **Browser impersonation (`--impersonate`)**: defaults to `chrome` when `curl_cffi` is installed (pass `--impersonate none` to disable). Run `uv run embi doctor` to verify `yt-dlp impersonation (curl-cffi)` and available browser targets.
- **Request spacing (`--sleep-subtitles`, `--sleep-interval`)**: defaults to `0.75s` between API requests (`sleep_requests`) and `15.0s` before subtitle downloads (`sleep_subtitles`). Use `--sleep-interval` for extra delay between media downloads.
- **Subtitle resilience (`--ignore-subtitle-errors`)**: enabled by default in video/audio mode so a subtitle HTTP 429/403 does not discard the downloaded video or audio; Embi logs a warning instead.
- **Multi-language warning**: requesting more than 2 subtitle languages at once emits a warning because YouTube aggressively rate-limits simultaneous subtitle fetches.

### Dedicated audio acquisition (`audio`)

Download audio only (music, podcasts) with the **original** audio track, **`m4a`** format, and **embedded cover thumbnail** enabled by default:

```powershell
# Original audio track + m4a + embedded thumbnail
uv run embi audio "https://youtube.com/watch?v=xxxx"

# Override format or language, or disable thumbnail
uv run embi audio "https://youtube.com/watch?v=xxxx" -af mp3 -l fr --no-thumbnail
```

(`embi download "<url>" -a` also defaults to `m4a` in audio-only mode while preserving your configured `audio_language` and `thumbnail` defaults.)

### Dedicated subtitles & thumbnail acquisition (`subtitles`, `thumbnail`)

Download subtitles directly without needing `-s` / `--subtitles`, or fetch the best-quality thumbnail with optional format conversion:

```powershell
# Subtitles only (subtitles enabled automatically)
uv run embi subtitles "https://youtube.com/watch?v=xxxx" -sl fr,en -sf srt

# Equivalent via download
uv run embi download "https://youtube.com/watch?v=xxxx" --subtitles-only -sl fr

# Best native thumbnail offered by yt-dlp
uv run embi thumbnail "https://youtube.com/watch?v=xxxx"

# Best thumbnail converted to PNG (supports original, jpg, png, webp)
uv run embi thumbnail "https://youtube.com/watch?v=xxxx" -tf png

# Equivalent via download
uv run embi download "https://youtube.com/watch?v=xxxx" --thumbnail-only -tf webp
```

### AI-assisted natural-language planning (`ask`)

Configure `[ai]` in your `config.toml` (view path via `uv run embi config show`), for example with **Gemini**:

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
uv run embi ask "Download https://youtube.com/watch?v=xxxx in French, 720p, with French subtitles and thumbnail"
```

### Interactive AI chat session (`chat`)

Use `chat` for a multi-turn conversation that retains your session history and can execute authorized Embi tasks (media inspection, diagnostics, planning, and downloads):

```powershell
uv run embi chat
# Or start with an initial prompt:
uv run embi chat "Inspect https://youtube.com/watch?v=xxxx and tell me the available audio languages"
```

Supported providers out of the box:
- `gemini` (`GEMINI_API_KEY` or `EMBI_API_KEY`)
- `openai` (`OPENAI_API_KEY` or `EMBI_API_KEY`)
- `openrouter` (`OPENROUTER_API_KEY` or `EMBI_API_KEY`, base URL `https://openrouter.ai/api/v1`)
- `ollama` (local `http://localhost:11434/v1`, no API key required)
- Any OpenAI-compatible endpoint via `[ai] base_url`

### Interactive TUI (`tui`)

Running `embi` with no arguments launches the interactive TUI by default (`[interaction] default_entrypoint = "tui"`). You can change this behavior to `help` or `chat` via `embi setup --default-entrypoint <tui|help|chat>` or `embi config edit`.

You can also launch the TUI explicitly:

Launch the full-screen terminal interface (wrapper around Embi AI's download, inspect, AI chat, config, and diagnostics workflows):

```powershell
uv run embi tui
```

Keyboard shortcuts: `1`–`5` switch tabs (`Download`, `Inspect`, `Chat`, `Config`, `Doctor`), `q` quits.

### Configuration management

```powershell
uv run embi config show
uv run embi config edit
uv run embi config reset
```

Default output filenames can be configured via `output.filename_style` (or `embi setup --only download --filename-style <style>`):
- `title` (default): `<title>.<ext>`
- `title_brackets`: `<title> [<channel>].<ext>` (falls back to `<title>.<ext>` if channel/uploader is unavailable)
- `title_parens`: `<title> (<channel>).<ext>` (falls back to `<title>.<ext>` if channel/uploader is unavailable)

Filename collisions when moving finished downloads from Embi's temporary staging folder can be configured via `output.collision_policy` (or `embi setup --only download --collision-policy <policy>`):
- `ask` (default): prompt to Rename, Overwrite, or Skip (with an option in the TUI modal to remember the choice as default; falls back to `rename` in non-interactive mode)
- `rename`: automatically rename to `<title> (1).<ext>`, `(2)`, etc. (keeping companion thumbnails/subtitles paired)
- `overwrite`: replace the existing file
- `skip`: keep the existing file and skip moving the colliding file

Audio quality can be configured independently from video resolution via `download.audio_quality` (or `embi setup --only download --audio-quality <value>`, default `192kbps`, preferring streams closest to `192kbps` with `182kbps` fallback).

## Testing & Packaging

```powershell
uv run pytest
uv run ruff check src tests
uv run ruff format --check src tests
uv build
```
