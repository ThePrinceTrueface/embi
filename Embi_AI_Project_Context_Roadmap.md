# EMBI AI — Project Context, Architecture & Development Roadmap

> **Project codename:** Embi AI  
> **Project type:** Intelligent media acquisition CLI and media-processing orchestrator  
> **Document purpose:** Provide an AI coding agent with the product context, architectural constraints, design system, implementation roadmap, and acceptance criteria required to build Embi AI.  
> **Initial language:** Python 3.12+ (target Python 3.12 or newer; verify actual dependency compatibility at implementation time).  
> **Status:** Architecture and planning baseline — not a claim that implementation already exists.

---

## 1. Product Vision

Embi AI is an intelligent CLI designed to help users acquire and process media from supported online sources without having to understand the complexity of `yt-dlp` or FFmpeg.

Embi combines:

- A friendly command-line interface.
- A CLI argument system designed specifically for Embi.
- `yt-dlp` as the media extraction/download engine.
- FFmpeg and FFprobe as media-processing tools.
- A media inspection and normalization layer.
- A deterministic resolution engine for user preferences, availability and fallbacks.
- A small AI model that interprets natural-language requests, plans operations and calls narrowly scoped tools.
- An execution layer that validates plans and safely runs operations.
- User preferences, configuration, sessions, diagnostics and download reporting.

### Product principle

**The user expresses the desired outcome. Embi determines a safe and feasible way to achieve it.**

Embi is not merely a thin shell around yt-dlp. It is an intelligent media acquisition and processing orchestrator.

### First release boundaries

Prioritize:

1. Single-media URL downloads.
2. Media inspection before download.
3. Video, audio-only and basic format selection.
4. Resolution and audio-language preferences.
5. Subtitle selection, retrieval and conversion.
6. Thumbnail retrieval.
7. FFmpeg/FFprobe configuration and validation.
8. Conversion and basic post-processing.
9. Interactive fallback and confirmation.
10. AI-assisted intent interpretation and planning.
11. Progress reporting, cancellation, diagnostics and clear errors.

Do not attempt to implement every possible media operation, platform, plugin, automation or desktop feature in the first version.

---

## 2. Product Requirements and Core Behavior

### 2.1 User intent

Embi should support both explicit CLI flags and natural-language requests.

Examples:

```bash
embi-ai download "https://youtube.com/watch?v=xxxx" -l fr -vf mp4 -t -q 720p -s -sf srt
```

The flags above are Embi's own proposed aliases, not yt-dlp's native flags.

Natural-language example:

```bash
embi-ai "Download this video in French, 720p, with French subtitles and the thumbnail."
```

The AI should convert this request into a structured, validated plan.

### 2.2 Initial CLI vocabulary

The initial aliases are proposals. Validate collisions, semantics and usability before finalizing them.

| Flag | Proposed meaning | Example |
|---|---|---|
| `-l` | Requested audio language | `-l fr` |
| `-vf` | Video/container format preference | `-vf mp4` |
| `-t` | Retrieve thumbnail | `-t` |
| `-q` | Requested video resolution | `-q 720p` |
| `-s` | Enable subtitle retrieval | `-s` |
| `-sf` | Subtitle output format | `-sf srt` |
| `-a` | Audio-only mode | `-a` |
| `-v` | Video mode | `-v` |
| `-sl` | Requested subtitle language(s) | `-sl fr` |
| `-sa` | Permit automatic subtitles | `-sa` |
| `-o` | Output filename | `-o "course"` |
| `-p` | Destination directory | `-p "./downloads"` |
| `-c` | Preserve/embed metadata where supported | `-c` |
| `-n` | Non-interactive mode | `-n` |
| `-d` | Diagnostic/debug mode | `-d` |

Avoid alias collisions with common system conventions and with native yt-dlp options. Provide full-length aliases for all important settings. Short aliases must be documented and tested.

Use a command parser, not a custom ad-hoc string parser.

### 2.3 CLI commands

Suggested command structure:

```text
embi-ai
├── download <URL> [options]
├── inspect <URL>
├── config
│   ├── show
│   ├── edit
│   └── reset
├── setup
├── doctor
├── version
└── help
```

Proposed examples:

```bash
embi-ai inspect "<URL>"
embi-ai download "<URL>" -q 720p -l fr -s
embi-ai download "<URL>" --auto
embi-ai config show
embi-ai config edit
embi-ai doctor
embi-ai setup
```

Design the command hierarchy to remain extensible.

---

## 3. Recommended Technology Stack

Use this stack unless a technical investigation demonstrates a concrete reason to change it.

| Area | Choice | Purpose |
|---|---|---|
| Language | Python 3.12+ | Core, orchestration, AI and integration |
| CLI framework | Typer | Typed command definitions and command hierarchy |
| Terminal presentation | Rich | Styled terminal output, tables, progress, prompts |
| Data validation | Pydantic | Request, metadata, configuration and plan validation |
| Downloader | yt-dlp Python API | Media extraction and download |
| Media processing | FFmpeg | Media conversion and post-processing |
| Media inspection | FFprobe | Media streams and technical metadata |
| Configuration | TOML | User configuration |
| AI integration | Provider-independent adapter | Models and tool/function calling |
| Tests | pytest | Unit, integration and regression testing |
| Lint/format | Ruff | Static analysis, linting and formatting |
| Dependency management | uv | Reproducible environment and project management |
| Packaging | PyInstaller or another tested packaging approach | Distribution and executable builds |

### Integration preferences

- Prefer the yt-dlp Python API where practical.
- Do not parse ordinary, unstable human-oriented yt-dlp stdout as the primary source of truth.
- Use structured metadata and documented API behavior.
- Use FFmpeg/FFprobe as external executables.
- Do not assume a Python package named `ffmpeg` is the FFmpeg binary.
- Do not require the AI model for deterministic operations.
- Keep AI-provider integrations behind an adapter interface.
- Avoid over-engineering plugin systems or distributed architectures in the initial version.

---

## 4. Architecture

Use a modular architecture. Start as a single Python application with clear module boundaries. Avoid microservices unless future requirements justify them.

```text
Embi AI CLI
│
├── CLI / UX
│   ├── Command parser
│   ├── Prompts
│   ├── Progress UI
│   └── Output / reporting
│
├── Application Layer
│   ├── Download workflow
│   ├── Inspect workflow
│   ├── Setup workflow
│   ├── Diagnostic workflow
│   └── Session management
│
├── AI Orchestrator
│   ├── Intent interpreter
│   ├── Tool registry
│   ├── Tool-call loop
│   ├── Planner
│   └── Structured output validation
│
├── Media Intelligence
│   ├── Media inspector
│   ├── Metadata normalizer
│   ├── Format catalog
│   ├── Language catalog
│   └── Subtitle catalog
│
├── Resolution / Planning
│   ├── Preference resolver
│   ├── Compatibility checker
│   ├── Fallback engine
│   ├── Confirmation policy
│   └── Download plan builder
│
├── Execution Engine
│   ├── Plan validator
│   ├── yt-dlp adapter
│   ├── FFmpeg adapter
│   ├── FFprobe adapter
│   ├── Process control
│   └── Progress / cancellation
│
├── Configuration
│   ├── User settings
│   ├── Defaults
│   ├── Paths
│   └── Validation
│
└── Infrastructure
    ├── Logging
    ├── Errors
    ├── Storage
    ├── Tests
    └── Packaging
```

### 4.1 Suggested package layout

Adapt this structure to actual implementation needs; do not create empty modules without a purpose.

```text
src/
  embi/
    __init__.py
    main.py
    cli/
      __init__.py
      app.py
      commands/
      arguments.py
      prompts.py
      presentation.py
    application/
      workflows/
      sessions/
    ai/
      orchestrator.py
      provider.py
      tool_registry.py
      schemas.py
      prompts/
    media/
      inspector.py
      normalizer.py
      formats.py
      languages.py
      subtitles.py
    planning/
      resolver.py
      fallback.py
      planner.py
      validation.py
      models.py
    execution/
      executor.py
      process.py
      ytdlp_adapter.py
      ffmpeg_adapter.py
      ffprobe_adapter.py
    config/
      settings.py
      manager.py
      defaults.py
    diagnostics/
      doctor.py
    logging/
      setup.py
    utils/
tests/
docs/
```

---

## 5. Core Workflow

The primary workflow is inspection → planning → resolution → validation → execution → reporting.

```mermaid
flowchart TD
    A[User request] --> B[Parse CLI or natural language]
    B --> C[Normalize request]
    C --> D[Inspect media source]
    D --> E[Normalize source metadata]
    E --> F[Resolve user preferences]
    F --> G{Request feasible?}
    G -->|Yes| H[Build plan]
    G -->|Partial| I[Resolve alternatives]
    G -->|No| J[Evaluate fallback]
    I --> K{Confirmation required?}
    J --> K
    K -->|Yes| L[Prompt user]
    K -->|No| H
    L -->|Accepted| H
    L -->|Declined| M[Cancel or revise]
    H --> N[Validate plan]
    N --> O[Execute]
    O --> P[Report result]
```

### Phase 1 — Interpret request

Normalize user intent into a typed request model.

Fields may include:

- URL or source.
- Media mode: video, audio-only, or another supported mode.
- Requested video resolution.
- Requested audio language.
- Container preference.
- Subtitle preferences.
- Subtitle source policy.
- Subtitle output format.
- Thumbnail preference.
- Output directory and filename.
- Metadata preferences.
- Additional explicitly supported processing operations.
- Whether automatic resolution is permitted.
- Whether the request is interactive.

The parser and AI should produce the same canonical request model.

### Phase 2 — Inspect source

Inspect before downloading.

Use yt-dlp structured inspection mechanisms, preferably through its API when practical. Inspection should not download the media.

Extract and normalize, where available:

- Title and media identifier.
- Duration.
- Source/site.
- Media types.
- Available format identifiers.
- Resolution and dimensions.
- Video codecs.
- Audio codecs.
- Container and extensions.
- Bitrates and file-size estimates when available.
- Audio tracks and language information.
- Manual subtitles.
- Automatic subtitles.
- Subtitle formats.
- Thumbnail metadata.
- Other relevant metadata.

Availability and reliability vary by source. Missing fields must be represented as unknown, not invented.

### Phase 3 — Normalize metadata

Do not expose unnecessarily large raw extractor JSON to the AI.

Create a normalized, bounded representation. Preserve useful raw information only where required for later operations.

Example:

```json
{
  "title": "Example video",
  "duration_seconds": 1840,
  "formats": [
    {
      "format_id": "example-id",
      "resolution": "720p",
      "container": "mp4",
      "video_codec": "h264",
      "audio_present": false
    }
  ],
  "audio_tracks": [
    {
      "language": "fr",
      "codec": "aac"
    }
  ],
  "subtitles": {
    "manual": ["fr", "en"],
    "automatic": ["fr", "es"]
  }
}
```

This is an illustrative normalized schema, not a guaranteed extractor response.

### Phase 4 — Resolve preferences

Compare requested options with actual source capabilities.

Resolution is primarily deterministic. AI can help interpret ambiguity and propose alternatives, but should not override hard validation rules.

### Phase 5 — Plan

Build a structured plan with:

- Actions.
- Selected format or formats.
- Audio track selection.
- Subtitle selection.
- Conversion operations.
- Output paths.
- Thumbnail operations.
- Dependencies.
- Confirmation requirements.
- Expected outcomes.
- Warnings or tradeoffs.

### Phase 6 — Validate

The engine validates the plan independently of the model.

### Phase 7 — Execute

Run only validated operations. Track progress, errors, cancellation and output artifacts.

### Phase 8 — Report

Provide a concise, useful final report:

- Success, partial success or failure.
- Output files.
- Applied options.
- Deviations from original request.
- Warnings.
- Relevant next steps.

---

## 6. Media Inspection and Metadata Normalization

Create a Media Inspector service.

Responsibilities:

1. Inspect the URL using yt-dlp.
2. Return structured extractor information.
3. Normalize formats and streams.
4. Identify languages when reliably available.
5. Identify manual and automatic subtitles.
6. Identify formats and conversions that may be feasible.
7. Provide a compact representation to the planning layer.

The Inspector should distinguish:

- **Available:** confirmed from returned source information.
- **Unavailable:** explicitly absent from the returned information.
- **Unknown:** not reliably determined.

Do not confuse an unknown field with an unavailable feature.

### Format selection

Do not assume resolution labels alone determine a suitable format. A resolution may be available as separate video and audio streams. The planner must consider merging requirements, codecs, container compatibility and FFmpeg availability.

### Audio-language selection

Language metadata can be incomplete, mislabeled or ambiguous. Never silently substitute an unrelated language for a requested language.

### Subtitle selection

Distinguish:

- Manual subtitles.
- Automatic captions.
- Source subtitle language.
- Output conversion format.
- Embedded subtitles versus separate subtitle files.

SRT conversion may be feasible even when the source subtitle format is not SRT, but validate the conversion path.

---

## 7. Resolution and Fallback Engine

This is a critical component and must not be delegated entirely to AI.

Implement deterministic policies.

### Four resolution levels

#### Level 1 — Exact match

All important preferences are available. Proceed without asking unnecessary questions.

#### Level 2 — Low-impact alternative

An alternative satisfies the request with a minor deviation, subject to user preferences and fallback policy.

#### Level 3 — Material compromise

An alternative involves an important compromise. Ask the user in interactive mode.

#### Level 4 — Impossible request

No acceptable alternative exists. Explain why, offer a default configuration if useful, or request a revised instruction.

### Example: requested 720p

If 720p is unavailable:

- Prefer the closest lower resolution when the configured policy says so.
- A higher resolution may be offered, but should not automatically cause a significant increase in size or resource use.
- Respect a `confirm_on_upgrade` preference.
- If no usable format exists, explain the limitation.

### Example: requested French audio

If French is unavailable:

- Do not silently select another language.
- Check whether other compatible options exist.
- Report the available languages.
- Ask for a choice or apply an explicitly configured fallback policy.

### Example: requested French subtitles

If manual French subtitles are unavailable but automatic French captions are available:

- Respect subtitle source preferences.
- `manual-first`: prefer manual captions; allow automatic only according to fallback policy.
- `auto-allowed`: automatic captions are permitted.
- `manual-only`: automatic captions must not be used.
- Inform the user if the source changes from manual to automatic when the change is material or not previously authorized.

### Default fallback policy

Initial proposed settings:

```toml
[resolution]
strategy = "closest-lower"
allow_higher = true
confirm_on_upgrade = true

[interaction]
mode = "interactive"
fallback_confirmation = true

[subtitles]
source_policy = "manual-first"
auto_generated_allowed = false
```

These values are proposed defaults and may be changed after usability testing.

### Interactive mode

When an important preference cannot be satisfied:

1. Explain the unavailable option.
2. Present the detected alternatives.
3. Present a suggested fallback if appropriate.
4. Ask for confirmation.
5. Execute only after confirmation.

### Automatic mode

The `--auto` option permits resolution without interactive prompts, but only within explicitly configured policies.

Automatic mode must not:

- Invent tracks or formats.
- Ignore essential preferences.
- silently substitute unrelated languages.
- bypass access controls or DRM.
- exceed configured resource limits.
- misrepresent results.

When no permitted solution exists, fail clearly rather than making an unsafe or deceptive choice.

---

## 8. AI Orchestration

### 8.1 AI role

The AI is an intent interpreter and planning assistant. It is not the execution authority.

Its responsibilities:

- Interpret natural-language requests.
- Convert requests into the canonical request model.
- Examine normalized metadata.
- Call approved tools.
- Identify ambiguity.
- Suggest feasible alternatives.
- Produce structured plans.
- Explain compromises to users.

### 8.2 AI does not own

The AI must not:

- Execute arbitrary shell commands.
- Invent available formats or languages.
- Override validation.
- Arbitrarily change configuration.
- Bypass confirmation policies.
- Construct unrestricted command strings.
- Access arbitrary filesystem locations through tools.
- bypass platform access restrictions or DRM.
- claim successful operations without execution results.

### 8.3 Tool registry

Expose narrowly scoped, typed tools.

Suggested tools:

| Tool | Purpose |
|---|---|
| `inspect_media` | Inspect a URL and return normalized metadata |
| `get_available_formats` | Return relevant formats |
| `get_audio_languages` | Return detected audio languages |
| `get_subtitles` | Return manual/automatic subtitle information |
| `get_default_config` | Read current default policies |
| `check_conversion` | Check an operation against supported processing capabilities |
| `propose_alternative` | Generate or evaluate a candidate alternative |
| `request_confirmation` | Request user approval through the CLI |
| `execute_download` | Execute an approved download plan |
| `get_download_status` | Retrieve status for a current operation |
| `cancel_download` | Cancel an operation |
| `get_download_result` | Retrieve final results |

Tool outputs should be structured and bounded. Validate every tool argument and response.

### 8.4 AI-provider adapter

Design an adapter so the application can use different model providers without changing core workflows.

Potential capabilities:

- Chat or instruction messages.
- Structured outputs.
- Tool calling.
- Model configuration.
- Timeouts.
- Error handling.
- Token limits.
- Optional local-model support.

Do not hard-code one provider throughout the application.

### 8.5 AI prompt policy

The system prompt should state:

- The model is Embi's planning assistant.
- It must rely only on supplied metadata and tool results.
- It must not invent formats, languages or source capabilities.
- It must respect user preferences and policy.
- It must not generate free-form shell commands.
- It must return structured plans.
- It must ask for clarification or confirmation when required.
- It must not claim actions have completed before receiving execution results.

---

## 9. Plan Schema

Use Pydantic models for requests, normalized metadata, plans, tool arguments, configuration and results.

Example plan (illustrative):

```json
{
  "status": "ready",
  "media_type": "video",
  "preferences": {
    "audio_language": "fr",
    "resolution": "720p",
    "container": "mp4",
    "thumbnail": true,
    "subtitles": {
      "enabled": true,
      "language": "fr",
      "source_policy": "manual-first",
      "format": "srt"
    }
  },
  "actions": [
    "download_video",
    "download_thumbnail",
    "download_subtitles"
  ],
  "warnings": [],
  "requires_confirmation": false
}
```

Plan statuses may include:

- `ready`
- `needs_confirmation`
- `infeasible`
- `cancelled`

Validate:

- Allowed actions.
- Format selection.
- Language selection.
- Paths.
- Conversion steps.
- Dependencies.
- Resource limits.
- Confirmation rules.

The model output is untrusted input.

---

## 10. FFmpeg and FFprobe Integration

FFmpeg is a first-class subsystem for media processing, not merely a downloader dependency.

### 10.1 Scope

Initially support, where technically feasible:

- Audio extraction.
- Audio conversion.
- Video conversion.
- Subtitle conversion.
- Merging audio and video.
- Resolution changes.
- Basic compression.
- Bitrate configuration.
- Metadata operations.
- Thumbnail and frame extraction.
- Basic stream inspection through FFprobe.

Advanced editing, effects, complex editing timelines and elaborate transcoding presets are outside the first milestone.

### 10.2 Explicit executable paths

During first-run setup, prompt the user for:

- FFmpeg executable path.
- FFprobe executable path.

Example:

```text
Embi AI Setup

FFmpeg executable path:
> C:\Tools\ffmpeg\bin\ffmpeg.exe

FFprobe executable path:
> C:\Tools\ffmpeg\bin\ffprobe.exe

Validating...

FFmpeg: Valid
FFprobe: Valid

Paths saved.
```

Paths should be validated by executing the binaries with appropriate version/diagnostic arguments. Do not accept a path merely because a file exists.

### 10.3 Detection policy

- Detect binaries on PATH where appropriate.
- Ask the user to configure explicit paths during setup if detection fails or explicit configuration is preferred.
- Preserve explicit user configuration.
- Provide a configuration-edit command.
- Provide a diagnostic command.
- Explain when an operation requires a missing executable.
- Do not make all downloads fail just because FFmpeg is unavailable if the requested operation does not require it.

### 10.4 FFmpeg adapter

The FFmpeg adapter should:

- Build argument arrays.
- Avoid unrestricted shell command construction.
- Validate inputs and output paths.
- Check required capabilities.
- Use configured binary paths.
- Track process progress when possible.
- Support cancellation.
- Capture useful errors.
- Validate output files.
- Avoid unsafe path handling.

FFprobe should be used for output validation and stream inspection where appropriate.

---

## 11. Configuration System

Use TOML and a well-defined configuration location appropriate to the operating system.

Avoid scattering configuration reads throughout modules. Create a centralized config manager.

Illustrative configuration:

```toml
[tools]
yt_dlp_path = ""
ffmpeg_path = ""
ffprobe_path = ""

[download]
media_type = "video"
quality = "best-compatible"
container = "mp4"
audio_language = "original"
thumbnail = false

[resolution]
strategy = "closest-lower"
allow_higher = true
confirm_on_upgrade = true

[subtitles]
enabled = false
languages = []
format = "srt"
source_policy = "manual-first"
auto_generated_allowed = false

[interaction]
mode = "interactive"
fallback_confirmation = true

[output]
directory = "./downloads"
filename_template = "{title} [{id}]"

[ai]
enabled = false
provider = ""
model = ""
timeout_seconds = 60
```

This is a proposed initial configuration. Refine schema and defaults during implementation.

### Configuration commands

```bash
embi-ai config show
embi-ai config edit
embi-ai config reset
embi-ai setup
embi-ai doctor
```

`config reset` should require confirmation if it would overwrite existing user settings.

---

## 12. Security and Reliability

This section is mandatory.

### Process execution

- Do not execute model-generated shell strings.
- Prefer argument arrays and process APIs.
- Use controlled working directories.
- Validate input URLs and output paths.
- Prevent path traversal.
- Limit subprocess permissions where practical.
- Handle process termination and cancellation.
- Avoid exposing secrets in logs.

### AI safety

- Treat model outputs as untrusted.
- Validate tool calls and structured outputs.
- Keep tools narrowly scoped.
- Do not expose arbitrary filesystem access.
- Do not allow AI-generated commands to bypass application validation.

### Source restrictions

Embi should not bypass DRM, authentication barriers, paywalls or access restrictions. Respect applicable laws, terms, copyright and platform rules. Download and processing features should be used only for content the user is authorized to access and use.

### Resource management

Consider:

- File size and disk-space estimates.
- Concurrent download limits.
- Timeout policies.
- Memory usage.
- Cancellation.
- Retry policies.
- Partial downloads.
- Temporary files.
- Cleanup.

### Reliability

- Handle yt-dlp extractor errors.
- Handle unavailable sources.
- Handle network errors.
- Handle missing binaries.
- Handle conversion errors.
- Handle invalid configuration.
- Provide actionable error messages.
- Avoid falsely reporting success.

---

## 13. Professional CLI Design System

The CLI should feel polished, calm, modern, consistent and technically professional.

### 13.1 Design principles

- Minimal, not noisy.
- Readable in standard terminals.
- Structured information.
- Consistent status colors.
- Clear progress.
- Accessible color-independent meaning.
- No excessive decorative emoji.
- Useful output without AI theatrics.
- Respect non-interactive use and automation.
- Support terminal width and sensible wrapping.

### 13.2 Color palette

Use Rich styles and theme tokens rather than scattering colors throughout the code.

| Token | Suggested color | Usage |
|---|---|---|
| `primary` | `#7C3AED` | Embi accent, highlights |
| `secondary` | `#64748B` | Secondary information |
| `success` | `#16A34A` | Successful validation and actions |
| `warning` | `#D97706` | Warnings and compromises |
| `error` | `#DC2626` | Errors |
| `info` | `#0284C7` | Informational status |
| `muted` | `#94A3B8` | Low-emphasis text |
| `surface` | Terminal-default / neutral | Avoid assuming background color |

Use these as design tokens. Adapt contrast for light and dark terminals where feasible.

### 13.3 Typography / hierarchy

Use terminal-safe text hierarchy:

- Bold headings.
- Clear section separators.
- Short labels.
- Compact tables.
- Descriptive status labels.
- Consistent indentation.
- No assumptions about Unicode glyph availability; gracefully degrade.

### 13.4 Status vocabulary

Standardize:

- `INFO`
- `CHECK`
- `READY`
- `WARNING`
- `ERROR`
- `SUCCESS`
- `CANCELLED`

### 13.5 Output examples

Inspection:

```text
Embi AI
────────────────────────────────────────

Media inspection

Title      Introduction to Python
Duration   30:40
Source     YouTube

Available video
  1080p  MP4-compatible
  720p   MP4-compatible
  480p   MP4-compatible

Audio
  French
  English

Subtitles
  Manual     French, English
  Automatic  French, Spanish

Inspection complete.
```

Planning:

```text
Download plan

Video       720p
Audio       French
Container   MP4
Subtitles   French (SRT)
Thumbnail   Yes

Status      READY

Proceed? [Y/n]
```

Progress:

```text
Downloading

[progress bar]  42%
Downloaded      180 MiB
Speed           3.8 MiB/s
ETA             02:14
```

Completion:

```text
SUCCESS — Download complete

Video       ./downloads/Example [xxxx].mp4
Subtitles   ./downloads/Example [xxxx].fr.srt
Thumbnail   ./downloads/Example [xxxx].jpg

Duration     00:...
```

These are illustrative. Actual progress and file outputs depend on the source and selected operations.

### 13.6 UI components

Create reusable terminal presentation functions:

- `render_header`
- `render_section`
- `render_status`
- `render_metadata`
- `render_format_table`
- `render_plan`
- `render_confirmation`
- `render_progress`
- `render_error`
- `render_success`
- `render_diagnostic_report`

Do not implement presentation styles independently in every command.

---

## 14. Setup and Doctor

### `embi-ai setup`

Setup should be an approachable first-run experience:

1. Check Python/application requirements.
2. Check yt-dlp availability or embedded dependency.
3. Detect FFmpeg and FFprobe.
4. Prompt for executable paths if needed.
5. Validate paths.
6. Create configuration.
7. Optionally configure AI provider/model.
8. Validate AI connection only if configured and user agrees.
9. Report setup status.

### `embi-ai doctor`

Doctor should diagnose:

- Embi version.
- Python/runtime or packaging context.
- yt-dlp availability and version.
- FFmpeg availability and version.
- FFprobe availability and version.
- Config validity.
- Output directory access.
- AI configuration status (without exposing secrets).
- Optional dependency status.
- Potential compatibility issues.

Doctor should not automatically repair configuration without consent.

---

## 15. Testing Strategy

Build tests as each module is introduced.

### Unit tests

- CLI parsing.
- Configuration schema.
- Metadata normalization.
- Format resolution.
- Language resolution.
- Subtitle policies.
- Fallback behavior.
- Plan validation.
- Path validation.
- AI output validation.
- FFmpeg argument construction.

### Integration tests

- yt-dlp inspection on controlled fixtures or permitted test sources.
- yt-dlp download on small permitted test media.
- FFmpeg conversion on test assets.
- FFprobe output validation.
- Process cancellation.
- Missing executable handling.
- Configuration persistence.

### AI tests

- Structured intent extraction.
- Tool argument validation.
- Unavailable requested language.
- Unavailable resolution.
- Manual vs automatic subtitles.
- Ambiguous request.
- Malformed model response.
- Tool failure.
- Confirmation required.
- Model timeout.

Use mocked tools and deterministic test cases for most AI workflow tests. Live source integration tests should be limited, controlled and not relied upon for ordinary CI.

---

## 16. Development Roadmap

Implement in milestones. Do not jump to the AI before the deterministic core is dependable.

### Milestone 0 — Project foundation

Tasks:

- Create project structure.
- Initialize uv.
- Configure Python version.
- Add Typer, Rich, Pydantic and pytest.
- Configure Ruff.
- Establish packaging and entry point.
- Add basic help and version commands.
- Define architecture notes.
- Define core schemas.

Acceptance criteria:

- Application launches.
- CLI help works.
- Version command works.
- Test suite runs.
- Linting and formatting are configured.
- Basic package structure is documented.

### Milestone 1 — CLI and configuration

Tasks:

- Implement command hierarchy.
- Implement parser and initial aliases.
- Implement TOML configuration.
- Implement config show/edit/reset.
- Implement output paths.
- Implement interactive/non-interactive modes.
- Implement validation.

Acceptance criteria:

- Arguments parse reliably.
- Invalid arguments have clear errors.
- Configuration loads and saves.
- Defaults are centralized.
- Reset is safe.
- Output path validation works.

### Milestone 2 — yt-dlp adapter and inspection

Tasks:

- Integrate yt-dlp API.
- Implement inspection.
- Normalize metadata.
- Expose formats, languages and subtitles.
- Build inspect command.
- Handle errors and unknown fields.

Acceptance criteria:

- Inspect does not download media.
- Metadata is structured.
- Format and language data are normalized.
- Missing data is not fabricated.
- Errors are understandable.
- Tests use mocked extractor data and controlled integration cases.

### Milestone 3 — Deterministic download engine

Tasks:

- Build plan models.
- Implement format selection.
- Implement audio-language resolution.
- Implement subtitle selection.
- Implement thumbnail handling.
- Implement download execution.
- Implement progress and cancellation.
- Implement reporting.

Acceptance criteria:

- Exact supported requests download correctly.
- Plan is validated before execution.
- Progress is reported.
- Cancellation works where feasible.
- Result paths are reported accurately.
- No AI dependency is required.

### Milestone 4 — FFmpeg/FFprobe integration

Tasks:

- Implement setup prompts.
- Detect binaries.
- Configure explicit paths.
- Validate executable paths and versions.
- Implement adapter.
- Implement basic conversions.
- Implement subtitle conversion.
- Implement stream inspection.
- Integrate with plan validator.
- Implement doctor.

Acceptance criteria:

- Explicit paths persist.
- Invalid paths produce actionable errors.
- Missing binaries only block operations that need them.
- Conversion arguments are safely constructed.
- Outputs are validated.
- Cancellation/error handling is implemented.

### Milestone 5 — Resolution engine and fallback

Tasks:

- Implement exact-match resolver.
- Implement alternative selection policies.
- Implement resolution fallback.
- Implement language fallback policy.
- Implement subtitle source policies.
- Implement confirmation logic.
- Implement interactive and automatic modes.

Acceptance criteria:

- No silent material compromise.
- Exact matches require no unnecessary confirmation.
- Important compromises require confirmation in interactive mode.
- Automatic mode respects configured policies.
- Infeasible requests fail clearly.
- Resolution logic is testable without AI.

### Milestone 6 — AI orchestrator

Tasks:

- Implement provider adapter.
- Implement tool registry.
- Implement prompt policy.
- Implement intent extraction.
- Implement tool-call loop.
- Implement structured plan generation.
- Validate AI outputs.
- Integrate AI into inspect/plan/resolve workflows.
- Add timeout and error policies.

Acceptance criteria:

- AI never executes unrestricted commands.
- AI uses tools to inspect source data.
- AI plans only based on supplied data.
- Plans pass deterministic validation.
- Malformed model responses are handled.
- AI can be disabled without breaking core CLI.
- Provider implementation is isolated.

### Milestone 7 — UX polish and packaging

Tasks:

- Refine Rich theme.
- Improve progress display.
- Improve error messages.
- Implement completion summaries.
- Test packaging.
- Build supported executables.
- Document installation and usage.
- Add examples.
- Add release checklist.

Acceptance criteria:

- CLI is coherent and professional.
- Packaging works on selected platforms.
- Setup and doctor are reliable.
- Documentation matches actual implementation.
- Test coverage includes core failure cases.

### Milestone 8 — Optional advanced features

Only after the core is stable:

- Batch downloads.
- Playlist handling.
- Queue management.
- Resume/retry policy refinements.
- Advanced FFmpeg presets.
- Additional AI providers.
- Local AI providers.
- Plugin architecture.
- Desktop integration.
- API mode.
- Workflow extensions.

---

## 17. Implementation Rules for the Coding Agent

1. Read this document completely before coding.
2. Treat this document as the product and architecture baseline.
3. Begin by presenting a short implementation plan and the proposed initial project structure.
4. Do not create the entire project in one enormous code generation step.
5. Work milestone by milestone.
6. Before each milestone, identify relevant tasks, interfaces and tests.
7. Use modular, typed, maintainable Python.
8. Use Pydantic schemas for boundaries and structured data.
9. Use Typer and Rich consistently.
10. Keep core resolution deterministic and independent of AI.
11. Keep yt-dlp, FFmpeg and FFprobe behind adapters.
12. Do not parse unstable human-oriented stdout when a structured API or structured output is available.
13. Do not generate unrestricted shell commands from AI.
14. Use argument arrays and safe process execution.
15. Validate model outputs and plans.
16. Write tests for important behavior.
17. Do not invent source capabilities.
18. Do not silently change material user preferences.
19. Keep configuration centralized.
20. Preserve a professional, restrained CLI design.
21. Avoid unnecessary dependencies.
22. Avoid speculative abstractions and premature plugin systems.
23. Document decisions that materially change the architecture.
24. At the end of each milestone, report completed work, tests, known limitations and next steps.
25. If a requirement is unclear, identify it and propose a sensible option rather than silently assuming it.
26. Keep README and technical documentation synchronized with implementation.
27. Do not claim features are complete unless they are implemented and verified.

---

## 18. Definition of a Successful Initial Release

The initial Embi AI release should allow a user to:

- Install or run Embi.
- Configure yt-dlp and media-processing dependencies.
- Configure explicit FFmpeg and FFprobe paths.
- Inspect a supported URL.
- Understand the media's available formats and tracks.
- Request audio, video, resolution, language, subtitle and thumbnail preferences.
- Download using a validated deterministic plan.
- Convert supported outputs using FFmpeg.
- Receive a clear explanation when a request cannot be fulfilled.
- Confirm important alternatives.
- Use an AI model to interpret and plan requests.
- Execute only validated plans.
- Cancel downloads.
- Diagnose common configuration problems.
- Use the CLI without the AI when necessary.

---

## 19. Guiding Principle

**Embi AI should make media acquisition more accessible without sacrificing transparency, control, safety or technical reliability.**

The AI should make the interface more intelligent. The engine should make the execution dependable.

The product should remain useful even when the model is unavailable.
