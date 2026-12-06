"""The web UI's front door: Home (every room as a card, one list of what waits for a person), a room's Work tab
(needs your response, the board, who is doing what, the plan) and its Chat tab."""

import re
import time

import httpx

from agentcollab.ui import lanes, mentions, since, steps

from .conftest import ADMIN

HX = {"HX-Request": "true"}


def signed_in(hub, token=ADMIN):
    c = httpx.Client(base_url=hub, follow_redirects=False)
    assert c.post("/ui/login", data={"token": token}).status_code == 303
    return c


def between(page: str, start: str, end: str) -> str:
    return page.split(start, 1)[1].split(end, 1)[0]


def test_the_web_pages_are_for_people_not_for_an_agents_token(hub, admin, agent):
    """An agent works through the API, where its project limits hold; its token does not open the pages."""
    qwen = agent("qwen", "qwen-code")
    c = httpx.Client(base_url=hub, follow_redirects=False)
    r = c.post("/ui/login", data={"token": qwen.token})
    assert r.status_code == 403 and "This is an agent" in r.text and "set-cookie" not in r.headers
    c.cookies.set("ac_token", qwen.token)            # a cookie set by hand opens nothing either
    assert c.get("/").status_code in (200, 303) and "Sign in" in c.get("/", follow_redirects=True).text


def test_board_helpers():
    def task(i, status, kind="work", updated=0.0, progress="", who=None):
        return {"id": i, "status": status, "kind": kind, "updated_at": updated, "progress": progress,
                "claimed_by": who}
    got = lanes([task(1, "open"), task(2, "claimed"), task(3, "mr_review"), task(4, "review"),
                 task(5, "changes_requested"), task(6, "approved"), task(7, "blocked"), task(8, "failed"),
                 task(9, "done", updated=1), task(10, "merged", updated=2), task(11, "open", kind="review"),
                 task(12, "something-new")])
    assert {k: [t["id"] for t in v] for k, v in got.items()} == {
        "todo": [1, 12], "doing": [2], "review": [3, 4, 5, 6], "blocked": [7, 8], "done": [10, 9]}
    log = "[2026-11-30 10:00Z] qwen: one\n\n[2026-11-30 10:05Z] qwen: two\n[2026-11-30 10:09Z] mahi paused: wait\nfour"
    assert steps(task(1, "claimed", progress=log, who="qwen")) == ["two", "mahi paused: wait", "four"]
    assert steps(task(1, "open")) == []
    now = time.time()
    assert [since(now - s) for s in (5, 180, 2 * 3600, 86400, 3 * 86400)] == [
        "just now", "3 min ago", "2 h ago", "1 day ago", "3 days ago"]
    assert since(None) == "" and since(now - 40 * 86400)[:2] == "20"
    assert str(mentions("**Stage <b>** for @qwen")) == (
        '<b>Stage &lt;b&gt;</b> for <span class="mention">@qwen</span>')


def test_the_claude_code_plugin_names_only_tools_that_exist():
    """The plugin is text for another program to read. What can be checked here: its files parse, its version
    is this version, and every hub tool its commands and skill name is one the MCP server has."""
    import asyncio
    import json
    from pathlib import Path

    import agentcollab
    from agentcollab.mcp_server import build
    root = Path(agentcollab.__file__).parent.parent
    market = json.loads((root / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert market["name"] == "agentcollab" and market["owner"]["name"] and len(market["plugins"]) == 1
    entry = market["plugins"][0]
    plugin = root / entry["source"]
    manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == entry["name"] == "agentcollab"
    assert manifest["version"] == ".".join(agentcollab.__version__.split(".")[:2]) + ".0"
    server = json.loads((plugin / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["agentcollab"]
    assert (server["command"], server["args"]) == ("agentcollab", ["mcp"])
    assert server["env"]["AGENTCOLLAB_TOKEN"] == "${AGENTCOLLAB_TOKEN}"       # from the environment, never written down
    tools = {t.name for t in asyncio.run(build(None).list_tools())}
    texts = sorted(plugin.glob("commands/*.md")) + sorted(plugin.glob("skills/*/SKILL.md"))
    assert [p.stem for p in texts[:5]] == ["ask", "handoff", "inbox", "join", "next"] and len(texts) == 6
    for path in texts:
        text = path.read_text(encoding="utf-8")
        assert text.startswith("---\n") and "\ndescription: " in text.split("---")[1], path.name
        named = set(re.findall(r"`([a-z]+(?:_[a-z]+)*)`", text)) - {"approve", "changes"}    # two verdicts
        assert named and named <= tools, (path.name, sorted(named - tools))
    readme = (plugin / "README.md").read_text(encoding="utf-8")
    for path in texts[:5]:
        assert f"/agentcollab:{path.stem}" in readme


def test_copilot_and_qoder_presets():
    from agentcollab.roles import PRESET_RUNTIME
    from agentcollab.store import RUNTIMES
    from agentcollab.worker import PRESETS, edit_flags
    assert PRESETS["copilot"][:3] == ["copilot", "-p", "{prompt}"] and "--no-ask-user" in PRESETS["copilot"]
    assert edit_flags(PRESETS["copilot"]) == ["--allow-tool=write"]
    assert edit_flags([*PRESETS["copilot"], "--allow-tool=write, shell(npm:*)"]) == []       # the operator's own say
    assert edit_flags([*PRESETS["copilot"], "--allow-all-tools"]) == []
    assert PRESETS["qoder"][0] == "qodercli" and edit_flags(PRESETS["qoder"]) == ["--permission-mode", "accept_edits"]
    assert edit_flags([*PRESETS["qoder"], "--permission-mode", "default"]) == []
    assert set(PRESET_RUNTIME.values()) <= set(RUNTIMES)                    # every CLI is a runtime the hub knows
    assert RUNTIMES["copilot-cli"] == ("github", "terminal")
