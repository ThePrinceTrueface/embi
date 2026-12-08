"""Helpers for Embi's isolated temporary download directory."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from embi.config.manager import get_default_config_path

_TEMP_SUFFIXES: tuple[str, ...] = (".part", ".ytdl", ".temp")


@dataclass(frozen=True, slots=True)
class TempFileEntry:
    """Metadata for a single file inside Embi's temporary download directory."""

    relative_path: str
    path: Path
    size_bytes: int


def get_temp_download_dir() -> Path:
    """Return Embi's dedicated temporary directory for in-progress downloads."""
    env_override = os.environ.get("EMBI_TEMP_DIR")
    if env_override:
        return Path(env_override).expanduser()
    return get_default_config_path().parent / "temp" / "downloading"


def create_staging_dir(temp_dir: Path | None = None, *, job_id: str | None = None) -> Path:
    """Create (or reuse) an isolated per-download staging directory."""
    base_dir = temp_dir if temp_dir is not None else get_temp_download_dir()
    base_dir.mkdir(parents=True, exist_ok=True)
    folder_name = f"job_{job_id}" if job_id else f"job_{uuid4().hex[:12]}"
    staging_dir = base_dir / folder_name
    staging_dir.mkdir(parents=True, exist_ok=True)
    return staging_dir


def remove_staging_dir(job_id: str, temp_dir: Path | None = None) -> None:
    """Delete the staging directory for a given job_id if it exists."""
    base_dir = temp_dir if temp_dir is not None else get_temp_download_dir()
    staging_dir = base_dir / f"job_{job_id}"
    if staging_dir.is_dir():
        shutil.rmtree(staging_dir, ignore_errors=True)


def is_partial_temp_file(path: Path) -> bool:
    """Return True if the path looks like an incomplete yt-dlp/ffmpeg temp artifact."""
    lowered = path.name.lower()
    return any(lowered.endswith(suffix) or f"{suffix}-" in lowered for suffix in _TEMP_SUFFIXES)


def resolve_unique_destination(dest_path: Path) -> Path:
    """Return a non-colliding destination path using 'Title (1).ext' numbering."""
    if not dest_path.exists():
        return dest_path
    index = 1
    while True:
        candidate = dest_path.with_name(f"{dest_path.stem} ({index}){dest_path.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def apply_companion_rename(
    dest_path: Path,
    original_stem: str,
    renamed_stem: str,
) -> Path:
    """Apply a primary file's '(N)' stem suffix to a matching companion file."""
    if dest_path.name.startswith(f"{original_stem}."):
        suffix_part = dest_path.name[len(original_stem) :]
        return dest_path.with_name(f"{renamed_stem}{suffix_part}")
    return dest_path


def format_size(size_bytes: int) -> str:
    """Format a byte count into a compact human-readable string."""
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(max(0, size_bytes))
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{int(size)} B"  # pragma: no cover


def list_temp_files(temp_dir: Path | None = None) -> list[TempFileEntry]:
    """List all files currently present under Embi's temporary download directory."""
    base_dir = temp_dir if temp_dir is not None else get_temp_download_dir()
    if not base_dir.is_dir():
        return []

    entries: list[TempFileEntry] = []
    for item in sorted(base_dir.rglob("*")):
        if not item.is_file():
            continue
        try:
            size_bytes = item.stat().st_size
        except OSError:
            size_bytes = 0
        entries.append(
            TempFileEntry(
                relative_path=item.relative_to(base_dir).as_posix(),
                path=item,
                size_bytes=size_bytes,
            )
        )
    return entries


def get_temp_dir_stats(temp_dir: Path | None = None) -> tuple[int, int]:
    """Return (file_count, total_size_bytes) for the temporary download directory."""
    entries = list_temp_files(temp_dir)
    return len(entries), sum(entry.size_bytes for entry in entries)


def clear_temp_download_dir(temp_dir: Path | None = None) -> tuple[int, int]:
    """Delete all files and subdirectories inside Embi's temporary download directory."""
    base_dir = temp_dir if temp_dir is not None else get_temp_download_dir()
    if not base_dir.is_dir():
        return 0, 0

    removed_files = 0
    freed_bytes = 0

    for entry in list_temp_files(base_dir):
        try:
            entry.path.unlink()
            removed_files += 1
            freed_bytes += entry.size_bytes
        except OSError:
            continue

    # Remove empty subdirectories deepest-first while preserving base_dir itself.
    subdirs = sorted(
        (p for p in base_dir.rglob("*") if p.is_dir()),
        key=lambda p: len(p.parts),
        reverse=True,
    )
    for subdir in subdirs:
        try:
            shutil.rmtree(subdir)
        except OSError:
            continue

    return removed_files, freed_bytes


def prune_orphan_staging_dirs(
    active_job_ids: Iterable[str],
    temp_dir: Path | None = None,
) -> tuple[int, int]:
    """Delete leftover job_<id> staging folders not matching any active queue item."""
    base_dir = temp_dir if temp_dir is not None else get_temp_download_dir()
    if not base_dir.is_dir():
        return 0, 0

    active_folders = {f"job_{job_id}" for job_id in active_job_ids if job_id}
    removed_dirs = 0
    freed_bytes = 0

    for entry in base_dir.iterdir():
        if not entry.is_dir() or not entry.name.startswith("job_"):
            continue
        if entry.name in active_folders:
            continue
        dir_bytes = 0
        for item in entry.rglob("*"):
            if item.is_file():
                try:
                    dir_bytes += item.stat().st_size
                except OSError:
                    continue
        try:
            shutil.rmtree(entry)
            removed_dirs += 1
            freed_bytes += dir_bytes
        except OSError:
            continue

    return removed_dirs, freed_bytes
