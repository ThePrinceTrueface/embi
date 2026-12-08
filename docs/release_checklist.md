# Embi AI — Release Checklist

- [ ] `uv run pytest` passes with zero skipped or failing tests.
- [ ] `uv run ruff check src tests` passes with zero warnings.
- [ ] `uv run ruff format --check src tests` passes with all files formatted.
- [ ] `uv build` produces valid wheel and source distribution in `dist/`.
- [ ] `uv run embi --help` and `uv run embi version` execute cleanly.
- [ ] `uv run embi doctor` reports runtime, `yt-dlp`, `FFmpeg`/`FFprobe`, and config status accurately.
- [ ] `README.md` and `docs/architecture.md` match implemented commands and configuration schema.
- [ ] No API keys or local paths with secrets are committed to Git.
- [ ] Windows installer (`installer/embi.iss`) builds in CI and the `embi-setup-<version>.exe` asset is attached to the GitHub Release.
- [ ] Installer runs without administrator rights and installs to `%LocalAppData%\Programs\Embi`.
- [ ] Start menu shortcut "Embi" launches the application.
- [ ] After installation (new terminal), `embi --help` works when the "Ajouter au PATH" task is selected.
- [ ] Uninstall removes the application folder and the `{app}` entry from the user PATH.
