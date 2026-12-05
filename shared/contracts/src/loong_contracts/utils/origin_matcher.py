import re
from collections.abc import Iterable


_ALLOW_ALL_ORIGIN_TOKENS = frozenset({"*"})


def _normalize_origin(origin: str) -> str:
    """规范化 Origin：去空白、去末尾斜杠、协议与主机部分小写。"""
    cleaned = origin.strip().rstrip("/")
    if "://" not in cleaned:
        return cleaned.lower()

    scheme, rest = cleaned.split("://", 1)
    # 剥离可能误填的路径部分，保留 host[:port]
    host_port = rest.split("/", 1)[0]
    return f"{scheme.lower()}://{host_port.lower()}"


def _compile_origin_pattern(pattern: str) -> re.Pattern[str]:
    """将含 '*' 或 '?' 的 Origin 规则预编译为正则（'*' 匹配任意字符，含子域名/端口）。"""
    star_token = "__ORIGIN_STAR__"
    question_token = "__ORIGIN_QUESTION__"

    temp = pattern.replace("*", star_token).replace("?", question_token)
    escaped = re.escape(temp)
    regex_body = (
        escaped.replace(re.escape(star_token), r".*")
        .replace(re.escape(question_token), r".")
    )
    return re.compile(f"^{regex_body}$")


class OriginMatcher:
    """预编译 Origin 匹配器：支持精确 Origin、通配符模式与全放行配置。"""

    def __init__(self, patterns: Iterable[str], allow_all: bool = False) -> None:
        self.patterns: tuple[str, ...] = tuple(patterns)
        self.allow_all: bool = allow_all or any(
            p.strip() in _ALLOW_ALL_ORIGIN_TOKENS for p in self.patterns
        )

        exact_set: set[str] = set()
        wildcard_regexes: list[re.Pattern[str]] = []

        if not self.allow_all:
            for raw in self.patterns:
                item = _normalize_origin(raw)
                if not item:
                    continue

                if "*" in item or "?" in item:
                    wildcard_regexes.append(_compile_origin_pattern(item))
                else:
                    exact_set.add(item)

        self._exact_origins: frozenset[str] = frozenset(exact_set)
        self._wildcard_regexes: tuple[re.Pattern[str], ...] = tuple(wildcard_regexes)

    def match(self, origin: str | None) -> bool:
        """判断请求 Origin 是否匹配；全放行开启时直接返回 True。"""
        if self.allow_all:
            return True
        if not origin:
            return False

        norm = _normalize_origin(origin)
        if not norm:
            return False

        if norm in self._exact_origins:
            return True

        return any(regex.match(norm) is not None for regex in self._wildcard_regexes)



if __name__ == "__main__":
    # 1. 精确 Origin + 尾部斜杠/大小写规范化 + 子域通配符
    matcher = OriginMatcher([
        "https://app.loong-cloud.example.com/",
        "http://localhost:5173",
        "https://*.staging.example.com",
    ])
    assert matcher.match("https://app.loong-cloud.example.com") is True
    assert matcher.match("https://app.loong-cloud.example.com/") is True
    assert matcher.match("HTTPS://APP.LOONG-CLOUD.EXAMPLE.COM") is True
    assert matcher.match("http://localhost:5173") is True
    assert matcher.match("http://localhost:3000") is False
    assert matcher.match("https://web.staging.example.com") is True
    assert matcher.match("https://evil.example.com") is False
    assert matcher.match(None) is False

    # 2. 全部放行配置
    for m in (
        OriginMatcher([], allow_all=True),
        OriginMatcher(["*"]),
    ):
        assert m.match("https://any-site.example.com") is True
        assert m.match(None) is True

    print("All OriginMatcher assertions passed.")
