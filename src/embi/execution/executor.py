"""Plan execution orchestrator."""

import threading

from embi.config.settings import CollisionPolicy, FilenameStyle
from embi.execution.ytdlp_adapter import CollisionCallback, ProgressCallback, YtDlpAdapter
from embi.media.models import NormalizedMedia
from embi.planning.models import DownloadPlan, DownloadResult
from embi.planning.validation import validate_plan


class DownloadExecutor:
    """Validates and executes a DownloadPlan via configured adapters."""

    def __init__(
        self,
        adapter: YtDlpAdapter | None = None,
        *,
        cookies: str | None = None,
    ) -> None:
        self.adapter = adapter if adapter is not None else YtDlpAdapter(cookies=cookies)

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
        ignore_cookies: bool = False,
        collision_policy: CollisionPolicy = CollisionPolicy.ASK,
        collision_callback: CollisionCallback | None = None,
        staging_job_id: str | None = None,
    ) -> DownloadResult:
        """Validate the plan independently and execute the download."""
        validate_plan(plan, media, ffmpeg_available=ffmpeg_available)
        return self.adapter.download(
            plan,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
            filename_style=filename_style,
            filename_template=filename_template,
            ignore_cookies=ignore_cookies,
            collision_policy=collision_policy,
            collision_callback=collision_callback,
            staging_job_id=staging_job_id,
        )
