"""A2A (Agent2Agent, https://a2a-protocol.org): AgentCollab talks to agents of any vendor, both ways.

Hiring: an agent somebody built elsewhere (LangGraph, CrewAI, Google ADK, a vendor's) that publishes an Agent Card
joins a project by that card's address. Its skills become capabilities here (skill:<id>), so the tasks that need
one of them, and only those, go to it; the hub sends each one as an A2A message and follows its task to the end.

Being hired: the hub publishes its own card at /.well-known/agent-card.json, and answers A2A at /a2a. Another
system hands a project a piece of work (`build`) or a question (`consult`) and follows it as an A2A task.

Version 1.0 of the protocol (A2A-Version: 1.0, SendMessage, TASK_STATE_*, ROLE_*), and 0.3's names where they
differ (message/send, "completed", "user", parts with a "kind"), so agents on either can talk to it.
"""
from __future__ import annotations

import json
import re
import uuid

VERSION = "1.0"
DONE = {"TASK_STATE_COMPLETED": "completed", "completed": "completed"}
OVER = {"TASK_STATE_FAILED": "failed", "TASK_STATE_REJECTED": "rejected", "TASK_STATE_CANCELED": "canceled",
        "failed": "failed", "rejected": "rejected", "canceled": "canceled", "cancelled": "canceled"}
ASKS = {"TASK_STATE_INPUT_REQUIRED": "input", "input-required": "input", "TASK_STATE_AUTH_REQUIRED": "auth",
        "auth-required": "auth"}
METHODS = {"SendMessage": "send", "message/send": "send", "GetTask": "get", "tasks/get": "get",
           "CancelTask": "cancel", "tasks/cancel": "cancel"}
JSON_BLOCK = re.compile(r"```json\s*\n(.*?)```", re.S)


class A2AError(Exception):
    """An answer the other side gave, or did not, in words."""


# ---------- reading what an agent says ----------
def endpoint(card: dict) -> tuple[str, str]:
    """(the JSON-RPC address, the protocol version) an Agent Card offers; 0.3's single `url` too."""
    for i in card.get("supportedInterfaces") or card.get("supported_interfaces") or []:
        if str(i.get("protocolBinding") or i.get("protocol_binding") or "").upper() in ("JSONRPC", "JSON-RPC"):
            return str(i.get("url") or ""), str(i.get("protocolVersion") or i.get("protocol_version") or VERSION)
    if card.get("url"):
        return str(card["url"]), str(card.get("protocolVersion") or "0.3")
    raise A2AError("its Agent Card offers no JSON-RPC address")


def skills(card: dict) -> list[dict]:
    out = []
    for s in card.get("skills") or []:
        sid = re.sub(r"[^a-z0-9-]+", "-", str(s.get("id") or s.get("name") or "").lower()).strip("-")[:60]
        if sid:
            out.append({"id": sid, "name": str(s.get("name") or sid)[:120],
                        "description": str(s.get("description") or "")[:500]})
    return out


def text_of(thing: dict | None) -> str:
    """The words in a message, a task's status or its artifacts: text parts, and data parts as JSON."""
    if not thing:
        return ""
    out = []
    for p in thing.get("parts") or []:
        if not isinstance(p, dict):
            continue
        if isinstance(p.get("text"), str):
            out.append(p["text"])
        elif "data" in p and p.get("kind", "data") == "data":
            out.append(json.dumps(p["data"], ensure_ascii=False, indent=2))
    return "\n\n".join(x for x in out if x)


def result_of(task: dict) -> str:
    said = [text_of(a) for a in task.get("artifacts") or []]
    said.append(text_of((task.get("status") or {}).get("message")))
    return "\n\n".join(s for s in said if s).strip()


def state_of(task: dict) -> str:
    return str((task.get("status") or {}).get("state") or "")


# ---------- what the hub sends ----------
def message(text: str, data: dict | None = None, task_id: str | None = None, context: str | None = None,
            version: str = VERSION) -> dict:
    v1 = not version.startswith("0.")
    parts: list[dict] = [{"text": text} if v1 else {"kind": "text", "text": text}]
    if data is not None:
        parts.append({"data": data, "mediaType": "application/json"} if v1 else {"kind": "data", "data": data})
    m = {"messageId": str(uuid.uuid4()), "role": "ROLE_USER" if v1 else "user", "parts": parts}
    if not v1:
        m["kind"] = "message"
    if task_id:
        m["taskId"] = task_id
    if context:
        m["contextId"] = context
    return m


def request(method: str, params: dict, version: str = VERSION) -> dict:
    """A JSON-RPC request, by the method's 1.0 name, or its 0.3 name for an agent on 0.3."""
    old = {"SendMessage": "message/send", "GetTask": "tasks/get", "CancelTask": "tasks/cancel"}
    name = old[method] if version.startswith("0.") else method
    return {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": name, "params": params}


def data_in(detail: str) -> dict | None:
    """A ```json block in a task's detail: the structured input a specialist expects."""
    m = JSON_BLOCK.search(detail or "")
    if not m:
        return None
    try:
        got = json.loads(m.group(1))
    except ValueError:
        return None
    return got if isinstance(got, dict) else {"input": got}


def answer(reply: dict) -> dict:
    """The result of a JSON-RPC reply: {'task': ...} or {'message': ...}; A2AError for an error."""
    if not isinstance(reply, dict):
        raise A2AError("its answer was not JSON-RPC")
    if reply.get("error"):
        e = reply["error"]
        raise A2AError(f"{e.get('message') or 'error'} ({e.get('code')})")
    r = reply.get("result")
    if not isinstance(r, dict):
        raise A2AError("its answer had no result")
    if "task" in r or "message" in r:
        return r
    kind = r.get("kind")                                   # 0.3: the result is the task or the message itself
    if kind == "message" or ("parts" in r and "status" not in r):
        return {"message": r}
    return {"task": r}


# ---------- the hub as an A2A agent ----------
def card(base: str, version: str) -> dict:
    return {
        "name": "AgentCollab", "version": version,
        "description": ("A team of AI agents on a self-hosted hub: a consultant answers business questions, a "
                        "forward deployed engineer designs and plans work, builders deliver it and a tech lead "
                        "reviews it; people approve what matters. Name the project in the message's metadata "
                        "(\"project\"), or a token kept to one project is enough."),
        "provider": {"organization": "AgentCollab", "url": "https://github.com/mahi80/AgentCollab"},
        "supportedInterfaces": [{"url": f"{base}/a2a", "protocolBinding": "JSONRPC", "protocolVersion": VERSION}],
        "capabilities": {"streaming": False, "pushNotifications": False, "extendedAgentCard": False},
        "securitySchemes": {"agentcollab": {"httpAuthSecurityScheme": {"scheme": "Bearer",
                                                                       "description": "an AgentCollab token"}}},
        "security": [{"agentcollab": []}],
        "defaultInputModes": ["text/plain", "application/json"], "defaultOutputModes": ["text/plain"],
        "skills": [
            {"id": "build", "name": "Build it",
             "description": "Hand over a requirement: it is designed, planned (a person approves the plan), built, "
                            "reviewed and merged. The A2A task completes when the work is done.",
             "tags": ["software", "automation", "delivery"], "examples": ["Add a refund flow to the checkout"]},
            {"id": "consult", "name": "Consult",
             "description": "Ask a business or technical question; a consultant agent answers with a "
                            "recommendation, a framework and three scenarios.",
             "tags": ["strategy", "consulting"], "examples": ["Should we launch in India or the UAE first?"]}],
    }


STATE_OF = {"open": "TASK_STATE_SUBMITTED", "claimed": "TASK_STATE_WORKING", "review": "TASK_STATE_WORKING",
            "blocked": "TASK_STATE_WORKING", "paused": "TASK_STATE_WORKING", "done": "TASK_STATE_COMPLETED",
            "merged": "TASK_STATE_COMPLETED", "failed": "TASK_STATE_FAILED", "cancelled": "TASK_STATE_CANCELED"}


def as_task(t: dict, children: list[dict], context: str, words: str = "") -> dict:
    """A hub task as an A2A task. A requirement is complete when its plan was made and every task of it is."""
    state = STATE_OF.get(t["status"], "TASK_STATE_WORKING")
    left = [c for c in children if c["status"] not in ("done", "merged", "cancelled")]
    if state == "TASK_STATE_COMPLETED" and left:
        state = "TASK_STATE_WORKING"
    now = words or (t.get("result") or "")
    if children:
        now = (now + "\n\n" if now else "") + "\n".join(
            f"#{c['id']} {c['title']}: {c['status']}" for c in children[:60])
    task = {"id": str(t["id"]), "contextId": context, "status": {"state": state}}
    if now.strip():
        task["artifacts"] = [{"artifactId": f"result-{t['id']}", "name": "result", "parts": [{"text": now[:200000]}]}]
    return task
