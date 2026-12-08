"""Media inspection tab view for the Embi AI TUI."""

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Input, Label, Static

from embi.execution.ytdlp_adapter import YtDlpError
from embi.media.inspector import MediaInspector
from embi.media.models import NormalizedMedia
from embi.planning.validation import ValidationErrorDetail, validate_media_url


class InspectView(Vertical):
    """Wrapper view around MediaInspector."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._last_url: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel"):
            yield Label("Media URL", classes="field-label")
            with Horizontal(classes="row"):
                yield Input(
                    placeholder="https://youtube.com/watch?v=...",
                    id="insp-url",
                    classes="col",
                )
                yield Button("Inspect", variant="primary", id="insp-btn")
                yield Button("Use in Download", id="insp-use-btn", disabled=True)
            yield Static("Enter a URL and press Inspect.", id="insp-summary", classes="status-line")

        yield DataTable(id="insp-table")

    def on_mount(self) -> None:
        table = self.query_one("#insp-table", DataTable)
        table.add_columns("ID", "Resolution", "Container", "Video Codec", "Audio")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "insp-btn":
            self._run_inspect()
        elif event.button.id == "insp-use-btn" and self._last_url:
            self.app.send_url_to_download(self._last_url)  # type: ignore[attr-defined]

    def _render_media(self, media: NormalizedMedia) -> None:
        self._last_url = media.url
        self.query_one("#insp-use-btn", Button).disabled = False

        audio_langs = sorted({t.language or "unknown" for t in media.audio_tracks}) or ["none"]
        manual_subs = sorted(media.subtitles.manual) or ["none"]
        channel_part = f"Channel: {media.channel}  |  " if media.channel else ""
        summary = (
            f"Title: {media.title or 'Unknown'}  |  "
            f"{channel_part}"
            f"Source: {media.source or 'Unknown'}  |  "
            f"Audio: {', '.join(audio_langs)}  |  "
            f"Subtitles: {', '.join(manual_subs)}"
        )
        self.query_one("#insp-summary", Static).update(summary)

        table = self.query_one("#insp-table", DataTable)
        table.clear()
        for fmt in media.formats:
            if not fmt.has_video:
                continue
            table.add_row(
                fmt.format_id,
                fmt.resolution or "unknown",
                fmt.container or "unknown",
                fmt.video_codec or "unknown",
                "yes" if fmt.has_audio else "video-only",
            )

    @work(thread=True)
    def _run_inspect(self) -> None:
        raw_url = self.query_one("#insp-url", Input).value.strip()
        try:
            validated_url = validate_media_url(raw_url)
        except ValidationErrorDetail as exc:
            self.app.call_from_thread(
                self.query_one("#insp-summary", Static).update,
                f"Invalid URL: {exc}",
            )
            return

        self.app.call_from_thread(
            self.query_one("#insp-summary", Static).update,
            f"Inspecting {validated_url}...",
        )
        try:
            cookies = self.app.embi_config.download.cookies  # type: ignore[attr-defined]
            media = MediaInspector(cookies=cookies).inspect(validated_url)
        except YtDlpError as exc:
            self.app.call_from_thread(
                self.query_one("#insp-summary", Static).update,
                f"Inspection failed: {exc}",
            )
            return

        self.app.call_from_thread(self._render_media, media)
