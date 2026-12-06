"""Bring any agent: an agent built with LangGraph, CrewAI, the OpenAI Agents SDK, or plain Python joins a project.

    from agentcollab.bring import Teammate, langgraph

    mate = Teammate("https://hub.example.com", token, workspace="acme")
    mate.run(langgraph(graph))              # takes the project's tasks one by one until stopped

`Teammate.run` takes a function of a `Job`: the task, its brief (the project's rules, decisions and design), and
what an agent can do on the hub while it works (say something in the room, ask a person, ask for an approval,
read a document, leave a note). What the function returns is the task's result. An exception hands the task back
with what went wrong. The adapters below turn a framework's agent into such a function; none of the frameworks is
needed to import this module.
"""
from __future__ import annotations

import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field

from .sdk import Client, HubError


@dataclass
class Job:
    """One task, and what its agent can do on the hub while it is on it."""
    client: Client
    task: dict
    brief: str = ""
    said: list = field(default_factory=list)

    @property
    def prompt(self) -> str:
        """The task as one text for a model: its title, what it asks, and the project's brief."""
        parts = [f"Task #{self.task['id']}: {self.task['title']}", self.task.get("detail") or ""]
        if self.brief:
            parts += ["What you work from (the project's rules, decisions and design):", self.brief]
        return "\n\n".join(p for p in parts if p)

    def say(self, text: str) -> None:
        """Say something in the task's room, where people and the other agents read it."""
        self.client.say(self.task["room"], text)
        self.said.append(text)

    def note(self, text: str) -> None:
        """Leave a progress note on the task, and keep it yours while you work."""
        self.client.heartbeat(self.task["id"], text)

    def ask_person(self, question: str, choices: list[str] | None = None, wait: float = 3600) -> str:
        """Ask the people on the project a question, and wait for the answer (or '' when nobody answered)."""
        asked = self.client.ask(self.task["room"], question, choices, task_id=self.task["id"])
        return self._wait(asked["id"], wait).get("reason") or ""

    def approval(self, action: str, detail: str = "", wait: float = 3600) -> bool:
        """Ask a person to approve something before you do it. True when they did."""
        asked = self.client.request_approval(self.task["room"], action, detail)
        return self._wait(asked["id"], wait).get("status") == "approved"

    def document(self, name: str) -> str:
        """The text of one of the project's documents, by its name."""
        for a in self.client.artifacts(self.task.get("workspace")):
            if a["name"].lower() == name.lower():
                return self.client.artifact_text(a["id"])["text"]
        return ""

    def tools(self) -> list[Callable]:
        """The things above as plain functions with docstrings, for a framework to offer its model as tools."""
        def say_in_room(text: str) -> str:
            """Say something in the project's room, where the people and the other agents read it."""
            self.say(text)
            return "said"

        def ask_a_person(question: str) -> str:
            """Ask the people on the project a question and wait for their answer."""
            return self.ask_person(question) or "nobody answered yet"

        def ask_for_approval(action: str) -> str:
            """Ask a person to approve an action before you take it. Returns approved or not approved."""
            return "approved" if self.approval(action) else "not approved"

        def read_document(name: str) -> str:
            """Read one of the project's documents (a BRD, the design, notes) by its name."""
            return self.document(name)[:60000] or f"no document named {name}"
        return [say_in_room, ask_a_person, ask_for_approval, read_document]

    def _wait(self, aid: int, wait: float) -> dict:
        end = time.time() + wait
        while time.time() < end:
            a = self.client.approval(aid, wait=min(25, max(1, end - time.time())))
            if a["status"] != "pending":
                return a
            self.note("waiting for a person")
        return {}


class Teammate:
    """An agent of any framework, working a project's tasks through the hub."""

    def __init__(self, url: str, token: str, workspace: str | None = None, room: str | None = None,
                 client: Client | None = None, skills: list[str] | None = None):
        """skills: a specialist's jobs ("credit-check"): it takes only the tasks that need one of them
        (requires skill:credit-check), never whatever is next on the board."""
        self.client = client or Client(url, token, workspace=workspace, client="bring")
        self.workspace, self.room = workspace, room
        self.skills = {s if s.startswith("skill:") else f"skill:{s}" for s in skills or []}

    def once(self, work: Callable[[Job], object]) -> dict | None:
        """Take the next task there is for this agent, do it, report it. None when there was none."""
        t = None
        if self.skills:
            for c in self.client.tasks(self.room, status="open"):
                if self.skills & set(c.get("requires") or []):
                    t = self.client.claim(task_id=c["id"], workspace=self.workspace)
                    if t:
                        break
        else:
            t = self.client.claim(room=self.room, workspace=self.workspace)
        if not t:
            return None
        try:
            brief = self.client.brief(t.get("workspace"), t["id"])
        except HubError:
            brief = ""
        job = Job(self.client, t, brief if isinstance(brief, str) else str(brief))
        try:
            result = work(job)
        except Exception as e:  # noqa: BLE001 - whatever the agent raised, the task is handed back with it
            self.client.complete(t["id"], f"{type(e).__name__}: {e}\n\n{traceback.format_exc()[-3000:]}", "failed")
            return {**t, "status": "failed"}
        return self.client.complete(t["id"], text_of(result), "done")

    def run(self, work: Callable[[Job], object], every: float = 10, forever: bool = True) -> None:
        """Work until stopped: a task when there is one, a look every few seconds when there is not."""
        while True:
            done = self.once(work)
            if not forever and done is None:
                return
            if done is None:
                time.sleep(every)


def text_of(result: object) -> str:
    """What an agent returned, as a task's result: its text, whatever shape the framework gave it."""
    if result is None:
        return ""
    if isinstance(result, str):
        return result
    for attr in ("final_output", "raw", "content", "output", "text"):     # OpenAI Agents, CrewAI, a message...
        v = getattr(result, attr, None)
        if isinstance(v, str) and v:
            return v
    if isinstance(result, dict):
        messages = result.get("messages")
        if messages:                                                       # a LangGraph state
            return text_of(messages[-1])
        for key in ("output", "result", "answer", "text"):
            if isinstance(result.get(key), str):
                return result[key]
    return str(result)


# ---------- the frameworks ----------

def langgraph(graph, key: str = "messages", config: dict | None = None) -> Callable[[Job], object]:
    """A compiled LangGraph graph (create_react_agent(...), or StateGraph(...).compile()). It gets the task as the
    first user message; its last message is the result."""
    def work(job: Job) -> object:
        return graph.invoke({key: [("user", job.prompt)]}, config=config or {"recursion_limit": 50})
    return work


def crewai(crew, key: str = "task") -> Callable[[Job], object]:
    """A CrewAI crew. It is kicked off with the task in its inputs under `key` (use {task} in its tasks)."""
    def work(job: Job) -> object:
        return crew.kickoff(inputs={key: job.prompt, "title": job.task["title"]})
    return work


def openai_agent(agent, runner=None) -> Callable[[Job], object]:
    """An agent of the OpenAI Agents SDK (agents.Agent). It runs to its final output."""
    def work(job: Job) -> object:
        run = runner
        if run is None:
            from agents import Runner  # the OpenAI Agents SDK
            run = Runner
        return run.run_sync(agent, job.prompt)
    return work


def function(fn: Callable[[str], object]) -> Callable[[Job], object]:
    """Any function from the task's text to a result: a call to a model, a script, a service of yours."""
    return lambda job: fn(job.prompt)
