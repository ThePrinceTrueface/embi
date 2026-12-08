"""Persistent JSON cache for non-completed download queue items."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, ValidationError

from embi.config.manager import get_default_config_path
from embi.media.models import NormalizedMedia
from embi.planning.models import DownloadPlan, MediaRequest

if TYPE_CHECKING:
    from embi.execution.queue_runner import QueueItem

QUEUE_CACHE_SCHEMA_VERSION = 1


def get_default_queue_cache_path() -> Path:
    """Return the OS-appropriate default path for the persistent queue cache."""
    env_override = os.environ.get("EMBI_QUEUE_CACHE_PATH")
    if env_override:
        return Path(env_override).expanduser()
    return get_default_config_path().parent / "queue_cache.json"


class CachedQueueItem(BaseModel):
    """Serializable snapshot of one queued download item."""

    id: str
    url: str
    status: str
    request: MediaRequest
    media: NormalizedMedia
    plan: DownloadPlan
    error: str | None = None


class QueueCachePayload(BaseModel):
    """Versioned root payload stored in queue_cache.json."""

    schema_version: int = QUEUE_CACHE_SCHEMA_VERSION
    items: list[dict[str, object]] = Field(default_factory=list)


class QueueCacheStore:
    """Thread-safe atomic JSON store for non-completed queue items."""

    def __init__(self, cache_path: Path | None = None) -> None:
        self.cache_path = cache_path if cache_path is not None else get_default_queue_cache_path()
        self._lock = threading.Lock()

    def load(self) -> list[QueueItem]:
        """Load cached non-completed items, normalizing interrupted states to PENDING."""
        from embi.execution.queue_runner import QueueItem, QueueItemStatus

        with self._lock:
            if not self.cache_path.is_file():
                return []
            try:
                raw_text = self.cache_path.read_text(encoding="utf-8")
                raw_data = json.loads(raw_text)
                payload = QueueCachePayload.model_validate(raw_data)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError):
                return []

        if payload.schema_version != QUEUE_CACHE_SCHEMA_VERSION:
            return []

        restored: list[QueueItem] = []
        seen_ids: set[str] = set()
        seen_urls: set[str] = set()

        for entry in payload.items:
            try:
                cached = CachedQueueItem.model_validate(entry)
                status = QueueItemStatus(cached.status)
            except (ValidationError, ValueError):
                continue

            if status == QueueItemStatus.COMPLETED:
                continue
            if cached.id in seen_ids or cached.url in seen_urls:
                continue

            if status in {QueueItemStatus.RUNNING, QueueItemStatus.PAUSED}:
                restored_status = QueueItemStatus.PENDING
                restored_error = None
            elif status == QueueItemStatus.FAILED:
                restored_status = QueueItemStatus.FAILED
                restored_error = cached.error
            else:
                restored_status = QueueItemStatus.PENDING
                restored_error = None

            seen_ids.add(cached.id)
            seen_urls.add(cached.url)
            restored.append(
                QueueItem(
                    id=cached.id,
                    url=cached.url,
                    request=cached.request,
                    media=cached.media,
                    plan=cached.plan,
                    status=restored_status,
                    progress=0.0,
                    downloaded_bytes=0.0,
                    total_bytes=0.0,
                    result=None,
                    error=restored_error,
                    start_requested=False,
                    artifact_paths=[],
                )
            )
        return restored

    def save(self, items: Sequence[QueueItem]) -> None:
        """Atomically persist all non-completed queue items to disk."""
        from embi.execution.queue_runner import QueueItemStatus

        serialized_items: list[dict[str, object]] = []
        for item in items:
            if item.status == QueueItemStatus.COMPLETED:
                continue
            cached = CachedQueueItem(
                id=item.id,
                url=item.url,
                status=item.status.value,
                request=item.request.model_copy(deep=True),
                media=item.media.model_copy(deep=True),
                plan=item.plan.model_copy(deep=True),
                error=item.error if item.status == QueueItemStatus.FAILED else None,
            )
            serialized_items.append(cached.model_dump(mode="json"))

        payload = QueueCachePayload(
            schema_version=QUEUE_CACHE_SCHEMA_VERSION,
            items=serialized_items,
        )
        content = payload.model_dump_json(indent=2)

        with self._lock:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.cache_path.with_name(f"{self.cache_path.name}.tmp")
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, self.cache_path)
