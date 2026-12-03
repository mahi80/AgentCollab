"""The daemon: on the machine that has the code and the agent CLIs, it keeps running the workers the hub asks
for (its owner's Start and Stop in the web UI, or the hub's own staffing of a project within the limit a lead
set and the number this laptop's owner accepts), starts one again that died, and tells the hub how each is
doing and which CLIs this machine has.

It reports with the laptop's own token (which can do nothing else) or with its owner's. How many agents the hub
may start here by itself is the owner's to say: `--accept N`, none unless said.

It starts nothing but `agentcollab worker` (and, for an architect that supervises, `agentcollab orchestrate`)
with a preset from a fixed list, in a clone it was pointed at when it was started. The hub names an agent and a
preset; it cannot hand this machine a command or a path.

Started with `--self-update` it also keeps this laptop on the hub's version (selfupdate.py): the hub says a
version number and nothing more, and where that version comes from is the place this AgentCollab was installed
from. It installs it when none of this laptop's agents is working, goes on reporting while it does, and starts
itself again; a version that does not work here is put back."""

from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess  # nosec B404 - starts this package's own worker, by a fixed argument list
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, selfupdate, winproc
from .sdk import Client, HubError
from .selfupdate import UpdateError
from .winproc import NO_WINDOW, console_python
from .worker import PRESETS

LOG = logging.getLogger(__name__)
KNOWN = ("claude", "qwen", "codex", "gemini", "opencode", "copilot", "qoder")   # what a hub may ask for
STEADY = 60          # a worker that ran this long was running, not failing to start
LONGEST_WAIT = 300   # between two attempts to start a worker that keeps dying


@dataclass
class Running:
    agent: str
    workspace: str
    want: tuple                     # (preset, parallel, ask_permission): a change restarts the worker
    command: str = "worker"         # or "orchestrate": the supervisor beside an architect's worker
    proc: subprocess.Popen | None = None
    since: float = 0.0
    restarts: int = 0               # in a row, without a steady run in between
    error: str = ""
    next_try: float = 0.0
    state: str = "starting"


@dataclass
class Daemon:
    client: Client                  # this laptop's own token, or its owner's
    repos: dict[str, str]           # project -> its main clone on this machine
    name: str = field(default_factory=lambda: socket.gethostname().split(".")[0] or "machine")
    accept: int = 0                 # how many agents the hub may start here by itself; the owner says
    accept_in: tuple = ()           # ... in these projects (none named: every project there is a clone of)
    log_dir: Path = field(default_factory=lambda: Path.home() / ".agentcollab" / "daemon")
    clock: object = time.monotonic
    log: object = print
    self_update: bool = False       # the owner's to say: keep this laptop on the hub's version (selfupdate.py)
    updater: selfupdate.Updater | None = None
    aside: bool = True              # what takes long (asking the source, installing) runs beside the rounds

    def __post_init__(self) -> None:
        self.job = winproc.job()            # Windows: what this daemon starts ends when it does
        self.running: dict[tuple, Running] = {}     # (agent, project); a supervisor: (agent, project, "orchestrate")
        self.tokens: dict[str, str] = {}
        self.notes: dict[str, dict] = {}        # an agent that cannot run here, and why
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.update_note = ""                   # what this laptop last did, or could not do, about its version
        self.update_news = False                # ... and the project hears it, not only the laptop's owner
        self.handed_over = False                # Windows: another daemon was started to take this one's place
        self._plan: dict | None = None          # the hub's version, found at the source: installed once idle
        self._beside: threading.Thread | None = None    # asking the source, or installing, beside the rounds
        self._installing: dict | None = None    # what is being installed: until it is, nothing is started here
        self._failed: tuple[str, bool] | None = None    # why that did not work, and whether it is news
        self._stuck = False                     # it could not start itself again: left to its owner
        self._next_look, self._wait = 0.0, selfupdate.FIRST_WAIT
        self._asked = ""                        # the hub's version the source was last asked for
        self._looks: list[float] = []           # when the source was asked: a few times an hour at most
        self._watching: dict | None = None      # an update just made, until the laptop has shown it still works
        if self.self_update:
            self.updater = self.updater or selfupdate.Updater()
            state = self.updater.state()
            if state.get("news"):               # what the daemon before this one did: this one still says it
                self.update_note, self.update_news = str(state.get("note") or ""), True
            if state.get("to") == __version__ and not state.get("settled"):
                self._watching = state
            elif state.get("done") and not state.get("settled"):
                # It installed that version and started again, and this is still another one: what this daemon
                # loads is not what pip installs (it was started where a folder named agentcollab lies, or with
                # a PYTHONPATH). Installing it again would end here again, so that version is left alone.
                self.updater.keep(settled=True, bad=sorted({*state.get("bad", []), str(state.get("to"))}))
                self.say_update(f"installed {state.get('to')} and started again, and still runs {__version__}: "
                                f"it loads AgentCollab from {Path(__file__).parent}, which is not where pip "
                                "installs it", news=True)

    # ----- what is started -----
    def argv(self, want: dict, workspace: str, command: str = "worker") -> list[str]:
        argv = [console_python(), "-m", "agentcollab.cli", command, "--preset", want["preset"],
                "--repo", self.repos[workspace], "--workspace", workspace]
        if command != "worker":         # the supervisor reads what the others write; it changes no files
            return argv
        if want["parallel"] > 1:
            argv += ["--parallel", str(want["parallel"])]
        if want["ask_permission"] and want["preset"] == "claude":
            argv.append("--ask-permission")
        return argv

    def clis(self) -> list[str]:
        """The agent CLIs this machine has: what the hub picks from for a worker it places here."""
        return [p for p in KNOWN if shutil.which(PRESETS[p][0])]

    def spawn(self, argv: list[str], env: dict, log_path: Path) -> subprocess.Popen:
        with open(log_path, "ab") as out:       # the child keeps its own handle
            p = subprocess.Popen(argv, env=env, stdout=out, stderr=subprocess.STDOUT,  # noqa: S603 # nosec B603
                                 stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        winproc.join(getattr(self, "job", None), p)
        return p

    def start(self, r: Running, want: dict) -> None:
        if r.agent not in self.tokens:          # its own token for this machine: nobody else holds it
            self.tokens[r.agent] = self.client.machine_agent_token(self.name, r.agent)
        env = {**os.environ, "AGENTCOLLAB_URL": self.client.url, "AGENTCOLLAB_TOKEN": self.tokens[r.agent],
               "AGENTCOLLAB_MACHINE": self.name,    # the laptop's name on the hub, for what the worker reports
               "PYTHONUNBUFFERED": "1"}     # its log is a file: written line by line, readable while it runs
        r.proc = self.spawn(self.argv(want, r.workspace, r.command), env, self.log_path(r))
        r.since, r.state = self.clock(), "running"
        what = "" if r.command == "worker" else " as supervisor"
        self.log(f"[{self.name}] started {r.agent}{what} in {r.workspace} ({want['preset']}), pid {r.proc.pid}")

    def log_path(self, r: Running) -> Path:
        part = "" if r.command == "worker" else f".{r.command}"
        return self.log_dir / f"{r.agent}.{r.workspace}{part}.log"

    def last_lines(self, r: Running, n: int = 400) -> str:
        try:
            return self.log_path(r).read_bytes()[-n:].decode("utf-8", "replace").strip()
        except OSError:
            return ""

    def stop(self, r: Running, why: str = "stopped") -> None:
        if r.proc and r.proc.poll() is None:
            r.proc.terminate()
            try:
                r.proc.wait(10)
            except subprocess.TimeoutExpired:
                r.proc.kill()
            what = "" if r.command == "worker" else " (supervisor)"
            self.log(f"[{self.name}] stopped {r.agent}{what} in {r.workspace}")
        r.proc, r.state = None, why

    # ----- one round: report, learn what is wanted, make it so -----
    def projects_of(self, agent: dict) -> list[str]:
        """The clones here that this agent may work in."""
        return sorted(w for w in self.repos if not agent["workspaces"] or w in agent["workspaces"])

    def reconcile(self, wanted: list[dict], agents: dict[str, dict]) -> None:
        keep: set[tuple[str, str]] = set()
        self.notes = {}
        for want in wanted:
            name = want["agent"]
            if want["desired"] != "run" or name not in agents:
                continue
            projects = self.projects_of(agents[name])
            why = self.cannot(want["preset"], projects)
            if why:
                self.notes[name] = {"state": "cannot run", "error": why}
                continue
            for ws in projects:
                shapes = {(name, ws): (want["preset"], want["parallel"], want["ask_permission"])}
                if want.get("supervise"):       # an architect that also watches the others' work as it is written
                    shapes[(name, ws, "orchestrate")] = (want["preset"],)
                for key, shape in shapes.items():
                    keep.add(key)
                    r = self.running.get(key)
                    if r and r.want != shape:       # asked for differently: start it over as asked
                        self.stop(r)
                        r = None
                    if r is None:
                        r = self.running[key] = Running(name, ws, shape, key[2] if len(key) > 2 else "worker")
                    self.tend(r, want)
        for key in [k for k in self.running if k not in keep]:
            self.stop(self.running.pop(key))

    def cannot(self, preset: str, projects: list[str]) -> str:
        """Why a worker for this CLI cannot be started here; '' when it can."""
        if preset not in KNOWN:
            return f"this daemon does not know the CLI {preset}"
        if not shutil.which(PRESETS[preset][0]):
            return f"`{PRESETS[preset][0]}` is not on this machine's PATH"
        if not projects:
            return f"none of its projects has a clone on this machine (here: {', '.join(sorted(self.repos)) or 'none'})"
        return ""

    def tend(self, r: Running, want: dict) -> None:
        now = self.clock()
        if r.proc is not None and r.proc.poll() is not None:       # it died
            ran = now - r.since
            r.restarts = 1 if ran >= STEADY else r.restarts + 1
            r.error = f"exited with code {r.proc.returncode} after {int(ran)}s: {self.last_lines(r)}"[:600]
            r.proc, r.state = None, "restarting"
            r.next_try = now + min(LONGEST_WAIT, 2 ** r.restarts)
            self.log(f"[{self.name}] {r.agent} in {r.workspace} {r.error.splitlines()[0]}")
            if "replaced by a newer one" in r.error:     # another got it a newer token: this one's is dead now,
                self.tokens.pop(r.agent, None)           # and starting it again with it would fail for ever
        if r.proc is None and now >= r.next_try:
            try:
                self.start(r, want)
            except (HubError, OSError) as e:
                r.restarts += 1
                r.error, r.state = f"could not be started: {e}"[:600], "restarting"
                r.next_try = now + min(LONGEST_WAIT, 2 ** r.restarts)

    def report(self) -> list[dict]:
        said = [{"agent": r.agent, "workspace": r.workspace, "command": r.command, "state": r.state,
                 "restarts": r.restarts,
                 "error": r.error if r.state != "running" or r.restarts else "",
                 "since": time.time() - (self.clock() - r.since) if r.proc else None,
                 "pid": r.proc.pid if r.proc else None} for r in self.running.values()]
        return said + [{"agent": a, "workspace": "", "command": "worker", "restarts": 0, "since": None, "pid": None,
                        **n} for a, n in self.notes.items()]

    def beat(self) -> dict:
        return self.client.machine_heartbeat(self.name, socket.gethostname(), __version__, self.repos, self.report(),
                                             self.clis(), self.accept, list(self.accept_in),
                                             self_update=self.self_update, update=self.update_note,
                                             update_news=self.update_news)

    def step(self) -> float:
        got = self.beat()
        for agent in [a for a in self.tokens if a not in {w["agent"] for w in got["agents"]}]:
            del self.tokens[agent]      # no longer asked for here: if it comes back, it gets a new token
        if not self._installing:        # while this laptop's own files are replaced, nothing is started on them
            self.reconcile(got["agents"], {w["agent"]: w for w in got["agents"]})
        if self.self_update and self.updater:
            self.keep_up(got)
        return float(got.get("interval", 5))

    # ----- its own version: the hub's, when its owner said so -----
    def keep_up(self, got: dict) -> None:
        """One look at this laptop's own version. After an update: does the laptop still work (its live check)?
        Otherwise: is the hub on a newer version, does this laptop's source hold it, and is nobody here working?"""
        up = self.updater
        if self._stuck:
            return
        if self._installing:
            if not (self._beside and self._beside.is_alive()):
                self.installed()
            return
        if self._watching:
            said = up.failed_check(self._watching)
            if said:        # it passed before the update and fails after it: the update is what broke it
                self.undo(f"its live check failed: {said}")
                return
            if up.passed_check(self._watching) or up.clock() - self._watching.get("at", 0) > selfupdate.WATCH:
                up.keep(settled=True)
                self._watching = None
        hub = str(got.get("version") or "")
        if not selfupdate.VERSION.fullmatch(hub) or not selfupdate.newer(hub, __version__):
            self._plan = None
            if self.update_note and not self.update_news:   # it was behind, and is not any more
                self.say_update("")
            return
        if hub in up.state().get("bad", []):
            return          # it did not work here: said when it was put back, and not tried again
        if self._plan and self._plan["to"] == hub:      # found at the source: installed once nobody here works
            if any(w.get("busy") for w in got["agents"]):
                self.say_update(f"is on {__version__}; it installs the hub's {hub} once none of its agents is "
                                "working")
            else:
                self.install(self._plan)
            return
        now = self.clock()
        self._looks = [t for t in self._looks if now - t < 3600]
        if hub != self._asked and len(self._looks) < selfupdate.LOOKS_AN_HOUR:
            # the wait was for another version: this one is asked for at once (a hub that names a new version
            # every minute still gets the source asked a few times an hour, no more)
            self._next_look, self._wait = 0.0, selfupdate.FIRST_WAIT
        if (self._beside and self._beside.is_alive()) or now < self._next_look:
            return
        self._asked = hub
        self._looks.append(now)
        self.beside(self.look, hub)

    def beside(self, fn, *args) -> None:
        """What takes long runs beside the rounds: the laptop goes on reporting, so the hub does not take it
        for one that went away and move its agents elsewhere."""
        if not self.aside:
            fn(*args)
            return
        self._beside = threading.Thread(target=fn, args=args, daemon=True, name="self-update")
        self._beside.start()

    def say_update(self, note: str, news: bool = False) -> None:
        """What this laptop did, or could not do, about its own version: in its log, to the hub (its owner
        reads it under Tokens and laptops), and kept for the daemon that starts next. `news`: the project's
        room hears it too."""
        if (note, news) == (self.update_note, self.update_news):
            return
        if note:
            self.log(f"[{self.name}] {note}")
        self.update_note, self.update_news = note, news
        self.updater.keep(note=note, news=news)

    def look(self, hub: str) -> None:
        try:
            self._plan = self.updater.look(hub, __version__)
            self._wait = selfupdate.FIRST_WAIT
            self.log(f"[{self.name}] {hub} is at its source ({self._plan['sha'][:7]}): it is installed once the "
                     "agents here are idle")
        except UpdateError as e:
            self.cannot_update(f"is on {__version__}, not the hub's {hub}: {e}")
        except Exception as e:      # a look that broke is not asked again every round
            self.cannot_update(f"is on {__version__}, not the hub's {hub}: asking its source failed: {e!r}")

    def cannot_update(self, note: str, news: bool = False) -> None:
        """Say why, and try again later: after a quarter of an hour, then twice as long each time."""
        self._plan = None
        self.say_update(note, news)
        self._next_look = self.clock() + self._wait
        self._wait = min(selfupdate.LONGEST_WAIT, self._wait * 2)

    def install(self, plan: dict) -> None:
        """Nobody here is working: stop the workers (they run the files that are about to be replaced) and
        install. The rounds go on meanwhile; installed() follows when it is done."""
        self._plan = None
        self.log(f"[{self.name}] updating itself from {plan['from']} to {plan['to']} ({plan['sha'][:7]})")
        for r in self.running.values():
            self.stop(r, "updating")
        self._installing, self._failed = plan, ("installing it did not finish", False)
        self.beside(self._apply, plan)
        if not self.aside:
            self.installed()

    def _apply(self, plan: dict) -> None:
        try:
            self.updater.apply(plan)
            self._failed = None
        except UpdateError as e:
            self._failed = (str(e), isinstance(e, selfupdate.Undone))
        except Exception as e:
            self._failed = (f"is on {plan['from']}, not the hub's {plan['to']}: installing it failed: {e!r}", False)

    def installed(self) -> None:
        plan, self._installing = self._installing, None
        if self._failed:        # the next round starts the workers again, on what is installed
            self.cannot_update(*self._failed)
            return
        self.say_update(f"updated itself from {plan['from']} to {plan['to']}", news=True)
        self.updater.keep(done=True)    # installed and checked: the daemon that starts next should be this version
        try:
            self.restart()
        except UpdateError as e:
            self.stuck(f"installed {plan['to']} and could not start itself again on it ({e}): start its daemon "
                       "again by hand")

    def undo(self, why: str) -> None:
        """The update that was just made is what broke this laptop: put back what ran before it, say so, and
        start again on that."""
        state, self._watching = self._watching, None
        for r in self.running.values():     # they run the files that are about to be replaced
            self.stop(r, "updating")
        done = self.updater.put_back(state, why)
        self.say_update(str(done), news=True)
        if not done.back:
            self._stuck = True              # what is installed is for its owner to sort out
            return
        try:
            self.restart()
        except UpdateError as e:
            self.stuck(f"{done}; it could not start itself again ({e}): start its daemon again by hand")

    def stuck(self, note: str) -> None:
        """What is installed is not what this daemon runs, and it could not start itself again: said, and left
        to its owner. It installs nothing more until it is started again."""
        self._stuck = True
        self.say_update(note, news=True)

    def restart(self) -> None:
        """Start this daemon again the way it was started, on what is installed now. It does not come back
        from this; when the daemon cannot be started again, UpdateError says why and this one goes on."""
        for r in self.running.values():
            self.stop(r, "updating")
        argv = [sys.executable, "-m", "agentcollab.cli", *sys.argv[1:]]
        self.log(f"[{self.name}] starting again on what is installed now")
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.flush()
        if os.name == "nt":
            self.hand_over(argv)        # Windows has no exec
        try:        # the same process: whatever started it (systemd, launchd, WSL's launcher) still holds it
            os.execv(sys.executable, argv)  # noqa: S606 # nosec B606 - this interpreter, this package, the same arguments
        except OSError as e:
            raise UpdateError(f"{sys.executable}: {e.strerror or e}") from e

    def hand_over(self, argv: list[str], takes: float = 8.0) -> None:
        """Start the daemon that takes this one's place, and end. That one waits for this laptop's lock, which
        this one holds until it ends. It is given a moment to show that it starts at all: if it ended in that
        moment, this daemon stays and UpdateError says so."""
        try:    # no handles of this one's: the new daemon writes its own log, as one started at sign-in does
            p = subprocess.Popen(argv, env={**os.environ, "AGENTCOLLAB_DAEMON_TAKEOVER": "1"},  # noqa: S603 # nosec B603
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 close_fds=True,
                                 creationflags=NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        except OSError as e:
            raise UpdateError(f"{argv[0]}: {e.strerror or e}") from e
        try:
            code = p.wait(takes)
        except subprocess.TimeoutExpired:
            self.handed_over = True     # it runs, and reports from here on
            self.log(f"[{self.name}] the new daemon runs (pid {p.pid}), with no window; its log is "
                     f"{self.log_dir / 'daemon.log'}")
            raise SystemExit(0) from None
        raise UpdateError(f"the daemon that was to take over ended at once with code {code}; its log is "
                          f"{self.log_dir / 'daemon.log'}")

    def run(self, once: bool = False) -> None:
        self.log(f"[{self.name}] daemon for {', '.join(f'{w} ({p})' for w, p in sorted(self.repos.items()))} "
                 f"on {self.client.url}; logs in {self.log_dir}")
        try:
            while True:
                try:
                    wait = self.step()
                except (HubError, OSError) as e:        # the hub is away: keep what runs, ask again
                    LOG.debug("round failed: %r", e)
                    wait = 5.0
                except Exception as e:
                    if not self._watching:
                        raise
                    # the version this laptop just installed fails where the one before it ran: back to that
                    self.undo(f"its daemon failed: {e!r}"[:300])
                    wait = 5.0
                if once:
                    return
                time.sleep(wait)
        except KeyboardInterrupt:
            pass
        finally:
            if not once:
                self.shutdown()

    def shutdown(self) -> None:
        for r in self.running.values():
            self.stop(r)
        if self.handed_over:        # the daemon that takes over reports from here on
            return
        try:
            self.beat()
        except (HubError, OSError):
            pass
