"""`agentcollab service`: start this laptop's daemon by itself, when the person signs in, and again if it stops.

One command for every system: a launchd agent on macOS, a systemd user service on Linux, and on Windows and
WSL a launcher in the person's Startup folder that Windows runs, with no window, when they sign in (on WSL it
starts the daemon inside the distribution, which also keeps WSL running). A scheduled task that starts at
sign-in needs an administrator on many laptops, and PowerShell's Register-ScheduledTask then says "Ready"
without saving it; the Startup folder needs nothing.

The laptop's token is kept in a file only its owner can read, and the service reads it from there: it is
never written into a unit file, a plist, a task definition or a command line, where `ps` or Task Scheduler
would show it.
"""

from __future__ import annotations

import os
import platform
import shlex
import subprocess  # nosec B404 - fixed programs (launchctl, systemctl, powershell), never a shell
import sys
from pathlib import Path

LABEL = "com.agentcollab.daemon"
UNIT = "agentcollab-daemon.service"
LAUNCHER = "AgentCollab daemon.vbs"     # in the Windows Startup folder
WSL_LAUNCHER = "AgentCollab WSL daemon.vbs"   # its own name: the WSL daemon and the Windows one run side by side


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


def with_path(argv: list[str], path: str | None = None) -> list[str]:
    """Started by launchd, systemd or Windows, the daemon does not get the PATH of your shell, and the agent
    CLIs (claude, qodercli, codex, … often in ~/.local/bin, npm's or Homebrew's folder) are not found. It runs
    with the PATH this was installed from."""
    path = path if path is not None else os.environ.get("PATH", "")
    return ["/usr/bin/env", f"PATH={path}", *argv] if path else argv


def plist(argv: list[str], logs: Path, path: str | None = None) -> str:
    args = "\n".join(f"    <string>{_xml(a)}</string>" for a in argv)
    path = path if path is not None else os.environ.get("PATH", "")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array>
{args}
  </array>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>{_xml(path)}</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>ProcessType</key><string>Background</string>
  <key>StandardOutPath</key><string>{_xml(str(logs / "daemon.log"))}</string>
  <key>StandardErrorPath</key><string>{_xml(str(logs / "daemon.log"))}</string>
</dict>
</plist>
"""


def unit(argv: list[str], path: str | None = None) -> str:
    path = (path if path is not None else os.environ.get("PATH", "")).replace('"', "")
    return f"""[Unit]
Description=AgentCollab daemon: runs the agents the hub asks this laptop for
After=network-online.target
Wants=network-online.target

[Service]
ExecStart={shlex.join(argv)}
Restart=always
RestartSec=30
Environment=PYTHONUNBUFFERED=1
Environment="PATH={path}"

[Install]
WantedBy=default.target
"""


def windows_launcher(argv: list[str]) -> str:
    """A .vbs for the Startup folder that runs the daemon with no window (pythonw)."""
    exe = argv[0]
    if exe.lower().endswith("python.exe"):
        exe = exe[:-len("python.exe")] + "pythonw.exe"
    return _vbs(" ".join(_win_quote(a) for a in [exe, *argv[1:]]))


def wsl_launchers(argv: list[str], distro: str, user: str, cmd_path: str) -> tuple[str, str]:
    """A .cmd that starts the daemon in this WSL distribution, and a .vbs for the Startup folder that runs it
    with no window. The .cmd's process is what keeps WSL running."""
    cmd = "@" + " ".join(_win_quote(a) for a in ["wsl.exe", "-d", distro, "-u", user, "--", *argv]) + "\r\n"
    return cmd, _vbs(f"cmd /c {_win_quote(cmd_path)}")


def _vbs(command: str) -> str:
    return 'CreateObject("WScript.Shell").Run "' + command.replace('"', '""') + '", 0, False\r\n'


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
    elif system in ("wsl", "windows"):
        win = _windows_dirs(system)
        if not win and not dry_run:
            raise SystemExit("cannot find your Windows profile from here: run this in PowerShell on Windows")
        profile, startup = win or (Path("C:/Users/you"), Path("C:/Users/you/AppData/Roaming/Microsoft/Windows/"
                                                               "Start Menu/Programs/Startup"))
        vbs_path = startup / (WSL_LAUNCHER if system == "wsl" else LAUNCHER)
        if system == "wsl":
            cmd_path = profile / ".agentcollab" / "wsl-daemon.cmd"
            # without Windows' own folders (/mnt/c/Program Files (x86)/…): their spaces and brackets would break
            # the launcher's command line, and nothing the daemon runs is there
            linux_path = ":".join(x for x in os.environ.get("PATH", "").split(":") if x and not x.startswith("/mnt/"))
            cmd, vbs = wsl_launchers(with_path(argv, linux_path), os.environ.get("WSL_DISTRO_NAME", "Ubuntu"),
                                     os.environ.get("USER", ""), _to_windows(cmd_path))
        else:
            cmd_path, cmd, vbs = None, "", windows_launcher(argv)
        said.append(f"wrote {_to_windows(vbs_path)}" + (f" and {_to_windows(cmd_path)}" if cmd_path else ""))
        if dry_run:
            said.append((cmd + "\n" if cmd else "") + vbs)
        else:
            if cmd_path:
                cmd_path.parent.mkdir(parents=True, exist_ok=True)
                cmd_path.write_text(cmd, encoding="utf-8", newline="")
            vbs_path.parent.mkdir(parents=True, exist_ok=True)
            vbs_path.write_text(vbs, encoding="utf-8", newline="")
            _start_vbs(vbs_path, system)
        said.append("Windows runs it when you sign in, with no window" + (" (and it keeps WSL running)"
                    if system == "wsl" else "") + "; it was started now too")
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
        win = _windows_dirs(system)
        if win:
            if system == "wsl":
                (win[1] / WSL_LAUNCHER).unlink(missing_ok=True)
                (win[0] / ".agentcollab" / "wsl-daemon.cmd").unlink(missing_ok=True)
            else:
                (win[1] / LAUNCHER).unlink(missing_ok=True)
    return [f"the daemon no longer starts by itself here; the token stays in {token_path()} "
            "(delete it, or revoke the laptop's token in the web UI)"]


def _windows_dirs(system: str) -> tuple[Path, Path] | None:
    """The Windows profile folder and Startup folder, as this side sees them (on WSL: under /mnt/c)."""
    if system == "windows":
        appdata = os.environ.get("APPDATA")
        profile = os.environ.get("USERPROFILE")
        if not appdata or not profile:
            return None
        return Path(profile), Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    try:
        out = _run(["cmd.exe", "/c", "echo %USERPROFILE%^|%APPDATA%"], check=False).stdout.strip()
        profile, appdata = (x.strip() for x in out.split("|", 1))
        conv = [_run(["wslpath", "-u", w]).stdout.strip() for w in (profile, appdata)]
    except (OSError, ValueError, subprocess.CalledProcessError):
        return None
    return Path(conv[0]), Path(conv[1]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _to_windows(path: Path) -> str:
    s = str(path).replace("\\", "/")
    m = s.startswith("/mnt/") and len(s) > 6 and s[6] == "/"
    return (s[5].upper() + ":\\" + s[7:].replace("/", "\\")) if m else s.replace("/", "\\") if ":" in s else s


def _start_vbs(vbs: Path, system: str) -> None:
    """Start it now as well, as Windows will at the next sign-in."""
    try:
        _run(["wscript.exe" if system == "wsl" else "wscript", _to_windows(vbs)], check=False)
    except OSError:
        pass


def _run(argv: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(argv, check=check, capture_output=True, text=True,  # noqa: S603  # nosec B603
                          encoding="utf-8", errors="replace")


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _ps(s: str) -> str:
    return s.replace("'", "''")


def _win_quote(a: str) -> str:
    return f'"{a}"' if (" " in a or not a) else a
