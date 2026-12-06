"""Bring any agent: a LangGraph, CrewAI or OpenAI Agents SDK agent, a JavaScript one, or a web address (n8n,
Zapier, a service) takes a project's tasks and reports back like any other teammate."""
import asyncio
import hashlib
import hmac
import json
import shutil
import subprocess
import time

import httpx
import pytest

from agentcollab import bring
from agentcollab.sdk import Client

from .conftest import ADMIN


def _project(admin):
    admin.create_workspace("acme", "mahi80/acme")


def test_a_framework_agent_takes_the_tasks_meant_for_it(hub, admin):
    _project(admin)
    token = admin.register("acme-graph", "custom", ["role:marketing"], workspaces=["acme"])["token"]
    first = admin.create_task("acme", "Write the launch post", requires=["role:marketing"])
    second = admin.create_task("acme", "Draft the FAQ", requires=["role:marketing"])
    third = admin.create_task("acme", "Plan the webinar", requires=["role:marketing"])

    class Graph:                                     # what create_react_agent(...) gives: invoke(state) -> state
        def invoke(self, state, config=None):
            asked = state["messages"][0][1]
            assert asked.startswith(f"Task #{first['id']}: Write the launch post")
            return {"messages": [("user", asked), type("AIMessage", (), {"content": "Launch post, ready."})()]}

    class Crew:
        def kickoff(self, inputs):
            return type("CrewOutput", (), {"raw": f"FAQ for {inputs['title']}"})()

    class Runner:
        @staticmethod
        def run_sync(agent, prompt):
            raise RuntimeError("model unavailable")

    mate = bring.Teammate(hub, token, workspace="acme")
    assert mate.once(bring.langgraph(Graph()))["result"] == "Launch post, ready."
    assert mate.once(bring.crewai(Crew()))["result"] == "FAQ for Draft the FAQ"
    assert mate.once(bring.openai_agent(object(), runner=Runner))["status"] == "failed"
    assert "RuntimeError: model unavailable" in admin.task(third["id"])["result"]
    assert admin.task(second["id"])["status"] == "done"
    assert mate.once(bring.function(lambda p: p)) is None                      # nothing left for it
    # a specialist takes only the tasks that need its skill
    loan = admin.create_task("acme", "Score loan A-1", requires=["skill:credit-check"])
    admin.create_task("acme", "Anything at all")
    token = admin.register("scorer", "custom", ["skill:credit-check"], workspaces=["acme"])["token"]
    scorer = bring.Teammate(hub, token, workspace="acme", skills=["credit-check"])
    assert scorer.once(bring.function(lambda p: "712"))["id"] == loan["id"]
    assert scorer.once(bring.function(lambda p: "x")) is None
    assert [f.__name__ for f in bring.Job(mate.client, admin.task(first["id"])).tools()] == [
        "say_in_room", "ask_a_person", "ask_for_approval", "read_document"]


def test_a_web_address_is_handed_the_task_and_answers_on_its_link(hub, hub_app, admin, monkeypatch):
    _project(admin)
    admin.register("acme-n8n", "custom", ["role:marketing"], workspaces=["acme"])
    with pytest.raises(Exception, match="https"):
        admin.set_hook("acme-n8n", "http://example.com/hook")
    secret = admin.set_hook("acme-n8n", "https://n8n.example.com/webhook/abc")["secret"]
    assert secret
    calls = []

    def post(url, body, headers):
        calls.append((url, body, headers))
        return 200
    hub_app.state.hook_post = post
    t = admin.create_task("acme", "Post the launch on LinkedIn", requires=["role:marketing"])
    asyncio.run(hub_app.state.tend_hooks())
    deadline = time.time() + 5
    while not calls and time.time() < deadline:
        time.sleep(0.1)
    url, body, headers = calls[0]
    assert url == "https://n8n.example.com/webhook/abc"
    want = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert headers["X-AgentCollab-Signature"] == want                             # it can tell the hub sent it
    sent = json.loads(body)
    assert sent["task"]["id"] == t["id"] and sent["task"]["title"] == "Post the launch on LinkedIn"
    assert admin.task(t["id"])["claimed_by"] == "acme-n8n"
    reply = sent["reply_path"]
    assert httpx.post(hub + reply, json={"status": "working", "note": "drafting"}).json()["ok"] is True
    asyncio.run(hub_app.state.tend_hooks())
    assert len(calls) == 1                                                       # one task at a time
    assert httpx.post(hub + reply, json={"result": "Posted: linkedin.com/p/1"}).json()["status"] == "done"
    assert admin.task(t["id"])["result"] == "Posted: linkedin.com/p/1"
    assert httpx.post(hub + reply, json={"result": "again"}).status_code == 404     # a link answers once
    # a service that is down: the task is offered again; one that never answers: a person is asked to look
    hub_app.state.hook_post = lambda url, body, headers: 503
    t2 = admin.create_task("acme", "Email the partners", requires=["role:marketing"])
    asyncio.run(hub_app.state.tend_hooks())
    assert admin.task(t2["id"])["status"] == "open"
    hub_app.state.hook_post = post
    monkeypatch.setenv("AGENTCOLLAB_HOOK_WAIT", "0")
    asyncio.run(hub_app.state.tend_hooks())
    time.sleep(0.05)
    asyncio.run(hub_app.state.tend_hooks())
    assert admin.task(t2["id"])["status"] == "blocked"
    assert "did not answer" in admin.task(t2["id"])["result"]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_a_javascript_agent_takes_its_task(hub, admin, tmp_path):
    _project(admin)
    token = admin.register("acme-js", "custom", ["role:frontend"], workspaces=["acme"])["token"]
    t = admin.create_task("acme", "Name the button", requires=["role:frontend"])
    js = (tmp_path / "agent.mjs")
    sdk = (__import__("pathlib").Path(__file__).parent.parent / "sdk" / "js" / "index.js").as_uri()
    js.write_text(f"""import {{ Teammate, fromFunction }} from "{sdk}";
const mate = new Teammate({{ url: process.argv[2], token: process.argv[3], workspace: "acme" }});
const done = await mate.once(fromFunction(async (prompt, job) => {{ await job.say("on it"); return "Save changes"; }}));
console.log(JSON.stringify({{ status: done.status, none: await mate.once(() => "x") }}));
""")
    out = subprocess.run(["node", str(js), hub, token], capture_output=True, text=True, timeout=60)  # noqa: S603
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {"status": "done", "none": None}
    assert admin.task(t["id"])["result"] == "Save changes"
    assert any(m["text"] == "on it" for m in Client(hub, ADMIN).messages("acme"))
