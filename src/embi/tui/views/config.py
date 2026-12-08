"""Configuration & Setup tab view for the Embi AI TUI."""

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Label, Select, Static, Switch

from embi.ai.provider import get_api_key_source, get_provider_defaults
from embi.config.manager import ConfigError, ConfigManager
from embi.config.secrets import SecretStorageError, delete_api_key, set_api_key
from embi.config.settings import CollisionPolicy, EmbiConfig, FilenameStyle
from embi.planning.models import ThumbnailMode
from embi.planning.validation import ValidationErrorDetail, validate_output_directory
from embi.tui.choices import (
    AI_PROVIDER_OPTIONS,
    AUDIO_FORMAT_OPTIONS,
    AUDIO_QUALITY_OPTIONS,
    COLLISION_POLICY_OPTIONS,
    FILENAME_STYLE_OPTIONS,
    LANGUAGE_OPTIONS,
    SUBTITLE_FORMAT_OPTIONS,
    SUBTITLE_LANGUAGE_OPTIONS,
    VIDEO_CONTAINER_OPTIONS,
    VIDEO_QUALITY_OPTIONS,
    set_select_value,
)
from embi.tui.modals import ConfirmResetModal


class ConfigView(VerticalScroll):
    """Wrapper view around EmbiConfig and ConfigManager."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._loading_config = False

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel"):
            yield Label("Output & Naming", classes="section-title")
            with Horizontal(classes="row"):
                with Vertical(classes="col"):
                    yield Label("Output directory", classes="field-label")
                    yield Input(id="cfg-output-dir")
                with Vertical(classes="col"):
                    yield Label("Filename style", classes="field-label")
                    yield Select(
                        FILENAME_STYLE_OPTIONS,
                        value=FilenameStyle.TITLE.value,
                        allow_blank=False,
                        id="cfg-filename-style",
                    )
                with Vertical(classes="col-last"):
                    yield Label("On file exists", classes="field-label")
                    yield Select(
                        COLLISION_POLICY_OPTIONS,
                        value=CollisionPolicy.ASK.value,
                        allow_blank=False,
                        id="cfg-collision-policy",
                    )

            yield Label("Download Defaults", classes="section-title")
            with Horizontal(classes="row"):
                with Vertical(classes="col"):
                    yield Label("Video quality", classes="field-label")
                    yield Select(
                        VIDEO_QUALITY_OPTIONS,
                        value="best-compatible",
                        allow_blank=False,
                        id="cfg-quality",
                    )
                with Vertical(classes="col"):
                    yield Label("Video container", classes="field-label")
                    yield Select(
                        VIDEO_CONTAINER_OPTIONS,
                        value="mp4",
                        allow_blank=False,
                        id="cfg-container",
                    )
                with Vertical(classes="col"):
                    yield Label("Audio format", classes="field-label")
                    yield Select(
                        AUDIO_FORMAT_OPTIONS,
                        value="m4a",
                        allow_blank=False,
                        id="cfg-audio-format",
                    )
                with Vertical(classes="col"):
                    yield Label("Audio quality", classes="field-label")
                    yield Select(
                        AUDIO_QUALITY_OPTIONS,
                        value="192kbps",
                        allow_blank=False,
                        id="cfg-audio-quality",
                    )
                with Vertical(classes="col-last"):
                    yield Label("Audio language", classes="field-label")
                    yield Select(
                        LANGUAGE_OPTIONS,
                        value="original",
                        allow_blank=False,
                        id="cfg-audio-lang",
                    )

            with Horizontal(classes="row"):
                with Horizontal(classes="switch-row"):
                    yield Switch(value=False, id="cfg-lang-fallback-enabled")
                    yield Label("Language fallback", classes="switch-label")
                with Vertical(classes="col"):
                    yield Label("Fallback language", classes="field-label")
                    yield Select(
                        LANGUAGE_OPTIONS,
                        value="original",
                        allow_blank=False,
                        id="cfg-lang-fallback",
                    )
                with Vertical(classes="col"):
                    yield Label("Subtitle format", classes="field-label")
                    yield Select(
                        SUBTITLE_FORMAT_OPTIONS,
                        value="srt",
                        allow_blank=False,
                        id="cfg-sub-format",
                    )
                with Vertical(classes="col-last"):
                    yield Label("Subtitle languages", classes="field-label")
                    yield Select(
                        SUBTITLE_LANGUAGE_OPTIONS,
                        value="",
                        allow_blank=False,
                        id="cfg-sub-langs",
                    )

            with Horizontal(classes="row"):
                with Horizontal(classes="switch-row"):
                    yield Switch(value=True, id="cfg-thumbnail")
                    yield Label("Thumbnail", classes="switch-label")
                with Vertical(classes="col"):
                    yield Select(
                        [
                            ("embed", ThumbnailMode.EMBED.value),
                            ("sidecar", ThumbnailMode.SIDECAR.value),
                            ("both", ThumbnailMode.BOTH.value),
                        ],
                        value=ThumbnailMode.EMBED.value,
                        allow_blank=False,
                        id="cfg-thumb-mode",
                    )
                with Horizontal(classes="switch-row"):
                    yield Switch(value=False, id="cfg-subtitles")
                    yield Label("Subtitles", classes="switch-label")

            with Horizontal(classes="row"):
                with Vertical(classes="col"):
                    yield Label("yt-dlp cookies (optional path or header)", classes="field-label")
                    yield Input(
                        placeholder="Path to cookies.txt or raw Cookie header",
                        id="cfg-cookies",
                    )
                with Vertical(classes="col-last"):
                    yield Label("Max parallel downloads (1-5)", classes="field-label")
                    yield Input(placeholder="3", id="cfg-max-parallel")

            yield Label("AI Assistant", classes="section-title")
            with Horizontal(classes="row"):
                with Horizontal(classes="switch-row"):
                    yield Switch(value=False, id="cfg-ai-enabled")
                    yield Label("AI enabled", classes="switch-label")
                with Vertical(classes="col"):
                    yield Label("Provider", classes="field-label")
                    yield Select(
                        AI_PROVIDER_OPTIONS,
                        value="",
                        allow_blank=False,
                        id="cfg-ai-provider",
                    )
                with Vertical(classes="col"):
                    yield Label("Model", classes="field-label")
                    yield Input(placeholder="gemini-2.5-flash", id="cfg-ai-model")
                with Vertical(classes="col-last"):
                    yield Label("Base URL (optional)", classes="field-label")
                    yield Input(placeholder="https://...", id="cfg-ai-base-url")

            with Horizontal(classes="row"):
                with Vertical(classes="col"):
                    yield Label("API key (OS keyring)", classes="field-label")
                    yield Input(
                        placeholder="Leave blank to keep existing key",
                        password=True,
                        id="cfg-ai-api-key",
                    )
                with Vertical(classes="col"):
                    yield Label("API key status", classes="field-label")
                    yield Static("Not configured", id="cfg-ai-key-status", classes="status-line")
                with Vertical(classes="col-last"):
                    yield Label(" ", classes="field-label")
                    yield Button("Clear key", id="cfg-ai-key-clear-btn")

            with Horizontal(classes="row"):
                yield Button("Save", variant="primary", id="cfg-save-btn")
                yield Button("Reload", id="cfg-reload-btn")
                yield Button("Reset Defaults", variant="error", id="cfg-reset-btn")

            yield Static("", id="cfg-status", classes="status-line")

    def on_mount(self) -> None:
        self.load_from_config(self.app.embi_config)  # type: ignore[attr-defined]

    def load_from_config(self, config: EmbiConfig) -> None:
        """Populate form fields from the supplied EmbiConfig."""
        self._loading_config = True
        try:
            self.query_one("#cfg-output-dir", Input).value = config.output.directory
            self.query_one("#cfg-filename-style", Select).value = config.output.filename_style.value
            set_select_value(
                self.query_one("#cfg-collision-policy", Select),
                COLLISION_POLICY_OPTIONS,
                config.output.collision_policy.value,
                default=CollisionPolicy.ASK.value,
            )
            set_select_value(
                self.query_one("#cfg-quality", Select),
                VIDEO_QUALITY_OPTIONS,
                config.download.quality,
                default="best-compatible",
            )
            set_select_value(
                self.query_one("#cfg-container", Select),
                VIDEO_CONTAINER_OPTIONS,
                config.download.container,
                default="mp4",
            )
            set_select_value(
                self.query_one("#cfg-audio-format", Select),
                AUDIO_FORMAT_OPTIONS,
                config.download.audio_format,
                default="m4a",
            )
            set_select_value(
                self.query_one("#cfg-audio-quality", Select),
                AUDIO_QUALITY_OPTIONS,
                config.download.audio_quality,
                default="192kbps",
            )
            set_select_value(
                self.query_one("#cfg-audio-lang", Select),
                LANGUAGE_OPTIONS,
                config.download.audio_language,
                default="original",
            )
            self.query_one(
                "#cfg-lang-fallback-enabled", Switch
            ).value = config.download.fallback_language_enabled
            set_select_value(
                self.query_one("#cfg-lang-fallback", Select),
                LANGUAGE_OPTIONS,
                config.download.fallback_language,
                default="original",
            )
            set_select_value(
                self.query_one("#cfg-sub-format", Select),
                SUBTITLE_FORMAT_OPTIONS,
                config.subtitles.format,
                default="srt",
            )
            self.query_one("#cfg-thumbnail", Switch).value = config.download.thumbnail
            self.query_one("#cfg-thumb-mode", Select).value = config.download.thumbnail_mode.value
            self.query_one("#cfg-subtitles", Switch).value = config.subtitles.enabled
            set_select_value(
                self.query_one("#cfg-sub-langs", Select),
                SUBTITLE_LANGUAGE_OPTIONS,
                ",".join(config.subtitles.languages),
                default="",
            )
            self.query_one("#cfg-cookies", Input).value = config.download.cookies
            self.query_one("#cfg-max-parallel", Input).value = str(config.download.max_parallel)
            self.query_one("#cfg-ai-enabled", Switch).value = config.ai.enabled
            set_select_value(
                self.query_one("#cfg-ai-provider", Select),
                AI_PROVIDER_OPTIONS,
                config.ai.provider,
                default="",
            )
            self.query_one("#cfg-ai-model", Input).value = config.ai.model
            self.query_one("#cfg-ai-base-url", Input).value = config.ai.base_url
            self.query_one("#cfg-ai-api-key", Input).value = ""
            self._refresh_api_key_status(config.ai.provider)
        finally:
            self._loading_config = False

    def _refresh_api_key_status(self, provider: str) -> None:
        cleaned = provider.strip().lower()
        status = self.query_one("#cfg-ai-key-status", Static)
        if not cleaned:
            status.update("No provider selected")
            return
        source = get_api_key_source(cleaned)
        if source == "env":
            status.update("Configured (environment variable)")
        elif source == "keyring":
            status.update("Configured (OS keyring)")
        elif cleaned == "ollama":
            status.update("Local (no key required)")
        else:
            status.update("Not configured")

    def on_select_changed(self, event: Select.Changed) -> None:
        if self._loading_config or event.select.id != "cfg-ai-provider":
            return
        provider = str(event.value or "").strip().lower()
        self._refresh_api_key_status(provider)
        if not provider:
            return
        default_url, default_model = get_provider_defaults(provider)
        model_input = self.query_one("#cfg-ai-model", Input)
        url_input = self.query_one("#cfg-ai-base-url", Input)
        if not model_input.value.strip() and default_model:
            model_input.value = default_model
        if not url_input.value.strip() and default_url:
            url_input.value = default_url

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cfg-save-btn":
            self._save_config()
        elif event.button.id == "cfg-reload-btn":
            self._reload_config()
        elif event.button.id == "cfg-reset-btn":
            self.app.push_screen(ConfirmResetModal(), self._on_reset_confirmed)
        elif event.button.id == "cfg-ai-key-clear-btn":
            self._clear_api_key()

    def _clear_api_key(self) -> None:
        status = self.query_one("#cfg-status", Static)
        provider = str(self.query_one("#cfg-ai-provider", Select).value or "").strip().lower()
        if not provider:
            status.update("Select an AI provider before clearing its API key.")
            return
        try:
            removed = delete_api_key(provider)
        except SecretStorageError as exc:
            status.update(str(exc))
            return
        self.query_one("#cfg-ai-api-key", Input).value = ""
        self._refresh_api_key_status(provider)
        if removed:
            status.update(f"Removed stored API key for '{provider}' from OS keyring.")
        else:
            status.update(f"No stored API key in OS keyring for '{provider}'.")

    def _save_config(self) -> None:
        status = self.query_one("#cfg-status", Static)
        output_dir = self.query_one("#cfg-output-dir", Input).value.strip()
        try:
            validate_output_directory(output_dir)
        except ValidationErrorDetail as exc:
            status.update(f"Invalid output directory: {exc}")
            return

        cfg = self.app.embi_config.model_copy(deep=True)  # type: ignore[attr-defined]
        cfg.output.directory = output_dir
        cfg.output.filename_style = FilenameStyle(
            str(self.query_one("#cfg-filename-style", Select).value)
        )
        cfg.output.collision_policy = CollisionPolicy(
            str(self.query_one("#cfg-collision-policy", Select).value)
        )
        cfg.download.quality = str(self.query_one("#cfg-quality", Select).value)
        cfg.download.container = str(self.query_one("#cfg-container", Select).value).lower()
        cfg.download.audio_format = str(self.query_one("#cfg-audio-format", Select).value).lower()
        cfg.download.audio_quality = str(self.query_one("#cfg-audio-quality", Select).value)
        cfg.download.audio_language = str(self.query_one("#cfg-audio-lang", Select).value)
        cfg.download.fallback_language_enabled = self.query_one(
            "#cfg-lang-fallback-enabled", Switch
        ).value
        cfg.download.fallback_language = str(self.query_one("#cfg-lang-fallback", Select).value)
        cfg.subtitles.format = str(self.query_one("#cfg-sub-format", Select).value).lower()
        cfg.download.thumbnail = self.query_one("#cfg-thumbnail", Switch).value
        cfg.download.thumbnail_mode = ThumbnailMode(
            str(self.query_one("#cfg-thumb-mode", Select).value)
        )
        cfg.subtitles.enabled = self.query_one("#cfg-subtitles", Switch).value
        sub_raw = str(self.query_one("#cfg-sub-langs", Select).value or "")
        cfg.subtitles.languages = [p.strip() for p in sub_raw.split(",") if p.strip()]
        cfg.download.cookies = self.query_one("#cfg-cookies", Input).value.strip()
        max_parallel_raw = self.query_one("#cfg-max-parallel", Input).value.strip() or "3"
        try:
            max_parallel = int(max_parallel_raw)
        except ValueError:
            status.update("Max parallel must be an integer between 1 and 5.")
            return
        if not 1 <= max_parallel <= 5:
            status.update("Max parallel must be an integer between 1 and 5.")
            return
        cfg.download.max_parallel = max_parallel
        cfg.ai.enabled = self.query_one("#cfg-ai-enabled", Switch).value
        cfg.ai.provider = str(self.query_one("#cfg-ai-provider", Select).value).strip().lower()
        cfg.ai.model = self.query_one("#cfg-ai-model", Input).value.strip()
        cfg.ai.base_url = self.query_one("#cfg-ai-base-url", Input).value.strip()

        api_key_input = self.query_one("#cfg-ai-api-key", Input)
        api_key_raw = api_key_input.value.strip()
        if api_key_raw:
            try:
                set_api_key(cfg.ai.provider, api_key_raw)
            except SecretStorageError as exc:
                status.update(str(exc))
                return
            api_key_input.value = ""

        saved_path = ConfigManager().save(cfg)
        self.app.refresh_config(cfg)  # type: ignore[attr-defined]
        self._refresh_api_key_status(cfg.ai.provider)
        status.update(f"Saved configuration to {saved_path}")

    def _reload_config(self) -> None:
        status = self.query_one("#cfg-status", Static)
        try:
            cfg = ConfigManager().load()
        except ConfigError as exc:
            status.update(f"Failed to reload config: {exc}")
            return
        self.app.refresh_config(cfg)  # type: ignore[attr-defined]
        self.load_from_config(cfg)
        status.update("Reloaded configuration from disk.")

    def _on_reset_confirmed(self, confirmed: bool | None) -> None:
        if not confirmed:
            return
        cfg = ConfigManager().reset()
        self.app.refresh_config(cfg)  # type: ignore[attr-defined]
        self.load_from_config(cfg)
        self.query_one("#cfg-status", Static).update("Configuration reset to defaults.")
