from __future__ import annotations

import re

from playwright.async_api import Page

from ..base import ChallengeDetectorPlugin
from ..models import ChallengeContext, ChallengeDetectionResult

_AMAZON_URL_RE = re.compile(r"(/checkpoint|/errors/validateCaptcha|/ap/cvf)", re.I)
_AMAZON_SELECTORS = (
    "form#checkpointForm",
    "form[action*='/checkpoint']",
    "input#continueCheck",
    "input[name='continueCheck']",
)


class AmazonCheckpointPlugin(ChallengeDetectorPlugin):
    name = "amazon_checkpoint"
    priority = 10  # 站点专用插件优先
    domains = ("amazon.com", "amazon.co.jp", "amazon.de", "amazon.co.uk")
    threshold = 60
    short_circuit = True

    async def detect(self, page: Page, ctx: ChallengeContext) -> ChallengeDetectionResult:
        score = 0
        reasons: list[str] = []

        if _AMAZON_URL_RE.search(ctx.page_url):
            score += 65
            reasons.append("amazon_checkpoint_url")

        hit = await page.evaluate(
            """(sels) => sels.find((s) => Boolean(document.querySelector(s))) || null""",
            list(_AMAZON_SELECTORS),
        )
        if hit:
            score += 90
            reasons.append(f"dom:{hit}")

        return ChallengeDetectionResult(
            detected=score >= self.threshold,
            score=score,
            threshold=self.threshold,
            provider=self.name,
            reasons=reasons,
            url=ctx.page_url,
        )
