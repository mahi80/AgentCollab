"""A daemon that starts itself again, for real: the same command line, on what is installed now.

This is the step a laptop that updated itself ends with, and here nothing stands in for it. On macOS, Linux and
WSL the process becomes the new daemon, so whatever started it (systemd, launchd, WSL's launcher) still holds
it. Windows has no such thing: a new daemon is started, waits for the laptop's lock, and takes over when the old
one ends; it has no window, and writes its own log."""

import os
import re
import subprocess
import sys
import time

# The daemon as it runs before it starts itself again: it holds the laptop's lock, reports once, and restarts.
OLD_DAEMON = """
import sys
from agentcollab import winproc
from agentcollab.daemon import Daemon
from agentcollab.sdk import Client
url, token, clone = sys.argv[1:4]
sys.argv = ["agentcollab", "--url", url, "--token", token, "daemon", "--repo", "shop=" + clone]
d = Daemon(Client(url, token), {"shop": clone}, name="desk")
with winproc.only_one(d.log_dir / "daemon.lock") as first:
    assert first, "another daemon holds the lock"
    d.step()
    print("the old daemon reported", flush=True)
    d.restart()
"""


def _wait(what, seconds: float = 60):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        got = what()
        if got:
            return got
        time.sleep(0.25)
    return what()


def test_a_daemon_starts_itself_again_and_the_hub_hears_from_the_new_one(hub, admin, tmp_path):
    admin.create_workspace("shop", "mahi80/shop")
    token = admin.add_machine("desk")["token"]
    home, clone, out = tmp_path / "home", tmp_path / "clone", tmp_path / "old-daemon.txt"
    home.mkdir()
    clone.mkdir()
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "PYTHONUNBUFFERED": "1"}
    env.pop("AGENTCOLLAB_DAEMON_TAKEOVER", None)
    log = home / ".agentcollab" / "daemon" / "daemon.log"

    def read(path) -> str:
        return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""

    def seen() -> float:
        return next((m["last_seen"] for m in admin.machines() if m["name"] == "desk" and m["online"]), 0.0)
    new = None
    with open(out, "w", encoding="utf-8") as stream:
        old = subprocess.Popen([sys.executable, "-c", OLD_DAEMON, hub, token, str(clone)], env=env, cwd=tmp_path,
                               stdout=stream, stderr=subprocess.STDOUT)
    try:
        assert _wait(lambda: "the old daemon reported" in read(out)), read(out)
        if os.name == "nt":
            assert old.wait(60) == 0, read(out)                 # it ended once the new one was seen to run
            found = re.search(r"the new daemon runs \(pid (\d+)\), with no window; its log is", read(out))
            assert found, read(out)
            new = int(found.group(1))
            started = "[desk] daemon for shop"
            assert _wait(lambda: started in read(log)), read(log)       # it got the lock, and writes its own log
        else:
            assert _wait(lambda: read(out).count("[desk] daemon for shop") == 1), read(out)
            assert old.poll() is None                           # the same process: it is the new daemon now
        since = time.time()
        assert _wait(lambda: seen() > since), (read(out), read(log))    # and the hub hears from the new daemon
    finally:
        if new:
            subprocess.run(["taskkill", "/PID", str(new), "/T", "/F"], capture_output=True)
        if old.poll() is None:
            old.terminate()
            old.wait(20)
