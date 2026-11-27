"""Media Inspector service orchestrating yt-dlp inspection and normalization."""

from embi.execution.ytdlp_adapter import YtDlpAdapter
from embi.media.models import NormalizedMedia
from embi.media.normalizer import normalize_extractor_info


class MediaInspector:
    """Inspects media URLs and returns normalized, bounded metadata."""

    def __init__(self, adapter: YtDlpAdapter | None = None) -> None:
        self.adapter = adapter if adapter is not None else YtDlpAdapter()

    def inspect(self, url: str) -> NormalizedMedia:
        """Inspect a URL without downloading and return normalized metadata."""
        raw_info = self.adapter.inspect(url)
        return normalize_extractor_info(raw_info, url=url)
