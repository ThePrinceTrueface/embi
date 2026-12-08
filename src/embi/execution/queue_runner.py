"""Bounded parallel download queue shared by TUI (and later CLI)."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from embi.config.settings import CollisionPolicy, FilenameStyle
from embi.execution.executor import DownloadExecutor
from embi.execution.queue_cache import QueueCacheStore
from embi.execution.temp_files import prune_orphan_staging_dirs, remove_staging_dir
from embi.execution.ytdlp_adapter import CollisionCallback, describe_download_stage
from embi.media.models import NormalizedMedia
from embi.planning.models import DownloadPlan, DownloadResult, MediaMode, MediaRequest, PlanStatus


class QueueItemStatus(StrEnum):
    """Lifecycle status of a single queued download."""

    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"


class StopIntent(StrEnum):
    """Why an active download worker was asked to stop."""

    NONE = "none"
    PAUSE = "pause"
    CANCEL = "cancel"
    REMOVE = "remove"


class QueueError(Exception):
    """Raised when a queue mutation is rejected."""


ProgressCallback = Callable[[dict[str, Any]], None]
ChangeCallback = Callable[[], None]
ExecuteFn = Callable[..., DownloadResult]


@dataclass
class QueueItem:
    """One media acquisition entry tracked by the download queue."""

    id: str
    url: str
    request: MediaRequest
    media: NormalizedMedia
    plan: DownloadPlan
    status: QueueItemStatus = QueueItemStatus.PENDING
    stage: str | None = None
    progress: float = 0.0
    downloaded_bytes: float = 0.0
    total_bytes: float = 0.0
    result: DownloadResult | None = None
    error: str | None = None
    start_requested: bool = False
    artifact_paths: list[str] = field(default_factory=list)


def _estimate_combined_total_bytes(plan: DownloadPlan, media: NormalizedMedia) -> float:
    """Return combined byte size when a video plan selects separate video + audio streams."""
    if plan.media_type != MediaMode.VIDEO or not plan.video_format_id or not plan.audio_format_id:
        return 0.0
    sizes = {
        fmt.format_id: fmt.filesize_bytes
        for fmt in media.formats
        if isinstance(fmt.filesize_bytes, int) and fmt.filesize_bytes > 0
    }
    video_size = sizes.get(plan.video_format_id)
    audio_size = sizes.get(plan.audio_format_id)
    if video_size is not None and audio_size is not None:
        return float(video_size + audio_size)
    return 0.0


def _artifact_candidates(path: str) -> list[Path]:
    """Return the recorded path plus common yt-dlp temporary siblings."""
    base = Path(path)
    candidates = [base]
    suffixes = (".part", ".ytdl")
    if base.suffix.lower() == ".part":
        candidates.append(base.with_suffix(""))
        candidates.append(Path(str(base.with_suffix("")) + ".ytdl"))
    else:
        for suffix in suffixes:
            candidates.append(Path(str(base) + suffix))
    # Deduplicate while preserving order.
    seen: set[str] = set()
    unique: list[Path] = []
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


def delete_item_artifacts(paths: list[str]) -> None:
    """Delete local files produced by one queue item execution."""
    for path in paths:
        for candidate in _artifact_candidates(path):
            try:
                if candidate.is_file():
                    candidate.unlink()
            except OSError:
                continue


class DownloadQueueRunner:
    """FIFO download queue with a bounded ThreadPoolExecutor."""

    def __init__(
        self,
        *,
        max_parallel: int = 3,
        execute_fn: ExecuteFn | None = None,
        ffmpeg_available: bool = True,
        filename_style: FilenameStyle = FilenameStyle.TITLE,
        filename_template: str = "{title}",
        collision_policy: CollisionPolicy = CollisionPolicy.ASK,
        collision_callback: CollisionCallback | None = None,
        cookies: str | None = None,
        on_change: ChangeCallback | None = None,
        cache_store: QueueCacheStore | None = None,
        temp_dir: Path | None = None,
    ) -> None:
        if not 1 <= max_parallel <= 5:
            raise ValueError("max_parallel must be between 1 and 5 inclusive.")
        self.max_parallel = max_parallel
        self.ffmpeg_available = ffmpeg_available
        self.filename_style = filename_style
        self.filename_template = filename_template
        self.collision_policy = collision_policy
        self.collision_callback = collision_callback
        self.cookies = cookies
        self.on_change = on_change
        self._cache_store = cache_store
        self._temp_dir = temp_dir
        self._execute_fn = execute_fn
        self._lock = threading.RLock()
        self._items: dict[str, QueueItem] = {}
        self._order: list[str] = []
        self._cancel_events: dict[str, threading.Event] = {}
        self._stop_intents: dict[str, StopIntent] = {}
        self._futures: dict[str, Future[None]] = {}
        # Pool sized to the hard ceiling; scheduling still respects max_parallel.
        self._executor = ThreadPoolExecutor(max_workers=5)
        self._closed = False
        if self._cache_store is not None:
            self.restore_items(self._cache_store.load())
            self.prune_orphan_temp_dirs()

    def prune_orphan_temp_dirs(self) -> tuple[int, int]:
        """Remove orphan job_* staging directories not linked to any item in the queue."""
        with self._lock:
            active_ids = list(self._items.keys())
        return prune_orphan_staging_dirs(active_ids, temp_dir=self._temp_dir)

    def set_max_parallel(self, max_parallel: int) -> None:
        """Update the active parallelism ceiling (1-5) without dropping queued items."""
        if not 1 <= max_parallel <= 5:
            raise ValueError("max_parallel must be between 1 and 5 inclusive.")
        with self._lock:
            self.max_parallel = max_parallel
            changed = self._schedule_locked()
        if changed:
            self._notify()

    def items(self) -> list[QueueItem]:
        """Return queue items in FIFO insertion order."""
        with self._lock:
            return [self._items[item_id] for item_id in self._order]

    def get(self, item_id: str) -> QueueItem | None:
        """Return one item by identifier, or None."""
        with self._lock:
            return self._items.get(item_id)

    def add(
        self,
        *,
        request: MediaRequest,
        media: NormalizedMedia,
        plan: DownloadPlan,
    ) -> QueueItem:
        """Inspected media becomes a PENDING queue item. Duplicate URLs are refused."""
        with self._lock:
            self._ensure_open()
            if any(existing.url == request.url for existing in self._items.values()):
                raise QueueError(f"URL already in queue: {request.url}")
            if plan.status == PlanStatus.INFEASIBLE:
                raise QueueError("Cannot enqueue an infeasible download plan.")
            item = QueueItem(
                id=str(uuid.uuid4()),
                url=request.url,
                request=request.model_copy(deep=True),
                media=media.model_copy(deep=True),
                plan=plan.model_copy(deep=True),
            )
            self._items[item.id] = item
            self._order.append(item.id)
            self._persist_locked()
        self._notify()
        return item

    def restore_items(self, items: list[QueueItem]) -> None:
        """Restore previously cached non-completed items into the queue without notifying."""
        with self._lock:
            self._ensure_open()
            for item in items:
                if item.status == QueueItemStatus.COMPLETED:
                    continue
                if item.id in self._items:
                    continue
                if any(existing.url == item.url for existing in self._items.values()):
                    continue
                self._items[item.id] = item
                self._order.append(item.id)

    def update_pending(
        self,
        item_id: str,
        *,
        request: MediaRequest,
        plan: DownloadPlan,
    ) -> QueueItem:
        """Replace preferences/plan for a PENDING item without re-inspection."""
        with self._lock:
            item = self._require(item_id)
            if item.status != QueueItemStatus.PENDING:
                raise QueueError("Settings can only be changed while the item is pending.")
            if plan.status == PlanStatus.INFEASIBLE:
                raise QueueError("Cannot apply an infeasible download plan.")
            item.request = request.model_copy(deep=True)
            item.plan = plan.model_copy(deep=True)
            item.error = None
            self._persist_locked()
        self._notify()
        return item

    def start(self, item_id: str) -> None:
        """Request start for a PENDING item, or resume a PAUSED item into the FIFO."""
        with self._lock:
            item = self._require(item_id)
            if item.status == QueueItemStatus.PAUSED:
                item.status = QueueItemStatus.PENDING
                item.start_requested = True
                item.error = None
                self._schedule_locked()
            elif item.status == QueueItemStatus.PENDING:
                item.start_requested = True
                item.error = None
                self._schedule_locked()
            else:
                raise QueueError(f"Cannot start item in status {item.status.value}.")
            self._persist_locked()
        self._notify()

    def start_all(self) -> None:
        """Mark every PENDING item as start-requested and fill free slots."""
        with self._lock:
            for item in self._items.values():
                if item.status == QueueItemStatus.PENDING:
                    item.start_requested = True
                    item.error = None
            self._schedule_locked()
            self._persist_locked()
        self._notify()

    def pause(self, item_id: str) -> None:
        """Stop a RUNNING download while keeping local .part files for resume."""
        with self._lock:
            item = self._require(item_id)
            if item.status != QueueItemStatus.RUNNING:
                raise QueueError("Pause is only available while a download is running.")
            self._stop_intents[item_id] = StopIntent.PAUSE
            event = self._cancel_events.get(item_id)
            if event is not None:
                event.set()
            self._persist_locked()
        self._notify()

    def resume(self, item_id: str) -> None:
        """Alias for start() on a paused item."""
        self.start(item_id)

    def retry(self, item_id: str) -> None:
        """Re-queue a FAILED (or PAUSED) item while keeping staged/partial files to resume."""
        with self._lock:
            item = self._require(item_id)
            if item.status not in {QueueItemStatus.FAILED, QueueItemStatus.PAUSED}:
                raise QueueError("Retry is only available for failed or paused items.")
            item.status = QueueItemStatus.PENDING
            item.start_requested = True
            item.error = None
            item.result = None
            self._schedule_locked()
            self._persist_locked()
        self._notify()

    def restart(self, item_id: str) -> None:
        """Delete staged/partial files for an item and restart its download from scratch."""
        with self._lock:
            item = self._require(item_id)
            if item.status == QueueItemStatus.RUNNING:
                raise QueueError("Cannot restart a running item; cancel or pause it first.")
            if item.status == QueueItemStatus.COMPLETED:
                raise QueueError("Cannot restart an already completed item.")
            delete_item_artifacts(list(item.artifact_paths))
            remove_staging_dir(item_id)
            self._reset_pending(item)
            item.start_requested = True
            self._schedule_locked()
            self._persist_locked()
        self._notify()

    def cancel(self, item_id: str) -> None:
        """Stop RUNNING/PAUSED work, delete this run's files, and reset to PENDING."""
        with self._lock:
            item = self._require(item_id)
            if item.status == QueueItemStatus.PAUSED:
                paths = list(item.artifact_paths)
                delete_item_artifacts(paths)
                remove_staging_dir(item_id)
                self._reset_pending(item)
                self._schedule_locked()
            elif item.status == QueueItemStatus.RUNNING:
                self._stop_intents[item_id] = StopIntent.CANCEL
                event = self._cancel_events.get(item_id)
                if event is not None:
                    event.set()
            else:
                raise QueueError("Cancel is only available for running or paused items.")
            self._persist_locked()
        self._notify()

    def remove(self, item_id: str) -> None:
        """Remove an item. Active/paused items also delete local execution artifacts."""
        with self._lock:
            item = self._require(item_id)
            if item.status == QueueItemStatus.RUNNING:
                self._stop_intents[item_id] = StopIntent.REMOVE
                event = self._cancel_events.get(item_id)
                if event is not None:
                    event.set()
            elif item.status == QueueItemStatus.PAUSED:
                delete_item_artifacts(list(item.artifact_paths))
                remove_staging_dir(item_id)
                self._drop_item(item_id)
                self._schedule_locked()
            else:
                if item.status == QueueItemStatus.FAILED:
                    delete_item_artifacts(list(item.artifact_paths))
                    remove_staging_dir(item_id)
                self._drop_item(item_id)
                self._schedule_locked()
            self._persist_locked()
        self._notify()

    def clear_completed(self) -> None:
        """Drop COMPLETED and FAILED items without deleting their output files."""
        with self._lock:
            removable = [
                item_id
                for item_id, item in self._items.items()
                if item.status in {QueueItemStatus.COMPLETED, QueueItemStatus.FAILED}
            ]
            for item_id in removable:
                self._drop_item(item_id)
            if removable:
                self._persist_locked()
        if removable:
            self._notify()

    def shutdown(self, *, wait: bool = True) -> None:
        """Stop accepting work and shut down the worker pool."""
        with self._lock:
            self._closed = True
            self._persist_locked()
            for event in self._cancel_events.values():
                event.set()
        self._executor.shutdown(wait=wait, cancel_futures=True)

    def _ensure_open(self) -> None:
        if self._closed:
            raise QueueError("Queue runner is shut down.")

    def _require(self, item_id: str) -> QueueItem:
        item = self._items.get(item_id)
        if item is None:
            raise QueueError(f"Unknown queue item: {item_id}")
        return item

    def _notify(self) -> None:
        if self.on_change is not None:
            self.on_change()

    def _running_count(self) -> int:
        return sum(1 for item in self._items.values() if item.status == QueueItemStatus.RUNNING)

    def _schedule_locked(self) -> bool:
        if self._closed:
            return False
        scheduled = False
        while self._running_count() < self.max_parallel:
            next_id = next(
                (
                    item_id
                    for item_id in self._order
                    if self._items[item_id].status == QueueItemStatus.PENDING
                    and self._items[item_id].start_requested
                ),
                None,
            )
            if next_id is None:
                return scheduled
            item = self._items[next_id]
            item.status = QueueItemStatus.RUNNING
            item.stage = "Downloading"
            item.start_requested = False
            item.progress = 0.0
            item.downloaded_bytes = 0.0
            item.total_bytes = 0.0
            item.error = None
            item.result = None
            cancel_event = threading.Event()
            self._cancel_events[next_id] = cancel_event
            self._stop_intents[next_id] = StopIntent.NONE
            future = self._executor.submit(self._run_item, next_id, cancel_event)
            self._futures[next_id] = future
            scheduled = True
        return scheduled

    def _run_item(self, item_id: str, cancel_event: threading.Event) -> None:
        with self._lock:
            item = self._items.get(item_id)
            if item is None:
                return
            request = item.request.model_copy(deep=True)
            media = item.media.model_copy(deep=True)
            plan = item.plan.model_copy(deep=True)
            if plan.status == PlanStatus.NEEDS_CONFIRMATION:
                plan.status = PlanStatus.READY

        recorded: list[str] = []
        known_combined_total = _estimate_combined_total_bytes(plan, media)
        stream_totals: dict[str, float] = {}
        stream_downloaded: dict[str, float] = {}

        def _on_progress(status: dict[str, Any]) -> None:
            filename = status.get("filename")
            if isinstance(filename, str) and filename not in recorded:
                recorded.append(filename)
            tmp = status.get("tmpfilename")
            if isinstance(tmp, str) and tmp not in recorded:
                recorded.append(tmp)

            stream_key = str(filename or tmp or "__default__")
            downloaded = status.get("downloaded_bytes") or 0
            total = status.get("total_bytes") or status.get("total_bytes_estimate") or 0
            hook_status = status.get("status")

            with self._lock:
                current = self._items.get(item_id)
                if current is None:
                    return
                current.artifact_paths = list(recorded)
                if hook_status == "downloading":
                    downloaded_val = (
                        float(downloaded) if isinstance(downloaded, (int, float)) else 0.0
                    )
                    total_val = (
                        float(total) if isinstance(total, (int, float)) and total > 0 else 0.0
                    )
                    stream_downloaded[stream_key] = downloaded_val
                    if total_val > 0:
                        stream_totals[stream_key] = total_val
                    agg_downloaded = sum(stream_downloaded.values())
                    agg_total = max(known_combined_total, sum(stream_totals.values()))
                    pct = min(100.0, agg_downloaded / agg_total * 100.0) if agg_total > 0 else 0.0
                    current.stage = describe_download_stage(status)
                    current.downloaded_bytes = agg_downloaded
                    current.total_bytes = agg_total
                    current.progress = pct
                elif hook_status == "finished":
                    if stream_key in stream_totals:
                        stream_downloaded[stream_key] = stream_totals[stream_key]
                    elif isinstance(downloaded, (int, float)) and downloaded > 0:
                        stream_downloaded[stream_key] = float(downloaded)
                        stream_totals[stream_key] = float(downloaded)
                    agg_downloaded = sum(stream_downloaded.values())
                    agg_total = max(known_combined_total, sum(stream_totals.values()))
                    if agg_total > 0 and known_combined_total > 0 and agg_downloaded < agg_total:
                        current.progress = min(100.0, agg_downloaded / agg_total * 100.0)
                    else:
                        current.progress = 100.0
                    current.stage = "Processing"
                elif hook_status == "postprocessing":
                    current.progress = 100.0
                    stage = status.get("stage")
                    if isinstance(stage, str) and stage.strip():
                        current.stage = stage.strip()
                    else:
                        pp = status.get("postprocessor")
                        current.stage = (
                            f"Post-processing ({pp})"
                            if isinstance(pp, str) and pp
                            else "Post-processing"
                        )
            self._notify()

        item_filename_style = self.filename_style
        if request.filename_style:
            try:
                item_filename_style = FilenameStyle(request.filename_style)
            except ValueError:
                item_filename_style = self.filename_style

        try:
            result = self._execute(
                plan,
                media,
                progress_callback=_on_progress,
                cancel_event=cancel_event,
                ignore_cookies=request.ignore_cookies,
                filename_style=item_filename_style,
                staging_job_id=item_id,
            )
        except Exception as exc:  # pragma: no cover - defensive boundary
            result = DownloadResult(success=False, error=str(exc))

        with self._lock:
            item = self._items.get(item_id)
            if item is None:
                return
            intent = self._stop_intents.get(item_id, StopIntent.NONE)
            for path in result.output_files:
                if path not in recorded:
                    recorded.append(path)
            item.artifact_paths = list(recorded)
            item.result = result
            self._cancel_events.pop(item_id, None)
            self._stop_intents.pop(item_id, None)
            self._futures.pop(item_id, None)

            if intent == StopIntent.REMOVE:
                delete_item_artifacts(recorded)
                remove_staging_dir(item_id)
                self._drop_item(item_id)
            elif intent == StopIntent.CANCEL or (result.cancelled and intent != StopIntent.PAUSE):
                delete_item_artifacts(recorded)
                remove_staging_dir(item_id)
                self._reset_pending(item)
            elif intent == StopIntent.PAUSE or (result.cancelled and intent == StopIntent.PAUSE):
                item.status = QueueItemStatus.PAUSED
                item.stage = None
                item.start_requested = False
            elif result.success:
                item.status = QueueItemStatus.COMPLETED
                item.stage = None
                item.progress = 100.0
                item.error = None
            else:
                item.status = QueueItemStatus.FAILED
                item.stage = None
                item.error = result.error or "Download failed."
                item.start_requested = False

            self._schedule_locked()
            self._persist_locked()
        self._notify()

    def _execute(
        self,
        plan: DownloadPlan,
        media: NormalizedMedia,
        *,
        progress_callback: ProgressCallback,
        cancel_event: threading.Event,
        ignore_cookies: bool,
        filename_style: FilenameStyle | None = None,
        staging_job_id: str | None = None,
    ) -> DownloadResult:
        resolved_style = filename_style if filename_style is not None else self.filename_style
        if self._execute_fn is not None:
            return self._execute_fn(
                plan,
                media,
                ffmpeg_available=self.ffmpeg_available,
                progress_callback=progress_callback,
                cancel_event=cancel_event,
                filename_style=resolved_style,
                filename_template=self.filename_template,
                ignore_cookies=ignore_cookies,
            )
        return DownloadExecutor(cookies=self.cookies).execute(
            plan,
            media,
            ffmpeg_available=self.ffmpeg_available,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
            filename_style=resolved_style,
            filename_template=self.filename_template,
            ignore_cookies=ignore_cookies,
            collision_policy=self.collision_policy,
            collision_callback=self.collision_callback,
            staging_job_id=staging_job_id,
        )

    def _reset_pending(self, item: QueueItem) -> None:
        item.status = QueueItemStatus.PENDING
        item.stage = None
        item.start_requested = False
        item.progress = 0.0
        item.downloaded_bytes = 0.0
        item.total_bytes = 0.0
        item.result = None
        item.error = None
        item.artifact_paths = []

    def _persist_locked(self) -> None:
        if self._cache_store is None:
            return
        items = [self._items[item_id] for item_id in self._order if item_id in self._items]
        self._cache_store.save(items)

    def _drop_item(self, item_id: str) -> None:
        self._items.pop(item_id, None)
        if item_id in self._order:
            self._order.remove(item_id)
        self._cancel_events.pop(item_id, None)
        self._stop_intents.pop(item_id, None)
        self._futures.pop(item_id, None)
