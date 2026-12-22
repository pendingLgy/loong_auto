from __future__ import annotations

from typing import Iterable

from playwright.async_api import Page

from .base import ChallengeDetectorPlugin
from .models import ChallengeContext, ChallengeDetectionResult


class ChallengeDetectorRegistry:
    """管理插件注册、按域名路由与多插件打分聚合。

     registry = ChallengeDetectorRegistry([
        AmazonCheckpointPlugin(),
        CommonWafDetectorPlugin(),
        DeclarativeRulePlugin(
            SiteChallengeProfile(
                name="custom_portal_guard",
                domains=("example-portal.com",),
                url_patterns=(r"/security-check",),
                selectors=("#sec-challenge-modal",),
                short_circuit=True,
            )
        ),
    ])

    # 运行期动态替换/新增某站点插件（无需改 FlowExecutionEngine）
    registry.register(MyCustomSitePlugin(), replace=True)

    """

    def __init__(self, plugins: Iterable[ChallengeDetectorPlugin] | None = None) -> None:
        self._plugins: dict[str, ChallengeDetectorPlugin] = {}
        if plugins:
            for p in plugins:
                self.register(p)

    def register(self, plugin: ChallengeDetectorPlugin, *, replace: bool = True) -> None:
        if not replace and plugin.name in self._plugins:
            raise ValueError(f"detector plugin already registered: {plugin.name}")
        self._plugins[plugin.name] = plugin

    def unregister(self, name: str) -> None:
        self._plugins.pop(name, None)

    def resolve_plugins(self, url: str, *, include_names: list[str] | None = None) -> list[ChallengeDetectorPlugin]:
        selected: list[ChallengeDetectorPlugin] = []
        for plugin in self._plugins.values():
            if include_names is not None and plugin.name not in include_names:
                continue
            if plugin.supports(url):
                selected.append(plugin)
        selected.sort(key=lambda p: p.priority)
        return selected

    async def detect(
        self,
        page: Page,
        ctx: ChallengeContext,
        *,
        global_threshold: int = 60,
        include_names: list[str] | None = None,
    ) -> ChallengeDetectionResult:
        plugins = self.resolve_plugins(ctx.page_url, include_names=include_names)
        total_score = 0
        all_reasons: list[str] = []
        matched_providers: list[str] = []

        for plugin in plugins:
            res = await plugin.detect(page, ctx)
            if res.score > 0:
                total_score += res.score
                all_reasons.extend(f"[{plugin.name}]{r}" for r in res.reasons)
            if res.detected:
                matched_providers.append(plugin.name)
                if plugin.short_circuit:
                    return ChallengeDetectionResult(
                        detected=True,
                        score=max(total_score, res.score),
                        threshold=plugin.threshold,
                        provider=",".join(matched_providers),
                        reasons=all_reasons,
                        url=ctx.page_url,
                    )

        return ChallengeDetectionResult(
            detected=total_score >= global_threshold,
            score=total_score,
            threshold=global_threshold,
            provider=",".join(matched_providers) if matched_providers else "none",
            reasons=all_reasons,
            url=ctx.page_url,
        )
