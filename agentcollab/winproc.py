"""Windows: keep agents and the programs they run out of sight.

pythonw has no console, so every console program it starts (claude, git, node) opens a window of its own that
flashes and closes. A worker runs under python.exe started with no window instead: it gets a hidden console and the
programs it runs share it. NO_WINDOW on each run is the second line, for a worker started some other way.
"""
import subprocess
import sys
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HIDDEN = {"creationflags": NO_WINDOW} if NO_WINDOW else {}


def console_python(exe: str | None = None) -> str:
    """python.exe beside pythonw.exe, when there is one; otherwise the interpreter as it is."""
    exe = exe or sys.executable
    p = Path(exe)
    if p.name.lower() == "pythonw.exe":
        twin = p.with_name("python.exe")
        if twin.exists():
            return str(twin)
    return exe
