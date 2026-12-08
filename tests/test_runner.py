"""The hosted runner: each worker in a container of its own, with an environment written from nothing, the
container stopped and removed with the worker, and one workspace's daemon kept apart from another's.

Docker is the stand-in (tests/fake_docker.py, through AGENTCOLLAB_DOCKER); the hubs are real."""

import contextlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from agentcollab import cli
from agentcollab import runner as runners
from agentcollab.github import GitHub
from agentcollab.hub import create_app
from agentcollab.runner import HostedDaemon, Limits, Runner, RunnerError, Workspace, container_env, load_config
from agentcollab.sdk import Client

from .conftest import FakeGitHub, _serve

FAKE = Path(__file__).with_name("fake_docker.py")
# the shim runs through cmd.exe on Windows, which is no place for hosted runners: they are Linux servers
docker_only = pytest.mark.skipif(os.name == "nt", reason="hosted runners run on Linux and macOS servers")
HOST_SECRETS = {"ANTHROPIC_API_KEY": "sk-ant-host-0123456789", "OPENAI_API_KEY": "sk-host-openai-0123456789",
                "OPENROUTER_API_KEY": "sk-or-host-0123456789", "GITHUB_TOKEN": "ghp_host0123456789",
                "AGENTCOLLAB_ADMIN_TOKEN": "ac_admin_host0123456789", "AWS_SECRET_ACCESS_KEY": "aws-host-secret",
                "AGENTCOLLAB_DATABASE_URL": "postgresql://hub:pw@db/hub", "SOME_HOST_SETTING": "host-only"}
BOX_ENV = {"AGENTCOLLAB_URL", "AGENTCOLLAB_TOKEN", "AGENTCOLLAB_MACHINE", "AGENTCOLLAB_PLATFORM_MODELS",
           "PYTHONUNBUFFERED", "ANTHROPIC_BASE_URL",
           "ANTHROPIC_AUTH_TOKEN", "OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENROUTER_BASE_URL", "OPENROUTER_API_KEY"}


def until(what, timeout: float = 30):
    end = time.time() + timeout
    while time.time() < end:
        got = what()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError("it did not happen in time")


@pytest.fixture
def docker(tmp_path, monkeypatch):
    """The stand-in docker on AGENTCOLLAB_DOCKER; returns what it was asked and which containers there are."""
    state = tmp_path / "docker-state.json"
    monkeypatch.setenv("FAKE_DOCKER_STATE", str(state))
    shim = tmp_path / "bin" / "docker"
    shim.parent.mkdir()
    # the runner hands the docker client only a few of its own variables: the shim says where the state is
    shim.write_text(f"#!/bin/sh\nFAKE_DOCKER_STATE='{state}' exec {sys.executable} {FAKE} \"$@\"\n", encoding="utf-8")
    shim.chmod(0o755)
    monkeypatch.setenv("AGENTCOLLAB_DOCKER", str(shim))
    lock = Path(f"{state}.lock")

    def read() -> dict:
        for _ in range(4000):
            with contextlib.suppress(FileExistsError):
                lock.mkdir()
                break
            time.sleep(0.005)
        try:
            s = json.loads(state.read_text(encoding="utf-8")) if state.exists() else {"calls": []}
        finally:
            lock.rmdir()
        s.setdefault("containers", {})
        s["verbs"] = [c[0] for c in s["calls"]]
        return s
    read.shim = str(shim)
    return read


@pytest.fixture
def host_secrets(monkeypatch):
    """What this server's own environment holds: none of it may reach a container."""
    for k, v in HOST_SECRETS.items():
        monkeypatch.setenv(k, v)


def hosted(client: Client, url: str, tmp_path, name: str = "acme", clone: str = Workspace.clone, **kw) -> HostedDaemon:
    ws = Workspace(url=url, machine_token=client.token, name=name, clone=clone)
    return HostedDaemon(client, {}, name="hosted-test", log_dir=tmp_path / "logs" / name, log=lambda *_: None,
                        image="agentcollab-runner:test", limits=Limits(**kw), workspace=ws)


@pytest.fixture
def laptop(hub, admin):
    """A project, an agent that may work in it, and the laptop token of the hosted runner."""
    admin.create_workspace("shop", "mahi80/shop")
    admin.register("coder", "claude-code", ["code"], workspaces=["shop"])
    return Client(hub, admin.add_machine("hosted-test")["token"])


# ---------- the config ----------
def write(path: Path, text: str, mode: int = 0o600) -> Path:
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


def test_config_names_workspaces_tokens_and_limits(tmp_path):
    (tmp_path / "globex.token").write_text("ac_mch_globex\n", encoding="utf-8")
    cfg = load_config(write(tmp_path / "runner.toml", """
image = "agentcollab-runner:1"
name = "hosted-vm1"
[limits]
memory = "2g"
cpus = "1.5"
pids = 256
network = "agentcollab-runners"
[[workspace]]
url = "https://acme.agentcollab.example.com/"
machine_token = "ac_mch_acme"
accept = 3
accept_in = ["shop"]
[[workspace]]
url = "https://globex.agentcollab.example.com"
machine_token_file = "globex.token"
clone = "https://globex.agentcollab.example.com/git/{repo}.git"
"""))
    assert (cfg.name, cfg.image, cfg.clis) == ("hosted-vm1", "agentcollab-runner:1", ("claude", "codex", "hermes"))
    assert (cfg.limits.memory, cfg.limits.cpus, cfg.limits.pids, cfg.limits.work) == ("2g", "1.5", 256, "8g")
    acme, globex = cfg.workspaces
    assert (acme.url, acme.name, acme.machine_token, acme.accept, acme.accept_in) == (
        "https://acme.agentcollab.example.com", "acme", "ac_mch_acme", 3, ("shop",))
    assert (globex.name, globex.machine_token, globex.accept) == ("globex", "ac_mch_globex", 0)
    assert "ac_mch" not in repr(acme)                       # a token is not printed with its workspace


@pytest.mark.parametrize(("text", "says"), [
    ('[[workspace]]\nurl = "https://a.example.com"\nmachine_token = "t"\n', "which image"),
    ('image = "i"\n', "no [[workspace]]"),
    ('image = "i"\n[[workspace]]\nurl = "https://a.example.com"\n', "no machine_token"),
    ('image = "i"\n[[workspace]]\nmachine_token = "t"\n', "no url"),
    ('image = "i"\n[[workspace]]\nurl = "ftp://a"\nmachine_token = "t"\n', "expected https://"),
    ('image = "i"\n[limits]\nram = "1g"\n[[workspace]]\nurl = "https://a.example.com"\nmachine_token = "t"\n',
     "has no ram"),
    ('image = "i"\nclis = ["emacs"]\n[[workspace]]\nurl = "https://a.example.com"\nmachine_token = "t"\n',
     "emacs is not a CLI"),
    ('image = "i"\n[[workspace]]\nurl = "https://a.example.com"\nmachine_token = "t"\n'
     '[[workspace]]\nurl = "https://a.example.com/"\nmachine_token = "u"\n', "listed twice"),
    ('image = "i"\n[[workspace]\n', "runner.toml"),
    ('image = "i"\n[[workspace]]\nurl = "https://a.example.com"\nmachine_token = "t"\nclone = "{host}/{repo}"\n',
     "takes {repo} and {url} only"),
])
def test_a_config_that_cannot_work_says_why(tmp_path, text, says):
    with pytest.raises(RunnerError, match=re.escape(says)):
        load_config(write(tmp_path / "runner.toml", text))


def test_a_config_with_tokens_that_others_can_read_is_refused(tmp_path):
    path = write(tmp_path / "runner.toml", 'image = "i"\n[[workspace]]\nurl = "https://a.example.com"\n'
                                           'machine_token = "ac_mch_secret"\n', mode=0o644)
    if os.name == "nt":         # no POSIX modes: nothing to refuse
        assert load_config(path).workspaces[0].machine_token == "ac_mch_secret"
        return
    with pytest.raises(RunnerError, match="chmod 600") as e:
        load_config(path)
    assert "ac_mch_secret" not in str(e.value)


def test_the_command_line_checks_a_config(tmp_path, capsys):
    path = write(tmp_path / "runner.toml", 'image = "img:1"\nname = "hosted-x"\n[[workspace]]\n'
                                           'url = "https://a.example.com"\nmachine_token = "ac_mch_secret"\n')
    cli.main(["runner", "--config", str(path), "--check"])
    out = capsys.readouterr().out
    assert "hosted-x: 1 workspace(s) (https://a.example.com), image img:1" in out and "ac_mch" not in out
    with pytest.raises(SystemExit, match="no \\[\\[workspace\\]\\]"):
        cli.main(["runner", "--config", str(write(tmp_path / "empty.toml", 'image = "i"\n'))])


def test_a_container_is_given_the_hub_and_its_gateway_and_nothing_else():
    env = container_env("https://acme.example.com", "ac_agent_tok", "hosted-vm1")
    assert set(env) == BOX_ENV
    assert env["ANTHROPIC_BASE_URL"] == "https://acme.example.com/llm/anthropic"
    assert env["OPENAI_BASE_URL"] == "https://acme.example.com/llm/openai/v1"
    assert env["OPENROUTER_BASE_URL"] == "https://acme.example.com/llm/openrouter/v1"
    assert {env[k] for k in ("AGENTCOLLAB_TOKEN", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY",
                             "OPENROUTER_API_KEY")} == {"ac_agent_tok"}
    assert container_env("https://a.example.com", "t", "m", hermes_model="x/y")["AGENTCOLLAB_HERMES_MODEL"] == "x/y"
    proxied = container_env("https://acme.example.com", "t", "m", proxy="http://egress:3128")
    assert set(proxied) - BOX_ENV == {"HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"}


# ---------- the containers ----------
@docker_only
def test_a_worker_runs_in_a_hardened_container_with_only_its_own_environment(docker, host_secrets, laptop, admin,
                                                                             hub, tmp_path):
    d = hosted(laptop, hub, tmp_path)
    d.refresh(force=True)
    d.step()                                            # the runner reports; its CLIs are the image's
    assert [m["clis"] for m in admin.machines()] == [["claude", "codex", "hermes"]]
    assert d.cannot("qwen", ["shop"]).startswith("the hosted runner's image has no qwen")
    admin.start_agent("coder", "hosted-test", "claude")
    d.step()
    r = d.running[("coder", "shop")]
    name = d.container(r)
    box = until(lambda: docker()["containers"].get(name))
    run = docker()["calls"][-1]
    token = box["env"]["AGENTCOLLAB_TOKEN"]
    assert run == [
        "run", "--name", name,
        "--label", "agentcollab.runner=hosted-test", "--label", "agentcollab.workspace=acme",
        "--label", "agentcollab.project=shop", "--label", "agentcollab.agent=coder",
        "--label", "agentcollab.command=worker",
        "--user", "10001:10001", "--read-only", "--init",
        "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=512m",     # noqa: S108  a tmpfs inside the container
        "--tmpfs", "/work:rw,nosuid,nodev,exec,size=8g,uid=10001,gid=10001",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--pids-limit", "512", "--memory", "4g", "--cpus", "2",
        *[x for k in sorted(BOX_ENV) for x in ("-e", k)],
        "agentcollab-runner:test", "https://github.com/mahi80/shop.git", "/work/shop",
        "python", "-m", "agentcollab.cli", "worker", "--preset", "claude", "--repo", "/work/shop",
        "--workspace", "shop"]
    assert not {"-v", "--volume", "--mount", "--privileged", "--cap-add"} & set(run)
    assert "docker.sock" not in " ".join(run) and token not in " ".join(run)     # values never on a command line
    assert box["env"] == container_env(hub, token, "hosted-test")
    assert token.startswith("ac_") and token != laptop.token
    seen = json.dumps(box["env"])
    for value in HOST_SECRETS.values():
        assert value not in seen
    assert not any(v.startswith(("sk-", "ghp_", "ac_admin")) for v in box["env"].values())
    for k, value in HOST_SECRETS.items():           # the docker client itself is not handed them either
        assert box["client_env"].get(k) != value
    assert r.proc.poll() is None and admin.fleet()["agents"][0]["state"] in ("running", "starting")
    d.step()
    assert admin.fleet()["agents"][0]["state"] == "running"
    d.shutdown()


@docker_only
def test_limits_and_the_egress_network_come_from_the_config(docker, laptop, admin, hub, tmp_path):
    d = hosted(laptop, hub, tmp_path, memory="1g", cpus="0.5", pids=64, tmp="64m", work="1g", user="2000:3000",
               network="agentcollab-runners", proxy="http://egress:3128", clone="{url}/git/{repo}.git")
    d.refresh(force=True)
    d.step()
    admin.start_agent("coder", "hosted-test", "codex", parallel=2)
    d.step()
    name = d.container(d.running[("coder", "shop")])
    box = until(lambda: docker()["containers"].get(name))
    run = docker()["calls"][-1]
    for flag, value in (("--memory", "1g"), ("--cpus", "0.5"), ("--pids-limit", "64"), ("--user", "2000:3000"),
                        ("--network", "agentcollab-runners")):
        assert run[run.index(flag) + 1] == value
    assert "/work:rw,nosuid,nodev,exec,size=1g,uid=2000,gid=3000" in run
    assert "/tmp:rw,nosuid,nodev,noexec,size=64m" in run      # noqa: S108  a tmpfs inside the container
    assert run[-4:] == ["--workspace", "shop", "--parallel", "2"]
    assert f"{hub}/git/mahi80/shop.git" in run          # a clone through the hub, which holds the repo's access
    assert box["env"]["HTTPS_PROXY"] == "http://egress:3128"
    d.shutdown()


@docker_only
def test_a_stopped_worker_takes_its_container_with_it(docker, laptop, admin, hub, tmp_path):
    d = hosted(laptop, hub, tmp_path)
    d.refresh(force=True)
    d.step()
    admin.start_agent("coder", "hosted-test", "claude")
    d.step()
    r = d.running[("coder", "shop")]
    name, proc = d.container(r), r.proc
    until(lambda: docker()["containers"].get(name))
    admin.stop_agent("coder")
    d.step()
    s = docker()
    assert s["containers"] == {} and ("coder", "shop") not in d.running
    assert s["calls"][-2:] == [["stop", "--time", "10", name], ["rm", name]]   # stopped, then removed
    assert proc.wait(10) == 143                                                # the worker's process ended with it
    assert not d.containers


@docker_only
def test_a_worker_that_died_is_removed_before_the_next_starts(docker, laptop, admin, hub, tmp_path):
    clock = [1000.0]
    d = hosted(laptop, hub, tmp_path)
    d.clock = lambda: clock[0]
    d.refresh(force=True)
    d.step()
    admin.start_agent("coder", "hosted-test", "claude")
    d.step()
    r = d.running[("coder", "shop")]
    name, proc = d.container(r), r.proc
    until(lambda: docker()["containers"].get(name))
    subprocess.run([docker.shim, "stop", name], check=True, capture_output=True)    # it ended by itself
    proc.wait(10)
    d.step()
    assert r.state == "restarting" and r.proc is None and "exited with code 143" in r.error
    assert docker()["containers"][name]["state"] == "exited"        # still there, until another takes its place
    clock[0] += 10
    d.step()
    until(lambda: docker()["verbs"].count("run") == 2)      # docker run is started, and says so a moment later
    s = docker()
    assert s["calls"][-3:-1] == [["stop", "--time", "10", name], ["rm", name]] and s["calls"][-1][0] == "run"
    assert s["containers"][name]["state"] == "running" and r.state == "running"
    d.shutdown()
    assert docker()["containers"] == {}


@docker_only
def test_containers_an_earlier_runner_left_behind_are_removed(docker, laptop, admin, hub, tmp_path):
    first = hosted(laptop, hub, tmp_path)
    first.refresh(force=True)
    first.step()
    admin.start_agent("coder", "hosted-test", "claude")
    first.step()
    name = first.container(first.running[("coder", "shop")])
    until(lambda: docker()["containers"].get(name))
    # the first runner was killed: its container runs on. One for another workspace on this server is not its own.
    subprocess.Popen([docker.shim, "run", "--name", "other", "--label", "agentcollab.runner=hosted-test",
                      "--label", "agentcollab.workspace=globex", "img", "sleep"], stdout=subprocess.DEVNULL)
    until(lambda: "other" in docker()["containers"])
    second = hosted(laptop, hub, tmp_path)
    second.halt.set()
    second.run()
    assert set(docker()["containers"]) == {"other"}
    subprocess.run([docker.shim, "stop", "other"], check=True, capture_output=True)


def second_hub(tmp_path):
    gh = GitHub(token="ghtest", transport=httpx.MockTransport(FakeGitHub().handler))
    server, t, url = _serve(create_app(str(tmp_path / "second.db"), "ac_admin_two", "mahi", github=gh,
                                       files_dir=str(tmp_path / "files-two")))
    return server, t, url


@docker_only
def test_two_workspaces_stay_apart_and_one_that_fails_stops_neither(docker, host_secrets, laptop, admin, hub,
                                                                      tmp_path):
    server, t, other = second_hub(tmp_path)
    try:
        admin2 = Client(other, "ac_admin_two")
        admin2.create_workspace("shop", "globex/shop")              # the same names, in another workspace
        admin2.register("coder", "codex", ["code"], workspaces=["shop"])
        laptop2 = Client(other, admin2.add_machine("hosted-test")["token"])
        cfg = runners.Config(image="agentcollab-runner:test", name="hosted-test", log_dir=tmp_path / "logs",
                             workspaces=[Workspace(hub, laptop.token, name="acme"),
                                         Workspace(other, laptop2.token, name="globex"),
                                         Workspace("http://127.0.0.1:9", "ac_mch_nowhere", name="away")])
        logs: list[str] = []
        run = Runner(cfg, log=logs.append, backoff=0.2)
        threads = run.start()
        until(lambda: len(run.daemons) == 2 and all(d.repos for d in run.daemons.values()))
        until(lambda: "http://127.0.0.1:9" in run.errors)
        admin.start_agent("coder", "hosted-test", "claude")
        admin2.start_agent("coder", "hosted-test", "codex")
        boxes = until(lambda: len(docker()["containers"]) == 2 and docker()["containers"], timeout=40)
        by_workspace = {b["labels"]["agentcollab.workspace"]: b for b in boxes.values()}
        acme, globex = by_workspace["acme"], by_workspace["globex"]
        assert (acme["env"]["AGENTCOLLAB_URL"], globex["env"]["AGENTCOLLAB_URL"]) == (hub, other)
        assert acme["env"]["ANTHROPIC_BASE_URL"] == f"{hub}/llm/anthropic"
        assert globex["env"]["OPENAI_BASE_URL"] == f"{other}/llm/openai/v1"
        assert acme["command"][0] == "https://github.com/mahi80/shop.git"
        assert globex["command"][0] == "https://github.com/globex/shop.git"
        ta, tg = acme["env"]["AGENTCOLLAB_TOKEN"], globex["env"]["AGENTCOLLAB_TOKEN"]
        assert ta != tg
        assert Client(hub, ta).me()["name"] == "coder" and Client(other, tg).me()["name"] == "coder"
        with pytest.raises(Exception, match="401"):
            Client(other, ta).me()                          # one workspace's agent token is nothing in another
        for box in boxes.values():
            assert set(box["env"]) == BOX_ENV and not any(v in json.dumps(box["env"]) for v in HOST_SECRETS.values())
        assert all("ac_mch" not in line and ta not in line and tg not in line for line in logs)
        run.stop()
        for th in threads:
            th.join(60)
        assert not any(th.is_alive() for th in threads)
        assert docker()["containers"] == {}                 # the runner ended, and took every container with it
    finally:
        server.should_exit = True
        t.join(5)


def test_a_token_that_is_not_this_runners_laptop_is_refused(hub, admin, laptop):
    cfg = runners.Config(image="i", name="hosted-other", workspaces=[])
    run = Runner(cfg)
    with pytest.raises(RunnerError, match="hosted-test's"):
        run.daemon_for(Workspace(hub, laptop.token))
    with pytest.raises(RunnerError, match="not a laptop's token"):
        run.daemon_for(Workspace(hub, admin.token))


def test_without_docker_the_runner_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTCOLLAB_DOCKER", str(tmp_path / "no-docker"))
    path = write(tmp_path / "runner.toml", 'image = "i"\n[[workspace]]\nurl = "https://a.example.com"\n'
                                           'machine_token = "t"\n')
    with pytest.raises(SystemExit, match="not on this server's PATH"):
        cli.main(["runner", "--config", str(path)])
