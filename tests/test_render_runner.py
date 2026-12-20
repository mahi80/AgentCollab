"""A hosted runner where Docker cannot run (a Render worker): it learns its workspaces from the platform, and each
worker is a process with its own HOME and clone, removed with it."""
from __future__ import annotations

import os
import re
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from agentcollab import runner
from agentcollab.daemon import Running

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the process runner is for Linux hosts")


def test_a_runner_set_up_by_its_environment():
    with pytest.raises(runner.RunnerError, match="AGENTCOLLAB_RUNNER_PLATFORM"):
        runner.config_from_env({})
    cfg = runner.config_from_env({"AGENTCOLLAB_RUNNER_PLATFORM": "https://app.vajra.ink",
                                  "AGENTCOLLAB_RUNNER_KEY": "secret-key-x", "AGENTCOLLAB_RUNNER_NAME": "hosted-render",
                                  "AGENTCOLLAB_RUNNER_CLIS": "claude"})
    assert (cfg.mode, cfg.name, cfg.clis, cfg.workspaces) == ("process", "hosted-render", ("claude",), [])
    assert cfg.enrol.clone == "{url}/git/{repo}.git" and cfg.enrol.accept == 2
    assert "secret-key-x" not in repr(cfg.enrol)


def test_the_platform_enrols_a_runner_in_every_active_workspace(tmp_path):
    from agentcollab import platform as plat
    from tests.test_platform import DOMAIN, KEY, FakeGoogle
    google = FakeGoogle()
    p = plat.Platform(DOMAIN, str(tmp_path / "platform"), KEY, google=google, owners=["owner@example.com"],
                      files_root=tmp_path / "files", hub_options={"reap_interval": 3600},
                      billing_env={"AGENTCOLLAB_RUNNER_KEY": "runner-secret"})
    with TestClient(p, base_url=f"http://app.{DOMAIN}") as browser:
        google.next = "mahi@example.com"
        browser.get("/auth/start", follow_redirects=False)
        browser.get("/auth/google", params={"code": "c", "state": "s"})
        t = re.search(r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)
        for slug in ("acme", "globex"):
            browser.post("/spaces", data={"name": slug, "slug": slug, "csrf": t}, follow_redirects=False)
        ask = {"name": "hosted-render", "known": []}
        assert browser.post("/runner/enrol", json=ask).status_code == 404                     # no key: nothing
        assert browser.post("/runner/enrol", json=ask, headers={"Authorization": "Bearer wrong"}).status_code == 404
        h = {"Authorization": "Bearer runner-secret"}
        got = browser.post("/runner/enrol", json=ask, headers=h).json()["workspaces"]
        assert sorted(w["url"] for w in got) == [f"https://acme.{DOMAIN}", f"https://globex.{DOMAIN}"]
        tok = next(w["token"] for w in got if w["slug"] == "acme")
        who = browser.get(f"http://acme.{DOMAIN}/api/machine", headers={"Authorization": f"Bearer {tok}"}).json()
        assert who == {"name": "hosted-render", "owner": "mahi", "hosted": True}
        again = browser.post("/runner/enrol", json={**ask, "known": [w["url"] for w in got]}, headers=h).json()
        assert again["workspaces"] == []                                           # what it serves is not re-made
        bad = browser.post("/runner/enrol", json={"name": "my-laptop", "known": []}, headers=h)
        assert bad.status_code == 400


def test_the_runner_starts_serving_what_it_is_enrolled_in():
    cfg = runner.config_from_env({"AGENTCOLLAB_RUNNER_PLATFORM": "https://app.x", "AGENTCOLLAB_RUNNER_KEY": "k",
                                  "AGENTCOLLAB_RUNNER_NAME": "hosted-render"})
    seen = []

    class Answer:
        status_code = 200

        @staticmethod
        def json():
            return {"workspaces": [{"url": "https://acme.x", "token": "ac_mch_1"}]}

    def post(url, json, headers, timeout):
        seen.append((url, json, headers))
        return Answer()
    r = runner.Runner(cfg)
    new = r.enrol_once(post=post)
    assert [w.url for w in new] == ["https://acme.x"] and new[0].clone == "{url}/git/{repo}.git"
    assert seen[0][0] == "https://app.x/runner/enrol" and seen[0][2] == {"Authorization": "Bearer k"}
    assert r.enrol_once(post=post) == []          # known now: asked about, not added twice
    assert seen[1][1]["known"] == ["https://acme.x"]


class FakeClient:
    url = "https://acme.x"

    def machine_projects(self, name):
        return [{"name": "shop", "repo": "o/shop"}, {"name": "advice", "repo": "local/advice"}]


def test_a_worker_without_docker_has_its_own_home_and_clone(tmp_path):
    origin = tmp_path / "o" / "shop.git"
    src = tmp_path / "src"
    subprocess.run(["git", "init", "-q", "-b", "main", str(src)], check=True)
    (src / "README").write_text("the shop")
    env = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "a",
           "GIT_COMMITTER_EMAIL": "a@x"}
    subprocess.run(["git", "-C", str(src), "add", "."], check=True)
    subprocess.run(["git", "-C", str(src), "commit", "-qm", "one"], check=True, env=env)
    subprocess.run(["git", "clone", "-q", "--bare", str(src), str(origin)], check=True)
    ws = runner.Workspace(url="https://acme.x", machine_token="m", clone=f"file://{tmp_path}/{{repo}}.git")
    os.environ["OPENAI_API_KEY"] = "sk-of-the-runner"
    try:
        d = runner.ProcessDaemon(FakeClient(), {}, name="hosted-render", workspace=ws, image_clis=("claude",),
                                 log_dir=tmp_path / "logs", work_dir=tmp_path / "work", log=lambda *_: None)
        d.refresh(force=True)
        assert list(d.repos) == ["shop"]                          # the hub's own work is not served here
        r = Running(agent="shop-backend", workspace="shop", want=("claude", 1, False))
        d._starting = r
        argv = d.argv({"preset": "claude", "parallel": 1, "ask_permission": False}, "shop")
        assert argv[argv.index("--repo") + 1] == str(d.folder(r) / "shop")
        show = [sys.executable, "-c", "import os,pathlib;print(pathlib.Path('README').read_text());"
                "print(os.environ['HOME']);print(os.environ.get('OPENAI_API_KEY'));"
                "print(os.environ['ANTHROPIC_AUTH_TOKEN'])"]
        log = tmp_path / "w.log"
        r.proc = d.spawn(show, {"AGENTCOLLAB_TOKEN": "agent-tok"}, log)
        d._starting = None
        r.proc.wait(60)
        out = log.read_text()
        assert "the shop" in out and str(d.folder(r) / "home") in out
        assert "sk-of-the-runner" not in out and "agent-tok" in out        # the gateway's key is the agent's own
        cfg = (d.folder(r) / "home" / ".gitconfig").read_text()
        assert "extraHeader = Authorization: Bearer agent-tok" in cfg and "[http \"https://acme.x/\"]" in cfg
        d.stop(r)
        assert not d.folder(r).exists()
    finally:
        os.environ.pop("OPENAI_API_KEY", None)


def test_the_scaler_sees_demand_and_retires_a_runner_that_is_gone(tmp_path):
    """deploy/aws-runners: the scaler asks how many of the hubs' agents wait for a runner and how busy each runner is,
    and after shutting one down it is forgotten in every workspace (refused while it still reports)."""
    from agentcollab import __version__
    from agentcollab import platform as plat
    from agentcollab.staffing import HUB
    from tests.test_platform import DOMAIN, KEY, FakeGoogle
    google = FakeGoogle()
    p = plat.Platform(DOMAIN, str(tmp_path / "platform"), KEY, google=google, owners=["owner@example.com"],
                      files_root=tmp_path / "files", hub_options={"reap_interval": 3600},
                      billing_env={"AGENTCOLLAB_RUNNER_KEY": "runner-secret"})
    with TestClient(p, base_url=f"http://app.{DOMAIN}") as browser:
        google.next = "mahi@example.com"
        browser.get("/auth/start", follow_redirects=False)
        browser.get("/auth/google", params={"code": "c", "state": "s"})
        t = re.search(r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)
        browser.post("/spaces", data={"name": "acme", "slug": "acme", "csrf": t}, follow_redirects=False)
        h = {"Authorization": "Bearer runner-secret"}
        assert browser.get("/runner/demand").status_code == 404
        assert browser.get("/runner/demand", headers={"Authorization": "Bearer no"}).status_code == 404
        assert browser.get("/runner/demand", headers=h).json() == {"wanted": 0, "waiting": 0, "runners": {}}

        import asyncio
        store = asyncio.run(p.hub("acme")).state.store
        store.create_workspace("app", "mahi80/app")
        for n in ("app-backend-1", "app-backend-2"):
            store.register_agent(n, "claude-code", ["code"], workspaces=["app"], roles=["backend"], owner=HUB)
        store.set_fleet("app-backend-1", "", "claude", HUB, desired="run", managed=True)    # no runner yet
        got = browser.get("/runner/demand", headers=h).json()
        assert (got["wanted"], got["waiting"]) == (2 - 1, 1)
        store.create_workspace("deck", "local/deck")        # the hub's own work: no runner takes it
        store.register_agent("deck-architect", "qwen-code", ["code"], workspaces=["deck"], roles=["architect"],
                             owner=HUB)
        store.set_fleet("deck-architect", "", "qwen", HUB, desired="run", managed=True)
        got = browser.get("/runner/demand", headers=h).json()
        assert (got["wanted"], got["waiting"]) == (1, 1)    # 0.82.16: it starts no VM that would wait forever

        store.claim_machine("hosted-i-0abc", "mahi", hosted=True)
        store.machine_seen("hosted-i-0abc", "ip", __version__, {"app": "/work/app"}, [], clis=["claude"],
                           owner="mahi", accept=2)
        store.update_fleet("app-backend-1", HUB, machine="hosted-i-0abc")
        got = browser.get("/runner/demand", headers=h).json()
        assert got["waiting"] == 0 and got["runners"]["hosted-i-0abc"]["busy"] == 1
        assert got["runners"]["hosted-i-0abc"]["online"] is True
        assert "acme" not in str(got) and "app-backend" not in str(got)            # counts only

        assert browser.post("/runner/retire", json={"name": "hosted-i-0abc"}, headers=h).status_code == 409
        store._x("update machines set last_seen=0 where name='hosted-i-0abc'")    # the VM was shut down
        assert browser.post("/runner/retire", json={"name": "my-laptop"}, headers=h).status_code == 400
        out = browser.post("/runner/retire", json={"name": "hosted-i-0abc"}, headers=h).json()
        assert out == {"retired": "hosted-i-0abc", "workspaces": 1}
        assert store.get_machine("hosted-i-0abc") is None
        assert store.get_fleet("app-backend-1")["machine"] == ""
        assert browser.get("/runner/demand", headers=h).json()["runners"] == {}


def test_a_runner_set_up_by_its_environment_puts_its_containers_on_the_network_it_is_given():
    """Audit, 0.82.55: one runner serves several workspaces, and on Docker's default bridge their containers can
    reach each other. The AWS runners name a network with inter-container traffic off; it reaches docker run."""
    from pathlib import Path
    base = {"AGENTCOLLAB_RUNNER_PLATFORM": "https://app.x", "AGENTCOLLAB_RUNNER_KEY": "k",
            "AGENTCOLLAB_RUNNER_MODE": "docker"}
    assert runner.config_from_env(base).limits.network == ""
    cfg = runner.config_from_env({**base, "AGENTCOLLAB_RUNNER_NETWORK": "acrun"})
    assert cfg.limits.network == "acrun"
    tf = (Path(__file__).parent.parent / "deploy" / "aws-runners" / "vm.sh.tftpl").read_text()
    assert "enable_icc=false" in tf and "AGENTCOLLAB_RUNNER_NETWORK=acrun" in tf
