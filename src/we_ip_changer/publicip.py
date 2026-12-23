"""Ask independent services for our public IPv4 and require several to agree."""

import re
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from we_ip_changer.wan import clean_ipv4


@dataclass(frozen=True)
class PublicIP:
    ip: str | None  # None unless enough sources agree
    warp: bool = False
    answers: dict = field(default_factory=dict)

    @property
    def online(self):
        return any(self.answers.values()) or bool(self.ip)


def fetch(url, timeout):
    """Body of `url`, or None. Proxies are ignored so we see the real line."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.read(4096).decode("ascii", "ignore")
    except Exception:  # a source that fails in any way just loses its vote
        return None


def _address(body):
    """Accepts a bare address or Cloudflare's `ip=...` trace format."""
    trace = re.search(r"^ip=(\S+)", body or "", re.M)
    return clean_ipv4(trace.group(1) if trace else body)


def lookup(sources, votes, timeout, fetcher=fetch):
    with ThreadPoolExecutor(len(sources)) as pool:
        bodies = list(pool.map(lambda url: fetcher(url, timeout), sources))
    answers = dict(zip(sources, map(_address, bodies), strict=True))
    warp = any(re.search(r"^warp=(on|plus)", body or "", re.M) for body in bodies)
    top = Counter(a for a in answers.values() if a).most_common(1)
    return PublicIP(top[0][0] if top and top[0][1] >= votes else None, warp, answers)
