"""Plan execution orchestrator."""

import threading

from embi.config.settings import FilenameStyle
from embi.execution.ytdlp_adapter import ProgressCallback, YtDlpAdapter
from embi.media.models import NormalizedMedia
from embi.planning.models import DownloadPlan, DownloadResult
from embi.planning.validation import validate_plan


class DownloadExecutor:
    """Validates and executes a DownloadPlan via configured adapters."""

    def __init__(self, adapter: YtDlpAdapter | None = None) -> None:
        self.adapter = adapter if adapter is not None else YtDlpAdapter()

    def execute(
        self,
        plan: DownloadPlan,
        media: NormalizedMedia,
        *,
        ffmpeg_available: bool = True,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        filename_style: FilenameStyle = FilenameStyle.TITLE,
        filename_template: str = "{title}",
    ) -> DownloadResult:
        """Validate the plan independently and execute the download."""
        validate_plan(plan, media, ffmpeg_available=ffmpeg_available)
        return self.adapter.download(
            plan,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
            filename_style=filename_style,
            filename_template=filename_template,
        )
