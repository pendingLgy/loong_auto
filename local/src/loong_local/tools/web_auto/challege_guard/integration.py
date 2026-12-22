from __future__ import annotations

from collections import deque
from typing import Deque

from playwright.async_api import Page, Response

from .models import ChallengeContext, ChallengeDetectionResult, NetworkSignal
from .registry import ChallengeDetectorRegistry


class HumanChallengeDetectedError(RuntimeError):
    def __init__(self, node_id: str, result: ChallengeDetectionResult) -> None:
        self.node_id = node_id
        self.result = result
        super().__init__(
            f"human_challenge_detected:node={node_id},provider={result.provider},"
            f"score={result.score},url={result.url},reasons={result.reasons}"
        )


class PlaywrightChallengeMonitor:
    """挂在 PlaywrightBrowserSession 上的被动信号采集器。"""

    def __init__(self, registry: ChallengeDetectorRegistry, *, max_records: int = 50) -> None:
        self.registry = registry
        self._responses: Deque[NetworkSignal] = deque(maxlen=max_records)
        self._nav_hits: Deque[str] = deque(maxlen=20)

    def bind(self, page: Page) -> None:
        def _on_response(resp: Response) -> None:
            url = resp.url or ""
            if resp.status in (403, 429, 503) or any(
                k in url.lower() for k in ("checkpoint", "captcha", "challenge", "/ap/cvf")
            ):
                self._responses.append(NetworkSignal(url=url, status=resp.status))

        def _on_frame_nav(frame) -> None:
            url = frame.url or ""
            if any(k in url.lower() for k in ("/checkpoint", "/errors/validatecaptcha", "/ap/cvf", "challenge")):
                self._nav_hits.append(url)

        page.on("response", _on_response)
        page.on("framenavigated", _on_frame_nav)

    def clear(self) -> None:
        self._responses.clear()
        self._nav_hits.clear()

    async def check(self, page: Page, *, threshold: int = 60) -> ChallengeDetectionResult:
        ctx = ChallengeContext(
            page_url=page.url or "",
            frame_urls=[f.url or "" for f in page.frames],
            recent_responses=list(self._responses),
            frame_nav_hits=list(self._nav_hits),
        )
        return await self.registry.detect(page, ctx, global_threshold=threshold)
