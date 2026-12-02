"""`agentcollab service`: start this laptop's daemon by itself, when the person signs in, and again if it stops.

One command for every system: a launchd agent on macOS, a systemd user service on Linux, a scheduled task at
sign-in on Windows, and on WSL a Windows scheduled task that starts the daemon inside the distribution (which
also keeps WSL running, as a service inside it does not when no window is open).

The laptop's token is kept in a file only its owner can read, and the service reads it from there: it is
never written into a unit file, a plist, a task definition or a command line, where `ps` or Task Scheduler
would show it.
"""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess  # nosec B404 - fixed programs (launchctl, systemctl, powershell), never a shell
import sys
from pathlib import Path

LABEL = "com.agentcollab.daemon"
UNIT = "agentcollab-daemon.service"
TASK = "AgentCollab daemon"
WSL_TASK = "AgentCollab daemon (WSL)"


def home() -> Path:
    return Path.home() / ".agentcollab"


def token_path() -> Path:
    return home() / "laptop.token"


def kind() -> str:
    """Which way this system starts things by itself: macos, wsl, linux or windows."""
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("win"):
        return "windows"
    if "microsoft" in platform.release().lower() or os.environ.get("WSL_DISTRO_NAME"):
        return "wsl"
    return "linux"


def keep_token(token: str, path: Path | None = None) -> Path:
    """Write the laptop's token where only its owner can read it."""
    path = path or token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token.strip() + "\n")
    os.chmod(path, 0o600)       # an existing file keeps its old mode with O_CREAT
    return path


def read_token(path: str | Path) -> str:
    p = Path(path).expanduser()
    if os.name == "posix" and p.stat().st_mode & 0o077:
        raise SystemExit(f"{p} can be read by others: chmod 600 {p}")
    return p.read_text(encoding="utf-8").strip()


def daemon_argv(url: str, token_file: Path, daemon_args: list[str]) -> list[str]:
    """The command the service runs: this Python, this package, the token from its file."""
    return [sys.executable, "-m", "agentcollab.cli", "--url", url, "--token-file", str(token_file), "daemon",
            *daemon_args]


def plist(argv: list[str], logs: Path) -> str:
    args = "\n".join(f"    <string>{_xml(a)}</string>" for a in argv)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array>
{args}
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>ProcessType</key><string>Background</string>
  <key>StandardOutPath</key><string>{_xml(str(logs / "daemon.log"))}</string>
  <key>StandardErrorPath</key><string>{_xml(str(logs / "daemon.log"))}</string>
</dict>
</plist>
"""


def unit(argv: list[str]) -> str:
    return f"""[Unit]
Description=AgentCollab daemon: runs the agents the hub asks this laptop for
After=network-online.target
Wants=network-online.target

[Service]
ExecStart={shlex.join(argv)}
Restart=always
RestartSec=30
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
"""


def windows_task(argv: list[str], name: str = TASK) -> str:
    """PowerShell that registers a task at sign-in which restarts the daemon if it stops."""
    exe, rest = argv[0], argv[1:]
    if exe.lower().endswith("python.exe"):          # pythonw: no console window at all
        exe = exe[:-len("python.exe")] + "pythonw.exe"
    return _task_ps(exe, " ".join(_win_quote(a) for a in rest), name)


def wsl_task(argv: list[str], distro: str, user: str) -> str:
    """PowerShell that registers a Windows task at sign-in starting the daemon inside this WSL distribution.
    The task's process is what keeps WSL running; it starts with no window."""
    inner = " ".join(_win_quote(a) for a in ["-d", distro, "-u", user, "--", *argv])
    return _task_ps("wsl.exe", inner, WSL_TASK, hidden=True)


def _task_ps(exe: str, args: str, name: str, hidden: bool = False) -> str:
    action = (f"New-ScheduledTaskAction -Execute 'conhost.exe' -Argument '--headless {_ps(exe)} {_ps(args)}'"
              if hidden else f"New-ScheduledTaskAction -Execute '{_ps(exe)}' -Argument '{_ps(args)}'")
    return ("$a = " + action + "; "
            "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; "
            "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
            "-ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) "
            "-StartWhenAvailable -MultipleInstances IgnoreNew; "
            f"Register-ScheduledTask -TaskName '{_ps(name)}' -Action $a -Trigger $t -Settings $s -Force | Out-Null; "
            f"Start-ScheduledTask -TaskName '{_ps(name)}'")


def install(url: str, daemon_args: list[str], token: str | None, dry_run: bool = False,
            system: str | None = None) -> list[str]:
    """Set the daemon to start by itself here. Returns what was done (or, with dry_run, what would be)."""
    system = system or kind()
    said: list[str] = []
    tfile = token_path()
    if token:
        if not dry_run:
            keep_token(token, tfile)
        said.append(f"kept this laptop's token in {tfile} (only you can read it)")
    elif not tfile.exists() and not dry_run:
        raise SystemExit(f"no token in {tfile}: run this again and paste the laptop's token when asked")
    argv = daemon_argv(url, tfile, daemon_args)
    logs = home() / "daemon"
    if system == "macos":
        path = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        said.append(f"wrote {path}")
        if not dry_run:
            logs.mkdir(parents=True, exist_ok=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(plist(argv, logs), encoding="utf-8")
            domain = f"gui/{os.getuid()}"
            _run(["launchctl", "bootout", domain, str(path)], check=False)
            _run(["launchctl", "bootstrap", domain, str(path)])
        said.append("it starts when you sign in, and again if it stops; logs in " + str(logs / "daemon.log"))
    elif system == "linux":
        path = Path.home() / ".config" / "systemd" / "user" / UNIT
        said.append(f"wrote {path}")
        if not dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(unit(argv), encoding="utf-8")
            _run(["systemctl", "--user", "daemon-reload"])
            _run(["systemctl", "--user", "enable", "--now", UNIT])
        said.append("it starts when you sign in, and again if it stops; logs: journalctl --user -u " + UNIT)
        said.append("to keep it running while nobody is signed in: sudo loginctl enable-linger " +
                    os.environ.get("USER", "$USER"))
    elif system == "wsl":
        distro, user = os.environ.get("WSL_DISTRO_NAME", "Ubuntu"), os.environ.get("USER", "")
        ps = wsl_task(argv, distro, user)
        if dry_run:
            said.append(ps)
        elif _powershell(ps):
            said.append(f"registered the Windows task “{WSL_TASK}”: when you sign in to Windows it starts the "
                        f"daemon in {distro}, again if it stops, and keeps WSL running")
        else:
            said.append("could not reach Windows from here; in PowerShell on this PC run:\n" + ps)
    elif system == "windows":
        ps = windows_task(argv)
        if dry_run:
            said.append(ps)
        else:
            _run(["powershell", "-NoProfile", "-Command", ps])
            said.append(f"registered the task “{TASK}”: it starts when you sign in, and again if it stops")
    else:
        raise SystemExit(f"unknown system {system!r}")
    return said


def remove(system: str | None = None) -> list[str]:
    system = system or kind()
    if system == "macos":
        path = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        _run(["launchctl", "bootout", f"gui/{os.getuid()}", str(path)], check=False)
        path.unlink(missing_ok=True)
    elif system == "linux":
        _run(["systemctl", "--user", "disable", "--now", UNIT], check=False)
        (Path.home() / ".config" / "systemd" / "user" / UNIT).unlink(missing_ok=True)
    else:
        name = WSL_TASK if system == "wsl" else TASK
        cmd = (f"Stop-ScheduledTask -TaskName '{name}' -ErrorAction SilentlyContinue; "
               f"Unregister-ScheduledTask -TaskName '{name}' -Confirm:$false")
        if system == "wsl":
            _powershell(cmd)
        else:
            _run(["powershell", "-NoProfile", "-Command", cmd], check=False)
    return [f"the daemon no longer starts by itself here; the token stays in {token_path()} "
            "(delete it, or revoke the laptop's token in the web UI)"]


def _powershell(script: str) -> bool:
    exe = shutil.which("powershell.exe") or "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    if not Path(exe).exists() and not shutil.which(exe):
        return False
    try:
        return _run([exe, "-NoProfile", "-Command", script], check=False).returncode == 0
    except OSError:
        return False


def _run(argv: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(argv, check=check, capture_output=True, text=True,  # noqa: S603  # nosec B603
                          encoding="utf-8", errors="replace")


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _ps(s: str) -> str:
    return s.replace("'", "''")


def _win_quote(a: str) -> str:
    return f'"{a}"' if (" " in a or not a) else a
