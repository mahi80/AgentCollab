"""`agentcollab service`: the daemon starts by itself on macOS, Linux, Windows and WSL, and its token stays in a
file only its owner can read, never in a unit, a plist, a task or a command line."""

import os
import plistlib
import sys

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
    service.install("https://hub.example", ["--repo", "/home/mahi/code/cardflow", "--accept", "2"], TOKEN,
                    system="wsl")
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
