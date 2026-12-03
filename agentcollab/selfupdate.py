"""A laptop that keeps itself on the hub's version.

Its owner turns this on, on the laptop (`agentcollab daemon --self-update`, `service install --self-update`); the
hub cannot. What the hub contributes is a version number, checked for its form. When that number is newer than
the laptop's own, the daemon asks the place this AgentCollab was installed from (pip remembers it: a git
repository and the commit) what its main branch holds now. If that is exactly the hub's version, and none of
the laptop's agents is working, it is installed, asked whether this laptop's daemon would start on it, and the
daemon starts itself again. A version that does not start is put back at once. So is one with which the
laptop's live check fails when it passed before; neither is tried a second time.

The hub never names a place or a commit to install from. A hub that is wrong, or somebody else's, can at most
ask a laptop to be on a release that the laptop's own source already holds."""

from __future__ import annotations

import importlib.metadata
import json
import os
import re
import shutil
import subprocess  # nosec B404 - git and this interpreter's pip, by fixed argument lists
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .winproc import HIDDEN, console_python

VERSION = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}")     # all a hub may say: a release number
SHA = re.compile(r"[0-9a-f]{40}")
BRANCH = "main"
WATCH = 30 * 60         # seconds after an update in which a failing live check puts the old version back
FIRST_WAIT = 15 * 60    # after an update that could not be made: wait this long, then twice as long, ...
LONGEST_WAIT = 6 * 3600
LOOKS_AN_HOUR = 4       # how often a hub that names one new version after another gets the source asked
# What a live check says when the model behind the CLI was what failed (not signed in, out of quota, overloaded)
# or the hub was away. No version of AgentCollab changes that, so no update is put back for it.
NOT_THE_UPDATE = re.compile(
    r"not logged in|please run /login|not signed in|please sign in|login required|invalid api key|"
    r"authentication_error|oauth token has expired|failed to authenticate|oauth session expired|"
    r"token has been revoked|usage limit|rate.?limit|overloaded|credit balance|quota|api error|"
    r"cannot reach the hub|the hub is restarting or asleep|the hub's host", re.I)


class UpdateError(Exception):
    """Why this laptop is not on the hub's version (yet), in words for its owner."""


class Undone(UpdateError):
    """An update that was taken back, or that should have been and could not be: the project hears of it.
    `back`: what ran before is installed again."""

    def __init__(self, message: str, back: bool):
        super().__init__(message)
        self.back = back


def parts(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version or "")[:3]) or (0,)


def newer(version: str, than: str) -> bool:
    return parts(version) > parts(than)


def plain(url: str) -> str:
    """A repository's address as it may be shown: without a name or a token somebody put in it."""
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.hostname or "", p.path, "", "")) if p.username or p.password else url


def installed_from() -> tuple[str, str]:
    """The git repository this AgentCollab was installed from and the commit, as pip recorded them. Only a
    repository that is reached by https or ssh, or one on this laptop: what is installed with nobody watching
    does not come over a connection anybody on the way could answer."""
    try:
        read = importlib.metadata.distribution("agentcollab").read_text    # as UTF-8: it takes no encoding
        data = json.loads(read("direct_url.json") or "{}")
    except (importlib.metadata.PackageNotFoundError, ValueError):
        data = {}
    vcs = data.get("vcs_info") or {}
    url = str(data.get("url") or "")
    if vcs.get("vcs") != "git":
        raise UpdateError("this AgentCollab was not installed from a git repository (pip install "
                          "\"git+https://github.com/mahi80/AgentCollab@main\"), so it cannot update itself")
    if not url.startswith(("https://", "ssh://", "file://")):
        raise UpdateError(f"this AgentCollab was installed from {plain(url)}, which is not reached by https or "
                          "ssh: it does not update itself from there")
    return url, str(vcs.get("commit_id") or "")


class Updater:
    """The steps of one update, each a program run with a fixed argument list (never a shell).

    `line`: the command line this laptop's daemon was started with (after the program's name); the version
    that was installed is asked whether it would start with it."""

    def __init__(self, home: Path | None = None, run=None, clock=time.time, source=installed_from,
                 line: list[str] | None = None):
        self.home = home or Path.home() / ".agentcollab"
        self.run_program = run or self._run
        self.clock, self.source, self.line = clock, source, line
        self.python = console_python()
        self._writing = threading.Lock()

    @staticmethod
    def _run(argv: list[str], timeout: float = 900, cwd: str | None = None) -> subprocess.CompletedProcess:
        # nobody is there to answer: git must fail on a question, not wait for one
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
        return subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",  # noqa: S603 # nosec B603
                              timeout=timeout, cwd=cwd, env=env, stdin=subprocess.DEVNULL, check=False, **HIDDEN)

    def _do(self, argv: list[str], what: str, timeout: float = 900) -> str:
        # in this laptop's own AgentCollab folder, not wherever the daemon was started: `python -m` looks for
        # modules in the folder it runs in first, and that could be a project's clone
        self.home.mkdir(parents=True, exist_ok=True)
        try:
            p = self.run_program(argv, timeout=timeout, cwd=str(self.home))
        except subprocess.TimeoutExpired as e:
            raise UpdateError(f"{what} did not finish in {int(timeout)} seconds") from e
        except OSError as e:
            raise UpdateError(f"{what}: could not start {argv[0]}: {e.strerror or e}") from e
        if p.returncode != 0:
            # the last line it printed says what went wrong (an error's own line): that first, then the two
            # before it, without the marks Python puts under a line of code
            said = [x.strip() for x in ((p.stdout or "") + "\n" + (p.stderr or "")).splitlines()
                    if x.strip("\t ^~") and not x.startswith("Traceback (most recent call last)")]
            last = said[-1][:200] if said else f"it ended with code {p.returncode}"
            before = " / ".join(x[:120] for x in said[-3:-1])
            raise UpdateError(f"{what} failed: {last}" + (f" ({before})" if before else ""))
        return p.stdout or ""

    # ----- what is remembered between two runs of the daemon -----
    @property
    def path(self) -> Path:
        return self.home / "update.json"

    def state(self) -> dict:
        try:
            got = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            got = {}
        return got if isinstance(got, dict) else {}

    def keep(self, **changes) -> dict:
        with self._writing:     # the daemon's rounds and what it does beside them both write here
            state = {**self.state(), **changes}
            self.home.mkdir(parents=True, exist_ok=True)
            aside = self.path.with_name(f"update.{os.getpid()}.tmp")
            aside.write_text(json.dumps(state, indent=1), encoding="utf-8")
            os.replace(aside, self.path)    # whole or not at all: which versions did not work here is in it
            return state

    # ----- the steps -----
    def head(self, url: str) -> str:
        """The commit the source's main branch is at now."""
        out = self._do(["git", "ls-remote", url, f"refs/heads/{BRANCH}"], f"asking {plain(url)} for its {BRANCH}",
                       timeout=120)
        sha = (out.split() or [""])[0]
        if not SHA.fullmatch(sha):
            raise UpdateError(f"{plain(url)} has no branch {BRANCH}")
        return sha

    def pip(self, *args: str) -> list[str]:
        return [self.python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-input", *args]

    def version_at(self, url: str, sha: str) -> str:
        """The version of AgentCollab at a commit of the source: built aside, so nothing installed is touched
        (and what was built is at hand for the install that follows)."""
        self.home.mkdir(parents=True, exist_ok=True)
        for left in self.home.glob("update-*"):     # one that could not be removed last time (a file was in use)
            shutil.rmtree(left, ignore_errors=True)
        aside = tempfile.mkdtemp(prefix="update-", dir=self.home)
        try:
            self._do(self.pip("--no-deps", "--target", aside, f"git+{url}@{sha}"), "fetching the new version")
            try:
                text = (Path(aside) / "agentcollab" / "__init__.py").read_text(encoding="utf-8")
            except OSError as e:
                raise UpdateError(f"{plain(url)} at {sha[:7]} is not AgentCollab") from e
            found = re.search(r"^__version__\s*=\s*[\"']([^\"']+)[\"']", text, re.M)
            return found.group(1) if found else ""
        finally:
            shutil.rmtree(aside, ignore_errors=True)

    def install(self, url: str, sha: str, again: bool = False) -> None:
        """`again`: put it there whether or not pip takes it to be there already (what ran before, after an
        installation that went wrong); what it depends on stays as it is."""
        how = ("--force-reinstall", "--no-deps") if again else ("--upgrade",)
        self._do(self.pip(*how, f"git+{url}@{sha}"), "installing it")

    def starts(self, what: str = "starting the new version") -> str:
        """The version that is installed now, as a new Python finds it, asked whether this laptop's daemon
        would start on it: the daemon's own command line with `--check`. Every version answers that with all a
        laptop runs loaded and its version last; it starts nothing."""
        line = list(sys.argv[1:] if self.line is None else self.line)
        if "daemon" in line:
            argv = [self.python, "-m", "agentcollab.cli", *line, "--check"]
        else:           # not started as a daemon (a program of somebody's own): can it be loaded, at least
            argv = [self.python, "-c", "import agentcollab.daemon, agentcollab.worker; "
                                       "print(agentcollab.__version__)"]
        return (self._do(argv, what, timeout=180).split() or [""])[-1]

    def look(self, hub_version: str, mine: str) -> dict:
        """Before anything is stopped: is the hub's version what this laptop's source holds? Returns what to
        install ({"url", "sha", "from", "to", "was"}); raises UpdateError with what the owner should know."""
        if not VERSION.fullmatch(hub_version or ""):
            raise UpdateError("the hub did not say a version this laptop can read")
        url, was = self.source()
        sha = self.head(url)
        there = self.version_at(url, sha)
        if there != hub_version:
            raise UpdateError(f"the hub runs {hub_version}, and {plain(url)} holds {there or 'no version'} "
                              f"on {BRANCH}: it waits until they are the same")
        return {"url": url, "sha": sha, "from": mine, "to": hub_version, "was": was}

    def apply(self, plan: dict) -> None:
        """Install what look() found and check that this laptop's daemon starts on it. If it does not, what was
        there before is put back, and Undone says so."""
        self.keep(**{"from": plan["from"], "to": plan["to"], "was": plan["was"], "url": plan["url"],
                     "sha": plan["sha"], "at": self.clock(), "settled": False, "done": False})
        try:
            self.install(plan["url"], plan["sha"])
        except UpdateError as e:
            try:        # the download may have failed with nothing changed, or the installation is half done
                found = self.starts()
            except UpdateError:
                found = ""
            self.keep(settled=True)
            if found == plan["from"]:
                raise UpdateError(f"is on {plan['from']}, not the hub's {plan['to']}: {e}") from e
            raise self.put_back(plan, str(e), blame=False) from e
        try:
            found = self.starts()
        except UpdateError as e:
            raise self.put_back(plan, str(e)) from e
        if found != plan["to"]:
            raise self.put_back(plan, f"what was installed says it is {found or 'nothing'}, not {plan['to']}")

    def put_back(self, plan: dict, why: str, blame: bool = True) -> Undone:
        """Back to what was installed before. `blame`: the new version is what does not work here, so it is not
        tried again. Returns what happened, in words for the laptop's owner (raise it, or say it)."""
        if blame:
            self.keep(bad=sorted({*self.state().get("bad", []), plan["to"]}))
        self.keep(settled=True)
        what = f"{plan['to']} does not work here" if blame else f"installing {plan['to']} did not finish"
        if not SHA.fullmatch(plan.get("was") or ""):
            return Undone(f"{what} ({why}), and what was installed before is not known: install {plan['from']} "
                          "by hand", back=False)
        try:
            self.install(plan["url"], plan["was"], again=True)
            self.starts(f"starting {plan['from']} again")
        except UpdateError as e:
            return Undone(f"{what} ({why}), and {plan['from']} could not be put back ({e}): install it by hand",
                          back=False)
        return Undone(f"went back to {plan['from']}: {what} ({why})", back=True)

    def _checked(self) -> dict:
        try:
            seen = json.loads((self.home / "checked.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return seen if isinstance(seen, dict) else {}

    def failed_check(self, state: dict) -> str:
        """What the laptop's live check said, if it failed with the new version after passing with the old one
        for the same CLI, and not for something no version of AgentCollab decides (the CLI is not signed in,
        its model is out of quota or overloaded, the hub was away): then the update is what broke it.
        '' otherwise."""
        seen = self._checked()
        new, old = f" / agentcollab {state.get('to')}", f" / agentcollab {state.get('from')}"
        for key, got in seen.items():
            if not isinstance(got, dict) or not key.endswith(new) or got.get("ok"):
                continue
            said = str(got.get("said") or "it did not pass")
            before = seen.get(key[:-len(new)] + old)
            if (got.get("at", 0) >= state.get("at", 0) - 5 and isinstance(before, dict) and before.get("ok")
                    and not NOT_THE_UPDATE.search(said)):
                return said[:200]
        return ""

    def passed_check(self, state: dict) -> bool:
        new = f" / agentcollab {state.get('to')}"
        return any(isinstance(got, dict) and key.endswith(new) and got.get("ok")
                   and got.get("at", 0) >= state.get("at", 0) - 5 for key, got in self._checked().items())
