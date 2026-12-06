"""Hermes Agent (Nous Research) as a worker: `--preset hermes` runs it over ACP, so what it asks permission for
reaches the people on the hub and it gets the hub's tools; a laptop's daemon may start it too."""
import json
import os
import stat
import sys
from pathlib import Path

from agentcollab import cli, daemon, roles, worker

FAKE = Path(__file__).parent / "fake_acp_agent.py"


def test_the_hermes_preset_runs_hermes_over_acp_with_the_hubs_tools(admin, agent, tmp_path, monkeypatch, hub):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    seen = tmp_path / "seen.json"
    exe = bin_ / ("hermes.cmd" if os.name == "nt" else "hermes")
    if os.name == "nt":
        exe.write_text(f'@"{sys.executable}" "{FAKE}" work\r\n')
    else:
        exe.write_text(f'#!/bin/sh\n[ "$1" = acp ] || exit 9\nexec "{sys.executable}" "{FAKE}" work\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(bin_) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("FAKE_ACP_LOG", str(seen))
    made = {}

    class Caught(worker.Worker):                    # the worker the command line builds, run on one task
        def __init__(self, **kw):
            super().__init__(**kw)
            made["w"] = self

        def step(self, wait=0):
            return None
    monkeypatch.setattr(worker, "Worker", Caught)
    token = admin.register("hermes-builder", "hermes", ["code"])["token"]
    t = admin.create_task("general", "Add the feature file", assignee="hermes-builder")
    cli.main(["--url", hub, "--token", token, "worker", "--preset", "hermes", "--once", "--cwd", str(tmp_path)])
    w = made["w"]
    assert w.adapter.command == ["hermes", "acp"] and w.adapter.mcp is True
    w.adapter.wait = 1                               # nobody answers what it asks here: denied after a second
    w.client.claim(task_id=t["id"])
    code, out = w.run_cli("Add feature.txt", cwd=str(tmp_path), task_id=t["id"])
    assert code == 0 and out.startswith("wrote feature.txt")
    session = json.loads(seen.read_text())["session"]
    assert session["mcpServers"][0]["name"] == "agentcollab"                   # the hub's tools, for the session
    assert next(a for a in admin.agents() if a["name"] == "hermes-builder")["vendor"] == "nous"


def test_hermes_is_a_cli_like_the_others():
    assert worker.PRESETS["hermes"][:3] == ["hermes", "chat", "-q"] and "--oneshot" in worker.PRESETS["hermes"]
    assert "hermes" in daemon.KNOWN and roles.PRESET_RUNTIME["hermes"] == "hermes"
