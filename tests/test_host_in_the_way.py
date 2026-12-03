"""When what stands in front of the hub answers in its place (a firewall's "blocked" page, a sign-in wall, a
redirect), that is said as what it is. CardFlow's agents were told "denied" for requests the hub never saw: its
host's firewall had turned them away, and the people on the hub knew nothing of it."""

import asyncio
import json
import sys

import httpx
import pytest

from agentcollab.local import Local
from agentcollab.mcp_server import build
from agentcollab.sdk import Client, HubBlocked, HubError
from agentcollab.worker import Worker

PAGE = "<!DOCTYPE html><html><head><title>Blocked</title></head><body>Sorry, you have been blocked</body></html>"


def answering(status, body="", kind="text/html; charset=utf-8", **headers):
    def handler(_req):
        return httpx.Response(status, content=body.encode(), headers={"content-type": kind, **headers})
    return Client("http://hub.test", "ac_x", transport=httpx.MockTransport(handler))


def test_a_page_from_the_host_is_not_the_hubs_answer():
    with pytest.raises(HubBlocked) as e:
        answering(403, PAGE, **{"cf-ray": "a64109e89de43ef1"}).me()
    assert str(e.value) == ("403: the hub's host answered with a web page in place of the hub, which never saw "
                            "the request (cf-ray a64109e89de43ef1)")
    assert (e.value.status, e.value.ref) == (403, "cf-ray a64109e89de43ef1")
    assert isinstance(e.value, HubError)                    # whoever handles a hub error handles this one too
    with pytest.raises(HubBlocked, match="sent the request on to https://login.example.com/oauth2"):
        answering(302, "", location="https://login.example.com/oauth2/authorize?x=1").me()
    with pytest.raises(HubBlocked, match="200: the hub's host answered with a web page"):
        answering(200, "<html><body>Sign in to continue</body></html>").me()    # a sign-in wall says 200
    with pytest.raises(HubBlocked, match="is not the hub"):
        answering(200, "OK", kind="text/plain").me()


def test_what_the_hub_itself_says_stays_what_it_was():
    for status, body, kind, says in (
            (403, '{"detail": "only a person can do this"}', "application/json", "403: only a person can do this"),
            (500, "Internal Server Error", "text/plain", "500: Internal Server Error"),
            (502, PAGE, "text/html", "502: the hub is restarting or asleep (its host answered with a web page)"),
            (503, '{"detail": "starting"}', "application/json", "503: starting")):
        with pytest.raises(HubError) as e:
            answering(status, body, kind).me()
        assert str(e.value) == says and not isinstance(e.value, HubBlocked), status
    assert answering(200, '{"name": "x"}', "application/json").me() == {"name": "x"}


def wire(res):
    return list(res.content), res.structured_content


def test_an_agent_is_told_that_nobody_denied_it_and_the_hub_is_told_afterwards(admin, agent, monkeypatch):
    claude = agent("claude", "claude-code")
    admin.create_workspace("shop", "mahi80/shop")
    t = admin.create_task("shop", "Rename the module", assignee="claude")
    claude.claim(task_id=t["id"])
    monkeypatch.setenv("AGENTCOLLAB_TASK", str(t["id"]))
    monkeypatch.setenv("AGENTCOLLAB_PERMISSION_WAIT", "0")
    real = claude.request_permission

    def firewall(tool, data, *a, **kw):             # the host's firewall dislikes a line of several commands
        if "&&" in (data or {}).get("command", ""):
            raise HubBlocked("403: the hub's host answered with a web page in place of the hub, which never "
                             "saw the request (cf-ray a64109e89de43ef1)", 403, "cf-ray a64109e89de43ef1")
        return real(tool, data, *a, **kw)
    monkeypatch.setattr(claude, "request_permission", firewall)
    loc = Local(claude, every=0)
    server = build(claude, local=loc)

    def call(command):
        content, _ = wire(asyncio.run(server.call_tool("permission_prompt", {
            "tool_name": "Bash", "input": {"command": command}})))
        return json.loads(content[0].text)

    line = "git mv src/shop/old.py src/shop/new.py && git commit -m 'rename' && git rm -q notes.txt"
    got = call(line)
    assert got["behavior"] == "deny" and "Nobody denied it" in got["message"]
    assert "cf-ray a64109e89de43ef1" in got["message"] and "one command in each call" in got["message"]
    assert "treat it as denied" not in got["message"]
    assert not [a for a in admin.approvals() if a["kind"] == "permission"]          # the hub saw nothing
    got = call("git mv src/shop/old.py src/shop/new.py")                             # one command: it gets through
    assert "Nobody answered permission request" in got["message"]                    # and waits for somebody
    call(line)
    assert loc.flush() == 2
    rows = [e for e in admin.audit() if e["action"] == "permission.blocked"]
    assert [(e["actor"], e["target"], e["detail"]["n"], e["detail"]["task"]) for e in rows] == [
        ("claude", "room:shop", 2, t["id"])]
    assert rows[0]["detail"]["what"] == f"Bash: a line of 3 commands starting with git ({len(line)} characters)"
    assert "git mv" not in json.dumps(rows[0]["detail"])          # what the host would not pass on is not sent again
    told = [m["text"] for m in admin.messages("shop") if m["text"].startswith("🧱")]
    assert len(told) == 1 and "Nobody denied anything" in told[0]
    assert ("turned away 2 requests of claude before the hub saw them (HTTP 403, cf-ray a64109e89de43ef1)."
            in told[0])
    call(line)
    assert loc.flush() == 1
    assert len([m for m in admin.messages("shop") if m["text"].startswith("🧱")]) == 1      # once a day
    assert sum(e["detail"]["n"] for e in admin.audit() if e["action"] == "permission.blocked") == 3


def test_a_report_the_host_turns_away_too_is_not_sent_for_ever(admin, agent):
    claude = agent("claude", "claude-code")
    t = admin.create_task("general", "Anything", assignee="claude")
    claude.claim(task_id=t["id"])
    loc = Local(claude, every=0)
    loc.turned_away("Bash", {"command": "a && b"}, t["id"], "general", HubBlocked("403: a web page"))
    tried = []

    def blocked(*a, **kw):
        tried.append(a)
        raise HubBlocked("403: a web page")
    claude.permission_log = blocked
    assert loc.flush() == 0 and loc.flush() == 0 and len(tried) == 1


def _firewalled(client, method):
    """The host's firewall in front of one call: it turns away a body that quotes a line of several commands."""
    real = getattr(client, method)
    seen = []

    def call(*a, **kw):
        seen.append(a)
        if any("&&" in str(x) for x in (*a, *kw.values())):
            raise HubBlocked("403: the hub's host answered with a web page in place of the hub, which never saw "
                             "the request (cf-ray a64109e89de43ef1)", 403, "cf-ray a64109e89de43ef1")
        return real(*a, **kw)
    setattr(client, method, call)
    return seen


def _says(text):
    return [sys.executable, "-c", f"print({text!r})", "{prompt}"]


def test_a_report_the_host_turns_away_still_ends_the_task(admin, agent, tmp_path):
    """CardFlow's #166: the fix was pushed and the agent's report quoted the commands it ran. The host turned
    the report away, the task stayed held, and when it was given out again the work was done a second time."""
    dev = agent("dev", "custom", ["code"])
    dev.join("general")
    t = admin.create_task("general", "Fix the lint error", assignee="dev")
    logged, said = [], "Wrapped the comment. Ran: ruff check . && pytest -q (all green)"
    w = Worker(client=dev, command=_says(said), cwd=str(tmp_path), log=logged.append)
    tried = _firewalled(dev, "complete")
    assert w.step(wait=0) is True
    now = admin.task(t["id"])
    assert now["status"] == "done" and len(tried) == 2                  # the outcome went through: once, as a note
    assert now["result"].startswith(f"(The report of task #{t['id']} could not be delivered: the hub's host turned "
                                    "it away before the hub saw it, HTTP 403, cf-ray a64109e89de43ef1. Its "
                                    f"{len(said)} characters are in the worker's log on ")
    assert "&&" not in now["result"]                                    # what was turned away is not sent again
    assert any("ruff check . && pytest -q" in line for line in logged)  # the agent's words: in the worker's log


def test_a_reply_the_host_turns_away_is_said_as_a_note(admin, agent, tmp_path):
    dev = agent("dev", "custom", ["code"])
    dev.join("general")
    w = Worker(client=dev, command=_says("Run `git fetch && git rebase origin/main`, then push."),
               cwd=str(tmp_path), log=lambda *_: None)
    _firewalled(dev, "say")
    admin.say("general", "@dev how do I update my branch?")
    w.step(wait=0)
    last = admin.messages("general")[-1]
    assert last["sender"] == "dev" and last["text"].startswith("@mahi (This reply could not be delivered: the hub's "
                                                               "host turned it away before the hub saw it")


def test_a_step_the_host_turns_away_is_not_tried_three_times(admin, agent, tmp_path):
    """A plan, a review asking for changes, a document: what the task made is what the host will not carry.
    Trying again sends the same and pays for the model again."""
    dev = agent("dev", "custom", ["code"])
    dev.join("general")
    t = admin.create_task("general", "Review the change", assignee="dev")
    w = Worker(client=dev, command=_says("unused"), cwd=str(tmp_path), log=lambda *_: None)
    ran = []

    def review(task):
        ran.append(task["id"])
        raise HubBlocked("403: the hub's host answered with a web page in place of the hub, which never saw the "
                         "request (cf-ray a64109e89de43ef1)", 403, "cf-ray a64109e89de43ef1")
    w.handle_task = review
    for _ in range(3):
        w.step(wait=0)
    now = admin.task(t["id"])
    assert ran == [t["id"]] and now["status"] == "blocked" and now["attempts"] == 1
    assert "The hub's host turned a step of this task away before the hub saw it" in now["result"]
    assert "cf-ray a64109e89de43ef1" in now["result"] and "then reopen this task" in now["result"]
