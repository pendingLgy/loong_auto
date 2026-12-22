from __future__ import annotations

import re

from playwright.async_api import Page

from ..base import ChallengeDetectorPlugin
from ..models import ChallengeContext, ChallengeDetectionResult

_WAF_IFRAME_SELECTORS = (
    "iframe[src*='challenges.cloudflare.com']",
    "iframe[src*='turnstile']",
    "iframe[src*='recaptcha']",
    "iframe[src*='hcaptcha']",
    "iframe[src*='awsglobalregion']",
    "iframe[src*='captcha']",
)

_WAF_URL_RE = re.compile(r"(captcha|challenge|turnstile|waf|verify|robot)", re.I)


class CommonWafDetectorPlugin(ChallengeDetectorPlugin):
    name = "common_waf"
    priority = 50
    domains = ()  # 通用插件
    threshold = 60

    async def detect(self, page: Page, ctx: ChallengeContext) -> ChallengeDetectionResult:
        score = 0
        reasons: list[str] = []

        for url in [ctx.page_url, *ctx.frame_urls]:
            if url and _WAF_URL_RE.search(url):
                score += 40
                reasons.append(f"url_match:{url}")
                break

        for frame in page.frames:
            try:
                hit = await frame.evaluate(
                    """(sels) => {
                        for (const s of sels) {
                            const el = document.querySelector(s);
                            if (!el) continue;
                            const r = el.getBoundingClientRect();
                            const st = getComputedStyle(el);
                            if (st.display !== 'none' && st.visibility !== 'hidden' && (r.width > 0 || r.height > 0)) {
                                return s;
                            }
                        }
                        return null;
                    }""",
                    list(_WAF_IFRAME_SELECTORS),
                )
                if hit:
                    score += 70
                    reasons.append(f"iframe:{hit}")
                    break
            except Exception:
                continue

        http_hits = [r for r in ctx.recent_responses if r.status in (403, 429, 503)]
        if http_hits:
            score += min(30, len(http_hits) * 15)
            reasons.append(f"http_status:{http_hits[-1].status}")

        return ChallengeDetectionResult(
            detected=score >= self.threshold,
            score=score,
            threshold=self.threshold,
            provider=self.name,
            reasons=reasons,
            url=ctx.page_url,
        )
