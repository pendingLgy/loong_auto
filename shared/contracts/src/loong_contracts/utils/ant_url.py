import re
from collections.abc import Iterable
from functools import lru_cache


def _normalize_path(path: str) -> str:
    """规范化请求路径：剥离 query string 并合并多余斜杠（保留根路径 '/'）。"""
    clean_path = path.split("?", 1)[0]
    if clean_path != "/" and "//" in clean_path:
        clean_path = re.sub(r"/+", "/", clean_path)
    return clean_path


def _normalize_pattern(pattern: str) -> str:
    """规范化匹配模式：仅合并多余斜杠，不截断 Ant 通配符 '?'。"""
    if pattern != "/" and "//" in pattern:
        return re.sub(r"/+", "/", pattern)
    return pattern


_UNESCAPED_WILDCARD_RE = re.compile(r"(?<!\\)[*?]")

def has_wildcard(pattern: str) -> bool:
    """判断路径模式是否包含未转义的 Ant 通配符（* 或 ?）。"""
    return _UNESCAPED_WILDCARD_RE.search(pattern) is not None

@lru_cache(maxsize=512)
def compile_ant_pattern(pattern: str) -> re.Pattern[str]:
    """将单个路径模式编译为已缓存的正则表达式对象（无通配符时等价于精确全字匹配）。"""
    normalized = _normalize_pattern(pattern)

    double_star_slash = "__ANT_DOUBLE_STAR_SLASH__"
    double_star = "__ANT_DOUBLE_STAR__"
    single_star = "__ANT_SINGLE_STAR__"
    question = "__ANT_QUESTION__"

    # "**/": 匹配 0 层或多层目录前缀，例如 "/**/foo" 可匹配 "/foo" 或 "/a/b/foo"
    temp = (
        normalized.replace("**/", double_star_slash)
        .replace("**", double_star)
        .replace("*", single_star)
        .replace("?", question)
    )

    escaped = re.escape(temp)

    regex_str = (
        escaped.replace(re.escape(double_star_slash), r"(?:[^/]+/)*")
        .replace(re.escape(double_star), r".*")
        .replace(re.escape(single_star), r"[^/]*")
        .replace(re.escape(question), r"[^/]")
    )

    return re.compile(f"^{regex_str}$")


def compile_ant_patterns(patterns: Iterable[str]) -> tuple[re.Pattern[str], ...]:
    """批量预编译多个路径模式，返回不可变的已编译正则元组。"""
    return tuple(compile_ant_pattern(p) for p in patterns)


class CompiledUrlMatcher:
    """预编译 URL 匹配器：无通配符走精确集合查找，含通配符走预编译正则。"""

    def __init__(self, patterns: Iterable[str]) -> None:
        self.patterns: tuple[str, ...] = tuple(patterns)
        exact_set: set[str] = set()
        wildcard_patterns: list[str] = []

        for raw in self.patterns:
            norm = _normalize_pattern(raw)
            if has_wildcard(norm):
                wildcard_patterns.append(norm)
            else:
                exact_set.add(norm)

        self._exact_paths: frozenset[str] = frozenset(exact_set)
        self._wildcard_patterns: tuple[re.Pattern[str], ...] = compile_ant_patterns(
            wildcard_patterns
        )

    def match(self, path: str) -> bool:
        """判断请求路径是否匹配任一精确规则或通配符规则。"""
        clean_path = _normalize_path(path)
        if clean_path in self._exact_paths:
            return True
        return any(regex.match(clean_path) is not None for regex in self._wildcard_patterns)


def match_ant_path(pattern: str, path: str) -> bool:
    """判断单个模式（无通配符或 Ant 通配符）是否匹配给定 URL 路径。"""
    clean_path = _normalize_path(path)
    norm_pattern = _normalize_path(pattern)
    if not has_wildcard(norm_pattern):
        return clean_path == norm_pattern
    return compile_ant_pattern(norm_pattern).match(clean_path) is not None


def match_any_ant_path(patterns: Iterable[str], path: str) -> bool:
    """判断路径是否命中模式集合中的任意一条（无通配符或 Ant 通配符）。"""
    clean_path = _normalize_path(path)
    for p in patterns:
        norm_p = _normalize_path(p)
        if not has_wildcard(norm_p):
            if clean_path == norm_p:
                return True
        elif compile_ant_pattern(norm_p).match(clean_path) is not None:
            return True
    return False


if __name__ == "__main__":
    matcher = CompiledUrlMatcher([
        "/health",
        "/health/info",
        "/api/v1/auth/login",
        "/api/v?/public/*",
        "/static/**",
        "/users/profile/*",
    ])

    # 精确无通配符路径
    assert "/health" in matcher._exact_paths
    assert matcher.match("/health?from=lb") is True
    assert matcher.match("/health/info") is True
    assert matcher.match("/health/extra") is False
    assert matcher.match("/api/v1/auth/login") is True

    # Ant 通配符路径
    print("exact_paths:", matcher._exact_paths)
    print("has_wildcard:", {p: has_wildcard(p) for p in matcher.patterns})
    print("patterns:", matcher.patterns)
    print("wildcard_patterns:", [p.pattern for p in matcher._wildcard_patterns])
    assert len(matcher._wildcard_patterns) == 3
    assert matcher.match("/api/v1/public/status") is True
    assert matcher.match("/api/v1/public/status/info") is False
    assert matcher.match("/static/app.js") is True
    assert matcher.match("/api/v1/users/profile") is False
    assert matcher.match("/users/profile") is False
    assert matcher.match("/users/profile/info") is True
    assert matcher.match("/users/profile/info?id=1") is True
    assert matcher.match("/users/profile/info/test") is False
