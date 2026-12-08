"""Media Inspector service orchestrating yt-dlp inspection and normalization."""

from embi.config.settings import DownloadConfig
from embi.execution.ytdlp_adapter import YtDlpAdapter
from embi.media.models import NormalizedMedia
from embi.media.normalizer import normalize_extractor_info


class MediaInspector:
    """Inspects media URLs and returns normalized, bounded metadata."""

    def __init__(
        self,
        adapter: YtDlpAdapter | None = None,
        *,
        cookies: str | None = None,
        download_config: DownloadConfig | None = None,
    ) -> None:
        if adapter is not None:
            self.adapter = adapter
        elif download_config is not None:
            self.adapter = YtDlpAdapter(
                cookies=cookies if cookies is not None else download_config.cookies,
                impersonate=download_config.impersonate,
                sleep_requests=download_config.sleep_requests,
            )
        else:
            self.adapter = YtDlpAdapter(cookies=cookies)

    def inspect(self, url: str, *, ignore_cookies: bool = False) -> NormalizedMedia:
        """Inspect a URL without downloading and return normalized metadata."""
        raw_info = (
            self.adapter.inspect(url, ignore_cookies=ignore_cookies)
            if ignore_cookies
            else self.adapter.inspect(url)
        )
        return normalize_extractor_info(raw_info, url=url)
