from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class NetworkSignal:
    url: str
    status: int
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class ChallengeContext:
    page_url: str
    frame_urls: list[str] = field(default_factory=list)
    recent_responses: list[NetworkSignal] = field(default_factory=list)
    frame_nav_hits: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ChallengeDetectionResult:
    detected: bool
    score: int = 0
    threshold: int = 60
    provider: str = "none"
    reasons: list[str] = field(default_factory=list)
    url: str = ""
