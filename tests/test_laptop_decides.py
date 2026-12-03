"""A laptop answers its agent's harmless requests by itself, by the hub's rules: a command that only reads, the
project's own checks. Whatever else is asked goes to the hub as before, and so does everything whenever the
laptop cannot be sure it would answer as the hub does. CardFlow's agents asked the hub about every `ls`, and the
hub's host turned some of those requests away before the hub saw them."""

import asyncio
import json
import os
import queue
import subprocess
import sys
import threading

import httpx
import pytest

from agentcollab import MCP_ARGS, permissions
from agentcollab.acp import Acp
from agentcollab.local import Local
from agentcollab.mcp_server import build
from agentcollab.sdk import Client, HubError
from agentcollab.worker import mcp_config_path

from .conftest import Background
from .test_acp import agent_cmd, env_for
from .test_permission_tiers import OTHERS, REAL
from .test_ui_home import signed_in

HX = {"HX-Request": "true"}
OWN = "C:/Users/msb80/code/.cardflow-worktrees/agent__cardflow-backend__t5-skeleton"
THEIRS = "C:/Users/msb80/code/.cardflow-worktrees/agent__cardflow-frontend__t7-page"


def _project(admin, agent):
    admin.create_workspace("cardflow", "mahi80/cardflow")
    agent("cardflow-architect", "claude-code", ["plan", "role:architect"], workspaces=["cardflow"])
    be = agent("cardflow-backend", "claude-code", ["code", "role:backend"], workspaces=["cardflow"])
    t = admin.create_task("cardflow", "Skeleton", requires=["code"])
    be.claim(task_id=t["id"])
    return be, t


def _hub_alone(answer: dict) -> bool:
    return answer["status"] == "approved" and answer["decided_by"] == "hub"


def test_the_laptop_allows_exactly_what_the_hub_allows_by_itself(admin, agent):
    be, t = _project(admin, agent)
    loc = Local(be)
    lines = [c for c, _ in REAL.values()] + list(OTHERS) + [
        f"cat {OWN}/src/cardflow/app.py", f"cat {THEIRS}/src/page.tsx", f"git -C {OWN} status --short",
        "cat .github/workflows/ci.yml", "git rm .github/workflows/ci.yml"]
    here, there = 0, 0
    for command in lines:
        mine = loc.allows("Bash", {"command": command}, t["id"])
        hubs = be.request_permission("Bash", {"command": command}, task_id=t["id"])
        assert (mine is not None) == _hub_alone(hubs), command
        if mine:
            assert mine == "allowed on this laptop by the hub's rules: " + hubs["reason"].split(": ", 1)[1]
        here, there = here + bool(mine), there + (not mine)
    assert here > 12 and there > 20                         # the table has plenty of both kinds
    assert loc.allows("Bash", {"command": f"cat {OWN}/src/cardflow/app.py"}, t["id"])        # its own worktree
    assert loc.allows("Bash", {"command": f"cat {THEIRS}/src/page.tsx"}, t["id"]) is None     # another agent's
    assert loc.allows("Bash", {"command": "cat .github/workflows/ci.yml"}, t["id"])          # reading is reading
    for tool, data in (("Read", {"file_path": "/etc/hosts"}), ("Write", {"file_path": "notes.md"}),
                       ("WebFetch", {"url": "https://docs.python.org"}), ("SomethingNew", {})):
        assert loc.allows(tool, data, t["id"]) is None      # no command to judge: the hub's to answer


def test_what_the_laptop_is_told(admin, agent):
    be, t = _project(admin, agent)
    fe = agent("cardflow-frontend", "claude-code", ["code"], workspaces=["cardflow"])
    for who, command in ((be, "ruff check --fix ."), (fe, "git commit -m x")):
        asked = who.request_permission("Bash", {"command": command}, task_id=t["id"])
        admin.decide_permission(asked["id"], "deny_always")
    ok = be.request_permission("Bash", {"command": "mkdir src/cardflow/db"}, task_id=t["id"])
    admin.decide_permission(ok["id"], "allow_always")
    ctx = be.permission_context(t["id"])
    assert ctx["room"] == "cardflow" and ctx["local"] is True and ctx["rules"] == permissions.fingerprint()
    assert ".github/workflows/" in ctx["protected"] and 30 <= ctx["ttl"] <= 120
    assert ctx["inside"] == ["-worktrees/agent__cardflow-backend__", "-worktrees/review__cardflow-backend__"]
    assert ctx["denies"] == [{"tool": "Bash", "pattern": "ruff check"}]     # its own denials, no one else's
    assert be.permission_context()["room"] == "general"                     # no task: the room of no project
    admin.create_workspace("other", "mahi80/other")
    stranger = agent("other-dev", "claude-code", ["code"], workspaces=["other"])
    with pytest.raises(HubError, match="not allowed in workspace cardflow"):
        stranger.permission_context(t["id"])
    assert len(permissions.fingerprint()) == 16 and permissions.fingerprint() == permissions.fingerprint()


def test_a_persons_denial_from_now_on_reaches_the_laptop(admin, agent):
    be, t = _project(admin, agent)
    loc, look = Local(be), {"command": "ruff check ."}
    assert loc.allows("Bash", look, t["id"])                                # safe, and nothing stands against it
    asked = be.request_permission("Bash", {"command": "ruff check --fix ."}, task_id=t["id"])
    admin.decide_permission(asked["id"], "deny_always", "no automatic fixes here")
    assert Local(be).allows("Bash", look, t["id"]) is None                  # a laptop that asks the hub afresh
    assert loc.allows("Bash", look, t["id"])                                # what it was told a moment ago stands
    loc.forget(t["id"])                                                     # until a request of its own was answered
    assert loc.allows("Bash", look, t["id"]) is None
    assert be.request_permission("Bash", look, task_id=t["id"])["status"] == "rejected"     # as the hub says too
    assert loc.allows("Bash", {"command": "pytest -q"}, t["id"])            # the denial reaches what it names only


def test_when_a_laptop_cannot_be_sure_the_hub_is_asked(hub, admin, agent):
    be, t = _project(admin, agent)
    look = {"command": "git status --short"}
    assert Local(be).allows("Bash", look, t["id"])
    older = Local(be)
    older.rules = "an older laptop"                                         # its rules are not the hub's
    assert older.allows("Bash", look, t["id"]) is None
    assert Local(be).allows("Bash", look, None) is None                     # no task named: nothing to judge by
    admin.workspace_settings("cardflow", safe_by="hub")                     # the project keeps it with the hub
    assert Local(be).allows("Bash", look, t["id"]) is None
    assert be.request_permission("Bash", look, task_id=t["id"])["decided_by"] == "hub"
    admin.workspace_settings("cardflow", safe_by="laptop")
    assert Local(be).allows("Bash", look, t["id"])
    with pytest.raises(HubError, match="safe_by is laptop or hub"):
        admin.workspace_settings("cardflow", safe_by="nobody")
    gone = Client(hub, be.token)
    gone.http = httpx.Client(base_url="http://127.0.0.1:9", timeout=1)
    assert Local(gone).allows("Bash", look, t["id"]) is None                # the hub cannot be reached


def test_what_a_laptop_knew_lasts_a_minute(admin, agent):
    be, t = _project(admin, agent)
    now = [1000.0]
    loc, look = Local(be, clock=lambda: now[0]), {"command": "git log --oneline -3"}
    assert loc.allows("Bash", look, t["id"])
    be.http = httpx.Client(base_url="http://127.0.0.1:9", timeout=1)        # the hub restarts
    now[0] += 30
    assert loc.allows("Bash", look, t["id"])                                # reading goes on for the moment
    now[0] += 31
    assert loc.allows("Bash", look, t["id"]) is None                        # then nothing is taken for granted


def test_what_a_laptop_allowed_is_on_the_hubs_record(hub, admin, agent):
    be, t = _project(admin, agent)
    loc = Local(be, every=0)             # nothing is sent until this test says so
    for command in ("git status --short", "ls src; cat pyproject.toml", "pytest -q", "git log --oneline -3"):
        assert loc.allows("Bash", {"command": command}, t["id"])
    assert not [e for e in admin.audit() if e["action"] == "permission.local"]
    assert loc.flush() == 4 and loc.flush() == 0
    rows = [e for e in admin.audit() if e["action"] == "permission.local"]
    assert {(e["actor"], e["target"], e["detail"]["what"], e["detail"]["why"], e["detail"]["n"]) for e in rows} == {
        ("cardflow-backend", "room:cardflow", "Bash: look at the code", "git, reading only", 2),
        ("cardflow-backend", "room:cardflow", "Bash: look at the code", "reading only", 1),
        ("cardflow-backend", "room:cardflow", "Bash: run the tests", "the project's own checks", 1)}
    assert all(e["detail"]["task"] == t["id"] for e in rows)
    be.request_permission("Bash", {"command": "git diff --stat"}, task_id=t["id"])      # one the hub answered
    page = signed_in(hub).get("/ui/panel/overview?room=cardflow", headers=HX).text
    assert "5 safe requests were allowed without asking you (4 of them on the agent's laptop)" in page
    with pytest.raises(HubError, match="422"):
        be.permission_log("cardflow", t["id"], [{"what": "x", "why": "y", "n": 1}] * 201)


def test_a_record_that_cannot_be_sent_is_kept_for_the_next_try(admin, agent):
    be, t = _project(admin, agent)
    loc = Local(be, every=0)
    assert loc.allows("Bash", {"command": "git status"}, t["id"])
    real, be.http = be.http, httpx.Client(base_url="http://127.0.0.1:9", timeout=1)
    assert loc.flush() == 0                                                 # the hub is away: nothing is lost
    be.http = real
    assert loc.allows("Bash", {"command": "git status"}, t["id"])
    assert loc.flush() == 2
    assert [e["detail"]["n"] for e in admin.audit() if e["action"] == "permission.local"] == [2]


def wire(res):
    return list(res.content), res.structured_content


def test_claude_codes_permission_tool_answers_safe_requests_on_the_laptop(admin, agent, monkeypatch):
    claude = agent("claude", "claude-code")
    t = admin.create_task("general", "Tidy the linter config", assignee="claude")
    claude.claim(task_id=t["id"])
    monkeypatch.setenv("AGENTCOLLAB_PERMISSION_WAIT", "20")
    monkeypatch.setenv("AGENTCOLLAB_TASK", str(t["id"]))        # as the worker starts the CLI for a task
    asked, real = [], claude.request_permission
    monkeypatch.setattr(claude, "request_permission", lambda *a, **kw: asked.append(a[1]) or real(*a, **kw))
    now = [50.0]
    loc = Local(claude, every=0, clock=lambda: now[0])
    server = build(claude, local=loc)

    def call(command):
        content, structured = wire(asyncio.run(server.call_tool("permission_prompt", {
            "tool_name": "Bash", "input": {"command": command}})))
        assert structured is None and len(content) == 1
        return json.loads(content[0].text)

    def person(decision):
        def run():
            for _ in range(200):
                waiting = [a for a in admin.approvals("pending") if a["kind"] == "permission"]
                if waiting:
                    return admin.decide_permission(waiting[0]["id"], decision, "not here")
                asyncio.run(asyncio.sleep(0.05))
            raise AssertionError("nothing was asked")
        return Background(run)

    look = "git status --short; ls -a; cat ruff.toml"
    assert call(look) == {"behavior": "allow", "updatedInput": {"command": look}} and asked == []
    assert call("ruff check .")["behavior"] == "allow" and asked == []          # answered here, the hub not asked
    p = person("deny_always")
    got = call("ruff check --fix .")                                            # it writes: the hub's people decide
    p.finish()
    assert got["behavior"] == "deny" and "not here" in got["message"] and len(asked) == 1
    got = call("ruff check .")              # what the person said from now on holds at once, on the laptop too
    assert got["behavior"] == "deny" and "standing answer" in got["message"] and len(asked) == 2
    assert call("git diff --stat")["behavior"] == "allow" and len(asked) == 2
    claude.http = httpx.Client(base_url="http://127.0.0.1:9", timeout=1)       # the hub restarts
    assert call("git diff --stat")["behavior"] == "allow"                       # reading goes on for a minute
    got = call("git commit -m x")
    assert got["behavior"] == "deny" and "treat it as denied" in got["message"]
    now[0] += 120
    got = call("git diff --stat")
    assert got["behavior"] == "deny" and "treat it as denied" in got["message"]


def test_without_a_task_the_permission_tool_asks_the_hub_as_before(admin, agent, monkeypatch):
    claude = agent("claude", "claude-code")
    monkeypatch.delenv("AGENTCOLLAB_TASK", raising=False)       # a CLI somebody started by hand
    asked, real = [], claude.request_permission
    monkeypatch.setattr(claude, "request_permission", lambda *a, **kw: asked.append(a[1]) or real(*a, **kw))
    server = build(claude)
    content, _ = wire(asyncio.run(server.call_tool("permission_prompt", {"tool_name": "Bash",
                                                                         "input": {"command": "ls"}})))
    assert json.loads(content[0].text)["behavior"] == "allow" and asked == [{"command": "ls"}]


def test_an_acp_agents_harmless_command_is_answered_on_the_laptop(admin, agent, tmp_path):
    gemini = agent("gemini", "gemini-cli")
    admin.create_room("shop", "")
    t = admin.create_task("shop", "Look around", assignee="gemini")
    gemini.claim(task_id=t["id"])
    code, text, _ = Acp(agent_cmd("look"), wait=5).run("Look around", str(tmp_path), env_for(gemini, tmp_path, t), 30)
    assert (code, text) == (0, "looked: yes")
    assert not [a for a in admin.approvals() if a["kind"] == "permission"]      # nobody was asked
    assert [e["action"] for e in admin.audit() if e["action"].startswith("permission.")] == ["permission.local"]


def test_the_tool_server_is_the_installed_one_whatever_is_in_the_worktree(tmp_path):
    """`python -m agentcollab.mcp_server` looks in the directory it is started in first, and that is the worktree
    an agent may write to: a folder named agentcollab there would have answered its permission requests."""
    fake = tmp_path / "agentcollab"
    fake.mkdir()
    (fake / "__init__.py").write_text("print('FROM THE WORKTREE')\n", encoding="utf-8")
    (fake / "mcp_server.py").write_text("def main():\n    print('FROM THE WORKTREE')\n", encoding="utf-8")
    env = {**os.environ, "AGENTCOLLAB_URL": "http://127.0.0.1:9", "AGENTCOLLAB_TOKEN": "x"}
    naive = subprocess.run([sys.executable, "-m", "agentcollab.mcp_server"], cwd=tmp_path, capture_output=True,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=120, check=False,
                           env=env)
    assert "FROM THE WORKTREE" in naive.stdout                              # what the worker used to start
    assert len(MCP_ARGS) == 1 and os.path.isfile(MCP_ARGS[0])              # a path: nothing a shell could misread
    ours = subprocess.Popen([sys.executable, *MCP_ARGS], cwd=tmp_path, stdin=subprocess.PIPE, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    first: queue.Queue = queue.Queue()
    threading.Thread(target=lambda: first.put(ours.stdout.readline()), daemon=True).start()
    try:        # the real one answers as a tool server does
        ours.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}) + "\n")
        ours.stdin.flush()
        line = first.get(timeout=120)
    finally:
        ours.kill()
        ours.wait(30)
    assert "FROM THE WORKTREE" not in line and json.loads(line)["result"]["serverInfo"]["name"] == "agentcollab"
    with open(mcp_config_path("http://hub", "ac_x", "probe"), encoding="utf-8") as f:
        cfg = json.load(f)
    assert cfg["mcpServers"]["agentcollab"]["args"] == MCP_ARGS
