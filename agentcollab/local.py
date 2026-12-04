"""What a laptop answers by itself: its agent's safe requests (a command that only reads, the project's own
checks), by the hub's rules.

The hub hands a laptop what it judges such a request by (the project's protected paths, the agent's own
worktrees, what a person denied the agent from now on) and says which rules it uses. A laptop answers only when
its own rules are those rules, the request is safe by them and no standing denial covers it; what it allowed it
puts on the hub's record afterwards. Everything else is the hub's to answer, as before, and so is every request
whenever the laptop cannot be sure: the hub cannot be reached, the rules differ, the project keeps safe requests
with the hub, or the request names no task. A laptop is never more lenient than the hub.

Why: an agent at work asks about every `ls` and every test run. Each was a round trip to the hub, each a line
of shell in a request body that a host's firewall may turn away, and each stopped while the hub restarted."""

from __future__ import annotations

import atexit
import threading
import time
import weakref

import httpx

from . import permissions
from .sdk import Client, HubBlocked, HubError

TTL = 60.0          # seconds a laptop goes by what the hub last told it (the hub may say less)
EVERY = 2.0         # seconds between reports of what was allowed here (0: only when flush() is called)
KEPT = 400          # lines kept for the hub's record while it cannot be reached; older ones are counted, not kept
_ALL: weakref.WeakSet = weakref.WeakSet()


class Local:
    def __init__(self, client: Client, ttl: float = TTL, every: float = EVERY, clock=time.monotonic):
        self.client, self.ttl, self.every, self.clock = client, ttl, every, clock
        self.rules = permissions.fingerprint()
        self._lock = threading.Lock()
        self._known: dict[int, tuple[float, dict]] = {}             # task -> (until when, what the hub said)
        self._allowed: dict[tuple, int] = {}                        # (room, task, what, why) -> how many times
        self._blocked: dict[tuple, int] = {}
        self._timer: threading.Timer | None = None
        _ALL.add(self)

    # ----- what the hub judges by -----
    def context(self, task_id: int) -> dict | None:
        """What the hub said about this task's requests, asked again when it is older than a minute. None when
        the hub cannot be asked: then nothing is answered here."""
        with self._lock:
            until, ctx = self._known.get(task_id, (0.0, None))
        if ctx is not None and self.clock() < until:
            return ctx
        try:
            ctx = self.client.permission_context(task_id)
        except (HubError, httpx.HTTPError):
            ctx = None
        if not isinstance(ctx, dict) or not isinstance(ctx.get("rules"), str):
            ctx = None          # whatever answered, it was not this: nothing is taken from it
        with self._lock:
            if ctx is None:
                self._known.pop(task_id, None)
            else:
                self._known[task_id] = (self.clock() + min(self.ttl, float(ctx.get("ttl") or self.ttl)), ctx)
        return ctx

    def forget(self, task_id: int | None = None) -> None:
        """A request went to the hub: what a person answers there may hold from now on, so the next request is
        judged by what the hub says then."""
        with self._lock:
            if task_id is None:
                self._known.clear()
            else:
                self._known.pop(task_id, None)

    # ----- the answer -----
    def allows(self, tool: str, data: dict, task_id: int | None, here: str = "", own: bool | None = None,
               resets: bool = False) -> str | None:
        """Why this request may run without asking the hub; None when the hub is to be asked (which says nothing
        about whether it would be allowed). `here`: the folder the agent's CLI was started in; `own`: its worker
        says that folder is the agent's own to change; `resets`: the CLI returns there after a line that left
        it."""
        if task_id is None or not self.rules:
            return None
        ctx = self.context(task_id)
        if not ctx or ctx.get("local") is not True or ctx.get("rules") != self.rules:
            return None
        try:
            protected = tuple(str(x) for x in ctx.get("protected") or ())
            inside = tuple(str(x) for x in ctx.get("inside") or ())
            denied = [(str(d["tool"]), str(d["pattern"])) for d in ctx.get("denies") or []]
        except (TypeError, KeyError):
            return None         # not what the hub sends: nothing is answered by it
        ground = permissions.ground_of(protected, inside, here, own, resets, ctx.get("run") is True,
                                       str(ctx.get("repo") or ""))
        level, why = permissions.tier(tool, data, ground=ground)
        if level != permissions.SAFE:
            return None
        command = permissions.command_of(data)
        if any(t == tool and permissions.denies(pattern, command) for t, pattern in denied):
            return None         # a person said no to this from now on: the hub tells the agent so
        what = f"{tool}: {permissions.describe(tool, data, inside)}"[:200]
        self._note(self._allowed, (ctx.get("room"), task_id, what, why[:200]))
        return f"allowed on this laptop by the hub's rules: {why}"

    def turned_away(self, tool: str, data: dict, task_id: int | None, room: str | None, error: HubBlocked) -> None:
        """The hub's host answered a request in place of the hub. The hub never saw it, so it is told afterwards:
        its people cannot fix what they do not know of. What is told is which request it was, in a few plain
        words: the request itself is what the host would not pass on."""
        command = permissions.command_of(data)
        if command:
            parts = permissions.split_parts(command)
            first = (parts[0].split() or ["?"])[0][:40] if parts else "?"
            what = (f"{tool}: a line of {len(parts)} command{'' if len(parts) == 1 else 's'} starting with "
                    f"{first} ({len(command)} characters)")
        else:
            what = tool
        why = (f"HTTP {error.status}" + (f", {error.ref}" if error.ref else "")) if error.status else str(error)
        self._note(self._blocked, (room, task_id, what[:200], why[:200]))

    def _note(self, into: dict, key: tuple) -> None:
        with self._lock:
            into[key] = into.get(key, 0) + 1
            if self._timer is None and self.every > 0:
                self._timer = threading.Timer(self.every, self._report)
                self._timer.daemon = True
                self._timer.start()

    # ----- the hub's record -----
    def _report(self) -> None:
        with self._lock:
            self._timer = None
        self.flush()
        with self._lock:
            if (self._allowed or self._blocked) and self._timer is None:    # the hub was away: try again later
                self._timer = threading.Timer(max(self.every, 15.0), self._report)
                self._timer.daemon = True
                self._timer.start()

    def flush(self, patient: bool = True) -> int:
        """Send what was answered here to the hub's record. Returns how many answers reached it. What cannot be
        sent while the hub is away is kept for the next try."""
        with self._lock:
            allowed, self._allowed = self._allowed, {}
            blocked, self._blocked = self._blocked, {}
        groups: dict[tuple, tuple[list, list]] = {}
        for kind, lines in enumerate((allowed, blocked)):
            for key, n in lines.items():
                groups.setdefault(key[:2], ([], []))[kind].append((key, n))
        sent = 0
        for (room, task_id), (ok, no) in groups.items():
            for i in range(0, max(len(ok), len(no)), 50):
                some, none = ok[i:i + 50], no[i:i + 50]
                try:
                    self.client.permission_log(room, task_id, *([{"what": k[2], "why": k[3], "n": n} for k, n in x]
                                                                 for x in (some, none)), patient=patient)
                    sent += sum(n for _, n in (*some, *none))
                except (HubError, httpx.HTTPError, OSError) as e:
                    if isinstance(e, HubBlocked) or (str(e)[:3].isdigit() and str(e)[0] == "4"):
                        continue    # the host, or the hub, refused this very report: sending it again changes nothing
                    self._keep(self._allowed, some)     # the hub is away: a record late is not one lost
                    self._keep(self._blocked, none)
        return sent

    def _keep(self, into: dict, lines: list) -> None:
        with self._lock:        # counted with whatever was answered meanwhile
            for key, n in lines:
                into[key] = into.get(key, 0) + n
            while len(into) > KEPT:
                into.pop(next(iter(into)))


def flush_all() -> None:
    """Before the program ends: one quick try for whatever is not on the hub's record yet."""
    for loc in list(_ALL):
        loc.flush(patient=False)


atexit.register(flush_all)
