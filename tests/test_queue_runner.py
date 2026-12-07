"""Unit tests for DownloadQueueRunner."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from embi.config.settings import FilenameStyle
from embi.execution.queue_runner import (
    DownloadQueueRunner,
    QueueError,
    QueueItemStatus,
    delete_item_artifacts,
)
from embi.media.models import NormalizedFormat, NormalizedMedia
from embi.planning.models import DownloadPlan, DownloadResult, MediaMode, MediaRequest, PlanStatus


def _media(url: str = "https://youtube.com/watch?v=vid1") -> NormalizedMedia:
    return NormalizedMedia(
        id="vid1",
        title="Sample Video",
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


def _plan(
    url: str = "https://youtube.com/watch?v=vid1", output_dir: str = "./downloads"
) -> DownloadPlan:
    return DownloadPlan(
        status=PlanStatus.READY,
        url=url,
        media_type=MediaMode.VIDEO,
        video_format_id="22",
        container="mp4",
        output_dir=output_dir,
        actions=["download_video"],
    )


def _add(runner: DownloadQueueRunner, url: str) -> str:
    item = runner.add(request=_request(url), media=_media(url), plan=_plan(url))
    return item.id


def test_rejects_duplicate_urls() -> None:
    runner = DownloadQueueRunner(
        max_parallel=2, execute_fn=lambda *a, **k: DownloadResult(success=True)
    )
    _add(runner, "https://youtube.com/watch?v=a")
    with pytest.raises(QueueError, match="already in queue"):
        _add(runner, "https://youtube.com/watch?v=a")
    runner.shutdown(wait=False)


def test_max_parallel_bounds_and_fifo(tmp_path: Path) -> None:
    started: list[str] = []
    release = threading.Event()
    lock = threading.Lock()

    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        with lock:
            started.append(plan.url)
        release.wait(timeout=2)
        cancel_event = kwargs.get("cancel_event")
        assert isinstance(cancel_event, threading.Event)
        if cancel_event.is_set():
            return DownloadResult(success=False, cancelled=True)
        return DownloadResult(success=True, output_files=[str(tmp_path / "out.mp4")])

    runner = DownloadQueueRunner(max_parallel=2, execute_fn=_execute)
    ids = [_add(runner, f"https://youtube.com/watch?v={idx}") for idx in ("a", "b", "c")]
    runner.start_all()
    deadline = time.time() + 2
    while time.time() < deadline:
        with lock:
            if len(started) >= 2:
                break
        time.sleep(0.01)
    with lock:
        assert started == [
            "https://youtube.com/watch?v=a",
            "https://youtube.com/watch?v=b",
        ]
    statuses = {item.id: item.status for item in runner.items()}
    assert statuses[ids[0]] == QueueItemStatus.RUNNING
    assert statuses[ids[1]] == QueueItemStatus.RUNNING
    assert statuses[ids[2]] == QueueItemStatus.PENDING
    assert runner.get(ids[2]) is not None
    assert runner.get(ids[2]).start_requested is True

    release.set()
    deadline = time.time() + 2
    while time.time() < deadline:
        if all(item.status == QueueItemStatus.COMPLETED for item in runner.items()):
            break
        time.sleep(0.01)
    assert [item.status for item in runner.items()] == [QueueItemStatus.COMPLETED] * 3
    runner.shutdown()


def test_pause_keeps_part_and_resume_restarts(tmp_path: Path) -> None:
    part = tmp_path / "clip.mp4.part"
    part.write_text("partial", encoding="utf-8")
    gate = threading.Event()
    calls = {"n": 0}

    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        calls["n"] += 1
        cancel_event = kwargs["cancel_event"]
        progress_callback = kwargs["progress_callback"]
        assert callable(progress_callback)
        progress_callback(
            {
                "status": "downloading",
                "filename": str(part),
                "downloaded_bytes": 10,
                "total_bytes": 100,
            }
        )
        gate.wait(timeout=2)
        assert isinstance(cancel_event, threading.Event)
        if cancel_event.is_set():
            return DownloadResult(success=False, cancelled=True, output_files=[str(part)])
        return DownloadResult(success=True, output_files=[str(tmp_path / "clip.mp4")])

    runner = DownloadQueueRunner(max_parallel=1, execute_fn=_execute)
    item_id = _add(runner, "https://youtube.com/watch?v=pause")
    runner.start(item_id)
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item_id).status != QueueItemStatus.RUNNING:
        time.sleep(0.01)

    runner.pause(item_id)
    gate.set()
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item_id).status != QueueItemStatus.PAUSED:
        time.sleep(0.01)
    assert runner.get(item_id).status == QueueItemStatus.PAUSED
    assert part.exists()

    gate.clear()
    runner.resume(item_id)
    deadline = time.time() + 2
    while time.time() < deadline and (
        runner.get(item_id).status != QueueItemStatus.RUNNING or calls["n"] < 2
    ):
        time.sleep(0.01)
    assert calls["n"] == 2
    gate.set()
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item_id).status != QueueItemStatus.COMPLETED:
        time.sleep(0.01)
    assert runner.get(item_id).status == QueueItemStatus.COMPLETED
    runner.shutdown()


def test_cancel_resets_pending_and_deletes_artifacts(tmp_path: Path) -> None:
    part = tmp_path / "clip.mp4.part"
    part.write_text("partial", encoding="utf-8")
    ytdl = tmp_path / "clip.mp4.ytdl"
    ytdl.write_text("meta", encoding="utf-8")
    gate = threading.Event()

    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        progress_callback = kwargs["progress_callback"]
        cancel_event = kwargs["cancel_event"]
        progress_callback(
            {
                "status": "downloading",
                "filename": str(tmp_path / "clip.mp4"),
                "downloaded_bytes": 10,
                "total_bytes": 100,
            }
        )
        gate.wait(timeout=2)
        assert isinstance(cancel_event, threading.Event)
        if cancel_event.is_set():
            return DownloadResult(
                success=False,
                cancelled=True,
                output_files=[str(tmp_path / "clip.mp4")],
            )
        return DownloadResult(success=True)

    runner = DownloadQueueRunner(max_parallel=1, execute_fn=_execute)
    item_id = _add(runner, "https://youtube.com/watch?v=cancel")
    runner.start(item_id)
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item_id).status != QueueItemStatus.RUNNING:
        time.sleep(0.01)

    runner.cancel(item_id)
    gate.set()
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item_id).status != QueueItemStatus.PENDING:
        time.sleep(0.01)
    item = runner.get(item_id)
    assert item is not None
    assert item.status == QueueItemStatus.PENDING
    assert item.progress == 0.0
    assert item.start_requested is False
    assert not part.exists()
    assert not ytdl.exists()
    runner.shutdown()


def test_remove_running_deletes_and_drops(tmp_path: Path) -> None:
    part = tmp_path / "gone.mp4.part"
    part.write_text("x", encoding="utf-8")
    gate = threading.Event()

    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        kwargs["progress_callback"](
            {
                "status": "downloading",
                "filename": str(part),
                "downloaded_bytes": 1,
                "total_bytes": 10,
            }
        )
        gate.wait(timeout=2)
        return DownloadResult(success=False, cancelled=True, output_files=[str(part)])

    runner = DownloadQueueRunner(max_parallel=1, execute_fn=_execute)
    item_id = _add(runner, "https://youtube.com/watch?v=remove")
    runner.start(item_id)
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item_id).status != QueueItemStatus.RUNNING:
        time.sleep(0.01)

    runner.remove(item_id)
    gate.set()
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item_id) is not None:
        time.sleep(0.01)
    assert runner.get(item_id) is None
    assert not part.exists()
    runner.shutdown()


def test_remove_pending_keeps_files(tmp_path: Path) -> None:
    kept = tmp_path / "kept.mp4"
    kept.write_text("ok", encoding="utf-8")
    runner = DownloadQueueRunner(
        max_parallel=1,
        execute_fn=lambda *a, **k: DownloadResult(success=True),
    )
    item_id = _add(runner, "https://youtube.com/watch?v=keep")
    runner.remove(item_id)
    assert runner.get(item_id) is None
    assert kept.exists()
    runner.shutdown(wait=False)


def test_error_isolates_other_items(tmp_path: Path) -> None:
    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        if plan.url.endswith("fail"):
            return DownloadResult(success=False, error="boom")
        return DownloadResult(success=True, output_files=[str(tmp_path / "ok.mp4")])

    runner = DownloadQueueRunner(max_parallel=2, execute_fn=_execute)
    fail_id = _add(runner, "https://youtube.com/watch?v=fail")
    ok_id = _add(runner, "https://youtube.com/watch?v=ok")
    runner.start_all()
    deadline = time.time() + 2
    while time.time() < deadline:
        statuses = {item.id: item.status for item in runner.items()}
        if (
            statuses[fail_id] == QueueItemStatus.FAILED
            and statuses[ok_id] == QueueItemStatus.COMPLETED
        ):
            break
        time.sleep(0.01)
    assert runner.get(fail_id).status == QueueItemStatus.FAILED
    assert runner.get(fail_id).error == "boom"
    assert runner.get(ok_id).status == QueueItemStatus.COMPLETED
    runner.clear_completed()
    assert runner.items() == []
    runner.shutdown(wait=False)


def test_update_pending_and_settings_guard() -> None:
    runner = DownloadQueueRunner(
        max_parallel=1,
        execute_fn=lambda *a, **k: DownloadResult(success=True),
    )
    item_id = _add(runner, "https://youtube.com/watch?v=settings")
    new_request = _request("https://youtube.com/watch?v=settings")
    new_request.resolution = "1080p"
    new_plan = _plan("https://youtube.com/watch?v=settings")
    new_plan.container = "mkv"
    updated = runner.update_pending(item_id, request=new_request, plan=new_plan)
    assert updated.request.resolution == "1080p"
    assert updated.plan.container == "mkv"

    gate = threading.Event()

    def _blocking(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        gate.wait(timeout=2)
        return DownloadResult(success=True)

    runner.shutdown(wait=False)
    runner = DownloadQueueRunner(max_parallel=1, execute_fn=_blocking)
    item_id = _add(runner, "https://youtube.com/watch?v=noguard")
    runner.start(item_id)
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item_id).status != QueueItemStatus.RUNNING:
        time.sleep(0.01)
    with pytest.raises(QueueError, match="pending"):
        runner.update_pending(
            item_id, request=_request("https://youtube.com/watch?v=noguard"), plan=_plan()
        )
    gate.set()
    runner.shutdown()


def test_delete_item_artifacts_helper(tmp_path: Path) -> None:
    media = tmp_path / "video.mp4"
    part = tmp_path / "video.mp4.part"
    ytdl = tmp_path / "video.mp4.ytdl"
    media.write_text("m", encoding="utf-8")
    part.write_text("p", encoding="utf-8")
    ytdl.write_text("y", encoding="utf-8")
    delete_item_artifacts([str(media)])
    assert not media.exists()
    assert not part.exists()
    assert not ytdl.exists()


def test_max_parallel_constructor_validation() -> None:
    with pytest.raises(ValueError, match="max_parallel"):
        DownloadQueueRunner(max_parallel=0)
    with pytest.raises(ValueError, match="max_parallel"):
        DownloadQueueRunner(max_parallel=6)


def test_per_item_filename_style_overrides_runner_default() -> None:
    seen_styles: list[object] = []

    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        seen_styles.append(kwargs.get("filename_style"))
        return DownloadResult(success=True)

    runner = DownloadQueueRunner(
        max_parallel=1,
        filename_style=FilenameStyle.TITLE,
        execute_fn=_execute,
    )
    req = _request("https://youtube.com/watch?v=style1").model_copy(
        update={"filename_style": FilenameStyle.TITLE_BRACKETS.value}
    )
    item = runner.add(request=req, media=_media(req.url), plan=_plan(req.url))
    runner.start(item.id)
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item.id).status != QueueItemStatus.COMPLETED:
        time.sleep(0.01)
    runner.shutdown()

    assert seen_styles == [FilenameStyle.TITLE_BRACKETS]


def test_retry_failed_item_keeps_staged_artifacts(tmp_path: Path) -> None:
    part_file = tmp_path / "video.mp4.part"
    part_file.write_text("partial", encoding="utf-8")
    calls: list[bool] = []

    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        cb = kwargs.get("progress_callback")
        if len(calls) == 0:
            calls.append(False)
            if callable(cb):
                cb(
                    {
                        "status": "downloading",
                        "tmpfilename": str(part_file),
                        "downloaded_bytes": 50,
                        "total_bytes": 100,
                    }
                )
            return DownloadResult(success=False, error="Network dropped")
        calls.append(part_file.exists())
        return DownloadResult(success=True, output_files=[str(tmp_path / "video.mp4")])

    runner = DownloadQueueRunner(max_parallel=1, execute_fn=_execute)
    item = runner.add(request=_request(), media=_media(), plan=_plan())
    runner.start(item.id)

    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item.id).status != QueueItemStatus.FAILED:
        time.sleep(0.01)
    assert runner.get(item.id).status == QueueItemStatus.FAILED
    assert part_file.exists()

    runner.retry(item.id)
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item.id).status != QueueItemStatus.COMPLETED:
        time.sleep(0.01)
    runner.shutdown()

    assert runner.get(item.id).status == QueueItemStatus.COMPLETED
    assert calls == [False, True]


def test_restart_failed_item_deletes_artifacts_and_restarts(tmp_path: Path) -> None:
    part_file = tmp_path / "video.mp4.part"
    part_file.write_text("partial", encoding="utf-8")
    calls: list[bool] = []

    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        cb = kwargs.get("progress_callback")
        if len(calls) == 0:
            calls.append(True)
            if callable(cb):
                cb(
                    {
                        "status": "downloading",
                        "tmpfilename": str(part_file),
                        "downloaded_bytes": 50,
                        "total_bytes": 100,
                    }
                )
            return DownloadResult(success=False, error="Conversion failed")
        calls.append(part_file.exists())
        return DownloadResult(success=True, output_files=[str(tmp_path / "video.mp4")])

    runner = DownloadQueueRunner(max_parallel=1, execute_fn=_execute)
    item = runner.add(request=_request(), media=_media(), plan=_plan())
    runner.start(item.id)

    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item.id).status != QueueItemStatus.FAILED:
        time.sleep(0.01)
    assert runner.get(item.id).status == QueueItemStatus.FAILED

    runner.restart(item.id)
    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item.id).status != QueueItemStatus.COMPLETED:
        time.sleep(0.01)
    runner.shutdown()

    assert runner.get(item.id).status == QueueItemStatus.COMPLETED
    assert not part_file.exists()
    assert calls == [True, False]


def test_queue_item_tracks_download_and_postprocess_stages() -> None:
    observed_stages: list[str | None] = []
    proceed = threading.Event()

    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        cb = kwargs["progress_callback"]
        assert callable(cb)
        cb({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100})
        observed_stages.append(runner.get(item.id).stage)
        cb({"status": "finished", "filename": "video.mp4"})
        observed_stages.append(runner.get(item.id).stage)
        cb(
            {
                "status": "postprocessing",
                "postprocessor": "Merger",
                "stage": "Merging streams",
            }
        )
        observed_stages.append(runner.get(item.id).stage)
        cb(
            {
                "status": "postprocessing",
                "postprocessor": "FFmpegExtractAudio",
                "stage": "Converting audio",
            }
        )
        observed_stages.append(runner.get(item.id).stage)
        proceed.wait(timeout=2)
        return DownloadResult(success=True, output_files=["video.mp3"])

    runner = DownloadQueueRunner(max_parallel=1, execute_fn=_execute)
    item = runner.add(request=_request(), media=_media(), plan=_plan())
    assert item.stage is None

    runner.start(item.id)
    deadline = time.time() + 2
    while time.time() < deadline and len(observed_stages) < 4:
        time.sleep(0.01)
    proceed.set()

    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item.id).status != QueueItemStatus.COMPLETED:
        time.sleep(0.01)
    runner.shutdown()

    assert observed_stages == ["Downloading", "Processing", "Merging streams", "Converting audio"]
    assert runner.get(item.id).stage is None


def test_queue_item_multistream_progress_is_cumulative_and_labeled() -> None:
    snapshots: list[tuple[float, str | None]] = []
    proceed = threading.Event()

    media = NormalizedMedia(
        id="vid2",
        title="HD Video",
        url="https://youtube.com/watch?v=vid2",
        formats=[
            NormalizedFormat(
                format_id="137",
                container="mp4",
                resolution="1080p",
                has_video=True,
                has_audio=False,
                filesize_bytes=800,
            ),
            NormalizedFormat(
                format_id="140",
                container="m4a",
                has_video=False,
                has_audio=True,
                filesize_bytes=200,
            ),
        ],
    )
    plan = DownloadPlan(
        status=PlanStatus.READY,
        url=media.url,
        media_type=MediaMode.VIDEO,
        video_format_id="137",
        audio_format_id="140",
        container="mp4",
        output_dir="./downloads",
        actions=["download_video", "download_audio", "merge"],
    )

    def _execute(plan: DownloadPlan, media: NormalizedMedia, **kwargs: object) -> DownloadResult:
        cb = kwargs["progress_callback"]
        assert callable(cb)
        cb(
            {
                "status": "downloading",
                "filename": "vid2.f137.mp4",
                "downloaded_bytes": 400,
                "total_bytes": 800,
                "info_dict": {"vcodec": "avc1", "acodec": "none"},
            }
        )
        cur = runner.get(item.id)
        snapshots.append((cur.progress, cur.stage))

        cb(
            {
                "status": "finished",
                "filename": "vid2.f137.mp4",
                "info_dict": {"vcodec": "avc1", "acodec": "none"},
            }
        )
        cur = runner.get(item.id)
        snapshots.append((cur.progress, cur.stage))

        cb(
            {
                "status": "downloading",
                "filename": "vid2.f140.m4a",
                "downloaded_bytes": 100,
                "total_bytes": 200,
                "info_dict": {"vcodec": "none", "acodec": "mp4a"},
            }
        )
        cur = runner.get(item.id)
        snapshots.append((cur.progress, cur.stage))

        cb({"status": "postprocessing", "postprocessor": "Merger", "stage": "Merging streams"})
        cur = runner.get(item.id)
        snapshots.append((cur.progress, cur.stage))
        proceed.wait(timeout=2)
        return DownloadResult(success=True, output_files=["vid2.mp4"])

    runner = DownloadQueueRunner(max_parallel=1, execute_fn=_execute)
    item = runner.add(request=_request(media.url), media=media, plan=plan)
    runner.start(item.id)

    deadline = time.time() + 2
    while time.time() < deadline and len(snapshots) < 4:
        time.sleep(0.01)
    proceed.set()

    deadline = time.time() + 2
    while time.time() < deadline and runner.get(item.id).status != QueueItemStatus.COMPLETED:
        time.sleep(0.01)
    runner.shutdown()

    assert snapshots == [
        (40.0, "Downloading video"),
        (80.0, "Processing"),
        (90.0, "Downloading audio"),
        (100.0, "Merging streams"),
    ]
    assert runner.get(item.id).stage is None
