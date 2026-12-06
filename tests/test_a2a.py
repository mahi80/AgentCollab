"""A2A both ways: an agent elsewhere joins by its Agent Card and gets the tasks that need its skills; another
system hands this hub work, and follows it, as an A2A task."""
import asyncio
import json

import httpx
import pytest

from agentcollab import a2a
from agentcollab.sdk import Client, HubError

from .conftest import ADMIN

CARD = "https://scoring.bank.example/.well-known/agent-card.json"


class Remote:
    """A LangGraph credit scorer behind A2A 1.0: it asks once for a missing figure, then completes."""

    def __init__(self):
        self.sent, self.tasks = [], {}

    def http(self, url, body, headers, timeout=30):
        if body is None:
            assert url == CARD and headers["A2A-Version"] == "1.0"
            return 200, {"name": "Credit scorer", "supportedInterfaces": [
                {"url": "https://scoring.bank.example/a2a", "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}],
                "skills": [{"id": "credit-check", "name": "Credit check", "description": "Scores a loan file"}]}
        assert headers["A2A-Version"] == "1.0" and headers["Authorization"] == "Bearer bank-key"
        self.sent.append(body)
        if body["method"] == "GetTask":
            return 200, {"jsonrpc": "2.0", "id": body["id"], "result": self.tasks[body["params"]["id"]]}
        msg = body["params"]["message"]
        assert msg["role"] == "ROLE_USER"
        if body["params"]["configuration"]["returnImmediately"] is False:     # a call made mid-work
            return 200, {"jsonrpc": "2.0", "id": body["id"], "result": {"message": {
                "messageId": "m", "role": "ROLE_AGENT", "parts": [{"text": "score 712"}]}}}
        if msg.get("taskId"):                                                  # the answer to its question
            assert msg["parts"][0]["text"] == "Rs 18 lakh a year"
            self.tasks["r-1"] = {"id": "r-1", "contextId": msg["contextId"], "status": {"state": "TASK_STATE_WORKING"}}
            return 200, {"jsonrpc": "2.0", "id": body["id"], "result": {"task": self.tasks["r-1"]}}
        assert msg["parts"][1]["data"] == {"applicant": "A-17", "amount": 2500000}
        self.tasks["r-1"] = {"id": "r-1", "contextId": msg["contextId"], "status": {
            "state": "TASK_STATE_INPUT_REQUIRED", "message": {"parts": [{"text": "What is the applicant's income?"}]}}}
        return 200, {"jsonrpc": "2.0", "id": body["id"], "result": {"task": self.tasks["r-1"]}}


def test_an_a2a_agent_joins_by_its_card_and_gets_the_tasks_for_its_skill(hub, hub_app, admin, agent):
    remote = Remote()
    hub_app.state.a2a_http = remote.http
    admin.create_workspace("loans", "mahi80/loans")
    admin.register("credit-scorer", "custom", [], workspaces=["loans"])
    got = admin._call("PUT", "/api/agents/credit-scorer/a2a",
                      json={"card_url": "https://scoring.bank.example", "token": "bank-key"})
    assert got["skills"][0]["id"] == "credit-check" and got["card_url"] == CARD
    assert "skill:credit-check" in next(a for a in admin.agents() if a["name"] == "credit-scorer")["capabilities"]
    with pytest.raises(HubError, match="https"):
        admin._call("PUT", "/api/agents/credit-scorer/a2a", json={"card_url": "http://evil.example/card.json"})
    admin.create_task("loans", "Write the loan page")                         # not for it
    t = admin.create_task("loans", "Score loan A-17", requires=["skill:credit-check"],
                          detail='```json\n{"applicant": "A-17", "amount": 2500000}\n```')
    run = lambda: asyncio.run(hub_app.state.tend_a2a())  # noqa: E731
    run()
    assert admin.task(t["id"])["claimed_by"] == "credit-scorer" and len(remote.sent) == 1
    q = next(a for a in admin.approvals("pending") if a["kind"] == "question")
    assert q["action"] == "credit-scorer asks: What is the applicant's income?"
    run()
    assert len(remote.sent) == 1                                               # it waits for a person
    admin.answer(q["id"], "Rs 18 lakh a year")
    run()                                                                      # the answer goes back to it
    remote.tasks["r-1"] = {"id": "r-1", "status": {"state": "TASK_STATE_COMPLETED"}, "artifacts": [
        {"artifactId": "a", "parts": [{"data": {"score": 712, "decision": "approve"}}]}]}
    run()
    done = admin.task(t["id"])
    assert done["status"] == "done" and json.loads(done["result"]) == {"score": 712, "decision": "approve"}
    assert [b["method"] for b in remote.sent] == ["SendMessage", "SendMessage", "GetTask"]
    # a builder calls it mid-work, as a specialist
    builder = agent("loans-backend", "custom", ["code"], workspaces=["loans"])
    said = builder._call("POST", "/api/a2a/call", json={"agent": "credit-scorer", "text": "score",
                                                        "data": {"applicant": "B-2"}})
    assert said == {"state": "completed", "text": "score 712"}


def test_another_system_hands_this_hub_work_over_a2a(hub, admin):
    card = httpx.get(f"{hub}/.well-known/agent-card.json").json()
    assert card["supportedInterfaces"][0]["url"].endswith("/a2a") and {s["id"] for s in card["skills"]} == {
        "build", "consult"}
    admin.create_workspace("shop", "mahi80/shop")
    rpc = lambda body, token=ADMIN: httpx.post(f"{hub}/a2a", json=body, headers={  # noqa: E731
        "Authorization": f"Bearer {token}", "A2A-Version": "1.0"}).json()
    sent = rpc({"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {
        "message": {"messageId": "m1", "role": "ROLE_USER", "contextId": "ctx-9",
                    "parts": [{"text": "Add a refund button to the checkout"}],
                    "metadata": {"project": "shop"}}}})
    task = sent["result"]["task"]
    assert task["contextId"] == "ctx-9" and task["status"]["state"] in ("TASK_STATE_SUBMITTED", "TASK_STATE_WORKING")
    hub_task = admin.task(int(task["id"]))
    assert hub_task["kind"] == "plan" and "Add a refund button" in hub_task["detail"]
    looked = rpc({"jsonrpc": "2.0", "id": 2, "method": "GetTask", "params": {"id": task["id"]}})
    assert looked["result"]["id"] == task["id"]
    # 0.3's names work too; a project the caller may not see is not there
    assert rpc({"jsonrpc": "2.0", "id": 3, "method": "tasks/get", "params": {"id": task["id"]}})["result"]["id"]
    assert rpc({"jsonrpc": "2.0", "id": 4, "method": "SendMessage", "params": {"message": {
        "parts": [{"text": "x y z"}]}}})["error"]["code"] == -32602                  # which project?
    admin.register("eve", kind="human", access="lead")
    admin._call("PUT", "/api/people/eve/projects", json={"projects": []})
    admin.create_workspace("other", "mahi80/other")
    eve = Client(hub, admin.register("eve2", kind="human", access="lead")["token"])
    admin._call("PUT", "/api/people/eve2/projects", json={"projects": ["other"]})
    assert rpc({"jsonrpc": "2.0", "id": 5, "method": "GetTask", "params": {"id": task["id"]}},
               eve.token)["error"]["code"] == -32001
    assert httpx.post(f"{hub}/a2a", json={}).status_code == 401


def test_reading_a2a_answers_of_either_version():
    assert a2a.endpoint({"url": "https://x/a2a", "protocolVersion": "0.3.0"}) == ("https://x/a2a", "0.3.0")
    assert a2a.request("SendMessage", {}, "0.3.0")["method"] == "message/send"
    old = a2a.message("hi", {"a": 1}, version="0.3")
    assert old["role"] == "user"
    assert old["parts"] == [{"kind": "text", "text": "hi"}, {"kind": "data", "data": {"a": 1}}]
    assert a2a.answer({"result": {"kind": "task", "id": "t", "status": {"state": "completed"}}})["task"]["id"] == "t"
    assert a2a.answer({"result": {"kind": "message", "parts": [{"kind": "text", "text": "x"}]}})["message"]
    with pytest.raises(a2a.A2AError, match="nope"):
        a2a.answer({"error": {"code": -32001, "message": "nope"}})
