import ipaddress
import re
from collections.abc import Iterable


_ALLOW_ALL_IP_TOKENS = frozenset({"*", "0.0.0.0/0", "::/0"})
_LOCALHOST_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("127.0.0.1/32"),
    ipaddress.ip_network("::1/128"),
)


def _is_localhost_token(value: str) -> bool:
    return value.strip().lower() == "localhost"


class IpMatcher:
    """预编译 IP 匹配器：支持精确 IP、CIDR 网段、通配符、localhost 与全放行配置。"""

    def __init__(self, patterns: Iterable[str], allow_all: bool = False) -> None:
        self.patterns: tuple[str, ...] = tuple(patterns)
        self.allow_all: bool = allow_all or any(
            p.strip() in _ALLOW_ALL_IP_TOKENS for p in self.patterns
        )

        networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        wildcard_regexes: list[re.Pattern[str]] = []

        if not self.allow_all:
            for raw in self.patterns:
                item = raw.strip()
                if not item:
                    continue

                if _is_localhost_token(item):
                    networks.extend(_LOCALHOST_NETWORKS)
                elif "*" in item or "?" in item:
                    regex_body = (
                        re.escape(item).replace(r"\*", r"[^.]*").replace(r"\?", r"[^.]")
                    )
                    wildcard_regexes.append(re.compile(f"^{regex_body}$"))
                else:
                    networks.append(ipaddress.ip_network(item, strict=False))

        self._networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = tuple(networks)
        self._wildcard_regexes: tuple[re.Pattern[str], ...] = tuple(wildcard_regexes)

    def match(self, ip_str: str | None) -> bool:
        """判断客户端 IP 是否匹配；全放行开启时直接返回 True。"""
        if self.allow_all:
            return True
        if not ip_str:
            return False

        clean_ip = ip_str.strip()
        if _is_localhost_token(clean_ip):
            target_addrs = (ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1"))
            return any(
                addr.version == net.version and addr in net
                for addr in target_addrs
                for net in self._networks
            )

        try:
            addr = ipaddress.ip_address(clean_ip)
        except ValueError:
            return False

        for net in self._networks:
            if addr.version == net.version and addr in net:
                return True

        return any(regex.match(clean_ip) is not None for regex in self._wildcard_regexes)



if __name__ == "__main__":
    # 1. 白名单配置包含 "localhost"（匹配 "localhost"、"127.0.0.1"、"::1"）
    local_matcher = IpMatcher(["localhost", "10.20.0.0/16"])
    assert local_matcher.match("localhost") is True
    assert local_matcher.match("LOCALHOST") is True
    assert local_matcher.match("127.0.0.1") is True
    assert local_matcher.match("::1") is True
    assert local_matcher.match("10.20.1.5") is True
    assert local_matcher.match("192.168.1.10") is False

    # 2. 白名单配置写 "127.0.0.1"，请求来源为 "localhost" 时也能正常匹配
    v4_loopback_matcher = IpMatcher(["127.0.0.1"])
    assert v4_loopback_matcher.match("127.0.0.1") is True
    assert v4_loopback_matcher.match("localhost") is True
    assert v4_loopback_matcher.match("::1") is False

    # 3. 精确 IP + CIDR + 通配符组合
    mixed_matcher = IpMatcher(["127.0.0.1", "10.20.0.0/16", "192.168.1.*"])
    assert mixed_matcher.match("127.0.0.1") is True
    assert mixed_matcher.match("10.20.8.15") is True
    assert mixed_matcher.match("192.168.1.66") is True
    assert mixed_matcher.match("192.168.2.66") is False
    assert mixed_matcher.match("8.8.8.8") is False
    assert mixed_matcher.match("not-an-ip") is False

    # 4. 仅写 "0.0.0.0" 不会全放行其他 IP
    zero_matcher = IpMatcher(["0.0.0.0"])
    assert zero_matcher.match("0.0.0.0") is True
    assert zero_matcher.match("192.168.1.1") is False

    # 5. 全部放行配置
    for m in (
        IpMatcher([], allow_all=True),
        IpMatcher(["0.0.0.0/0", "::/0"]),
        IpMatcher(["*"]),
    ):
        assert m.match("localhost") is True
        assert m.match("8.8.8.8") is True
        assert m.match(None) is True

    print("All localhost and IP matcher assertions passed.")
