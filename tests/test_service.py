"""`agentcollab service`: the daemon starts by itself on macOS, Linux, Windows and WSL, and its token stays in a
file only its owner can read, never in a unit, a plist, a task or a command line."""

import os
import plistlib
import subprocess
import sys
import time
import types

import pytest

from agentcollab import cli, service
from agentcollab.sdk import Client

from .conftest import ADMIN

TOKEN = "ac_m_" + "x" * 40


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(service.Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def no_daemon_of_this_machine_is_touched(monkeypatch, request):
    """`service install` and `service remove` end the daemon that runs on the machine. In these tests that is
    a list a test fills, never the processes of whoever runs them (one test looks at real ones, and says so)."""
    if "real_processes" in request.keywords:
        return None
    running: list[tuple[int, int, list[str]]] = []
    monkeypatch.setattr(service, "_processes", lambda system: list(running))
    return running


@pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX")
def test_the_token_is_kept_where_only_its_owner_reads_it(home):
    path = service.keep_token(TOKEN + "\n")
    assert path == home / ".agentcollab" / "laptop.token"
    assert path.stat().st_mode & 0o777 == 0o600 and service.read_token(path) == TOKEN
    os.chmod(path, 0o644)
    with pytest.raises(SystemExit, match="can be read by others: chmod 600"):
        service.read_token(path)


def test_macos_gets_a_launchd_agent(home):
    said = service.install("https://hub.example", ["--repo", "/code/shop", "--accept", "2"], TOKEN, dry_run=True,
                           system="macos")
    argv = service.daemon_argv("https://hub.example", service.token_path(), ["--repo", "/code/shop"])
    doc = plistlib.loads(service.plist(argv, home / ".agentcollab" / "daemon").encode())
    assert doc["Label"] == "com.agentcollab.daemon" and doc["RunAtLoad"] and doc["KeepAlive"]
    assert doc["EnvironmentVariables"]["PATH"] == os.environ.get("PATH", "")  # Homebrew's and npm's CLIs too
    assert doc["ProgramArguments"] == [sys.executable, "-m", "agentcollab.cli", "--url", "https://hub.example",
                                       "--token-file", str(home / ".agentcollab" / "laptop.token"), "daemon",
                                       "--repo", "/code/shop"]
    assert TOKEN not in service.plist(argv, home)
    where = str(home / "Library" / "LaunchAgents" / "com.agentcollab.daemon.plist")
    assert any(where in s for s in said)


def test_linux_gets_a_systemd_user_service(home):
    said = service.install("https://hub.example", ["--accept", "2"], TOKEN, dry_run=True, system="linux")
    text = service.unit(service.daemon_argv("https://hub.example", service.token_path(), ["--accept", "2"]))
    assert "Restart=always" in text and "WantedBy=default.target" in text and "--token-file" in text
    assert 'Environment="PATH=' in text           # the agent CLIs are found as from the shell it was installed in
    assert TOKEN not in text
    assert any("loginctl enable-linger" in s for s in said)


def test_wsl_gets_a_startup_launcher_that_keeps_wsl_running(home, monkeypatch):
    """A task at sign-in needed an administrator on Mahi's laptop, and Register-ScheduledTask said "Ready" without
    saving it. The Startup folder needs nothing: Windows runs the launcher there at sign-in, with no window."""
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setenv("USER", "mahi")
    monkeypatch.setenv("PATH", "/home/mahi/.local/bin:/usr/bin:/mnt/c/Program Files (x86)/x")  # qodercli: first
    win = home / "mnt" / "c" / "Users" / "msb80"
    monkeypatch.setattr(service, "_windows_dirs", lambda system: (win, win / "Startup"))
    started = []
    monkeypatch.setattr(service, "_start_vbs", lambda vbs, system: started.append(vbs))
    said = service.install("https://hub.example", ["--repo", "/home/mahi/code/cardflow", "--accept", "2"], TOKEN,
                           system="wsl")
    assert not any("stopped the daemon" in line or "still running" in line for line in said)    # none ran
    cmd = (win / ".agentcollab" / "wsl-daemon.cmd").read_text(encoding="utf-8")
    (win / "Startup" / "AgentCollab daemon.vbs").write_text("the Windows daemon's", encoding="utf-8")
    vbs = (win / "Startup" / "AgentCollab WSL daemon.vbs").read_text(encoding="utf-8")
    assert cmd.startswith("@wsl.exe -d Ubuntu -u mahi -- /usr/bin/env PATH=") and "--token-file" in cmd
    assert "PATH=/home/mahi/.local/bin:/usr/bin " in cmd and "Program Files" not in cmd and TOKEN not in cmd
    assert vbs.startswith('CreateObject("WScript.Shell").Run "cmd /c ') and vbs.rstrip().endswith('", 0, False')
    assert started == [win / "Startup" / "AgentCollab WSL daemon.vbs"]             # started now, not at next sign-in
    service.remove(system="wsl")
    assert not (win / "Startup" / "AgentCollab WSL daemon.vbs").exists()
    # the Windows daemon's launcher is its own: installing or removing the WSL one never touched it (both had the
    # same name, so on Mahi's laptop the WSL install replaced the Windows daemon's launcher)
    assert (win / "Startup" / "AgentCollab daemon.vbs").read_text(encoding="utf-8") == "the Windows daemon's"


DAEMON = ["/home/mahi/ac/bin/python", "-m", "agentcollab.cli", "--url", "https://hub.example", "--token-file",
          "/home/mahi/.agentcollab/laptop.token", "daemon", "--repo", "cardflow=/home/mahi/code/cardflow"]


def test_which_command_lines_are_a_daemon():
    yes = [
        DAEMON,
        ["/usr/bin/python3", "/home/mahi/.local/bin/agentcollab", "--url", "https://hub.example", "daemon"],
        ["C:\\Python314\\pythonw.exe", "-m", "agentcollab.cli", "--url", "https://hub.example", "--token-file",
         "C:\\Users\\msb80\\.agentcollab\\laptop.token", "daemon", "--repo", "cardflow=C:\\code\\cardflow"],
        ["C:\\Users\\msb80\\AppData\\Local\\Programs\\Python\\Python314\\Scripts\\agentcollab.exe", "daemon",
         "--repo", "."],
        ["python", "-m", "agentcollab.cli", "daemon", "--self-update", "--accept", "4"],
    ]
    no = [
        [],
        ["/home/mahi/ac/bin/python", "-m", "agentcollab.cli", "worker", "--preset", "claude", "--repo", "/x"],
        ["/home/mahi/ac/bin/python", "/home/mahi/ac/lib/python3.12/site-packages/agentcollab/toolserver.py"],
        ["python", "-m", "agentcollab.cli", "--url", "https://hub.example", "service", "install", "--repo", "x"],
        [*DAEMON, "--check"],                                           # only asked whether it would start
        ["wsl.exe", "-d", "Ubuntu", "-u", "mahi", "--", "/usr/bin/env", "PATH=/usr/bin", *DAEMON],   # holds WSL's
        ["cmd", "/c", "C:\\Users\\msb80\\.agentcollab\\wsl-daemon.cmd"],
        ["python", "-m", "some.other.daemon", "daemon"], ["dockerd", "daemon"], ["python", "-m", "pytest", "-q"],
        ["bash", "-c", "python -m agentcollab.cli daemon"],
    ]
    assert [service._is_daemon(w) for w in yes] == [True] * len(yes)
    assert [service._is_daemon(w) for w in no] == [False] * len(no)


def test_installing_again_replaces_the_daemon_that_runs(home, monkeypatch, no_daemon_of_this_machine_is_touched):
    """The launcher only starts a daemon. While the one before held the laptop's lock, the new one ended at
    once: a new command line or a new version did nothing until its owner signed out and in."""
    running = no_daemon_of_this_machine_is_touched
    win = home / "mnt" / "c" / "Users" / "msb80"
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setattr(service, "_windows_dirs", lambda system: (win, win / "Startup"))
    did = []

    def kill(pid, sig):
        did.append(("asked to end", pid))
        running[:] = [x for x in running if x[0] != pid or pid == 77]      # 77 does not go
    monkeypatch.setattr(service.os, "kill", kill)
    clock = iter(range(0, 1_000_000, 5))        # every look at the time is five seconds on: no test waits
    monkeypatch.setattr(service, "time", types.SimpleNamespace(monotonic=clock.__next__, sleep=lambda s: None))
    monkeypatch.setattr(service, "_start_vbs", lambda vbs, system: did.append(("started", vbs.name)))
    me = os.getpid()
    running[:] = [(41, 1, DAEMON), (42, 41, ["/home/mahi/ac/bin/python", "-m", "agentcollab.cli", "worker"]),
                  (me, 43, ["python", "-m", "agentcollab.cli", "service", "install"]), (43, 1, ["bash"])]
    said = service.install("https://hub.example", ["--repo", "cardflow=/home/mahi/code/cardflow", "--self-update"],
                           TOKEN, system="wsl")
    assert did == [("asked to end", 41), ("started", "AgentCollab WSL daemon.vbs")]     # first the one, then the other
    assert "stopped the daemon that was running here (pid 41): the one started now takes its place" in said
    assert "--self-update" in (win / ".agentcollab" / "wsl-daemon.cmd").read_text(encoding="utf-8")
    # one that does not end is said, with what to do
    did.clear()
    running[:] = [(77, 1, DAEMON)]
    said = service.install("https://hub.example", ["--repo", "cardflow=/home/mahi/code/cardflow"], TOKEN, system="wsl")
    assert said[-1] == ("a daemon from before is still running here (pid 77) and could not be stopped: until you "
                        "sign out and in, it is the one that runs")
    assert did == [("asked to end", 77), ("asked to end", 77), ("started", "AgentCollab WSL daemon.vbs")]
    # a command that runs under the daemon (an agent's) never ends that daemon, and itself with it
    did.clear()
    running[:] = [(41, 1, DAEMON), (42, 41, ["python", "-m", "agentcollab.cli", "worker"]), (43, 42, ["claude"]),
                  (me, 43, ["python", "-m", "agentcollab.cli", "service", "install"])]
    assert service.running_daemons("wsl") == [] and service.stop_running("wsl") == [] and did == []
    # removing the service ends the daemon too, as launchd and systemd do
    running[:] = [(41, 1, DAEMON)]
    service.remove(system="wsl")
    assert did == [("asked to end", 41)]


@pytest.mark.real_processes
@pytest.mark.skipif(sys.platform == "darwin", reason="on macOS launchd stops and starts the daemon")
def test_a_daemon_that_really_runs_is_found_and_ended(tmp_path):
    """With the system's own list of processes: /proc on Linux and WSL, PowerShell on Windows."""
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    # a daemon whose hub is not there waits for it: it runs, and does nothing
    daemon = subprocess.Popen([sys.executable, "-m", "agentcollab.cli", "--url", "http://127.0.0.1:9", "--token",
                               "ac_m_none", "daemon", "--repo", f"shop={tmp_path}"], env=env, cwd=tmp_path,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "agentcollab.cli", "worker"],
                             cwd=tmp_path)
    try:
        until = time.monotonic() + 60
        while daemon.pid not in service.running_daemons() and time.monotonic() < until:
            time.sleep(0.5)
        found = service.running_daemons()
        assert daemon.pid in found and other.pid not in found and os.getpid() not in found
        assert service.end(daemon.pid, wait=30) is True
        assert daemon.wait(30) is not None and daemon.pid not in service.running_daemons()
        assert other.poll() is None                                    # nothing else was touched
    finally:
        for p in (daemon, other):
            if p.poll() is None:
                p.kill()
            p.wait(20)


def test_windows_gets_a_startup_launcher_with_no_window():
    argv = ["C:\\Python314\\python.exe", "-m", "agentcollab.cli", "--url", "https://hub.example", "--token-file",
            "C:\\Users\\mahi\\.agentcollab\\laptop.token", "daemon", "--repo", "C:\\code\\my shop"]
    vbs = service.windows_launcher(argv)
    assert vbs.startswith('CreateObject("WScript.Shell").Run "C:\\Python314\\pythonw.exe -m agentcollab.cli ')
    assert '""C:\\code\\my shop""' in vbs and vbs.rstrip().endswith(", 0, False")
    assert service._to_windows(service.Path("/mnt/c/Users/msb80/x.vbs")) == "C:\\Users\\msb80\\x.vbs"


def test_the_daemon_reads_its_token_from_the_file(hub, admin, home, capsys):
    laptop = admin.add_machine("desk")["token"]
    path = service.keep_token(laptop)
    args = cli.main.__globals__["argparse"].Namespace(url=hub, token=None, token_file=str(path))
    assert cli._client(args).machine_whoami()["name"] == "desk"
    # the service command checks a pasted token is a laptop's before keeping it
    with pytest.raises(SystemExit, match="not a laptop's token"):
        cli.main(["--url", hub, "--token", ADMIN, "service", "install", "--new-token", "--dry-run"])
    cli.main(["--url", hub, "--token", laptop, "service", "install", "--new-token", "--dry-run", "--accept", "2",
              "--repo", "shop=/code/shop"])
    out = capsys.readouterr().out
    assert "the token is laptop desk's" in out
    assert Client(hub, laptop).machine_whoami()["name"] == "desk"


def test_the_service_keeps_the_platform_models_setting(monkeypatch):
    """A daemon started at sign-in has none of the shell's variables: a laptop on the platform's models fell back
    to the CLIs' own sign-in. Only switches and names are carried, never a key."""
    monkeypatch.setenv("AGENTCOLLAB_PLATFORM_MODELS", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-carried")
    argv = ["python", "-m", "agentcollab.cli", "daemon"]
    u = service.unit(argv, path="/usr/bin")
    assert 'Environment="AGENTCOLLAB_PLATFORM_MODELS=1"' in u and "sk-not-carried" not in u
    assert "<key>AGENTCOLLAB_PLATFORM_MODELS</key><string>1</string>" in service.plist(argv, service.Path("logs"))
    wsl = service.with_path(argv, "/usr/bin")
    assert wsl[:3] == ["/usr/bin/env", "PATH=/usr/bin", "AGENTCOLLAB_PLATFORM_MODELS=1"]
    monkeypatch.delenv("AGENTCOLLAB_PLATFORM_MODELS")
    assert "AGENTCOLLAB_PLATFORM_MODELS" not in service.unit(argv, path="/usr/bin")
