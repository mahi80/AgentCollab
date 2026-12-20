"""Limits that keep one client from hurting the hub: how much a request may carry, how fast one agent may call,
and how many wrong tokens one address may try. All state is in memory: a restart forgets it."""

from __future__ import annotations

import base64
import binascii
import ipaddress
import math
import time
import zlib
from collections import Counter, deque
from collections.abc import Callable


class Rate:
    """At most `per_minute` calls a minute for each key, with bursts up to that many (a token bucket).
    0 switches it off."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic):
        self.limit, self.clock = max(0, int(per_minute)), clock
        self._left: dict[str, tuple[float, float]] = {}

    def wait(self, key: str) -> float:
        """Count one call. Returns 0 when it may go ahead, otherwise the seconds until the next one may."""
        if not self.limit:
            return 0.0
        now = self.clock()
        left, at = self._left.get(key, (float(self.limit), now))
        left = min(float(self.limit), left + (now - at) * self.limit / 60)
        if left < 1:
            self._left[key] = (left, now)
            return (1 - left) * 60 / self.limit
        self._left[key] = (left - 1, now)
        return 0.0


class Failures:
    """Wrong tokens per address. After `limit` of them within `window` seconds the address is refused, valid
    token or not, until the oldest has aged out: otherwise every further guess would still be checked.
    Loopback is never refused: on one machine every client shares it, and one agent with a stale token must
    not lock the operator out. 0 switches it off."""

    def __init__(self, limit: int, window: float = 300, clock: Callable[[], float] = time.monotonic):
        self.limit, self.window, self.clock = max(0, int(limit)), window, clock
        self._seen: dict[str, deque[float]] = {}

    @staticmethod
    def _exempt(address: str) -> bool:
        try:
            return ipaddress.ip_address(address).is_loopback
        except ValueError:
            return not address          # no address to hold responsible

    def _recent(self, address: str) -> deque[float]:
        seen = self._seen.get(address) or deque()
        while seen and seen[0] <= self.clock() - self.window:
            seen.popleft()
        return seen

    def blocked(self, address: str) -> float:
        """Seconds this address still has to wait; 0 when it may try."""
        if not self.limit or self._exempt(address):
            return 0.0
        seen = self._recent(address)
        if len(seen) < self.limit:
            return 0.0
        return max(0.0, seen[0] + self.window - self.clock())

    def failed(self, address: str) -> bool:
        """Record a wrong token. True when this one reached the limit (worth one line in the audit log)."""
        if not self.limit or self._exempt(address):
            return False
        if len(self._seen) > 10_000:    # forget addresses that have gone quiet
            for quiet in [a for a in self._seen if not self._recent(a)]:
                del self._seen[quiet]
        seen = self._recent(address)
        seen.append(self.clock())
        self._seen[address] = seen
        return len(seen) == self.limit


def retry_after(seconds: float) -> dict[str, str]:
    return {"Retry-After": str(max(1, math.ceil(seconds)))}


class Gate:
    """ASGI middleware: refuses a request body above `max_body` bytes (declared, or counted while it streams in)
    and counts every answer by method and status class for /metrics."""

    def __init__(self, app, max_body: int, counts: Counter, big: dict[str, int] | None = None):
        self.app, self.max_body, self.counts, self.big = app, max_body, counts, big or {}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        method, seen, too_large, answered = scope.get("method", "GET"), 0, False, False
        limit = next((n for prefix, n in self.big.items() if scope.get("path", "").startswith(prefix)), self.max_body)

        async def answer(message):
            nonlocal answered
            if message["type"] == "http.response.start":
                answered = True
                self.counts[("requests", method, f"{message['status'] // 100}xx")] += 1
            await send(message)

        async def refuse():
            self.counts[("refused", "size")] += 1
            body = b'{"detail":"request body too large"}'
            await answer({"type": "http.response.start", "status": 413,
                          "headers": [(b"content-type", b"application/json"),
                                      (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})

        declared = dict(scope.get("headers") or []).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            return await refuse()

        async def counted_receive():
            nonlocal seen, too_large
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body") or b"")
                if seen > limit:              # stop feeding the app: to it, the client has gone away
                    too_large = True
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):      # whatever the app makes of the cut-off body, the answer is 413
            if not too_large:
                await answer(message)
            elif not answered:
                await refuse()

        await self.app(scope, counted_receive, guarded_send)
        if too_large and not answered:
            await refuse()


ENCODED = b"x-agentcollab-body"


class Unwrap:
    """ASGI middleware: a JSON body an agent sent as base64, or gzipped and then base64 (header
    `X-AgentCollab-Body: base64` or `gzip+base64`), is read as the JSON it carries. A firewall in front of the hub
    can take what a report quotes (commands, queries, paths) for an attack and answer 403 in the hub's place:
    #183's report was lost that way, base64 and all (a filter may decode base64). The agent sends it once more
    gzipped and encoded, which a filter does not unpack, and the hub reads it as if it had come plain."""

    def __init__(self, app, max_body: int = 64 * 1024 * 1024):
        self.app, self.max_body = app, max_body     # what it may unpack to: the size gate saw only the packed body

    async def __call__(self, scope, receive, send):
        how = dict(scope.get("headers") or []).get(ENCODED, b"").lower() if scope["type"] == "http" else b""
        if how not in (b"base64", b"gzip+base64"):
            return await self.app(scope, receive, send)
        chunks = []
        while True:
            m = await receive()
            if m["type"] != "http.request":
                break
            chunks.append(m.get("body", b""))
            if not m.get("more_body"):
                break
        try:
            body = base64.b64decode(b"".join(chunks), validate=True)
            if how == b"gzip+base64":
                # Unpacked a piece at a time and never past the size the hub takes a body at: 25 MB of gzipped
                # zeros unpack to some 25 GB, and this runs before any token is looked at (audit, 0.82.55)
                unzip = zlib.decompressobj(16 + zlib.MAX_WBITS)
                body = unzip.decompress(body, self.max_body + 1)
                if len(body) > self.max_body or unzip.unconsumed_tail:
                    msg = b'{"detail":"the body unpacks to more than the hub takes"}'
                    head = [(b"content-type", b"application/json"), (b"content-length", str(len(msg)).encode())]
                    await send({"type": "http.response.start", "status": 413, "headers": head})
                    return await send({"type": "http.response.body", "body": msg})
                if not unzip.eof:
                    raise ValueError("cut short")
        except (binascii.Error, ValueError, OSError, EOFError, zlib.error):
            msg = b'{"detail":"the body is not what its X-AgentCollab-Body header says"}'
            head = [(b"content-type", b"application/json"), (b"content-length", str(len(msg)).encode())]
            await send({"type": "http.response.start", "status": 400, "headers": head})
            return await send({"type": "http.response.body", "body": msg})
        headers = [(k, v) for k, v in scope["headers"] if k not in (ENCODED, b"content-type", b"content-length")]
        headers += [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        sent = False

        async def plain():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app({**scope, "headers": headers}, plain, send)


class Framed:
    """ASGI middleware: every page may be shown in a frame only by a page of its own address (the diagram frame
    is one), never by another site, which could lay it under a page of its own and have a person click Approve
    unseen (clickjacking; audit, 0.82.55). Also: a file is never read as another type than it says, and other
    sites are told no more than the address a link came from."""

    HEADERS = ((b"x-frame-options", b"SAMEORIGIN"), (b"x-content-type-options", b"nosniff"),
               (b"referrer-policy", b"strict-origin-when-cross-origin"))

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def sending(message):
            if message["type"] == "http.response.start":
                head = list(message.get("headers") or [])
                have = {k.lower() for k, _ in head}
                head += [(k, v) for k, v in self.HEADERS if k not in have]
                head.append((b"content-security-policy", b"frame-ancestors 'self'"))   # beside a page's own
                message = {**message, "headers": head}
            await send(message)
        await self.app(scope, receive, sending)
