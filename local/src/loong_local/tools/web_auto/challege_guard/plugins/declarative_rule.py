from __future__ import annotations

from dataclasses import dataclass
import re

from playwright.async_api import Page

from ..base import ChallengeDetectorPlugin
from ..models import ChallengeContext, ChallengeDetectionResult


@dataclass(slots=True)
class SiteChallengeProfile:
    name: str
    domains: tuple[str, ...]
    url_patterns: tuple[str, ...] = ()
    selectors: tuple[str, ...] = ()
    text_patterns: tuple[str, ...] = ()
    threshold: int = 60
    priority: int = 20
    short_circuit: bool = False


class DeclarativeRulePlugin(ChallengeDetectorPlugin):
    def __init__(self, profile: SiteChallengeProfile) -> None:
        self.name = profile.name
        self.domains = profile.domains
        self.threshold = profile.threshold
        self.priority = profile.priority
        self.short_circuit = profile.short_circuit
        self._profile = profile
        self._url_res = [re.compile(p, re.I) for p in profile.url_patterns]
        self._text_res = [re.compile(p, re.I) for p in profile.text_patterns]

    async def detect(self, page: Page, ctx: ChallengeContext) -> ChallengeDetectionResult:
        score = 0
        reasons: list[str] = []

        if any(r.search(ctx.page_url) for r in self._url_res):
            score += 60
            reasons.append("profile_url_match")

        if self._profile.selectors:
            hit = await page.evaluate(
                """(sels) => sels.find((s) => Boolean(document.querySelector(s))) || null""",
                list(self._profile.selectors),
            )
            if hit:
                score += 80
                reasons.append(f"profile_selector:{hit}")

        if self._text_res:
            text = await page.evaluate("() => (document.body?.innerText || '').slice(0, 4000)")
            if any(r.search(text) for r in self._text_res):
                score += 35
                reasons.append("profile_text_match")

        return ChallengeDetectionResult(
            detected=score >= self.threshold,
            score=score,
            threshold=self.threshold,
            provider=self.name,
            reasons=reasons,
            url=ctx.page_url,
        )
