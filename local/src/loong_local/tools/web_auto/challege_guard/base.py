from __future__ import annotations

from abc import ABC, abstractmethod
from urllib.parse import urlparse

from playwright.async_api import Page

from .models import ChallengeContext, ChallengeDetectionResult


class ChallengeDetectorPlugin(ABC):
    """可插拔人机验证检测器协议。"""

    name: str = "base"
    priority: int = 100  # 越小越先执行
    domains: tuple[str, ...] = ()  # 空元组表示通用插件；非空表示仅匹配指定域名（支持后缀如 ".amazon.com"）
    threshold: int = 60
    short_circuit: bool = False  # 命中强特征时是否短路直接判定

    def supports(self, url: str) -> bool:
        if not self.domains:
            return True
        host = (urlparse(url).hostname or "").lower()
        if not host:
            return False
        for pattern in self.domains:
            p = pattern.lower()
            if p.startswith(".") and (host == p[1:] or host.endswith(p)):
                return True
            if host == p or host.endswith(f".{p}"):
                return True
        return False

    @abstractmethod
    async def detect(self, page: Page, ctx: ChallengeContext) -> ChallengeDetectionResult:
        raise NotImplementedError
