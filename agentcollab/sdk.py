"""Small synchronous Python client for the hub. Used by the MCP bridge, the worker and your own agents.

    from agentcollab.sdk import Client
    c = Client("http://localhost:8765", token="ac_...")
    c.say("general", "@qwen can you take the parser?")
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import socket
import time
import uuid
from typing import Any

import httpx

from . import __version__


class HubError(Exception):
    pass


class HubAway(HubError):
    """The hub could not be reached, or its host says it is restarting or asleep. Nobody refused anything, so
    it is worth asking again."""


class HubBlocked(HubError):
    """Something in front of the hub answered in its place (a firewall's "blocked" page, a sign-in page, a
    redirect): the hub never saw the request, and nobody on it refused anything. `status` is what it answered
    with, `ref` the reference its support asks for (empty when it gave none)."""

    def __init__(self, message: str, status: int = 0, ref: str = ""):
        super().__init__(message)
        self.status, self.ref = status, ref


AWAY = (502, 503, 504)          # the hub's host says it is restarting or asleep, not the hub refusing
REQUEST_IDS = ("cf-ray", "x-request-id", "rndr-id", "x-amzn-requestid", "x-amz-cf-id", "x-azure-ref",
               "x-cloud-trace-context", "x-ms-request-id")     # what a host's support asks for


def _web_page(r: httpx.Response) -> bool:
    """A page for a browser, where the hub answers in JSON."""
    kind = r.headers.get("content-type", "").lower()
    return "html" in kind or r.text.lstrip()[:15].lower().startswith(("<!doctype", "<html"))


class Client:
    def __init__(self, url: str | None = None, token: str | None = None, timeout: float = 90, transport=None,
                 workspace: str | None = None, instance: str | None = None, cwd: str | None = None,
                 client: str = "sdk"):
        """workspace scopes this instance to one project: it only hears that project's rooms and only claims
        that project's tasks. None = unscoped (sees everything). '-' = cross-project rooms only."""
        self.url = (url or os.environ.get("AGENTCOLLAB_URL", "http://127.0.0.1:8765")).rstrip("/")
        self.token = token or os.environ.get("AGENTCOLLAB_TOKEN", "")
        if not self.token:
            raise HubError("no token: set AGENTCOLLAB_TOKEN or pass token=")
        self.instance = instance or f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        headers = {"X-Agent-Token": self.token, "X-Instance": self.instance, "X-Host": socket.gethostname(),
                   "X-Cwd": cwd or os.getcwd(), "X-Client": client, "X-Version": __version__}
        kw: dict[str, Any] = {"base_url": self.url, "timeout": timeout, "headers": headers}
        if transport is not None:
            kw["transport"] = transport
        self.http = httpx.Client(**kw)
        # how long a call waits out a hub that is away (restarting, asleep) before it reports the failure
        self.away_for = float(os.environ.get("AGENTCOLLAB_HUB_AWAY", "240"))
        self.workspace: str | None = None
        self.use_workspace(workspace if workspace is not None else os.environ.get("AGENTCOLLAB_WORKSPACE"))

    def use_workspace(self, workspace: str | None) -> None:
        """Switch this instance's project scope (desktop apps call this when you change project)."""
        self.workspace = workspace
        if workspace is None:
            self.http.headers.pop("X-Workspace", None)
        else:
            self.http.headers["X-Workspace"] = workspace

    def _request(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            return self.http.request(method, path, **kw)
        except httpx.TransportError as e:   # the hub is away (asleep, restarting, no network): said, not a crash
            raise HubAway(f"cannot reach the hub at {self.url}: {e.__class__.__name__}") from e

    def _call(self, method: str, path: str, **kw) -> Any:
        r = self._steady(method, path, **kw)
        if "json" in kw and r.status_code in (403, 406) and _web_page(r):
            # A firewall in front of the hub answered in its place: it can take what a report or a design quotes
            # (commands, queries, paths) for an attack, and #183's report was turned away as base64 too (a filter may
            # decode it). The same body once more, gzipped and then base64, which a filter does not unpack; the hub
            # reads it back (limits.Unwrap). If that is turned away too, it is said as before.
            body = base64.b64encode(gzip.compress(json.dumps(kw.pop("json")).encode()))
            head = {**(kw.pop("headers", None) or {}), "X-AgentCollab-Body": "gzip+base64",
                    "Content-Type": "text/plain"}
            r = self._steady(method, path, content=body, headers=head, **kw)
        for _ in range(3):   # the hub says this agent is calling too fast: slow down as asked, do not fail the work
            pause = r.headers.get("retry-after", "") if r.status_code == 429 else ""
            if not pause.isdigit() or int(pause) > 10:   # a longer wait (wrong tokens from this address) is an error
                break
            time.sleep(int(pause))
            r = self._request(method, path, **kw)
        return self._result(r)

    def _result(self, r: httpx.Response) -> Any:
        """What the hub answered, or the error it gave. A web page or a redirect where the hub answers in JSON
        came from what stands in front of the hub (its host's firewall, a sign-in wall): that is said as what it
        is, with the reference the host's support asks for, because nobody on the hub refused anything."""
        page = _web_page(r)
        if r.status_code in AWAY and page:
            raise HubAway(f"{r.status_code}: the hub is restarting or asleep (its host answered with a web page)")
        if page or 300 <= r.status_code < 400:
            ref = next((f"{h} {r.headers[h]}" for h in REQUEST_IDS if r.headers.get(h)), "")
            what = (f"sent the request on to {r.headers.get('location', 'another address')[:120]}"
                    if 300 <= r.status_code < 400 else "answered with a web page")
            raise HubBlocked(f"{r.status_code}: the hub's host {what} in place of the hub, which never saw the "
                             f"request" + (f" ({ref})" if ref else ""), r.status_code, ref)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except Exception:
                detail = r.text
            raise (HubAway if r.status_code in AWAY else HubError)(f"{r.status_code}: {str(detail)[:2000]}")
        try:
            return r.json()
        except ValueError as e:     # not a page and not JSON: still not the hub
            raise HubBlocked(f"{r.status_code}: what answered at {self.url} is not the hub ({r.text[:80]!r})",
                             r.status_code) from e

    def _steady(self, method: str, path: str, **kw) -> httpx.Response:
        """A call that rides out the hub being away for a while (a deploy restarts it in a minute or two; a free
        host wakes it): a work result reported then must not be lost, or its task stays held by nobody."""
        waited, pause = 0.0, 2.0
        while True:
            try:
                r = self._request(method, path, **kw)
                if r.status_code not in AWAY or waited >= self.away_for:
                    return r
            except HubError:
                if waited >= self.away_for:
                    raise
            time.sleep(pause)
            waited += pause
            pause = min(pause * 2, 30.0)

    # identity
    def me(self) -> dict:
        return self._call("GET", "/api/me")

    def agents(self) -> list[dict]:
        return self._call("GET", "/api/agents")

    def register(self, name: str, runtime: str = "custom", capabilities: list[str] | None = None,
                 kind: str = "agent", workspaces: list[str] | None = None, roles: list[str] | None = None,
                 access: str = "") -> dict:
        """An agent of yours; or, for an admin, a person (kind='human') with `access`."""
        return self._call("POST", "/api/agents", json={"name": name, "runtime": runtime, "kind": kind,
                                                       "capabilities": capabilities or [], "access": access,
                                                       "workspaces": workspaces or [], "roles": roles or []})

    def set_status(self, status: str) -> dict:
        return self._call("POST", "/api/agents/status", json={"status": status})

    # rooms & messages
    def rooms(self) -> list[dict]:
        return self._call("GET", "/api/rooms")

    def create_room(self, name: str, topic: str = "", workspace: str | None = None) -> dict:
        return self._call("POST", "/api/rooms", json={"name": name, "topic": topic, "workspace": workspace})

    def join(self, room: str) -> dict:
        return self._call("POST", f"/api/rooms/{room}/join")

    def say(self, room: str, text: str) -> dict:
        return self._call("POST", f"/api/rooms/{room}/messages", json={"text": text})

    def messages(self, room: str, after: int = 0, limit: int = 50) -> list[dict]:
        return self._call("GET", f"/api/rooms/{room}/messages", params={"after": after, "limit": limit})

    def inbox(self, after: int = 0, wait: float = 0) -> list[dict]:
        return self._call("GET", "/api/inbox", params={"after": after, "wait": wait})

    # tasks
    def create_task(self, room: str, title: str, detail: str = "", assignee: str = "any",
                    depends_on: list[int] | None = None, requires: list[str] | None = None,
                    workspace: str | None = None, paths: list[str] | None = None, budget: int | None = None,
                    skills: list[str] | None = None) -> dict:
        return self._call("POST", f"/api/rooms/{room}/tasks", json={
            "title": title, "detail": detail, "assignee": assignee, "depends_on": depends_on or [],
            "requires": requires or [], "workspace": workspace, "paths": paths or [], "budget": budget,
            "skills": skills or []})

    def task(self, task_id: int) -> dict:
        return self._call("GET", f"/api/tasks/{task_id}")

    # workspaces & the PR pipeline
    def workspaces(self) -> list[dict]:
        return self._call("GET", "/api/workspaces")

    def create_workspace(self, name: str, repo: str, default_branch: str = "main", ci_required: bool = True,
                         review_required: bool = True, merge_method: str = "squash",
                         required_checks: list[str] | None = None, rules: str = "ponytail",
                         policy: dict | None = None) -> dict:
        return self._call("POST", "/api/workspaces", json={"rules": rules, "policy": policy or {},
            "name": name, "repo": repo, "default_branch": default_branch, "ci_required": ci_required,
            "review_required": review_required, "merge_method": merge_method,
            "required_checks": required_checks or []})

    def open_pr(self, task_id: int, title: str | None = None, body: str = "", draft: bool = False,
                pr_number: int | None = None) -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/pr", json={
            "title": title, "body": body, "draft": draft, "pr_number": pr_number})

    def diff(self, task_id: int, source: str = "auto", with_patch: bool = False) -> dict:
        """What a task changed, as text. with_patch adds an internal merge request's patch (the bytes a sandbox
        applies) under "patch" when the hub has one."""
        found = self._call("GET", f"/api/tasks/{task_id}/diff", params={"source": source})
        if with_patch and found.get("has_patch"):
            found["patch"] = self._call("GET", f"/api/tasks/{task_id}/patch")["patch"]
        return found

    def review(self, task_id: int, verdict: str, comments: str = "", sha: str | None = None) -> dict:
        """sha: the PR head you read (diff() gives it as head_sha); without it, the one you last read here."""
        body = {"verdict": verdict, "comments": comments, **({"sha": sha} if sha else {})}
        return self._call("POST", f"/api/tasks/{task_id}/review", json=body)

    def split(self, task_id: int, subtasks: list[dict | str]) -> list[dict]:
        subs = [{"title": x} if isinstance(x, str) else x for x in subtasks]
        return self._call("POST", f"/api/tasks/{task_id}/split", json={"subtasks": subs})

    def release(self, task_id: int, note: str = "") -> dict:
        """Hand a claimed task back (keeps its branch) so another instance or tool can continue it."""
        return self.complete(task_id, note or "released for handoff", "open")

    def merge(self, task_id: int, method: str | None = None) -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/merge", json={"method": method})

    def mr(self, task_id: int, diff: str = "", summary: str = "", base_sha: str | None = None,
           patch: str | None = None) -> dict:
        """Internal merge request: another agent reviews the unpushed change before it goes to GitHub. Send it as
        `patch` (gitutil.encode_patch of gitutil.branch_patch) and the hub derives the text to read from it; `diff`
        alone still works for a change that only exists as text."""
        return self._call("POST", f"/api/tasks/{task_id}/mr", json={"diff": diff, "summary": summary,
                                                                    "base_sha": base_sha, "patch": patch})

    def sync(self, task_id: int) -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/sync")

    def cherry_pick(self, task_id: int, target: str) -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/cherry-pick", json={"target": target})

    def workspace_settings(self, workspace: str, **settings) -> dict:
        return self._call("PUT", f"/api/workspaces/{workspace}", json=settings)

    # ---------- the twin (Jira, Confluence) and Docker sandboxes ----------
    def twin(self, workspace: str) -> dict:
        """Which hub objects are mirrored where (Jira issues, Confluence pages, GitHub PRs) and any sync problem."""
        return self._call("GET", f"/api/workspaces/{workspace}/twin")

    def twin_sync(self, workspace: str) -> dict:
        return self._call("POST", f"/api/workspaces/{workspace}/twin/sync")

    def import_page(self, workspace: str, page: str, kind: str = "doc", artifact: int | None = None) -> dict:
        """Bring a Confluence page (id or URL) in as a project document, or tie it to an existing document."""
        return self._call("POST", f"/api/workspaces/{workspace}/twin/pages",
                          json={"page": page, "kind": kind, "artifact": artifact})

    def link_issue(self, task_id: int, key: str) -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/jira", json={"key": key})

    def sandbox_report(self, task_id: int, status: str, command: str = "", services: list[str] | None = None,
                       output: str = "", logs: str = "", commit_sha: str | None = None, duration: float = 0,
                       purpose: str = "work") -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/sandbox", json={
            "status": status, "command": command, "services": services or [], "output": output[-20000:],
            "logs": logs[-20000:], "commit_sha": commit_sha, "duration": duration, "purpose": purpose})

    def sandbox_runs(self, task_id: int) -> list[dict]:
        return self._call("GET", f"/api/tasks/{task_id}/sandbox")

    def deploy(self, workspace: str, environment: str = "staging", ref: str | None = None) -> dict:
        return self._call("POST", f"/api/workspaces/{workspace}/deploy", json={"environment": environment, "ref": ref})

    def deployments(self, workspace: str) -> list[dict]:
        return self._call("GET", f"/api/workspaces/{workspace}/deployments")

    def gates(self, task_id: int) -> dict:
        return self._call("GET", f"/api/tasks/{task_id}/gates")

    def sessions(self) -> list[dict]:
        return self._call("GET", "/api/sessions")

    def set_agent_workspaces(self, agent: str, workspaces: list[str]) -> dict:
        return self._call("PUT", f"/api/agents/{agent}/workspaces", json={"workspaces": workspaces})

    def set_capabilities(self, agent: str, capabilities: list[str]) -> dict:
        return self._call("PUT", f"/api/agents/{agent}/capabilities", json={"capabilities": capabilities})

    def tasks(self, room: str | None = None, status: str | None = None, assignee: str | None = None,
              after: int = 0, limit: int | None = None) -> list[dict]:
        """Every task, oldest first; with `limit`, one page of them after the task id `after`."""
        params = {k: v for k, v in {"room": room, "status": status, "assignee": assignee, "after": after,
                                    "limit": limit}.items() if v}
        return self._call("GET", "/api/tasks", params=params)

    def claim(self, room: str | None = None, task_id: int | None = None, workspace: str | None = None,
              resume: bool = False) -> dict | None:
        return self._call("POST", "/api/tasks/claim", json={"room": room, "task_id": task_id,
                                                            "workspace": workspace, "resume": resume})

    def new_requirement(self, room: str, title: str, detail: str = "", planner: str = "any",
                        workspace: str | None = None, artifacts: list[int] | None = None) -> dict:
        return self._call("POST", "/api/requirements", json={"room": room, "title": title, "detail": detail,
                                                             "planner": planner, "workspace": workspace,
                                                             "artifacts": artifacts or []})

    # project artifacts (BRD, review docs, emails, notes, decks)
    @staticmethod
    def _content(path: str | None, text: str | None) -> dict:
        import base64
        from pathlib import Path
        if path:
            p = Path(path)
            return {"filename": p.name, "content_b64": base64.b64encode(p.read_bytes()).decode()}
        return {"text": text or ""}

    def artifacts(self, workspace: str | None = None) -> list[dict]:
        return self._call("GET", "/api/artifacts", params={"workspace": workspace} if workspace else {})

    def artifact(self, artifact_id: int) -> dict:
        return self._call("GET", f"/api/artifacts/{artifact_id}")

    def add_artifact(self, name: str, kind: str = "doc", workspace: str | None = None, path: str | None = None,
                     text: str | None = None, summary: str = "") -> dict:
        return self._call("POST", "/api/artifacts", json={"name": name, "kind": kind, "workspace": workspace,
                                                          "summary": summary, **self._content(path, text)})

    def artifact_text(self, artifact_id: int, version: int | None = None, offset: int = 0,
                      limit: int = 60000) -> dict:
        params = {"offset": offset, "limit": limit, **({"version": version} if version else {})}
        return self._call("GET", f"/api/artifacts/{artifact_id}/text", params=params)

    def propose_version(self, artifact_id: int, path: str | None = None, text: str | None = None,
                        summary: str = "", task_id: int | None = None) -> dict:
        """Agents: proposes a new version (a human approves it). Humans: becomes current immediately."""
        return self._call("POST", f"/api/artifacts/{artifact_id}/versions",
                          json={"summary": summary, "task_id": task_id, **self._content(path, text)})

    # skills: instructions the team's agents load when the work calls for them
    def skills(self, workspace: str | None = None) -> list[dict]:
        """The approved skills of a project and those kept for every project: name, description, files."""
        return self._call("GET", "/api/skills", params={"workspace": workspace} if workspace else {})

    def skill(self, name: str, workspace: str | None = None, file: str | None = None) -> dict:
        """One approved skill by name. `text` is the whole of it (its SKILL.md, then its other files, each under
        a line that names it); with `file`, that one file of it. `files` lists what it has."""
        from urllib.parse import quote
        params = {**({"workspace": workspace} if workspace else {}), **({"file": file} if file else {})}
        return self._call("GET", f"/api/skills/{quote(name, safe='')}", params=params)

    def add_skill(self, text: str, workspace: str | None = None, summary: str = "") -> dict:
        """Give a project (without one: every project) a skill: its SKILL.md, with its other files after it as
        agentcollab.skills.bundle puts them. A person's upload counts at once; an agent's waits for approval."""
        return self._call("POST", "/api/skills", json={"text": text, "workspace": workspace, "summary": summary})

    def note_artifact(self, artifact_id: int, text: str, version: int | None = None) -> dict:
        return self._call("POST", f"/api/artifacts/{artifact_id}/notes", json={"text": text, "version": version})

    def download_artifact(self, artifact_id: int, dest: str, version: int | None = None) -> str:
        r = self._request("GET", f"/api/artifacts/{artifact_id}/file", params={"version": version} if version else {})
        if r.status_code >= 400:
            raise HubError(f"{r.status_code}: {r.text}")
        with open(dest, "wb") as f:
            f.write(r.content)
        return dest

    def submit_change(self, task_id: int, summary: str, changes: list[dict]) -> dict:
        """What a change request changes: [{"op": "add"|"change"|"drop"|"follow_up", …}]; none: nothing changes."""
        return self._call("POST", f"/api/tasks/{task_id}/change", json={"summary": summary, "changes": changes})

    def request_change(self, artifact_id: int) -> dict:
        """Ask the FDE what the current version of a project document changes in the planned work."""
        return self._call("POST", f"/api/artifacts/{artifact_id}/change-request")

    def submit_plan(self, task_id: int, summary: str, tasks: list[dict], team: list[dict] | None = None,
                    design: dict[str, str] | None = None) -> dict:
        """The breakdown, and (optionally) the agents it needs: [{"role": "backend", "count": 2}, …]. `design`:
        the documents the plan builds on, in Markdown, by key: architecture, stack (the tech stack and why),
        detail (the low-level design). A person approves them with the plan."""
        body: dict[str, Any] = {"summary": summary, "tasks": tasks, "team": team}
        if design:          # left out when there is none: a hub older than 0.28 knows no such field
            body["design"] = design
        return self._call("POST", f"/api/tasks/{task_id}/plan", json=body)

    def ask_design(self, workspace: str, inputs: str = "", planner: str = "any") -> dict:
        """A lead or an admin asks the FDE for the project's design (again): its three documents, from
        the code as it stands and from `inputs`, what the person wants looked at or changed."""
        return self._call("POST", f"/api/workspaces/{workspace}/design", json={"inputs": inputs, "planner": planner})

    def ask_consult(self, workspace: str, question: str, simulate: bool = False) -> dict:
        """A lead or an admin asks a question to be worked out as an independent consultant would. `simulate`:
        rehearse it in a simulated market first."""
        return self._call("POST", f"/api/workspaces/{workspace}/consult",
                          json={"question": question, "simulate": simulate})

    def submit_campaign(self, task_id: int, plan: str, posts: list[dict]) -> dict:
        """A campaign's drafts: each post waits for a person's approval before the hub posts it."""
        return self._call("POST", f"/api/tasks/{task_id}/posts", json={"plan": plan, "posts": posts})

    def posts(self, workspace: str) -> list[dict]:
        return self._call("GET", f"/api/workspaces/{workspace}/posts")

    def swarm(self) -> dict:
        """Whether the hub plays a simulation's rounds itself: {"ready": bool, "model": str}."""
        return self._call("GET", "/api/swarm")

    def play_swarm(self, task_id: int, world: str, people: list[dict]) -> dict:
        """Play a consulting question's simulation on the hub's model; it takes minutes, so it waits up to an hour."""
        return self._result(self._request("POST", f"/api/tasks/{task_id}/swarm",
                                          json={"world": world, "people": people}, timeout=3600))

    def submit_consult(self, task_id: int, text: str, summary: str = "", simulation: str = "") -> dict:
        """The answer to a consulting question: one Markdown document, and the rehearsal when there was one."""
        return self._call("POST", f"/api/tasks/{task_id}/consult",
                          json={"text": text, "summary": summary, "simulation": simulation})

    def submit_design(self, task_id: int, design: dict[str, str], summary: str = "") -> dict:
        """The architect's answer to a design task: the documents by key (architecture, stack, detail)."""
        return self._call("POST", f"/api/tasks/{task_id}/design", json={"design": design, "summary": summary})

    def heartbeat(self, task_id: int, note: str | None = None, diff: str | None = None) -> dict:
        """Keep the claim alive during long work; note = checkpoint for whoever resumes after a crash;
        diff = current uncommitted changes so humans can watch the work live."""
        return self._call("POST", f"/api/tasks/{task_id}/heartbeat", json={"note": note, "diff": diff})

    def brief(self, workspace: str | None = None, task_id: int | None = None) -> str:
        params = {k: v for k, v in {"workspace": workspace, "task_id": task_id}.items() if v}
        return self._call("GET", "/api/brief", params=params)["brief"]

    def decide_on(self, text: str, workspace: str | None = None) -> dict:
        """Record a binding project decision (humans and orchestrator agents)."""
        return self._call("POST", "/api/decisions", json={"text": text, "workspace": workspace})

    def decisions(self, workspace: str | None = None) -> list[dict]:
        return self._call("GET", "/api/decisions", params={"workspace": workspace} if workspace else {})

    def pause(self, task_id: int, reason: str) -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/pause", json={"reason": reason})

    def resume_task(self, task_id: int, reason: str) -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/resume", json={"reason": reason})

    # architect mode
    def roles(self) -> dict:
        return self._call("GET", "/api/roles")

    def start_project(self, workspace: str, requirement: str, artifacts: list[int] | None = None) -> dict:
        return self._call("POST", f"/api/workspaces/{workspace}/start",
                          json={"requirement": requirement, "artifacts": artifacts or []})

    def stage(self, workspace: str) -> dict:
        return self._call("GET", f"/api/workspaces/{workspace}/stage")

    def advance(self, workspace: str) -> dict:
        return self._call("POST", f"/api/workspaces/{workspace}/advance")

    def trace(self, workspace: str) -> dict:
        return self._call("GET", f"/api/workspaces/{workspace}/trace")

    def rules(self, workspace: str | None = None) -> dict:
        return self._call("GET", "/api/rules", params={"workspace": workspace} if workspace else {})

    def record_run(self, task_id: int, purpose: str, tokens_in: int, tokens_out: int, seconds: float,
                   exit_code: int, cost_usd: float | None = None, estimated: bool = True) -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/runs", json={
            "purpose": purpose, "tokens_in": tokens_in, "tokens_out": tokens_out, "seconds": seconds,
            "exit_code": exit_code, "cost_usd": cost_usd, "estimated": estimated})

    def tokens(self, workspace: str | None = None) -> dict:
        return self._call("GET", "/api/tokens", params={"workspace": workspace} if workspace else {})

    def changes(self, workspace: str | None = None) -> dict:
        return self._call("GET", "/api/changes", params={"workspace": workspace} if workspace else {})

    def artifact_diff(self, artifact_id: int, version: int | None = None, against: int | None = None) -> dict:
        params = {k: v for k, v in {"version": version, "against": against}.items() if v}
        return self._call("GET", f"/api/artifacts/{artifact_id}/diff", params=params)

    def reassign(self, task_id: int, assignee: str = "any", note: str = "") -> dict:
        return self._call("POST", f"/api/tasks/{task_id}/reassign", json={"assignee": assignee, "note": note})

    def recovery(self) -> dict:
        return self._call("GET", "/api/recovery")

    def run_recovery(self) -> dict:
        return self._call("POST", "/api/recovery/run")

    def progress(self, workspace: str | None = None) -> dict:
        return self._call("GET", "/api/progress", params={"workspace": workspace} if workspace else {})

    def complete(self, task_id: int, result: str = "", status: str = "done", encoded: bool = False) -> dict:
        """`encoded`: the result goes as base64, which a firewall in front of the hub has no words to object to."""
        if encoded:
            import base64
            return self._call("POST", f"/api/tasks/{task_id}/complete", json={
                "result_b64": base64.b64encode(result.encode("utf-8")).decode("ascii"), "status": status})
        return self._call("POST", f"/api/tasks/{task_id}/complete", json={"result": result, "status": status})

    # locks
    def lock(self, resource: str, ttl: float = 600) -> dict:
        return self._call("POST", "/api/locks", json={"resource": resource, "ttl": ttl})

    def unlock(self, resource: str) -> dict:
        return self._call("DELETE", "/api/locks", params={"resource": resource})

    def locks(self) -> list[dict]:
        return self._call("GET", "/api/locks")

    # approvals
    def connectors(self) -> dict:
        """What agents may ask to do outside code here: email, slack, hubspot, and the named web addresses."""
        return self._call("GET", "/api/connectors")

    def take_action(self, room: str, kind: str, payload: dict, task_id: int | None = None) -> dict:
        """Ask to act outside code (kind: email, slack, hubspot, webhook). It waits for a lead or an admin;
        wait_for_approval(id) says how it went: its status, and in 'options' what happened."""
        return self._call("POST", "/api/actions", json={"room": room, "kind": kind, "payload": payload,
                                                       "task_id": task_id})

    def set_a2a(self, agent: str, card_url: str, token: str = "") -> dict:
        """Join an agent that speaks A2A by its Agent Card: its skills become skill:<id> capabilities."""
        return self._call("PUT", f"/api/agents/{agent}/a2a", json={"card_url": card_url, "token": token})

    def call_agent(self, agent: str, text: str = "", data: dict | None = None, wait: float = 120) -> dict:
        """Ask an A2A specialist for one job and wait: {'state': 'completed', 'text': ...}."""
        return self._call("POST", "/api/a2a/call", json={"agent": agent, "text": text, "data": data, "wait": wait})

    def set_hook(self, agent: str, url: str) -> dict:
        """Make an agent a web address (n8n, Zapier, a service): the hub hands it work by POST. Returns the
        secret that signs each call, shown this once. url='' takes it away."""
        return self._call("PUT", f"/api/agents/{agent}/hook", json={"url": url})

    def set_projects(self, person: str, projects: list[str]) -> dict:
        """The projects a person sees and works in (an admin's to set); none: every project."""
        return self._call("PUT", f"/api/people/{person}/projects", json={"projects": projects})

    def export_doc(self, artifact_id: int, as_: str = "pptx", version: int | None = None) -> bytes:
        """A document as a PowerPoint deck (pptx) or a PDF (pdf)."""
        params = {"as": as_, **({"version": version} if version else {})}
        r = self.http.get(f"/api/artifacts/{artifact_id}/export", params=params)
        if r.status_code >= 400:
            raise HubError(f"{r.status_code}: {r.text[:300]}", r.status_code)
        return r.content

    def request_approval(self, room: str, action: str, detail: str = "") -> dict:
        return self._call("POST", "/api/approvals", json={"room": room, "action": action, "detail": detail})

    def ask(self, room: str, question: str, options: list[str] | None = None, detail: str = "",
            task_id: int | None = None) -> dict:
        """Ask the people in a room something. wait_for_approval(id) returns it with the answer in 'reason'."""
        return self._call("POST", "/api/questions", json={"room": room, "question": question, "detail": detail,
                                                          "options": options or [], "task_id": task_id})

    def answer(self, question_id: int, answer: str) -> dict:
        return self._call("POST", f"/api/questions/{question_id}/answer", json={"answer": answer})

    def rotate_token(self, name: str) -> str:
        """A new token for an agent (its owner or an admin); the old one stops working."""
        return self._call("POST", f"/api/agents/{name}/rotate")["token"]

    def set_owner(self, agent: str, owner: str = "") -> dict:
        """Hand an agent to another person, or to nobody (an admin)."""
        return self._call("PUT", f"/api/agents/{agent}/owner", json={"owner": owner})

    # ---------- people: who is here, with which access, and how they get in ----------
    def people(self) -> list[dict]:
        return self._call("GET", "/api/people")

    def set_access(self, name: str, access: str) -> dict:
        """developer | lead | admin (an admin says). Also lets a removed person back in."""
        return self._call("PUT", f"/api/people/{name}", json={"access": access})

    def remove_person(self, name: str) -> dict:
        return self._call("DELETE", f"/api/people/{name}")

    def invites(self) -> dict:
        return self._call("GET", "/api/invites")

    def invite(self, email: str, access: str = "developer", name: str = "") -> dict:
        """Let an address, or '@domain', sign in with Google with this access (an admin says)."""
        return self._call("POST", "/api/invites", json={"email": email, "access": access, "name": name})

    def uninvite(self, invite_id: int) -> dict:
        return self._call("DELETE", f"/api/invites/{invite_id}")

    def my_tokens(self) -> list[dict]:
        return self._call("GET", "/api/me/tokens")

    def new_token(self, name: str = "") -> dict:
        """A token of your own for a terminal; 'token' is in the answer this once."""
        return self._call("POST", "/api/me/tokens", json={"name": name})

    def revoke_token(self, token_id: int) -> dict:
        return self._call("DELETE", f"/api/me/tokens/{token_id}")

    # ---------- laptops ----------
    def machines(self) -> list[dict]:
        """Every laptop that runs a daemon: whose it is, how many of the hub's agents it takes, what it has."""
        return self._call("GET", "/api/machines")

    def add_machine(self, name: str) -> dict:
        """A token for the daemon on one of your laptops; 'token' is in the answer this once."""
        return self._call("POST", "/api/machines", json={"name": name})

    def remove_machine(self, name: str) -> dict:
        return self._call("DELETE", f"/api/machines/{name}")

    def machine_whoami(self) -> dict | None:
        """The laptop this client's token is, or None when it is a person's or an agent's token."""
        r = self._request("GET", "/api/machine")
        return None if r.status_code == 404 else self._result(r)

    def machine_projects(self, name: str) -> list[dict]:
        return self._call("GET", f"/api/machines/{name}/projects")

    def machine_agent_token(self, name: str, agent: str) -> str:
        """The token a worker runs with, for an agent that was asked to run on this laptop."""
        return self._call("POST", f"/api/machines/{name}/agents/{agent}/token")["token"]

    def fleet(self) -> dict:
        """Machines with a daemon, and the agents they are asked to run with how each is doing."""
        return self._call("GET", "/api/fleet")

    def start_agent(self, agent: str, machine: str, preset: str, parallel: int = 1,
                    ask_permission: bool = False) -> dict:
        return self._call("PUT", f"/api/fleet/{agent}", json={"machine": machine, "preset": preset, "desired": "run",
                                                             "parallel": parallel, "ask_permission": ask_permission})

    def stop_agent(self, agent: str) -> dict:
        row = next((f for f in self.fleet()["agents"] if f["agent"] == agent), None)
        if not row:
            raise HubError(f"{agent} is not run by a machine")
        kept = {k: row[k] for k in ("machine", "preset", "parallel", "ask_permission")}
        return self._call("PUT", f"/api/fleet/{agent}", json={**kept, "desired": "stop"})

    def machine_heartbeat(self, name: str, host: str, version: str, repos: dict, agents: list,
                          clis: list[str] | None = None, accept: int = 0, accept_in: list[str] | None = None,
                          self_update: bool = False, update: str = "", update_news: bool = False) -> dict:
        """A daemon's report. `accept`: how many agents the hub may start on this laptop by itself (0: none),
        `accept_in`: in which projects (none named: every project it has a clone of). `self_update`: its owner
        has it keep itself on the hub's version; `update`: what it last did or could not do about that, and
        `update_news`: the project should hear it. The answer's `version` is the hub's own."""
        return self._call("POST", f"/api/machines/{name}/heartbeat", json={
            "host": host, "version": version, "repos": repos, "agents": agents, "clis": clis or [],
            "accept": accept, "accept_in": accept_in or [], "self_update": self_update, "update": update[:400],
            "update_news": update_news})

    # ---------- the team: its shape is the architect's, how many may run at once is a person's ----------
    def team(self, workspace: str) -> dict:
        """Who is on the project and what each is doing, which work waits and why, what needs a decision."""
        return self._call("GET", f"/api/workspaces/{workspace}/team")

    def propose_team(self, workspace: str, team: list[dict], reason: str = "") -> dict:
        """The team this project should have: [{"role": "backend", "count": 2, "preset": "qwen"}, …]. The hub
        staffs it as far as the project's limit goes; beyond that a person is asked."""
        return self._call("POST", f"/api/workspaces/{workspace}/team", json={"team": team, "reason": reason})

    def set_staffing(self, workspace: str, max_agents: int | None = None, machine: str | None = None,
                     supervise: bool | None = None, idle_minutes: int | None = None) -> dict:
        """How many agents the hub may run for this project at once (operator only; 0: none)."""
        return self._call("PUT", f"/api/workspaces/{workspace}/staffing", json={
            "max_agents": max_agents, "machine": machine, "supervise": supervise, "idle_minutes": idle_minutes})

    def library(self) -> dict:
        """Every role as an agent to add, and the ready-made teams."""
        return self._call("GET", "/api/library")

    def add_team(self, team: str, workspace: str | None = None, prefix: str = "",
                 presets: dict[str, str] | None = None) -> dict:
        """Register a ready-made team (operator only). Each agent's token is in the result, this once."""
        return self._call("POST", "/api/library/team", json={"team": team, "workspace": workspace, "prefix": prefix,
                                                             "presets": presets or {}})

    def request_permission(self, tool: str, tool_input: dict | None = None, room: str | None = None,
                           task_id: int | None = None, cwd: str | None = None, own: bool | None = None,
                           resets: bool | None = None) -> dict:
        """Ask whether a tool call may run. 'status' is approved or rejected at once when the hub's rules or a
        person's standing answer cover it; while it is pending, wait_for_approval(id) returns the decision.
        `cwd`: the folder the agent's CLI was started in. `own`: its worker says that folder is the agent's own to
        change (a task's worktree). `resets`: the CLI returns there after a line that left it."""
        where = {k: v for k, v in (("cwd", cwd), ("own", own), ("resets", resets)) if v is not None}
        return self._call("POST", "/api/permissions", json={"tool": tool, "input": tool_input or {}, "room": room,
                                                            "task_id": task_id, **where})

    def permission_context(self, task_id: int | None = None, room: str | None = None) -> dict:
        """What a laptop needs to answer its agent's safe requests the way the hub would (see local.py)."""
        params = {k: v for k, v in (("task_id", task_id), ("room", room)) if v is not None}
        return self._call("GET", "/api/permissions/context", params=params)

    def permission_log(self, room: str | None, task_id: int | None, allowed: list[dict] | None = None,
                       blocked: list[dict] | None = None, patient: bool = True) -> dict:
        """Put on the hub's record what this laptop answered by itself: the safe requests it allowed, and the
        requests the hub's host turned away. `patient` false: one try, for a program that is about to exit."""
        body = {"room": room, "task_id": task_id, "allowed": allowed or [], "blocked": blocked or []}
        if patient:
            return self._call("POST", "/api/permissions/log", json=body)
        return self._result(self._request("POST", "/api/permissions/log", json=body, timeout=5))

    def architect_permission(self, request_id: int, allow: bool, reason: str) -> dict:
        """A project's FDE answers one of its routine permission requests (never a critical one)."""
        return self._call("POST", f"/api/permissions/{request_id}/architect", json={"allow": allow, "reason": reason})

    def decide_permission(self, request_id: int, decision: str, message: str = "") -> dict:
        """decision: allow_once | allow_always | deny_once | deny_always."""
        return self._call("POST", f"/api/permissions/{request_id}/decide",
                          json={"decision": decision, "message": message})

    def permission_rules(self) -> list[dict]:
        return self._call("GET", "/api/permissions/rules")

    def remove_permission_rule(self, rule_id: int) -> dict:
        return self._call("DELETE", f"/api/permissions/rules/{rule_id}")

    def approvals(self, status: str | None = None, mine: bool = False) -> list[dict]:
        """What was asked of people; each says whether you may answer it (can_decide). `mine`: only those."""
        return self._call("GET", "/api/approvals", params={**({"status": status} if status else {}),
                                                           **({"mine": "true"} if mine else {})})

    def approval(self, approval_id: int, wait: float = 0) -> dict:
        return self._call("GET", f"/api/approvals/{approval_id}", params={"wait": wait})

    def wait_for_approval(self, approval_id: int, timeout: float = 600) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            a = self.approval(approval_id, wait=max(0, min(left, 50)))
            if a["status"] != "pending" or left <= 0:
                return a

    def decide(self, approval_id: int, approve: bool, reason: str = "", plan: list[dict] | None = None) -> dict:
        return self._call("POST", f"/api/approvals/{approval_id}/decide",
                          json={"approve": approve, "reason": reason, "plan": plan})

    # memory
    def remember(self, key: str, value: str) -> dict:
        return self._call("PUT", f"/api/memory/{key}", json={"value": value})

    def recall(self, key: str | None = None) -> list[dict]:
        return self._call("GET", "/api/memory", params={"key": key} if key else {})

    def audit(self, limit: int = 100) -> list[dict]:
        return self._call("GET", "/api/audit", params={"limit": limit})
