# Embi AI — Release Checklist

- [ ] `uv run pytest` passes with zero skipped or failing tests.
- [ ] `uv run ruff check src tests` passes with zero warnings.
- [ ] `uv run ruff format --check src tests` passes with all files formatted.
- [ ] `uv build` produces valid wheel and source distribution in `dist/`.
- [ ] `uv run embi-ai --help` and `uv run embi-ai version` execute cleanly.
- [ ] `uv run embi-ai doctor` reports runtime, `yt-dlp`, `FFmpeg`/`FFprobe`, and config status accurately.
- [ ] `README.md` and `docs/architecture.md` match implemented commands and configuration schema.
- [ ] No API keys or local paths with secrets are committed to Git.
