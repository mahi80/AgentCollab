"""Windows: keep agents and the programs they run out of sight.

pythonw has no console, so every console program it starts (claude, git, node) opens a window of its own that
flashes and closes. A worker runs under python.exe started with no window instead: it gets a hidden console and the
programs it runs share it. NO_WINDOW on each run is the second line, for a worker started some other way.
"""
import contextlib
import os
import signal
import subprocess
import sys
import time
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


# ---- every program an agent starts ends with it ----
# A run stopped at its time limit takes its whole tree with it (Claude Code's tool server, a shell it started), and
# on Windows the daemon puts each worker in a job that closes when the daemon ends, however it ends (Stop-
# ScheduledTask kills it outright): nothing it started is left behind holding a token a restart replaced.
_live: set = set()


def kill_tree(p: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,  # noqa: S603, S607 # nosec B603 B607
                       creationflags=NO_WINDOW, check=False)
    else:                       # run() started it as the leader of its own group: the group is its tree
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    p.kill()


def kill_all() -> None:
    """Stop every program run() has running in this process, with what each started."""
    for p in list(_live):
        kill_tree(p)


class Stopped(subprocess.SubprocessError):
    """The run was stopped from outside before it ended (the hub took its task back): what it had printed."""

    def __init__(self, output: str | None, stderr: str | None):
        super().__init__("stopped")
        self.output, self.stderr = output, stderr


def run(argv: list[str], *, timeout: float | None = None, stop=None, **kw) -> subprocess.CompletedProcess:
    """subprocess.run for agent CLIs: hidden on Windows, and stopped with its whole tree at the time limit, or
    as soon as `stop` (a threading.Event) is set."""
    stdin_text = kw.pop("input", None)
    group = {"creationflags": NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    with subprocess.Popen(argv, **group, **kw) as p:  # noqa: S603 # nosec B603
        _live.add(p)
        try:
            if stdin_text is not None and hasattr(p.stdin, "reconfigure"):
                p.stdin.reconfigure(newline="\n")      # as it is: Windows would end each line of it with \r\n
            if stop is None:
                out, err = p.communicate(stdin_text, timeout=timeout)
            else:                                   # in short waits, to see the stop between them
                end = None if timeout is None else time.monotonic() + timeout
                while True:
                    try:
                        out, err = p.communicate(stdin_text, timeout=2.0)
                        break
                    except subprocess.TimeoutExpired:
                        stdin_text = None           # it was handed over in the first wait
                        if stop.is_set():
                            kill_tree(p)
                            out, err = p.communicate()
                            raise Stopped(out, err) from None
                        if end is not None and time.monotonic() >= end:
                            raise
        except subprocess.TimeoutExpired:
            kill_tree(p)
            out, err = p.communicate()
            raise subprocess.TimeoutExpired(p.args, timeout, output=out, stderr=err) from None
        finally:
            _live.discard(p)
    return subprocess.CompletedProcess(p.args, p.returncode, out, err)


def job() -> int | None:
    """Windows: a job whose processes all end when its last handle closes, that is when this process ends."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Io(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("Reads", "Writes", "Others", "ReadBytes", "WriteBytes",
                                                    "OtherBytes")]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]
    handle = k32.CreateJobObjectW(None, None)
    if not handle:
        return None
    info = Extended()
    info.Basic.LimitFlags = 0x2000      # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):   # 9: extended limits
        return None
    return handle


def join(handle: int | None, p: subprocess.Popen) -> bool:
    """Put a process (and so what it starts from now on) in the job. False where there is no job."""
    if not handle or os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    return bool(k32.AssignProcessToJobObject(handle, int(p._handle)))     # pylint: disable=protected-access


@contextlib.contextmanager
def only_one(path: Path, wait: float = 0):
    """Hold a lock on `path` while the block runs: True for the first process to ask, False while another holds
    it. The operating system lets go when the holder ends, however it ends, so a killed daemon leaves no stale lock.
    `wait`: seconds to go on asking, for a process that takes over from one that is about to end.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+", encoding="utf-8")  # noqa: SIM115
    try:
        until = time.monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= until:
                    yield False
                    return
                time.sleep(0.5)
        yield True
    finally:
        f.close()
