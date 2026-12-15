"""Robots rules and request pacing shared by the worker's public fetchers."""

from __future__ import annotations

import asyncio
import math
import re
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from string import ascii_letters, digits
from urllib.parse import quote
from weakref import WeakKeyDictionary, WeakValueDictionary

import httpx

BOT_NAME = "MARA"
USER_AGENT = f"{BOT_NAME}/1.0 (Multi-Agent Research Assistant)"
_MIN_INTERVAL = 0.5
_CACHE_SECONDS = 3600
_MAX_CACHED_ORIGINS = 1024
_URI_ESCAPE = re.compile(r"%[0-9a-fA-F]{2}|[^\x00-\x7f]")
_UNRESERVED = frozenset(ascii_letters + digits + "-._~")


def _normalized_path(path: str) -> str:
    def normalize(match: re.Match[str]) -> str:
        token = match[0]
        if not token.startswith("%"):
            return quote(token, safe="")
        char = chr(int(token[1:], 16))
        return char if char in _UNRESERVED else token.upper()

    return _URI_ESCAPE.sub(normalize, path)


def _matches(path: str, pattern: str) -> bool:
    anchored = pattern.endswith("$")
    first, *rest = pattern.removesuffix("$").split("*")
    if not rest:
        return path == first if anchored else path.startswith(first)
    if not path.startswith(first):
        return False
    position = len(first)
    for part in rest[:-1]:
        index = path.find(part, position)
        if index < 0:
            return False
        position = index + len(part)
    if anchored:
        return path.endswith(rest[-1]) and len(path) - len(rest[-1]) >= position
    return path.find(rest[-1], position) >= 0


@dataclass(frozen=True)
class RobotsRules:
    rules: tuple[tuple[str, bool], ...] = ()
    crawl_delay: float = 0.0

    def allows(self, url: httpx.URL) -> bool:
        if url.path == "/robots.txt":
            return True
        path = _normalized_path(url.raw_path.decode("ascii"))
        best = (-1, True)
        for pattern, allow in self.rules:
            if _matches(path, pattern):
                length = len(pattern.removesuffix("$").replace("*", ""))
                best = max(best, (length, allow))
        return best[1]


def parse_robots(text: str) -> RobotsRules:
    groups: list[tuple[set[str], RobotsRules]] = []
    agents: set[str] = set()
    rules: list[tuple[str, bool]] = []
    delay = 0.0
    has_directive = False
    for line in text.splitlines():
        key, _, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent" and value:
            if has_directive:
                groups.append((agents, RobotsRules(tuple(rules), delay)))
                agents, rules, delay, has_directive = set(), [], 0.0, False
            agents.add(value.lower())
        elif agents and key in {"allow", "disallow", "crawl-delay"}:
            has_directive = True
            if key == "crawl-delay":
                try:
                    seconds = float(value)
                except ValueError:
                    continue
                if math.isfinite(seconds) and seconds >= 0:
                    delay = max(delay, seconds)
            elif value.startswith("/"):
                rules.append((_normalized_path(value), key == "allow"))
    if agents:
        groups.append((agents, RobotsRules(tuple(rules), delay)))
    selected = [rule for names, rule in groups if BOT_NAME.lower() in names]
    if not selected:
        selected = [rule for names, rule in groups if "*" in names]
    return RobotsRules(
        tuple(item for group in selected for item in group.rules),
        max((group.crawl_delay for group in selected), default=0.0),
    )


class CrawlPolicy:
    def __init__(self) -> None:
        self._robots: OrderedDict[str, tuple[float, RobotsRules]] = OrderedDict()
        self._pending: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._gates: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._last_request: OrderedDict[str, float] = OrderedDict()

    async def rules_for(
        self, url: httpx.URL, load: Callable[[httpx.URL], Awaitable[RobotsRules]]
    ) -> RobotsRules:
        robots_url = url.copy_with(path="/robots.txt", query=None)
        key = str(robots_url)
        clock = asyncio.get_running_loop().time
        lock = self._pending.setdefault(key, asyncio.Lock())
        async with lock:
            entry = self._robots.get(key)
            if entry is not None and entry[0] > clock():
                self._robots.move_to_end(key)
                return entry[1]
            rules = await load(robots_url)
            self._robots[key] = (clock() + _CACHE_SECONDS, rules)
            self._robots.move_to_end(key)
            if len(self._robots) > _MAX_CACHED_ORIGINS:
                self._robots.popitem(last=False)
            return rules

    async def wait_turn(self, url: httpx.URL, crawl_delay: float = 0.0) -> None:
        clock = asyncio.get_running_loop().time
        host = url.raw_host.decode("ascii").lower().rstrip(".")
        interval = max(_MIN_INTERVAL, crawl_delay)
        gate = self._gates.setdefault(host, asyncio.Lock())
        async with gate:
            due = self._last_request.get(host, -math.inf) + interval
            while (wait := due - clock()) > 0:  # noqa: ASYNC110 - timer callbacks can wake early
                await asyncio.sleep(wait)
            now = clock()
            self._last_request[host] = now
            self._last_request.move_to_end(host)
            while next(iter(self._last_request.values())) < now - _CACHE_SECONDS:
                self._last_request.popitem(last=False)


_POLICIES: WeakKeyDictionary[asyncio.AbstractEventLoop, CrawlPolicy] = WeakKeyDictionary()


def crawl_policy() -> CrawlPolicy:
    loop = asyncio.get_running_loop()
    if loop not in _POLICIES:
        _POLICIES[loop] = CrawlPolicy()
    return _POLICIES[loop]
