"""Unit tests for persistent queue cache storage and runner integration."""

from __future__ import annotations

import json
import time
from pathlib import Path

from embi.execution.queue_cache import (
    QUEUE_CACHE_SCHEMA_VERSION,
    QueueCacheStore,
    get_default_queue_cache_path,
)
from embi.execution.queue_runner import DownloadQueueRunner, QueueItem, QueueItemStatus
from embi.media.models import NormalizedFormat, NormalizedMedia
from embi.planning.models import DownloadPlan, DownloadResult, MediaMode, MediaRequest, PlanStatus


def _media(
    url: str = "https://youtube.com/watch?v=vid1", title: str = "Sample Video"
) -> NormalizedMedia:
    return NormalizedMedia(
        id="vid1",
        title=title,
        url=url,
        formats=[
            NormalizedFormat(
                format_id="22",
                container="mp4",
                resolution="720p",
                has_video=True,
                has_audio=True,
            )
        ],
    )


def _request(url: str = "https://youtube.com/watch?v=vid1") -> MediaRequest:
    return MediaRequest(url=url, resolution="720p", auto=True)


def _plan(url: str = "https://youtube.com/watch?v=vid1") -> DownloadPlan:
    return DownloadPlan(
        status=PlanStatus.READY,
        url=url,
        media_type=MediaMode.VIDEO,
        video_format_id="22",
        container="mp4",
        output_dir="./downloads",
        actions=["download_video"],
    )


def _make_item(
    item_id: str,
    url: str,
    status: QueueItemStatus,
    *,
    title: str = "Sample Video",
    error: str | None = None,
    progress: float = 0.0,
) -> QueueItem:
    return QueueItem(
        id=item_id,
        url=url,
        request=_request(url),
        media=_media(url, title=title),
        plan=_plan(url),
        status=status,
        progress=progress,
        error=error,
        start_requested=status == QueueItemStatus.PENDING,
    )


def test_default_queue_cache_path_env_override(monkeypatch, tmp_path: Path) -> None:
    custom = tmp_path / "custom_queue.json"
    monkeypatch.setenv("EMBI_QUEUE_CACHE_PATH", str(custom))
    assert get_default_queue_cache_path() == custom


def test_cache_store_excludes_completed_and_normalizes_statuses(tmp_path: Path) -> None:
    cache_path = tmp_path / "queue_cache.json"
    store = QueueCacheStore(cache_path)

    items = [
        _make_item("1", "https://youtube.com/watch?v=1", QueueItemStatus.PENDING, title="Pending"),
        _make_item(
            "2",
            "https://youtube.com/watch?v=2",
            QueueItemStatus.RUNNING,
            title="Running",
            progress=45.0,
        ),
        _make_item(
            "3",
            "https://youtube.com/watch?v=3",
            QueueItemStatus.PAUSED,
            title="Paused",
            progress=60.0,
        ),
        _make_item(
            "4",
            "https://youtube.com/watch?v=4",
            QueueItemStatus.COMPLETED,
            title="Done",
            progress=100.0,
        ),
        _make_item(
            "5",
            "https://youtube.com/watch?v=5",
            QueueItemStatus.FAILED,
            title="Failed",
            error="Network timeout",
        ),
    ]
    store.save(items)

    restored = store.load()
    assert [item.id for item in restored] == ["1", "2", "3", "5"]

    by_id = {item.id: item for item in restored}
    assert by_id["1"].status == QueueItemStatus.PENDING
    assert by_id["1"].start_requested is False
    assert by_id["2"].status == QueueItemStatus.PENDING
    assert by_id["2"].progress == 0.0
    assert by_id["3"].status == QueueItemStatus.PENDING
    assert by_id["3"].progress == 0.0
    assert by_id["5"].status == QueueItemStatus.FAILED
    assert by_id["5"].error == "Network timeout"
    assert by_id["1"].media.title == "Pending"
    assert by_id["1"].plan.video_format_id == "22"


def test_cache_store_handles_missing_corrupted_and_partial_entries(tmp_path: Path) -> None:
    cache_path = tmp_path / "queue_cache.json"
    store = QueueCacheStore(cache_path)

    assert store.load() == []

    cache_path.write_text("{not valid json", encoding="utf-8")
    assert store.load() == []

    wrong_version = {"schema_version": QUEUE_CACHE_SCHEMA_VERSION + 99, "items": []}
    cache_path.write_text(json.dumps(wrong_version), encoding="utf-8")
    assert store.load() == []

    valid_entry = {
        "id": "ok-1",
        "url": "https://youtube.com/watch?v=ok",
        "status": "pending",
        "request": _request("https://youtube.com/watch?v=ok").model_dump(mode="json"),
        "media": _media("https://youtube.com/watch?v=ok", title="Valid").model_dump(mode="json"),
        "plan": _plan("https://youtube.com/watch?v=ok").model_dump(mode="json"),
        "error": None,
    }
    mixed = {
        "schema_version": QUEUE_CACHE_SCHEMA_VERSION,
        "items": [{"bad": "entry"}, valid_entry],
    }
    cache_path.write_text(json.dumps(mixed), encoding="utf-8")
    restored = store.load()
    assert len(restored) == 1
    assert restored[0].id == "ok-1"
    assert restored[0].media.title == "Valid"


def test_runner_persists_non_completed_items_across_restarts(tmp_path: Path) -> None:
    cache_path = tmp_path / "queue_cache.json"

    def _execute(plan, media, **kwargs):
        if "fail" in plan.url:
            return DownloadResult(success=False, error="Boom")
        return DownloadResult(success=True, output_files=[str(tmp_path / "done.mp4")])

    runner1 = DownloadQueueRunner(
        execute_fn=_execute,
        cache_store=QueueCacheStore(cache_path),
    )
    done_item = runner1.add(
        request=_request("https://youtube.com/watch?v=done"),
        media=_media("https://youtube.com/watch?v=done", title="Done Video"),
        plan=_plan("https://youtube.com/watch?v=done"),
    )
    fail_item = runner1.add(
        request=_request("https://youtube.com/watch?v=fail"),
        media=_media("https://youtube.com/watch?v=fail", title="Fail Video"),
        plan=_plan("https://youtube.com/watch?v=fail"),
    )
    pending_item = runner1.add(
        request=_request("https://youtube.com/watch?v=pending"),
        media=_media("https://youtube.com/watch?v=pending", title="Pending Video"),
        plan=_plan("https://youtube.com/watch?v=pending"),
    )

    runner1.start(done_item.id)
    runner1.start(fail_item.id)

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        d = runner1.get(done_item.id)
        f = runner1.get(fail_item.id)
        if d and f and d.status == QueueItemStatus.COMPLETED and f.status == QueueItemStatus.FAILED:
            break
        time.sleep(0.02)

    runner1.shutdown(wait=True)

    # New runner restores from cache without any inspection/network calls.
    runner2 = DownloadQueueRunner(
        execute_fn=_execute,
        cache_store=QueueCacheStore(cache_path),
    )
    restored = runner2.items()
    assert [item.id for item in restored] == [fail_item.id, pending_item.id]
    assert restored[0].status == QueueItemStatus.FAILED
    assert restored[0].error == "Boom"
    assert restored[0].media.title == "Fail Video"
    assert restored[1].status == QueueItemStatus.PENDING
    assert restored[1].media.title == "Pending Video"
    runner2.shutdown(wait=True)


def test_prune_orphan_staging_dirs_preserves_active_and_ignores_unrelated(tmp_path: Path) -> None:
    from embi.execution.temp_files import prune_orphan_staging_dirs

    temp_dir = tmp_path / "downloading"
    active_dir = temp_dir / "job_active-1"
    orphan_dir = temp_dir / "job_orphan-9"
    unrelated_dir = temp_dir / "other_dir"
    active_dir.mkdir(parents=True)
    orphan_dir.mkdir(parents=True)
    unrelated_dir.mkdir(parents=True)

    (active_dir / "video.mp4.part").write_bytes(b"keep-me")
    (orphan_dir / "dead.mp4.part").write_bytes(b"1234567890")
    (unrelated_dir / "note.txt").write_text("keep", encoding="utf-8")

    removed_dirs, freed_bytes = prune_orphan_staging_dirs(["active-1"], temp_dir=temp_dir)

    assert removed_dirs == 1
    assert freed_bytes == 10
    assert active_dir.exists()
    assert not orphan_dir.exists()
    assert unrelated_dir.exists()


def test_runner_startup_prunes_orphan_staging_dirs_only(tmp_path: Path) -> None:
    cache_path = tmp_path / "queue.json"
    temp_dir = tmp_path / "downloading"
    store = QueueCacheStore(cache_path)

    kept_item = QueueItem(
        id="paused-1",
        url="https://youtube.com/watch?v=paused1",
        request=_request("https://youtube.com/watch?v=paused1"),
        media=_media("https://youtube.com/watch?v=paused1"),
        plan=_plan("https://youtube.com/watch?v=paused1"),
        status=QueueItemStatus.PAUSED,
    )
    store.save([kept_item])

    kept_staging = temp_dir / "job_paused-1"
    orphan_staging = temp_dir / "job_crashed-99"
    kept_staging.mkdir(parents=True)
    orphan_staging.mkdir(parents=True)
    (kept_staging / "part.mp4.part").write_bytes(b"resume-data")
    (orphan_staging / "dead.mp4.part").write_bytes(b"orphan-data")

    runner = DownloadQueueRunner(
        execute_fn=lambda *a, **k: DownloadResult(success=True),
        cache_store=QueueCacheStore(cache_path),
        temp_dir=temp_dir,
    )
    runner.shutdown(wait=True)

    assert kept_staging.exists()
    assert not orphan_staging.exists()
