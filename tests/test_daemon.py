"""The daemon keeps the workers running that people start in the web UI: it starts them, starts one again that
died (waiting longer each time), stops what is no longer wanted, and tells the hub how each is doing."""

import subprocess
import sys

import httpx
import pytest

from agentcollab import cli
from agentcollab import daemon as daemons
from agentcollab.daemon import Daemon
from agentcollab.sdk import HubError

from .conftest import ADMIN

HX = {"HX-Request": "true"}
SLEEPER = [sys.executable, "-c", "import time; time.sleep(120)"]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def machine(admin, tmp_path, monkeypatch):
    """A daemon whose "workers" are small programs it really starts and stops, and whose clock the test moves."""
    monkeypatch.setattr(daemons.shutil, "which", lambda program: f"/usr/bin/{program}")
    admin.create_workspace("shop", "mahi80/shop")
    started = []

    class Fake(Daemon):
        dies = False

        def spawn(self, argv, env, log_path):
            started.append((argv, env))
            log_path.write_text((self.dies if isinstance(self.dies, str) else "ModuleNotFoundError: no module named "
                                 "qwen\n") if self.dies else "")
            return subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"] if self.dies else SLEEPER)
    d = Fake(admin, {"shop": str(tmp_path / "shop")}, name="laptop", log_dir=tmp_path / "logs", clock=Clock(),
             log=lambda *_: None)
    d.started = started
    yield d
    d.shutdown()


def test_start_stop_and_a_change_of_what_is_wanted(machine, admin, agent):
    qwen = agent("qwen", "qwen-code", workspaces=["shop"])
    assert machine.step() == 5 and not machine.started                     # nothing asked for yet
    view = admin.fleet()
    assert [(m["name"], m["online"], m["repos"]) for m in view["machines"]] == [
        ("laptop", True, machine.repos)] and view["agents"] == []
    with pytest.raises(HubError, match="403"):
        qwen.start_agent("qwen", "laptop", "qwen")                         # the operator's to decide
    with pytest.raises(HubError, match="unknown CLI"):
        admin.start_agent("qwen", "laptop", "emacs")
    with pytest.raises(HubError, match="no agent"):
        admin.start_agent("mahi", "laptop", "qwen")                        # a person is not started
    admin.start_agent("qwen", "laptop", "qwen", parallel=2)
    assert admin.fleet()["agents"][0]["state"] == "starting"
    machine.step()
    argv, env = machine.started[0]
    assert argv[1:] == ["-m", "agentcollab.cli", "worker", "--preset", "qwen", "--repo", machine.repos["shop"],
                        "--workspace", "shop", "--parallel", "2"]
    assert env["AGENTCOLLAB_URL"] == admin.url and env["AGENTCOLLAB_TOKEN"] != qwen.token
    with pytest.raises(HubError, match="401"):
        qwen.me()                                                          # its token is now the daemon's own
    machine.step()
    row = admin.fleet()["agents"][0]
    assert (row["agent"], row["state"], row["machine"], row["restarts"], row["error"]) == (
        "qwen", "running", "laptop", 0, "")
    assert len(machine.started) == 1                                       # it is left running, not started again
    proc = machine.running[("qwen", "shop")].proc

    admin.start_agent("qwen", "laptop", "qwen", parallel=1)                # asked for differently: started over
    machine.step()
    assert proc.poll() is not None and len(machine.started) == 2 and "--parallel" not in machine.started[1][0]
    proc = machine.running[("qwen", "shop")].proc
    admin.stop_agent("qwen")
    machine.step()
    machine.step()
    assert proc.poll() is not None and not machine.running
    assert admin.fleet()["agents"][0]["state"] == "stopped"
    with pytest.raises(HubError, match="is not run by a machine"):
        admin.stop_agent("nobody")
    assert {"fleet.run", "fleet.stop", "agent.rotate_token"} <= {e["action"] for e in admin.audit()}


def test_a_worker_that_keeps_dying_is_tried_again_more_slowly(machine, admin, agent):
    agent("qwen", "qwen-code")
    machine.dies = True
    admin.start_agent("qwen", "laptop", "qwen")
    machine.step()
    r = machine.running[("qwen", "shop")]
    r.proc.wait(10)
    machine.step()                                                         # found dead: not started at once
    assert (r.state, r.restarts, len(machine.started)) == ("restarting", 1, 1)
    assert "exited with code 3 after 0s: ModuleNotFoundError: no module named qwen" in r.error
    machine.step()
    row = admin.fleet()["agents"][0]
    assert row["state"] == "restarting" and "no module named qwen" in row["error"] and row["restarts"] == 1
    machine.clock.now += 2                                                 # 2 s later: one more try
    machine.step()
    assert len(machine.started) == 2
    r.proc.wait(10)
    machine.step()
    assert r.restarts == 2 and r.next_try == machine.clock.now + 4         # then 4 s, 8 s, … up to 5 minutes
    for _ in range(12):
        machine.clock.now = r.next_try                                     # time to try again
        machine.step()
        r.proc.wait(10)
        machine.clock.now += 1
        machine.step()                                                     # found dead a second later
    assert r.restarts == 14 and r.next_try - machine.clock.now == 300
    machine.dies = False                                                   # fixed: it stays up
    machine.clock.now += 301
    machine.step()
    machine.clock.now += 61
    machine.step()
    machine.step()
    assert admin.fleet()["agents"][0]["state"] == "running"


def test_a_worker_whose_token_was_replaced_gets_a_new_one(machine, admin, agent):
    """CardFlow's WSL night: a second daemon got the agents new tokens; when it was gone, the one left started
    them again and again with the token that had been replaced, and each copy stopped after 5 seconds."""
    agent("qwen", "qwen-code")
    admin.start_agent("qwen", "laptop", "qwen")
    machine.step()
    first = machine.started[-1][1]["AGENTCOLLAB_TOKEN"]
    r = machine.running[("qwen", "shop")]
    machine.stop(r)
    machine.dies = "this token of qwen was replaced by a newer one: this copy of qwen should stop\n"
    r.proc = None
    machine.start(r, admin.fleet()["agents"][0])
    r.proc.wait(10)
    machine.step()
    machine.dies = False
    machine.clock.now += 5
    machine.step()
    assert machine.started[-1][1]["AGENTCOLLAB_TOKEN"] != first          # a new token, not the dead one again


def test_what_cannot_run_here_says_why(machine, admin, agent, monkeypatch):
    admin.create_workspace("elsewhere", "mahi80/elsewhere")
    agent("far", "codex-cli", workspaces=["elsewhere"])
    agent("near", "codex-cli")
    admin.start_agent("far", "laptop", "codex")
    admin.start_agent("near", "laptop", "codex")
    monkeypatch.setattr(daemons.shutil, "which", lambda program: None)
    machine.step()
    machine.step()
    said = {f["agent"]: f for f in admin.fleet()["agents"]}
    assert said["near"]["state"] == "cannot run" and said["near"]["error"] == "`codex` is not on this machine's PATH"
    monkeypatch.setattr(daemons.shutil, "which", lambda program: "/usr/bin/codex")
    machine.step()
    machine.step()
    said = {f["agent"]: f for f in admin.fleet()["agents"]}
    assert said["near"]["state"] == "running" and not machine.notes.get("near")
    assert said["far"]["error"] == "none of its projects has a clone on this machine (here: shop)"
    machine.shutdown()                                                     # the hub hears that they stopped
    assert not any(w["state"] == "running" for m in admin.fleet()["machines"] for w in m["report"])


def test_start_and_stop_in_the_ui(machine, hub, admin, agent):
    agent("qwen", "qwen-code")
    agent("desk", "claude-desktop")
    c = httpx.Client(base_url=hub, follow_redirects=False)
    assert c.post("/ui/login", data={"token": ADMIN}).status_code == 303
    assert "▶ Start" not in c.get("/").text                               # no machine: nothing to start on
    r = c.post("/ui/fleet/qwen/start", headers=HX)
    assert "None of your laptops runs the daemon" in r.text
    assert "agentcollab daemon --repo ." in c.get("/ui/panel/live?room=general").text
    machine.step()
    side = c.get("/ui/sidebar").text
    assert side.count("▶ Start on laptop") == 2 and "⏹ Stop" not in side
    assert c.post("/ui/fleet/qwen/start").status_code == 403               # a write needs htmx's header
    r = c.post("/ui/fleet/desk/start", headers=HX)
    assert "claude-desktop that a worker cannot start" in r.text
    r = c.post("/ui/fleet/qwen/start", headers=HX)
    assert "starting on laptop" in r.text and "⏹ Stop" in r.text
    machine.step()
    machine.step()
    assert "running on laptop" in c.get("/ui/sidebar").text
    live = c.get("/ui/panel/live?room=general").text
    assert "<b>laptop</b>" in live and "reporting" in live and "qwen in shop: running" in live
    r = c.post("/ui/fleet/qwen/stop", headers=HX)
    assert "▶ Start on laptop" in r.text and admin.fleet()["agents"][0]["desired"] == "stop"
    machine.step()
    assert not machine.running

    modal = c.get("/ui/modal/library").text                                # a team that is started for you
    assert "Start them on laptop" in modal and "The daemon on laptop can start them for you." in modal
    r = c.post("/ui/library/team", data={"team": "pair", "ws": "shop", "prefix": "t-", "start": "laptop"},
               headers=HX)
    assert "The daemon on <b>laptop</b> is starting them" in r.text and "AGENTCOLLAB_TOKEN" not in r.text
    wanted = {f["agent"]: f for f in admin.fleet()["agents"] if f["desired"] == "run"}
    assert sorted(wanted) == ["t-coder", "t-reviewer"] and wanted["t-reviewer"]["ask_permission"] is True
    machine.step()
    assert [a[0][a[0].index("--preset") + 1] for a in machine.started[-2:]] == ["qwen", "claude"]
    assert "--ask-permission" in machine.started[-1][0] and "--ask-permission" not in machine.started[-2][0]


def test_the_daemon_command_finds_its_project_or_says_what_to_do(hub, admin, agent, tmp_path, monkeypatch, capsys):
    admin.create_workspace("shop", "mahi80/shop")
    worker = agent("qwen", "qwen-code")
    with pytest.raises(SystemExit, match="this is an agent's token"):
        cli.main(["--url", hub, "--token", worker.token, "daemon", "--repo", str(tmp_path)])
    with pytest.raises(SystemExit, match="not the clone of a project on this hub"):
        cli.main(["--url", hub, "--token", ADMIN, "daemon", "--repo", str(tmp_path)])
    monkeypatch.setattr(daemons.Path, "home", lambda: tmp_path)
    cli.main(["--url", hub, "--token", ADMIN, "daemon", "--repo", f"shop={tmp_path}", "--name", "ci-box", "--once"])
    assert "daemon for shop" in capsys.readouterr().out
    m = admin.fleet()["machines"][0]
    assert (m["name"], m["repos"]) == ("ci-box", {"shop": str(tmp_path)})


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as done:
        cli.main(["--version"])
    assert done.value.code == 0
    assert capsys.readouterr().out.strip() == f"agentcollab {cli.__version__}"


def test_an_account_problem_blocks_the_task_at_once(admin, agent):
    """Out of credit, a bad key, signed out: another attempt cannot help, so the task waits for a person."""
    w = agent("claude-code", "claude-code", ["code"])
    w.join("general")
    t = admin.create_task("general", "Plan it")
    w.claim(task_id=t["id"])
    w.complete(t["id"], "could not produce a valid plan: Credit balance is too low", "open")
    done = admin.task(t["id"])
    assert done["status"] == "blocked" and "out of credit" in done["result"]
    assert "press Resume" in done["result"]
    t2 = admin.create_task("general", "Fix it")
    w.claim(task_id=t2["id"])
    w.complete(t2["id"], "exit 1: tests failed", "open")       # an ordinary failure is tried again
    assert admin.task(t2["id"])["status"] == "open"


def test_workers_start_without_a_window(tmp_path, monkeypatch):
    """On Windows a worker started by a windowless daemon gets no console window anybody could close."""
    seen = {}

    class FakePopen:
        def __init__(self, argv, **kw):
            seen.update(kw)

    monkeypatch.setattr(daemons.subprocess, "Popen", FakePopen)
    d = Daemon.__new__(Daemon)
    d.spawn(["python", "-m", "agentcollab.cli", "worker"], {}, tmp_path / "w.log")
    assert seen["creationflags"] == daemons.NO_WINDOW
    assert daemons.NO_WINDOW == getattr(daemons.subprocess, "CREATE_NO_WINDOW", 0)


def test_a_hub_that_cannot_be_reached_is_a_hub_error_not_a_crash():
    """Render waking up, Wi-Fi dropping: the daemon and the workers catch HubError and ask again."""
    from agentcollab.sdk import Client
    c = Client("http://127.0.0.1:9", "x", timeout=0.5)        # nothing listens there
    with pytest.raises(HubError, match="cannot reach the hub"):
        c.me()
    with pytest.raises(HubError, match="cannot reach the hub"):
        c.machine_whoami()


def test_a_daemon_with_no_window_writes_its_own_log(tmp_path, monkeypatch):
    """Under pythonw (a scheduled task) there is no console: what the daemon says goes to daemon.log."""
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path)
    with pytest.raises(SystemExit, match="cannot reach the hub"):
        cli.main(["--url", "http://127.0.0.1:9", "--token", "x", "daemon", "--once"])
    sys.stdout.close()
    assert (tmp_path / ".agentcollab" / "daemon" / "daemon.log").exists()


def test_a_person_reopening_a_task_starts_its_attempts_again(admin, agent):
    """A task blocked after its attempts, reopened by a person, is open for the agents, not blocked at once."""
    w = agent("claude-code", "claude-code", ["code"])
    w.join("general")
    t = admin.create_task("general", "Flaky")
    for _ in range(10):                                  # until the hub stops handing it out
        if admin.task(t["id"])["status"] == "blocked":
            break
        w.claim(task_id=t["id"])
        w.complete(t["id"], "exit 1: it failed", "open")
    assert admin.task(t["id"])["status"] == "blocked"
    admin.complete(t["id"], "reopened by admin", "open")
    again = admin.task(t["id"])
    assert again["status"] == "open" and again["attempts"] == 0


def test_agents_start_with_a_console_python_not_pythonw(tmp_path):
    """pythonw has no console: every claude or git an agent ran from it flashed a window of its own."""
    from agentcollab import winproc
    (tmp_path / "pythonw.exe").write_text("")
    (tmp_path / "python.exe").write_text("")
    assert winproc.console_python(str(tmp_path / "pythonw.exe")) == str(tmp_path / "python.exe")
    assert winproc.console_python(str(tmp_path / "python.exe")) == str(tmp_path / "python.exe")
    lone = tmp_path / "lone"
    lone.mkdir()
    (lone / "pythonw.exe").write_text("")
    assert winproc.console_python(str(lone / "pythonw.exe")) == str(lone / "pythonw.exe")   # nothing better there


def test_every_program_an_agent_runs_is_started_hidden():
    import inspect

    from agentcollab import adapters, gitutil, runners, sandbox, worker
    for mod in (adapters, gitutil, runners, sandbox, worker):
        src = inspect.getsource(mod)
        assert src.count("subprocess.run(") == src.count("creationflags=NO_WINDOW"), mod.__name__


def test_a_run_that_hangs_says_what_it_printed(tmp_path, agent):
    """A CLI stopped at the time limit: its last lines, or that it printed nothing, are the task's note. And it is
    given no input to wait for."""
    import sys

    from agentcollab.worker import Worker
    w = Worker(agent("w", "custom", ["code"]), [sys.executable, "-c", "{prompt}"], cwd=str(tmp_path), timeout=2)
    code, out = w._run_cli("import time; print('waiting for sign-in', flush=True); time.sleep(30)")
    assert code == 124 and "its last output" in out and "waiting for sign-in" in out
    code, out = w._run_cli("import sys; sys.stdin.read(); print('read it')")
    assert code == 0 and "read it" in out                                   # no input to wait for: it goes on
    code, out = w._run_cli("import time; time.sleep(30)")
    assert code == 124 and "printed nothing" in out


def test_a_replaced_token_is_told_to_stop_and_is_no_guess(hub, admin, agent):
    """A restart gives an agent a new token. A copy left running with the old one hears that it was replaced,
    and its calls do not count as someone guessing tokens: they must not lock the laptop's address out."""
    import httpx
    old = agent("cardflow-backend", "claude-code", ["code"])
    new_token = admin.rotate_token("cardflow-backend")
    for _ in range(40):                                    # far more than the limit of wrong tokens
        r = httpx.get(f"{hub}/api/me", headers={"X-Agent-Token": old.token})
        assert r.status_code == 401 and "was replaced by a newer one" in r.text, r.text
    assert httpx.get(f"{hub}/api/me", headers={"X-Agent-Token": new_token}).status_code == 200   # not locked out
    for _ in range(40):                                    # a real guess still is one
        r = httpx.get(f"{hub}/api/me", headers={"X-Agent-Token": "ac_guess"})
    assert r.status_code in (401, 429)


def test_a_worker_whose_token_was_replaced_stops(tmp_path, hub, admin, agent, monkeypatch):
    import sys

    from agentcollab import winproc
    from agentcollab.worker import Worker
    w = Worker(agent("w", "custom", ["code"]), [sys.executable, "-c", "{prompt}"], cwd=str(tmp_path), poll_wait=0.2)
    admin.rotate_token("w")
    killed = []
    monkeypatch.setattr(winproc, "kill_all", lambda: killed.append(True))
    w.run_forever()                                        # returns instead of retrying for ever
    assert killed == [True]


def test_a_run_stopped_at_its_limit_takes_what_it_started_with_it(tmp_path):
    import subprocess
    import sys
    import time

    from agentcollab import winproc
    marker = tmp_path / "child.pid"
    code = ("import subprocess, sys, time; c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
            f" open(r'{marker}', 'w').write(str(c.pid)); time.sleep(60)")
    start = time.time()
    with pytest.raises(subprocess.TimeoutExpired):
        winproc.run([sys.executable, "-c", code], timeout=3, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert time.time() - start < 30 and not winproc._live
    if sys.platform == "win32":                            # the whole tree: the child it started is gone too
        time.sleep(1)
        out = subprocess.run(["tasklist", "/FI", f"PID eq {marker.read_text()}"], capture_output=True, text=True)
        assert marker.read_text() not in out.stdout


def test_what_the_daemon_starts_ends_when_it_does(tmp_path):
    """Stop-ScheduledTask kills the daemon outright: the job it holds takes its workers and their programs along.
    Elsewhere there is no job (a terminal's Ctrl-C or a service manager stops the group)."""
    import subprocess
    import time

    from agentcollab import winproc
    if sys.platform != "win32":
        assert winproc.job() is None and winproc.join(None, subprocess.Popen([sys.executable, "-c", "0"])) is False
        return
    script = tmp_path / "parent.py"
    script.write_text(
        "import subprocess, sys, time\n"
        "from agentcollab import winproc\n"
        "j = winproc.job()\n"
        "c = subprocess.Popen([sys.executable, '-c', 'import subprocess, sys, time; "
        "g = subprocess.Popen([sys.executable, \"-c\", \"import time; time.sleep(60)\"]); print(g.pid, flush=True); "
        "time.sleep(60)'], stdout=subprocess.PIPE, text=True)\n"
        "assert winproc.join(j, c)\n"
        "print(c.pid, c.stdout.readline().strip(), flush=True)\n"
        "time.sleep(60)\n")
    parent = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True)
    pids = parent.stdout.readline().split()
    assert len(pids) == 2
    parent.kill()                                          # like Stop-ScheduledTask: no clean shutdown
    parent.wait()
    time.sleep(2)
    for pid in pids:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
        assert pid not in out.stdout, f"{pid} outlived the daemon"


def test_one_daemon_per_machine(tmp_path, hub, admin, monkeypatch):
    """Four daemons on one laptop (each restart started one more) each gave the same agents new tokens. A second
    daemon now refuses to start while the first runs; the lock goes with the process, so a killed one leaves none."""
    from pathlib import Path

    from agentcollab import winproc
    admin.create_workspace("shop", "mahi80/shop")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    lock = tmp_path / ".agentcollab" / "daemon" / "daemon.lock"
    with winproc.only_one(lock) as first:
        assert first
        with winproc.only_one(lock) as second:
            assert second is False
        with pytest.raises(SystemExit, match="a daemon is already running on this machine"):
            cli.main(["--url", hub, "--token", ADMIN, "daemon", "--repo", f"shop={tmp_path}", "--once"])
    with winproc.only_one(lock) as again:                 # let go: the next one may start
        assert again


def test_git_in_the_tool_server_does_not_inherit_the_pipe_claude_talks_on(tmp_path):
    """Claude Code talks to the hub's tool server on its stdin. On Windows, a git started with that pipe as its
    own stdin, while the server reads from it, hung before it started: every permission request did, 30 minutes."""
    import subprocess
    script = tmp_path / "server.py"
    script.write_text(
        "import sys, threading\n"
        "from agentcollab import gitutil\n"
        "threading.Thread(target=sys.stdin.read, daemon=True).start()     # like the MCP server, always reading\n"
        f"print('slug', gitutil.repo_slug(r'{tmp_path}'), flush=True)\n")
    p = subprocess.Popen([sys.executable, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        out, _ = p.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        p.kill()
        raise AssertionError("git hung on the inherited pipe") from None
    assert out.startswith("slug")


def test_the_tool_server_is_told_its_project(tmp_path):
    import json

    from agentcollab.worker import mcp_config_path
    cfg = json.loads(open(mcp_config_path("http://hub", "ac_x", "be-1", "cardflow"), encoding="utf-8").read())
    assert cfg["mcpServers"]["agentcollab"]["env"]["AGENTCOLLAB_WORKSPACE"] == "cardflow"


def test_work_an_earlier_attempt_pushed_is_handed_in_not_blocked(tmp_path):
    """#2 wrote its code, pushed it, then could not open its pull request. Reopened, Claude rightly found nothing
    left to write, and the worker blocked it for 'no changes'. Commits ahead of the base are the work."""
    import subprocess

    from agentcollab import gitutil
    origin, wt = tmp_path / "origin.git", tmp_path / "wt"
    run = lambda *a, cwd=None: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)  # noqa: E731
    run("init", "-q", "--bare", "-b", "main", str(origin))
    run("clone", "-q", str(origin), str(wt))
    for k, v in (("user.email", "t@t"), ("user.name", "t")):
        run("config", k, v, cwd=wt)
    (wt / "a.txt").write_text("a")
    run("add", "-A", cwd=wt)
    run("commit", "-qm", "base", cwd=wt)
    run("push", "-q", "origin", "HEAD:main", cwd=wt)
    run("fetch", "-q", cwd=wt)
    assert gitutil.ahead(str(wt), "main") == 0                # nothing done yet: nothing to hand in
    (wt / "b.txt").write_text("b")
    run("add", "-A", cwd=wt)
    run("commit", "-qm", "the skeleton", cwd=wt)
    assert gitutil.ahead(str(wt), "main") == 1                # an earlier attempt's commit: hand it in
    assert gitutil.ahead(str(tmp_path), "main") == 0          # not a clone: no answer, no crash
