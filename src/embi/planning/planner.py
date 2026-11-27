"""Deterministic download plan builder."""

from embi.config.settings import EmbiConfig
from embi.media.models import NormalizedMedia
from embi.planning.models import DownloadPlan, MediaRequest
from embi.planning.resolver import resolve_plan


def build_download_plan(
    request: MediaRequest,
    media: NormalizedMedia,
    config: EmbiConfig | None = None,
) -> DownloadPlan:
    """Build a deterministic DownloadPlan using the preference resolver."""
    return resolve_plan(request, media, config=config)
