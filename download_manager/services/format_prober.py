from __future__ import annotations

import logging
from typing import Any, cast

from ..protocols import FormatProbeResult, FormatProberProtocol

logger = logging.getLogger(__name__)


class FormatProber(FormatProberProtocol):
    def __init__(self, media_extractor: Any):
        self._extractor = media_extractor

    async def probe(self, url: str) -> FormatProbeResult:
        return cast(FormatProbeResult, await self._extractor.probe_formats(url))
