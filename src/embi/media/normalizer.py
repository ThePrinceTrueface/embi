"""Normalize raw yt-dlp extractor dictionaries into bounded Pydantic models."""

from typing import Any

from embi.media.models import (
    AvailabilityState,
    NormalizedAudioTrack,
    NormalizedFormat,
    NormalizedMedia,
    NormalizedSubtitles,
)


def _clean_codec(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.lower() == "none":
        return None
    return cleaned


def _clean_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _normalize_format(raw: dict[str, Any]) -> NormalizedFormat | None:
    format_id = _clean_str(raw.get("format_id"))
    if format_id is None:
        return None

    vcodec = _clean_codec(raw.get("vcodec"))
    acodec = _clean_codec(raw.get("acodec"))

    height = raw.get("height") if isinstance(raw.get("height"), int) else None
    width = raw.get("width") if isinstance(raw.get("width"), int) else None
    resolution = f"{height}p" if height and height > 0 else _clean_str(raw.get("resolution"))
    if resolution == "audio only":
        resolution = None

    has_video = vcodec is not None or (height is not None and height > 0)
    has_audio = acodec is not None

    filesize = raw.get("filesize")
    filesize_is_approximate = False
    if not isinstance(filesize, int):
        approx = raw.get("filesize_approx")
        filesize = approx if isinstance(approx, int) else None
        filesize_is_approximate = filesize is not None

    fps_raw = raw.get("fps")
    fps = float(fps_raw) if isinstance(fps_raw, (int, float)) else None

    tbr_raw = raw.get("tbr")
    tbr = float(tbr_raw) if isinstance(tbr_raw, (int, float)) else None

    abr_raw = raw.get("abr")
    abr = float(abr_raw) if isinstance(abr_raw, (int, float)) else None

    return NormalizedFormat(
        format_id=format_id,
        container=_clean_str(raw.get("ext")),
        resolution=resolution,
        height=height,
        width=width,
        fps=fps,
        video_codec=vcodec,
        audio_codec=acodec,
        has_video=has_video,
        has_audio=has_audio,
        filesize_bytes=filesize,
        filesize_is_approximate=filesize_is_approximate,
        tbr_kbps=tbr,
        abr_kbps=abr,
    )


def _normalize_audio_tracks(
    raw_formats: list[dict[str, Any]],
) -> tuple[list[NormalizedAudioTrack], AvailabilityState]:
    tracks_by_key: dict[tuple[str | None, str | None], NormalizedAudioTrack] = {}
    saw_audio_stream = False

    for fmt in raw_formats:
        fmt_id = _clean_str(fmt.get("format_id"))
        acodec = _clean_codec(fmt.get("acodec"))
        if acodec is None or fmt_id is None:
            continue
        saw_audio_stream = True
        lang = _clean_str(fmt.get("language"))
        note = (_clean_str(fmt.get("format_note")) or "").lower()
        lang_pref = fmt.get("language_preference")
        is_original = (
            "original" in note
            or "default" in note
            or (isinstance(lang_pref, (int, float)) and lang_pref > 0)
        )
        key = (lang, acodec)
        if key not in tracks_by_key:
            tracks_by_key[key] = NormalizedAudioTrack(
                language=lang, codec=acodec, is_original=is_original, format_ids=[fmt_id]
            )
        else:
            tracks_by_key[key].format_ids.append(fmt_id)
            if is_original:
                tracks_by_key[key].is_original = True

    tracks = list(tracks_by_key.values())
    if not saw_audio_stream:
        return [], AvailabilityState.UNKNOWN
    has_known_lang = any(track.language is not None for track in tracks)
    availability = AvailabilityState.AVAILABLE if has_known_lang else AvailabilityState.UNKNOWN
    return tracks, availability


def _extract_subtitle_map(raw_subs: Any) -> dict[str, list[str]]:
    if not isinstance(raw_subs, dict):
        return {}
    result: dict[str, list[str]] = {}
    for lang, entries in raw_subs.items():
        if not isinstance(lang, str) or not isinstance(entries, list):
            continue
        exts: list[str] = []
        for entry in entries:
            if isinstance(entry, dict):
                ext = _clean_str(entry.get("ext"))
                if ext and ext not in exts:
                    exts.append(ext)
        result[lang] = exts
    return result


def normalize_extractor_info(raw: dict[str, Any], *, url: str) -> NormalizedMedia:
    """Convert raw yt-dlp extractor output into a compact NormalizedMedia model."""
    raw_formats = raw.get("formats")
    format_dicts = (
        [f for f in raw_formats if isinstance(f, dict)] if isinstance(raw_formats, list) else []
    )

    normalized_formats: list[NormalizedFormat] = []
    for fmt_dict in format_dicts:
        norm = _normalize_format(fmt_dict)
        if norm is not None:
            normalized_formats.append(norm)

    audio_tracks, audio_availability = _normalize_audio_tracks(format_dicts)

    manual_subs = _extract_subtitle_map(raw.get("subtitles"))
    auto_subs = _extract_subtitle_map(raw.get("automatic_captions"))
    if manual_subs or auto_subs:
        sub_availability = AvailabilityState.AVAILABLE
    elif "subtitles" in raw or "automatic_captions" in raw:
        sub_availability = AvailabilityState.UNAVAILABLE
    else:
        sub_availability = AvailabilityState.UNKNOWN

    thumb_url = _clean_str(raw.get("thumbnail"))
    if thumb_url is not None:
        thumb_availability = AvailabilityState.AVAILABLE
    elif "thumbnail" in raw:
        thumb_availability = AvailabilityState.UNAVAILABLE
    else:
        thumb_availability = AvailabilityState.UNKNOWN

    duration_raw = raw.get("duration")
    duration_seconds = int(duration_raw) if isinstance(duration_raw, (int, float)) else None

    return NormalizedMedia(
        id=_clean_str(raw.get("id")),
        title=_clean_str(raw.get("title")),
        channel=_clean_str(raw.get("channel")) or _clean_str(raw.get("uploader")),
        url=_clean_str(raw.get("webpage_url")) or url,
        source=_clean_str(raw.get("extractor_key")) or _clean_str(raw.get("extractor")),
        duration_seconds=duration_seconds,
        thumbnail_available=thumb_availability,
        thumbnail_url=thumb_url,
        formats=normalized_formats,
        audio_tracks=audio_tracks,
        audio_availability=audio_availability,
        subtitles=NormalizedSubtitles(
            manual=manual_subs,
            automatic=auto_subs,
            availability=sub_availability,
        ),
    )
