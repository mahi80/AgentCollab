"""Why CardFlow's agents "stopped responding": a hub that refused or could not take one step left the task held
by an agent that had moved on, until its lease ran out a quarter of an hour later."""

import httpx
import pytest

from agentcollab.sdk import Client, HubError
from agentcollab.worker import Worker


def test_a_reopened_task_with_a_pr_goes_back_to_review(admin, agent, fake_github):
    admin.create_workspace("app", "mahi80/app")
    author = agent("claude-code", "claude-code", ["code"], workspaces=["app"])
    agent("qwen", "qwen-code", ["review"], workspaces=["app"])
    t = admin.create_task("app", "Add CSV export", requires=["code"])
    author.claim(task_id=t["id"])
    author.open_pr(t["id"], body="adds /export")
    admin.complete(t["id"], "another go", "open")          # a person sends it back to work
    author.claim(task_id=t["id"])
    got = author.complete(t["id"], "pushed the fix", "done")   # it used to be refused (409) and stay held
    assert got["status"] == "review" and got["lease_expires"] is None
    assert "pushed the fix" in admin.task(t["id"])["progress"]


def _client(answers: list[httpx.Response], away: float) -> Client:
    def handle(_req):
        return answers.pop(0)
    c = Client("http://hub", "tok", transport=httpx.MockTransport(handle))
    c.away_for = away
    return c


def test_a_call_rides_out_the_hub_restarting(monkeypatch):
    monkeypatch.setattr("agentcollab.sdk.time.sleep", lambda s: None)
    page = httpx.Response(502, text="<!DOCTYPE html><html>Render</html>")
    c = _client([page, page, httpx.Response(200, json={"name": "x"})], away=240)
    assert c.me() == {"name": "x"}


def test_a_hub_away_too_long_is_said_in_one_line(monkeypatch):
    monkeypatch.setattr("agentcollab.sdk.time.sleep", lambda s: None)
    page = httpx.Response(502, text="<!DOCTYPE html><html>" + "x" * 50000 + "</html>")
    c = _client([page], away=0)
    with pytest.raises(HubError) as e:
        c.me()
    assert str(e.value) == "502: the hub is restarting or asleep (its host answered with a web page)"


class _Hub:
    def __init__(self):
        self.completed = []

    def complete(self, tid, result, status):
        self.completed.append((tid, status))
        return {}


def test_a_refused_step_hands_the_task_back(tmp_path):
    w = Worker.__new__(Worker)
    w.name, w.log, w.client = "devops", lambda *_: None, _Hub()

    def refuses(_t):
        raise HubError("409: something the hub would not take")
    w.handle_task = refuses
    w._safe_task({"id": 117})
    assert w.client.completed == [(117, "open")]          # back to open: not held, not failed

    def crashes(_t):
        raise RuntimeError("boom")
    w.handle_task = crashes
    w._safe_task({"id": 118})
    assert w.client.completed[-1] == (118, "failed")
