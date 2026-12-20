"""Hosted runners: the daemon, on a server of the platform's, with each worker in a container of its own.

A laptop's daemon starts `agentcollab worker` on the laptop, in its owner's clone, with its owner's CLIs and keys.
A hosted runner does the same for workspaces (hubs at <slug>.<domain>) whose people have no laptop running: the
hub sees one more laptop, `hosted-<host>`, and starts agents on it as on any other. What is different is where a
worker runs and what it is given:

- one container per worker, labelled with its workspace, project and agent, stopped and removed when the worker is;
- the project is cloned inside the container, into a tmpfs: nothing of this server's disk is mounted, no host
  credentials and no Docker socket;
- the container's environment is written out here from nothing: the hub's address, the agent's own token, and
  the hub's model gateway (/llm/...) as each CLI's provider, with that same token as its key. No variable of the
  runner's own environment reaches it, and no real provider key exists on this side at all;
- the container runs as a user without privileges, on a read-only root, with no capabilities, no new privileges,
  and limits on processes, memory and CPU.

    agentcollab runner --config runner.toml

The config names the workspaces this server serves (url, machine_token, accept, accept_in) and the limits every
container gets. Each workspace has its own daemon, in its own thread: one whose hub is away, or whose token was
revoked, goes on failing on its own while the others go on working (deploy/runner/README.md has an example).
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import socket
import stat
import subprocess  # nosec B404 - runs the docker client, by a fixed argument list
import threading
from dataclasses import dataclass, field, fields
from pathlib import Path
from urllib.parse import urlsplit

from . import winproc
from .daemon import KNOWN, Daemon, Running, console_python
from .sdk import Client, HubError
from .winproc import NO_WINDOW
from .worker import PRESETS

LOG = logging.getLogger(__name__)
IMAGE_CLIS = ("claude", "codex", "hermes")      # what deploy/runner/Dockerfile installs
WORK = "/work"                                  # the container's tmpfs: clones, HOME, what the agents build
# The docker client itself needs a few of this server's variables (which daemon, which config); none of them
# reaches a container, whose environment is only the names given with -e.
DOCKER_CLIENT_ENV = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH",
                     "DOCKER_TLS_VERIFY", "SYSTEMROOT", "TEMP", "TMP")
REFRESH = 60        # seconds between two looks at a workspace's projects (one added is served from then on)
NAME_PART = re.compile(r"[^a-zA-Z0-9_.-]+")


class RunnerError(Exception):
    """A config, or a workspace's answer, that this runner cannot work with; says why, never a token."""


@dataclass
class Limits:
    """What every container gets. Docker's own units: memory "4g", cpus "2", tmpfs sizes "512m"."""
    memory: str = "4g"
    cpus: str = "2"
    pids: int = 512
    tmp: str = "512m"
    work: str = "8g"
    user: str = "10001:10001"       # the image's runner user; never root
    network: str = ""               # a Docker network for egress rules (README); "" is Docker's default bridge
    proxy: str = ""                 # http://host:port of an egress proxy that allows only what README lists


@dataclass
class Workspace:
    url: str                        # https://<slug>.<domain>
    machine_token: str = field(repr=False)
    accept: int = 0
    accept_in: tuple = ()
    clone: str = "https://github.com/{repo}.git"     # {repo}: the project's OWNER/REPO; {url}: the hub's address
    name: str = ""                  # the slug: the host's first label unless said
    hermes_model: str = ""          # the model Hermes uses here (default: Nemotron 3 Ultra on OpenRouter)
    hermes_via: str = ""            # "open": the platform's own open-model server; else OpenRouter

    def __post_init__(self) -> None:
        self.url = self.url.rstrip("/")
        parts = urlsplit(self.url)
        if parts.scheme not in ("https", "http") or not parts.hostname:
            raise RunnerError(f"workspace url {self.url!r}: expected https://<slug>.<domain>")
        self.name = self.name or parts.hostname.split(".")[0]
        try:                        # a mistyped placeholder shows now, not when the first worker starts
            self.clone.format(repo="o/r", url=self.url)
        except (KeyError, IndexError, ValueError) as e:
            raise RunnerError(f"workspace {self.url}: clone {self.clone!r} takes {{repo}} and {{url}} only") from e


@dataclass
class Enrol:
    """Where a runner learns its workspaces by itself, instead of a list kept by hand: the platform's
    /runner/enrol, with the key the platform and the runner share. Each workspace that is active and not yet
    served gets a runner token from the platform; a workspace made tomorrow is served from then on."""
    platform: str                   # https://app.<domain>
    key: str = field(repr=False)
    accept: int = 2
    clone: str = "{url}/git/{repo}.git"     # through the hub: no GitHub credential on the runner


@dataclass
class Config:
    workspaces: list[Workspace]
    image: str
    name: str = field(default_factory=lambda: f"hosted-{socket.gethostname().split('.')[0] or 'runner'}")
    clis: tuple = IMAGE_CLIS
    limits: Limits = field(default_factory=Limits)
    log_dir: Path = field(default_factory=lambda: Path.home() / ".agentcollab" / "runner")
    mode: str = "docker"            # "process": no containers (a host that cannot run Docker, as Render)
    work_dir: Path = field(default_factory=lambda: Path.home() / ".agentcollab" / "work")
    enrol: Enrol | None = None


def _toml(path: Path) -> dict:
    try:
        import tomllib
    except ModuleNotFoundError:     # Python 3.10
        try:
            import tomli as tomllib
        except ModuleNotFoundError as e:
            raise RunnerError("reading runner.toml needs Python 3.11 or newer (or `pip install tomli`)") from e
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RunnerError(f"{path}: {e}") from e


def _token(entry: dict, where: str, base: Path) -> str:
    if entry.get("machine_token_file"):
        p = base / os.path.expanduser(entry["machine_token_file"])
        try:
            token = p.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise RunnerError(f"{where}: machine_token_file {p}: {e.strerror or e}") from e
    else:
        token = str(entry.get("machine_token") or "").strip()
    if not token:
        raise RunnerError(f"{where}: no machine_token (or machine_token_file): the laptop token of this runner, "
                          "made in that workspace under Tokens and laptops")
    return token


def _private(path: Path) -> None:
    """A file that holds tokens is its owner's alone, as ssh asks of a key."""
    if os.name == "nt":
        return
    mode = path.stat().st_mode
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise RunnerError(f"{path} holds laptop tokens and others can read it: chmod 600 {path}")


def load_config(path: str | Path) -> Config:
    path = Path(path)
    raw = _toml(path)
    entries = raw.get("workspace") or raw.get("workspaces") or []
    if not isinstance(entries, list) or not entries:
        raise RunnerError(f"{path}: no [[workspace]] to serve")
    if not raw.get("image"):
        raise RunnerError(f"{path}: say which image the workers run in: image = \"...\"")
    if any(e.get("machine_token") for e in entries):
        _private(path)
    known = {f.name for f in fields(Limits)}
    odd = sorted(set(raw.get("limits") or {}) - known)
    if odd:
        raise RunnerError(f"{path}: [limits] has no {odd[0]} (it has: {', '.join(sorted(known))})")
    workspaces, seen = [], set()
    for i, e in enumerate(entries, 1):
        where = f"{path}: workspace {i}"
        if not e.get("url"):
            raise RunnerError(f"{where}: no url")
        ws = Workspace(url=str(e["url"]), machine_token=_token(e, where, path.parent), accept=int(e.get("accept", 0)),
                       accept_in=tuple(e.get("accept_in") or ()), clone=str(e.get("clone") or Workspace.clone),
                       name=str(e.get("name") or ""), hermes_model=str(e.get("hermes_model") or ""),
                       hermes_via=str(e.get("hermes_via") or ""))
        if ws.url in seen:
            raise RunnerError(f"{where}: {ws.url} is listed twice")
        seen.add(ws.url)
        workspaces.append(ws)
    clis = tuple(raw.get("clis") or IMAGE_CLIS)
    unknown = sorted(set(clis) - set(KNOWN))
    if unknown:
        raise RunnerError(f"{path}: clis: {unknown[0]} is not a CLI the hub knows ({', '.join(KNOWN)})")
    cfg = Config(workspaces=workspaces, image=str(raw["image"]), clis=clis,
                 limits=Limits(**(raw.get("limits") or {})))
    if raw.get("name"):
        cfg.name = str(raw["name"])
    if raw.get("log_dir"):
        cfg.log_dir = Path(os.path.expanduser(str(raw["log_dir"])))
    return cfg


def container_env(url: str, token: str, machine: str, proxy: str = "", hermes_model: str = "",
                  hermes_via: str = "") -> dict[str, str]:
    """Everything a hosted worker's container is given. The CLIs reach their models through the hub's gateway,
    which holds the workspace's provider keys and counts what each agent spends; the agent's token is the key."""
    env = {"AGENTCOLLAB_URL": url, "AGENTCOLLAB_TOKEN": token, "AGENTCOLLAB_MACHINE": machine,
           "AGENTCOLLAB_PLATFORM_MODELS": "1", "PYTHONUNBUFFERED": "1",
           "ANTHROPIC_BASE_URL": f"{url}/llm/anthropic", "ANTHROPIC_AUTH_TOKEN": token,
           "OPENAI_BASE_URL": f"{url}/llm/openai/v1", "OPENAI_API_KEY": token,
           "OPENROUTER_BASE_URL": f"{url}/llm/openrouter/v1", "OPENROUTER_API_KEY": token}
    if hermes_model:    # Hermes's model on the gateway (worker.HERMES_MODEL when not said)
        env["AGENTCOLLAB_HERMES_MODEL"] = hermes_model
    if hermes_via == "open":    # the platform's own open-model server rather than OpenRouter
        env["AGENTCOLLAB_HERMES_VIA"] = "open"
    if proxy:       # the proxy's address only; what it lets through is its own config's
        env.update({k: proxy for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy")})
    return env


@dataclass
class HostedDaemon(Daemon):
    """The daemon of one workspace on a hosted runner: what it starts runs in containers (see the module)."""
    image: str = ""
    limits: Limits = field(default_factory=Limits)
    workspace: Workspace | None = None
    image_clis: tuple = IMAGE_CLIS
    docker: str = field(default_factory=lambda: os.environ.get("AGENTCOLLAB_DOCKER", "docker"))

    def __post_init__(self) -> None:
        super().__post_init__()
        self.halt = threading.Event()
        self.containers: set[str] = set()       # started by this daemon and not yet removed
        self.clones: dict[str, str] = {}        # project -> OWNER/REPO
        self._starting: Running | None = None
        self._looked = -REFRESH

    # ----- which projects, which CLIs -----
    def refresh(self, force: bool = False) -> None:
        """The workspace's projects, each served from a clone in its container."""
        now = self.clock()
        if not force and now - self._looked < REFRESH:
            return
        self._looked = now
        # a project with no repository on GitHub (local/<name>: consulting, decks) is the hub's own work
        projects = {p["name"]: p["repo"] for p in self.client.machine_projects(self.name)
                    if p.get("repo") and not p["repo"].startswith("local/")}
        self.clones = projects
        self.repos = {p: f"{WORK}/{p}" for p in projects}

    def clis(self) -> list[str]:
        return [p for p in KNOWN if p in self.image_clis]

    def cannot(self, preset: str, projects: list[str]) -> str:
        if preset not in self.image_clis:
            return f"the hosted runner's image has no {preset} (it has: {', '.join(self.clis())})"
        if not projects:
            return f"none of its projects is served here (here: {', '.join(sorted(self.repos)) or 'none'})"
        return ""

    # ----- what is started -----
    def argv(self, want: dict, workspace: str, command: str = "worker") -> list[str]:
        return ["python", *super().argv(want, workspace, command)[1:]]  # the image's interpreter, not this one's

    def container(self, r: Running) -> str:
        """One name per worker: the one that died is removed before the one in its place starts."""
        part = "" if r.command == "worker" else f"-{r.command}"
        tag = hashlib.sha256(f"{self.workspace.url}|{r.workspace}|{r.agent}|{r.command}".encode()).hexdigest()[:8]
        return NAME_PART.sub("-", f"ac-{self.workspace.name}-{r.workspace}-{r.agent}{part}")[:100] + f"-{tag}"

    def labels(self, r: Running) -> dict[str, str]:
        return {"agentcollab.runner": self.name, "agentcollab.workspace": self.workspace.name,
                "agentcollab.project": r.workspace, "agentcollab.agent": r.agent, "agentcollab.command": r.command}

    def run_argv(self, r: Running, env: dict, argv: list[str]) -> list[str]:
        lim = self.limits
        out = [self.docker, "run", "--name", self.container(r)]
        for k, v in self.labels(r).items():
            out += ["--label", f"{k}={v}"]
        uid, _, gid = lim.user.partition(":")
        out += ["--user", lim.user, "--read-only", "--init",
                "--tmpfs", f"/tmp:rw,nosuid,nodev,noexec,size={lim.tmp}",   # noqa: S108 # nosec B108 - the container's
                "--tmpfs", f"{WORK}:rw,nosuid,nodev,exec,size={lim.work},uid={uid},gid={gid or uid}",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--pids-limit", str(lim.pids), "--memory", lim.memory, "--cpus", lim.cpus]
        if lim.network:
            out += ["--network", lim.network]
        for k in sorted(env):       # by name only: the values reach docker's environment, never its command line
            out += ["-e", k]
        clone = self.workspace.clone.format(repo=self.clones[r.workspace], url=self.workspace.url)
        return [*out, self.image, clone, self.repos[r.workspace], *argv]

    def client_env(self, extra: dict | None = None) -> dict[str, str]:
        return {**{k: os.environ[k] for k in DOCKER_CLIENT_ENV if k in os.environ}, **(extra or {})}

    def start(self, r: Running, want: dict) -> None:
        self._starting = r
        try:
            super().start(r, want)
        finally:
            self._starting = None

    def spawn(self, argv: list[str], env: dict, log_path: Path) -> subprocess.Popen:
        """`docker run`, attached: the docker client is the worker's process here (its exit code, its output in
        the worker's log), and the container ends when the worker is stopped. Of `env` only the agent's token is
        used; the rest is the runner's own environment and stays here."""
        r = self._starting
        name = self.container(r)
        self.remove(name)               # one that died, or that an earlier runner left behind
        box = container_env(self.workspace.url, env["AGENTCOLLAB_TOKEN"], self.name, self.limits.proxy,
                            self.workspace.hermes_model, self.workspace.hermes_via)
        with open(log_path, "ab") as out:
            # pylint: disable-next=consider-using-with  # the worker outlives this call; stop() reaps it
            p = subprocess.Popen(self.run_argv(r, box, argv), env=self.client_env(box),  # noqa: S603 # nosec B603
                                 stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 creationflags=NO_WINDOW)
        self.containers.add(name)
        winproc.join(getattr(self, "job", None), p)
        return p

    def docker_call(self, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
        return subprocess.run([self.docker, *args], env=self.client_env(), capture_output=True,  # noqa: S603 # nosec B603
                              encoding="utf-8", errors="replace", timeout=timeout, check=False,
                              creationflags=NO_WINDOW)

    def remove(self, name: str) -> None:
        """Stop, then remove: what the worker wrote is gone with its tmpfs."""
        try:
            self.docker_call("stop", "--time", "10", name, timeout=40)
            self.docker_call("rm", name)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.log(f"[{self.name}] could not remove the container {name}: {e}")
            return
        self.containers.discard(name)

    def stop(self, r: Running, why: str = "stopped") -> None:
        name = self.container(r)
        if name in self.containers:
            self.remove(name)
            if r.proc:
                try:
                    r.proc.wait(10)
                except subprocess.TimeoutExpired:
                    r.proc.kill()
            what = "" if r.command == "worker" else " (supervisor)"
            self.log(f"[{self.name}] stopped {r.agent}{what} in {self.workspace.name}/{r.workspace}")
        r.proc, r.state = None, why

    def sweep(self) -> None:
        """The containers an earlier run of this runner left behind for this workspace (it was killed)."""
        got = self.docker_call("ps", "-a", "-q", "--filter", f"label=agentcollab.runner={self.name}",
                               "--filter", f"label=agentcollab.workspace={self.workspace.name}")
        for cid in got.stdout.split() if got.returncode == 0 else []:
            self.remove(cid)

    # ----- the rounds -----
    def step(self) -> float:
        self.refresh()
        return super().step()

    def run(self, once: bool = False) -> None:
        self.refresh(force=True)
        self.sweep()
        self.log(f"[{self.name}] serving {self.workspace.url}: {', '.join(sorted(self.repos)) or 'no projects yet'}")
        try:
            while not self.halt.is_set():
                try:
                    wait = self.step()
                except (HubError, OSError) as e:        # the hub is away: keep what runs, ask again
                    LOG.debug("round failed: %r", e)
                    wait = 5.0
                if once:
                    return
                self.halt.wait(wait)
        finally:
            if not once:
                self.shutdown()


@dataclass
class ProcessDaemon(HostedDaemon):
    """A hosted runner's daemon where Docker cannot run (a Render worker): each worker is a process with a folder
    of its own (its HOME and its clone, removed with it) and an environment written from nothing, as a
    container's is. What it lacks is the container's walls: the workers share this host's user, disk and
    network. For a platform in testing; client work wants the Docker runner (deploy/runner/README.md)."""
    work_dir: Path = field(default_factory=lambda: Path.home() / ".agentcollab" / "work")

    def clis(self) -> list[str]:
        return [p for p in super().clis() if shutil.which(PRESETS[p][0])]

    def folder(self, r: Running) -> Path:
        return self.work_dir / self.container(r)

    def argv(self, want: dict, workspace: str, command: str = "worker") -> list[str]:
        argv = Daemon.argv(self, want, workspace, command)
        r = self._starting
        if r is not None and "--repo" in argv:
            argv[argv.index("--repo") + 1] = str(self.folder(r) / workspace)
        return argv

    def spawn(self, argv: list[str], env: dict, log_path: Path) -> subprocess.Popen:
        r = self._starting
        name = self.container(r)
        self.remove(name)
        home = self.folder(r) / "home"
        box = {**container_env(self.workspace.url, env["AGENTCOLLAB_TOKEN"], self.name, self.limits.proxy,
                               self.workspace.hermes_model, self.workspace.hermes_via),
               "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache"),
               "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"), "DISABLE_AUTOUPDATER": "1"}
        clone = self.workspace.clone.format(repo=self.clones[r.workspace], url=self.workspace.url)
        launch = [console_python(), "-m", "agentcollab.hostedrun", clone, str(self.folder(r) / r.workspace), "--",
                  *argv]
        with open(log_path, "ab") as out:
            # pylint: disable-next=consider-using-with  # the worker outlives this call; stop() reaps it
            p = subprocess.Popen(launch, env=box, stdout=out, stderr=subprocess.STDOUT,  # noqa: S603 # nosec B603
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        self.containers.add(name)
        return p

    def remove(self, name: str) -> None:
        """What the worker wrote goes with it: its clone, its HOME, the tokens its git kept."""
        shutil.rmtree(self.work_dir / name, ignore_errors=True)
        self.containers.discard(name)

    def stop(self, r: Running, why: str = "stopped") -> None:
        if r.proc and r.proc.poll() is None:
            r.proc.terminate()
            try:
                r.proc.wait(20)
            except subprocess.TimeoutExpired:
                r.proc.kill()
        name = self.container(r)
        if name in self.containers:
            self.remove(name)
            self.log(f"[{self.name}] stopped {r.agent} in {self.workspace.name}/{r.workspace}")
        r.proc, r.state = None, why

    def sweep(self) -> None:
        """Folders an earlier run left for this workspace (it was killed): their names start with its slug."""
        prefix = NAME_PART.sub("-", f"ac-{self.workspace.name}-")
        for d in self.work_dir.glob(f"{prefix}*") if self.work_dir.exists() else []:
            shutil.rmtree(d, ignore_errors=True)


@dataclass
class Runner:
    """One HostedDaemon per workspace, each in a thread of its own."""
    config: Config
    log: object = print
    client: object = Client
    backoff: float = 5.0

    def __post_init__(self) -> None:
        self.halt = threading.Event()
        self.daemons: dict[str, HostedDaemon] = {}
        self.threads: list[threading.Thread] = []
        self.errors: dict[str, str] = {}

    def daemon_for(self, ws: Workspace) -> HostedDaemon:
        c = self.client(ws.url, ws.machine_token, client="runner")
        here = c.machine_whoami()
        if not here:
            raise RunnerError(f"{ws.url}: machine_token is not a laptop's token (make one for {self.config.name} "
                              "under Tokens and laptops)")
        if here["name"] != self.config.name:
            raise RunnerError(f"{ws.url}: that token is the laptop {here['name']}'s; this runner is "
                              f"{self.config.name} (make a laptop token for {self.config.name}, or set name)")
        cfg = self.config
        if cfg.mode == "process":
            return ProcessDaemon(c, {}, name=cfg.name, accept=ws.accept, accept_in=ws.accept_in,
                                 log_dir=cfg.log_dir / urlsplit(ws.url).hostname, log=self.log, image=cfg.image,
                                 limits=cfg.limits, workspace=ws, image_clis=cfg.clis,
                                 work_dir=cfg.work_dir / urlsplit(ws.url).hostname)
        return HostedDaemon(c, {}, name=cfg.name, accept=ws.accept, accept_in=ws.accept_in,
                            log_dir=cfg.log_dir / urlsplit(ws.url).hostname, log=self.log, image=cfg.image,
                            limits=cfg.limits, workspace=ws, image_clis=cfg.clis)

    def serve(self, ws: Workspace) -> None:
        """One workspace, until the runner stops. What goes wrong here stays here: it is said, and tried again."""
        wait = self.backoff
        while not self.halt.is_set():
            try:
                d = self.daemons[ws.url] = self.daemon_for(ws)
                if self.halt.is_set():
                    return
                d.halt = self.halt
                self.errors.pop(ws.url, None)
                d.run()
                return
            except Exception as e:      # any one workspace's failure: the others go on
                self.errors[ws.url] = str(e)[:400]
                self.log(f"[{self.config.name}] {ws.url}: {str(e)[:400]}; trying again in {int(wait)}s")
                self.halt.wait(wait)
                wait = min(300.0, wait * 2)

    def start(self) -> list[threading.Thread]:
        self.threads = [self.thread(ws) for ws in self.config.workspaces]
        if self.config.enrol:
            t = threading.Thread(target=self.enrolling, name="runner-enrol", daemon=True)
            t.start()
            self.threads.append(t)
        return self.threads

    def thread(self, ws: Workspace) -> threading.Thread:
        t = threading.Thread(target=self.serve, args=(ws,), name=f"runner-{ws.name}", daemon=True)
        t.start()
        return t

    def enrol_once(self, post=None) -> list[Workspace]:
        """Ask the platform for the workspaces this runner does not serve yet, each with a runner token."""
        import httpx
        e = self.config.enrol
        known = sorted({ws.url for ws in self.config.workspaces})
        post = post or httpx.post
        r = post(f"{e.platform.rstrip('/')}/runner/enrol", json={"name": self.config.name, "known": known},
                 headers={"Authorization": f"Bearer {e.key}"}, timeout=60)
        if r.status_code != 200:
            raise RunnerError(f"{e.platform}/runner/enrol answered {r.status_code}: {r.text[:200]}")
        new = [Workspace(url=w["url"], machine_token=w["token"], accept=int(w.get("accept") or e.accept),
                         clone=e.clone) for w in r.json().get("workspaces", []) if w.get("url") not in known]
        self.config.workspaces.extend(new)
        return new

    def enrolling(self, every: float = 60.0) -> None:
        """New workspaces are served from the round after they are made."""
        while not self.halt.is_set():
            try:
                for ws in self.enrol_once():
                    self.log(f"[{self.config.name}] now serving {ws.url}")
                    self.threads.append(self.thread(ws))
            except Exception as e:  # noqa: BLE001  the platform away: the workspaces served go on
                self.log(f"[{self.config.name}] could not ask the platform for workspaces: {str(e)[:300]}")
            self.halt.wait(every)

    def stop(self) -> None:
        self.halt.set()

    def run(self) -> None:
        """Until SIGTERM or Ctrl-C: then every container is stopped and removed before this returns."""
        import signal
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, lambda *_: self.stop())
        self.start()
        try:
            while not self.halt.is_set() and any(t.is_alive() for t in list(self.threads)):
                self.halt.wait(0.5)
        except KeyboardInterrupt:
            self.stop()
        for t in list(self.threads):
            t.join(60)


def check_docker(docker: str | None = None) -> str:
    """Why this server cannot run hosted workers; '' when it can."""
    docker = docker or os.environ.get("AGENTCOLLAB_DOCKER", "docker")
    if not (Path(docker).exists() or shutil.which(docker)):
        return f"`{docker}` is not on this server's PATH (deploy/runner/README.md)"
    return ""


def config_from_env(env: dict | None = None) -> Config:
    """A runner set up by its environment alone, as on Render: it learns its workspaces from the platform.
    AGENTCOLLAB_RUNNER_PLATFORM (https://app.<domain>) and AGENTCOLLAB_RUNNER_KEY are needed; the rest has
    defaults: AGENTCOLLAB_RUNNER_NAME, _MODE (process), _ACCEPT (2), _CLIS, _WORK, _LOGS, _NETWORK, _PROXY."""
    env = os.environ if env is None else env
    platform, key = env.get("AGENTCOLLAB_RUNNER_PLATFORM", ""), env.get("AGENTCOLLAB_RUNNER_KEY", "")
    if not platform or not key:
        raise RunnerError("set AGENTCOLLAB_RUNNER_PLATFORM (https://app.<domain>) and AGENTCOLLAB_RUNNER_KEY (the "
                          "key the platform has as the same name)")
    mode = env.get("AGENTCOLLAB_RUNNER_MODE", "process")
    if mode not in ("process", "docker"):
        raise RunnerError("AGENTCOLLAB_RUNNER_MODE: process or docker")
    clis = tuple(x.strip() for x in env.get("AGENTCOLLAB_RUNNER_CLIS", ",".join(IMAGE_CLIS)).split(",") if x.strip())
    unknown = sorted(set(clis) - set(KNOWN))
    if unknown:
        raise RunnerError(f"AGENTCOLLAB_RUNNER_CLIS: {unknown[0]} is not a CLI the hub knows ({', '.join(KNOWN)})")
    cfg = Config(workspaces=[], image=env.get("AGENTCOLLAB_RUNNER_IMAGE", "agentcollab-runner:local"), clis=clis,
                 mode=mode, enrol=Enrol(platform=platform, key=key, accept=int(env.get("AGENTCOLLAB_RUNNER_ACCEPT",
                                                                                         "2"))))
    if env.get("AGENTCOLLAB_RUNNER_NAME"):
        cfg.name = env["AGENTCOLLAB_RUNNER_NAME"]
    if env.get("AGENTCOLLAB_RUNNER_WORK"):
        cfg.work_dir = Path(env["AGENTCOLLAB_RUNNER_WORK"])
    if env.get("AGENTCOLLAB_RUNNER_LOGS"):
        cfg.log_dir = Path(env["AGENTCOLLAB_RUNNER_LOGS"])
    # A Docker network for the containers. One runner serves several workspaces, and on Docker's default bridge
    # their containers can reach each other: the AWS runners create one with inter-container traffic off and name it
    # here (audit, 0.82.55)
    if env.get("AGENTCOLLAB_RUNNER_NETWORK"):
        cfg.limits.network = env["AGENTCOLLAB_RUNNER_NETWORK"]
    if env.get("AGENTCOLLAB_RUNNER_PROXY"):
        cfg.limits.proxy = env["AGENTCOLLAB_RUNNER_PROXY"]
    return cfg


def main(config_path: str, log=print) -> None:
    cfg = config_from_env() if config_path == "-" else load_config(config_path)
    why = check_docker() if cfg.mode == "docker" else ""
    if why:
        raise RunnerError(why)
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    with winproc.only_one(cfg.log_dir / "runner.lock") as first:
        if not first:
            raise RunnerError(f"a runner is already running here (its lock: {cfg.log_dir / 'runner.lock'})")
        log(f"[{cfg.name}] hosted runner ({cfg.mode}) for {len(cfg.workspaces)} workspace(s)"
            + (f" and those {cfg.enrol.platform} enrols" if cfg.enrol else "") + f"; logs in {cfg.log_dir}")
        Runner(cfg, log=log).run()
