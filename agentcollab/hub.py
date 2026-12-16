"""The AgentCollab hub: REST + WebSocket server, GitHub PR/CI pipeline, and the web UI."""

from __future__ import annotations

import asyncio
import base64
import calendar
import collections
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from . import (
    __version__,
    a2a,
    alerts,
    connectors,
    design,
    gitutil,
    metrics,
    netguard,
    permissions,
    plainly,
    playbooks,
    skills,
)
from . import sandbox as sandboxes
from .atlassian import Confluence, Jira
from .db import DatabaseUnavailable, is_postgres
from .github import GitHub, GitHubError, verify_signature
from .limits import Failures, Gate, Rate, Unwrap, retry_after
from .people import decides, is_admin, is_person, may_decide, may_run, owns, trusted, who_decides
from .signin import OIDC, Google
from .staffing import MAX_RUNNING, Staffing, check_team, team_for
from .staffing import words as team_words
from .store import ALLOWANCE_UNTIL, IN_PROGRESS, MAX_BUDGET, SETTLED, Store, StoreError, allowance_wait, check_name
from .twin import Twin, check_config

STATIC = Path(__file__).parent / "static"
NOWHERE = "\u2205"                     # a project nobody can be in
HUB = "agentcollab"  # sender name for pipeline messages
AGENT_HOPS = 6        # agents answer each other this many times with no person in between (worker.max_agent_hops)
SIGNED_OUT = re.compile(r"not logged in|please run /login|not signed in|please sign in|login required|"
                        r"run `?\w+ login`?|invalid api key|authentication_error|oauth token has expired|"
                        r"failed to authenticate|oauth session expired|token has been revoked", re.I)
# On the hosted platform agents run on the platform's own servers, never on a person's laptop: client code and data
# stay off machines nobody manages, and every step of the work stays on the record
NO_LAPTOPS = ("Vajra runs agents on its own servers: a laptop cannot be added to a hosted workspace or report to it. "
              "To run agents on your own machines, host your own hub (docs/DEPLOY.md)")
# a task the hub runs itself (a researched deck or answer, a campaign) that waits for the model allowance
HUB_JOB = re.compile(r"\s*\[hub job: (research|campaign)\]")
# A model request the hub's host (its CDN or firewall) turned away: "403 Blocked", a Cloudflare page. The CLI then
# says it "failed to authenticate", but no sign-in is wrong and none would help: the same request may pass next time
HOST_REFUSED = re.compile(r"\b403\b\W{0,3}(?:blocked|forbidden)|cloudflare|cf-ray|attention required", re.I)
# The oldest AgentCollab a laptop may run without missing a fix to what runs there (daemon, worker, MCP server).
# Raised only when such a fix ships: a release that changes only the hub asks nobody to upgrade a laptop.
LAPTOP_MIN = "0.28.0"
# Below this a laptop's agents cannot do their work at all (before 0.25.5 not one of their commands ran), so the
# hub has it run none until it is upgraded: work done blind costs more than work that waits. Raised only for a
# fix of that weight.
LAPTOP_NEEDS = "0.25.5"
# A laptop whose owner has it keep itself on the hub's version is not asked to be upgraded for this long: it
# installs the version by itself once its agents are idle. One that is still behind after that is said so, with
# its own reason.
LAPTOP_LAG = 3600
LAPTOP_NEWS = 4         # what a laptop says about its own version reaches a room this often an hour, at most


def older(version: str | None, than: str | None = None) -> bool:
    """Whether a laptop's AgentCollab lacks fixes to what runs on laptops (a missing or odd version: yes)."""
    def parts(v: str) -> tuple[int, ...]:
        return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3]) or (0,)
    return parts(version or "") < parts(than or LAPTOP_MIN)


ENV_RETRIES = int(os.environ.get("AGENTCOLLAB_ENV_RETRIES", "3"))
ENV_RETRY_AFTER = float(os.environ.get("AGENTCOLLAB_ENV_RETRY_AFTER", "1800"))   # seconds
ENV_BLOCK = re.compile(r"attempts timed out|stopped responding|printed nothing|"
                       r"invalid result|not logged in|please run /login|failed to authenticate|oauth|"
                       r"credit balance|rate.?limit|429|could not be reached|connection (?:refused|reset)", re.I)
ARCHITECT_GRACE = float(os.environ.get("AGENTCOLLAB_ARCHITECT_GRACE", "300"))  # seconds a routine request waits
                                                                               # for the FDE to take it up
PERMISSION_CONTEXT_TTL = 60     # seconds a laptop answers safe requests by what the hub last told it
AWAY_TELL_AFTER = float(os.environ.get("AGENTCOLLAB_AWAY_TELL", "600"))    # seconds work waits for an agent that is
                                                                           # away before its person is told
AWAY_TELL_AGAIN = 6 * 3600      # ... and how long until they are told again, if it still waits
IDLE_HELD = 120     # seconds nothing has touched a task that its worker holds while it asks for other work
# A worker older than 0.26 hands a task back with the whole page its hub's host answered one of its steps with:
# "403: <!DOCTYPE html> ...", two thousand characters of it, in the room and under Stuck. Only where the worker
# itself wrote the words before it: an agent's own report may quote a page
HANDED_BACK = "handed back: the hub refused a step: "
NO_CHANGES = "(no changes were made)"      # how a worker ends the report of a task that changed no file
# How a task's report is written. A report is posted in the project's room, where its person reads it, often on a
# phone, and the next agent starts from it. The shape (what happened first, few numbered points, one next step, no
# preamble) follows the rules of the skill i-have-adhd (github.com/ayghri/i-have-adhd, MIT); keeping commands and
# errors word for word is caveman's (github.com/JuliusBrussee/caveman, Apache-2.0). Both are switches a person turns
# on in a session of their own; an agent the hub runs starts every task anew, so here it is part of the brief.
REPORT_RULES = """## Your report (its person reads it on a phone, and the next agent starts from it)
- First line: what happened. Done, not done or blocked; and if you need a person, what you need from them.
- Then what you changed, in five points or fewer of one line each (put small things together). Steps that follow \
each other are numbered.
- What you did not check or could not run: one line each.
- Last line: the one next step, and whose it is.
- Commands, paths, names and error messages exactly as they are. No preamble, no retelling of the task, no thanks."""
TOO_LONG_FOR = "this change is too long for a reviewing agent"    # how a reviewer's worker says its CLI has no room
# kinds of task, and the first AgentCollab whose workers know them
NEW_KINDS = {"design": "0.28.0", "consult": "0.42.0"}
HOST_PAGE = re.compile(r"(?P<lead>^" + re.escape(HANDED_BACK) + r"|the hub could not open the pull request: )"
                       r"(?P<status>\d{3}): \s*<(?:!doctype html|html)\b.*", re.I | re.S)


def in_a_line(text: str, limit: int = 300) -> str:
    """Somebody else's words as the hub passes them on in a room: one line, with no mention in it."""
    return " ".join(text.replace("@", "@\u200b").split())[:limit]


def host_said(result: str) -> tuple[str, str]:
    """What such a worker reported, with the page said in a sentence; and that sentence ("" when there was no
    page)."""
    m = HOST_PAGE.search(result)
    if not m:
        return result, ""
    title = re.search(r"<title>\s*([^<]{1,80}?)\s*</title>", m.group(0), re.I)
    page = ("the hub's host answered with a web page" + (f" titled “{title.group(1)}”" if title else "")
            + f" (HTTP {m.group('status')}) in place of the hub, which never saw the request")
    return result[:m.start()] + m.group("lead") + page, page


# An agent saying, in its own words, that it could not run commands: it worked blind, and what it pushed was
# never run. CardFlow's agents said so in every result for a day ("Every Bash and PowerShell call failed with a
# permission-prompt error", "shell is denied in this session") and nobody was told.
BLIND = re.compile(r"permission[- ]prompt|permission[- ]tool|\bno (?:shell\b|approval surface)|"
                   r"\b(?:shell|bash|powershell)\b[^.\n]{0,80}?\b(?:denied|rejected|blocked|unavailable|"
                   r"fail\w*|errored|permission errors?)|"
                   r"\b(?:denied|blocked|unavailable|rejected)\b[^.\n]{0,25}\bin this session", re.I)
BLIND_SAID_EVERY = 3600.0       # seconds: said once an hour for an agent on a laptop


# ---------- request bodies ----------
# How long free text sent to the hub may be, by the field's name: names and the like are short, titles a line,
# prose up to TEXT_MAX. Diffs, patches, logs, file contents and documents are bounded only by the request size.
SHORT_MAX, TITLE_MAX, TEXT_MAX = 200, 500, 200_000
SHORT = {"name", "runtime", "kind", "access", "owner", "room", "agent", "status", "email", "workspace", "repo",
         "default_branch", "merge_method", "purpose", "assignee", "planner", "routine_by", "safe_by", "run_by",
         "merge_by", "commit_sha", "base_sha", "sha", "ref", "method", "target", "environment", "verdict",
         "resource", "machine", "preset", "desired", "host", "version", "team", "decision", "filename"}
TITLE = {"title", "action"}
UNBOUNDED = {"content_b64", "diff", "patch", "output", "logs", "result", "simulation"}


class In(BaseModel):
    """What clients send. Free text is capped by its field's name (see SHORT, TITLE, TEXT_MAX)."""

    @field_validator("*")
    @classmethod
    def _bounded(cls, v, info):
        own = any(getattr(m, "max_length", None) for m in cls.model_fields[info.field_name].metadata)
        if isinstance(v, str) and info.field_name not in UNBOUNDED and not own:     # its own limit wins
            cap = SHORT_MAX if info.field_name in SHORT else TITLE_MAX if info.field_name in TITLE else TEXT_MAX
            if (cls.__name__.startswith(("Artifact", "Version")) and info.field_name == "text"):
                return v                               # a document's text: as long as its file may be
            if len(v) > cap:
                raise ValueError(f"{info.field_name}: at most {cap} characters ({len(v)} given)")
        return v


class AgentIn(In):
    name: str
    runtime: str = "custom"
    capabilities: list[str] = Field(default_factory=list)
    workspaces: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    kind: str = "agent"
    access: str = ""                                     # a person's: developer | lead | admin (an admin says)


class CapsIn(In):
    capabilities: list[str]


class OwnerIn(In):
    owner: str = ""                                      # the person an agent belongs to ('' = nobody)


class AccessIn(In):
    access: str                                          # developer | lead | admin


class ActionIn(In):
    room: str
    kind: str                                            # email | slack | hubspot | webhook
    payload: dict = Field(default_factory=dict)
    task_id: int | None = None


class A2AIn(In):
    card_url: str = Field(default="", max_length=2000)   # its Agent Card; '' takes it away
    token: str = Field(default="", max_length=4000)      # what it asks callers for (Bearer), if anything


class CallIn(In):
    agent: str
    text: str = Field(default="", max_length=200000)
    data: dict | None = None
    wait: float = Field(default=120, ge=1, le=600)


class HookIn(In):
    url: str = Field(default="", max_length=2000)        # '' takes the address away


class HookReplyIn(In):
    result: str = Field(default="", max_length=200000)
    status: str = "done"                                 # done | failed | blocked | working (a note, still at it)
    note: str = Field(default="", max_length=4000)


class ProjectsIn(In):
    projects: list[str] = Field(default_factory=list, max_length=200)    # none: every project


class InviteIn(In):
    email: str                                           # an address, or '@domain' for a Google Workspace domain
    access: str = "developer"
    name: str = ""                                       # the person this address is here, if it should be one


class TokenIn(In):
    name: str = Field(default="", max_length=60)         # what its owner calls it ("laptop")


class ConnectionIn(In):
    values: dict = Field(default_factory=dict)      # field -> value; blank keeps what is set, null clears it


class MachineNewIn(In):
    name: str
    hosted: bool = False                 # a runner of the platform's, not a person's laptop


class AgentWorkspacesIn(In):
    workspaces: list[str]


class RoomIn(In):
    name: str
    topic: str = ""
    workspace: str | None = None


class MessageIn(In):
    text: str


class WorkspaceIn(In):
    name: str
    repo: str
    default_branch: str = "main"
    ci_required: bool = True
    review_required: bool = True
    merge_method: str = "squash"
    required_checks: list[str] = Field(default_factory=list)
    rules: str = "ponytail"
    policy: dict = Field(default_factory=dict)


class NewRepoIn(In):
    name: str
    private: bool = True
    description: str = ""


class RunIn(In):
    purpose: str = "work"
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0
    exit_code: int = 0
    cost_usd: float | None = None
    estimated: bool = True


class TaskIn(In):
    title: str
    detail: str = ""
    assignee: str = "any"
    depends_on: list[int] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)
    workspace: str | None = None
    paths: list[str] = Field(default_factory=list)  # scope: what this task may change
    budget: int | None = Field(default=None, ge=1, le=MAX_BUDGET)   # planned size in changed lines
    skills: list[str] = Field(default_factory=list, max_length=20)  # skills the taker loads first


class DecisionIn(In):
    text: str
    workspace: str | None = None


class PauseIn(In):
    reason: str


class ClaimIn(In):
    room: str | None = None
    task_id: int | None = None
    workspace: str | None = None  # overrides the instance's X-Workspace scope
    resume: bool = False          # a restarted instance gets back the tasks it already held


class CompleteIn(In):
    result: str = ""
    result_b64: str = ""        # the same, as base64: how a worker resends what the hub's host turned away
    status: str = "done"


class PrIn(In):
    title: str | None = None
    body: str = ""
    draft: bool = False
    pr_number: int | None = None  # register a PR you opened yourself instead


class ArtifactIn(In):
    name: str
    kind: str = "doc"
    workspace: str | None = None
    filename: str | None = None
    content_b64: str | None = None   # binary files (docx, pptx, pdf, eml…)
    text: str | None = None          # or plain text / markdown
    summary: str = ""
    task_id: int | None = None


class VersionIn(In):
    filename: str | None = None
    content_b64: str | None = None
    text: str | None = None
    summary: str = ""
    task_id: int | None = None


class NoteIn(In):
    text: str
    version: int | None = None


class RequirementIn(In):
    room: str
    title: str
    detail: str = ""
    planner: str = "any"          # agent with the 'plan' capability, or any
    workspace: str | None = None
    artifacts: list[int] = Field(default_factory=list)  # BRD, notes, emails… the planner must read


class PlanIn(In):
    summary: str = ""
    tasks: list[dict]
    team: list[dict] | None = None        # the agents the plan needs: [{"role": "backend", "count": 2}]
    design: dict[str, str] | None = None  # the documents it builds on, in Markdown: architecture, stack, detail


class DesignIn(In):
    """The architect's answer to a design task: the documents by key (architecture, stack, detail)."""
    design: dict[str, str]
    summary: str = ""


class ConsultIn(In):
    question: str                         # what the person wants worked out
    simulate: bool = False                # rehearse it in a simulated market first
    answers: dict = Field(default_factory=dict)   # the intake's questions, answered: {kind: {key: value}}
    kind: str = Field("", max_length=20)          # the kind of work the person chose, over what the words read as


class PostDraft(In):
    network: str
    text: str = Field(max_length=70000)
    at: float = 0
    theme: str = Field("", max_length=600)
    image_url: str = Field("", max_length=2000)
    image_note: str = Field("", max_length=600)
    link: str = Field("", max_length=2000)


class CampaignIn(In):
    plan: str = Field("", max_length=8000)
    posts: list[PostDraft] = Field(default_factory=list, max_length=200)


class PostEdit(In):
    owner: str | None = Field(None, max_length=120)   # whose own account it goes out on; "" the workspace's
    text: str | None = Field(None, max_length=70000)
    at: float | None = None
    image_url: str | None = Field(None, max_length=2000)
    link: str | None = Field(None, max_length=2000)


class CardIn(In):
    words: str = Field("", max_length=300)
    style: int | None = Field(None, ge=0, le=20)


class CoachIn(In):
    text: str = Field("", max_length=8000)
    room: str = Field("", max_length=200)


class IntakeIn(In):
    question: str = Field(max_length=8000)
    kind: str = Field("", max_length=20)
    domain: str = Field("", max_length=60)        # the area of improvement work the person chose


class DraftIn(In):
    question: str = Field(max_length=8000)
    kind: str = Field("", max_length=20)
    client: str = Field("", max_length=200)
    answers: dict = Field(default_factory=dict)
    domain: str = Field("", max_length=60)
    numbers: str = Field("", max_length=1000)     # where the measures are now and where they should be


class SwarmIn(In):
    world: str
    people: list[dict]


class ConsultOut(BaseModel):
    text: str                             # the answer, in Markdown
    summary: str = ""
    simulation: str = ""                  # what the rehearsal showed, when one was asked for


class AskDesignIn(In):
    inputs: str = ""                      # what the person who asks wants looked at or changed
    planner: str = "any"


class ChangeIn(In):
    """What a new version of a project document changes in its planned work. No changes: nothing to change."""
    summary: str = ""
    changes: list[dict] = Field(default_factory=list, max_length=50)


class StaffingIn(In):
    max_agents: int | None = Field(default=None, ge=0, le=MAX_RUNNING)    # the hub runs this many at once; 0: none
    machine: str | None = Field(default=None, max_length=64)              # only on this machine; "": any
    supervise: bool | None = None         # the forward deployed engineer also watches the work while it is written
    idle_minutes: int | None = Field(default=None, ge=1, le=240)


class SkillIn(In):
    text: str = Field(min_length=1, max_length=skills.MAX_TOTAL)   # its SKILL.md, then its files (skills.bundle)
    workspace: str | None = None          # the project it is for; none: every project
    summary: str = Field(default="", max_length=500)                # where it came from, what changed


class TeamProposalIn(In):
    team: list[dict] = Field(max_length=40)                               # [{"role", "count", "preset"?}]
    reason: str = Field(default="", max_length=500)


class ArchitectDecisionIn(In):
    allow: bool
    reason: str = Field(default="", max_length=1000)


class WorkspaceSettingsIn(In):
    pre_push_review: bool | None = None   # internal MR: another agent approves before anything is pushed
    routine_by: str | None = None         # who answers routine permission requests: architect | people
    safe_by: str | None = None            # who allows safe permission requests: the agent's laptop | hub
    run_by: str | None = None             # a program the rules cannot read, in the agent's own folder: ask | agents
    merge_by: str | None = None           # who merges a reviewed, green PR: agents | people
    merge_method: str | None = None
    ci_required: bool | None = None
    review_required: bool | None = None
    deploy: dict | None = None            # {"mode": "github", "workflow": "deploy.yml", "ref": "main"} or
                                          # {"mode": "command", "commands": {"staging": [...argv], ...}, "cwd": "..."}
    policy: dict | None = None
    required_checks: list[str] | None = None
    twin: dict | None = None              # {"jira": {"project": "APP"}, "confluence": {"space": "ENG"}}
    sandbox: dict | None = None           # {"compose": "compose.sandbox.yml", "test": ["pytest", "-q"]}
    model: str | None = None              # the models its agents use on the platform: fast | balanced | accurate


class PageIn(In):
    page: str = Field(min_length=1, max_length=500)   # Confluence page id or URL
    kind: str = "doc"
    artifact: int | None = None                       # tie the page to this existing document instead


class IssueIn(In):
    key: str = Field(min_length=3, max_length=40)     # Jira issue key, e.g. APP-12


class SandboxRunIn(In):
    status: str                                       # passed | failed | error
    command: str = ""
    services: list[str] = []
    output: str = ""
    logs: str = ""
    commit_sha: str | None = None
    duration: float = 0
    purpose: str = "work"                             # work | review


class MrIn(In):
    base_sha: str | None = None       # the commit the change applies to (lets a reviewer run the change itself)
    diff: str = ""                    # the change as text; ignored when a patch comes with it
    patch: str | None = None          # the same change as bytes git applies (gitutil.encode_patch): binary files too
    summary: str = ""


class MergeIn(In):
    method: str | None = None             # merge | squash | rebase (overrides the project default)


class CherryPickIn(In):
    target: str                           # branch to apply the merged change to, e.g. release/1.2


class DeployIn(In):
    environment: str = "staging"
    ref: str | None = None


class StartIn(In):
    requirement: str
    artifacts: list[int] = Field(default_factory=list)


class HeartbeatIn(In):
    note: str | None = None
    diff: str | None = None  # current uncommitted diff of the agent's worktree (for live review)


class OrderIn(In):
    task_ids: list[int]


class ReassignIn(In):
    assignee: str = "any"
    note: str = ""


class SubtaskIn(In):
    title: str
    detail: str = ""
    assignee: str = "any"
    requires: list[str] = Field(default_factory=list)


class SplitIn(In):
    subtasks: list[SubtaskIn]


class ReviewIn(In):
    verdict: str  # approve | changes
    comments: str = ""
    sha: str | None = None      # the PR head the reviewer read (the diff gave it); else the one it last read here


class LockIn(In):
    resource: str
    ttl: float = 600


class ApprovalIn(In):
    room: str
    action: str
    detail: str = ""


class DecideIn(In):
    approve: bool
    reason: str = ""
    plan: list[dict] | None = None  # plan approvals: the human's edited task list


class QuestionIn(In):
    room: str
    question: str = Field(min_length=1, max_length=2000)
    options: list[str] = Field(default_factory=list, max_length=8)   # choices to offer; empty: any answer
    detail: str = ""
    task_id: int | None = None


class AnswerIn(In):
    answer: str = Field(min_length=1, max_length=4000)


class FleetIn(In):
    machine: str                                         # the daemon that should run this agent's worker
    preset: str                                          # the CLI: claude | qwen | codex | gemini | opencode
    desired: str = "run"                                 # run | stop
    parallel: int = Field(default=1, ge=1, le=8)
    ask_permission: bool = False
    managed: bool = False                                # the hub starts and stops it as the project's work needs


class MachineIn(In):
    host: str = ""
    version: str = ""
    repos: dict[str, str] = Field(default_factory=dict)  # project -> where its clone is on that machine
    agents: list[dict] = Field(default_factory=list, max_length=200)    # how each worker is doing
    clis: list[str] = Field(default_factory=list, max_length=20)        # the agent CLIs on that machine's PATH
    accept: int = Field(default=0, ge=0, le=MAX_RUNNING)  # agents the hub may start here by itself (0: none)
    accept_in: list[str] = Field(default_factory=list, max_length=50)   # ... in these projects ([]: all it has)
    self_update: bool = False                            # its owner has it keep itself on the hub's version
    update: str = Field(default="", max_length=400)      # what it last did, or could not do, about that
    update_news: bool = False                            # ... and the project hears it (it updated itself, went
    #                                                      back to what it ran before, or needs a hand)


class TeamIn(In):
    team: str                                            # a key of roles.TEAMS
    workspace: str | None = None                         # the project its agents may work in (none: any)
    prefix: str = Field(default="", max_length=24)       # "shop-" makes shop-architect, shop-backend, …
    presets: dict[str, str] = Field(default_factory=dict)   # member name -> CLI, where not the team's default


class PermissionIn(In):
    tool: str = Field(min_length=1, max_length=200)      # as the agent's own tool is called: Bash, Write, …
    input: dict = Field(default_factory=dict)            # what the tool would be called with
    room: str | None = None                              # default: the task's room, else general
    task_id: int | None = None
    cwd: str | None = Field(default=None, max_length=600)    # the folder the agent's CLI was started in
    own: bool | None = None                              # its worker says that folder is the agent's own to change
    resets: bool | None = None                           # its CLI returns to that folder after a line that left it


class PermissionLine(BaseModel):
    what: str = Field(min_length=1, max_length=300)      # the request in plain words: "Bash: look at the code"
    why: str = Field(default="", max_length=300)         # why it was safe, or what the host answered
    n: int = Field(default=1, ge=1, le=100_000)          # how many requests this line stands for


class PermissionLogIn(In):
    room: str | None = None                              # default: the task's room, else general
    task_id: int | None = None
    allowed: list[PermissionLine] = Field(default_factory=list, max_length=200)   # safe: answered on the laptop
    blocked: list[PermissionLine] = Field(default_factory=list, max_length=50)    # the hub's host turned them away


class PermissionDecideIn(In):
    decision: str                                        # allow_once | allow_always | deny_once | deny_always
    message: str = Field(default="", max_length=2000)    # what the agent is told, most useful with a denial


class MemoryIn(In):
    value: str


class StatusIn(In):
    status: str = "online"


# ---------- live events ----------
class Events:
    def __init__(self) -> None:
        self.sockets: dict[WebSocket, dict] = {}         # each socket, and who holds it
        self.allows = lambda who, type_, data: True      # set by the hub: may this holder see this event?
        self.queues: set[asyncio.Queue] = set()  # HTMX UI server-sent-event clients
        self.changed = asyncio.Condition()
        self.listeners: list = []                # called with the event type (the twin wakes up on changes)

    async def emit(self, type_: str, data: Any) -> None:
        for listener in self.listeners:
            listener(type_)
        payload = json.dumps({"type": type_, "data": data})
        dead = []
        for ws, who in list(self.sockets.items()):
            try:
                if self.allows(who, type_, data):
                    await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.sockets.pop(ws, None)
        for q in list(self.queues):
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait((type_, data))
        async with self.changed:
            self.changed.notify_all()

    async def wait(self, timeout: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            async with self.changed:
                await asyncio.wait_for(self.changed.wait(), timeout)


class Kept:
    """A small table the hub keeps across restarts: one value per key, in its memory table."""

    def __init__(self, store: Store, name: str) -> None:
        self.store, self.name = store, name

    def get(self, key, default=None):
        rows = self.store.recall(HUB, f"{self.name}:{key}")
        return json.loads(rows[0]["value"]) if rows else default

    def __getitem__(self, key):
        found = self.get(key)
        if found is None:
            raise KeyError(key)
        return found

    def __setitem__(self, key, value) -> None:
        self.store.remember(HUB, f"{self.name}:{key}", json.dumps(value))

    def pop(self, key, default=None):
        found = self.get(key, default)
        self.store.forget(HUB, f"{self.name}:{key}")
        return found


class Live:
    """A client whose settings can change while the hub runs (a connection made in the app): everything is asked
    of the client it holds now."""

    def __init__(self, target):
        object.__setattr__(self, "target", target)

    def __getattr__(self, name):
        return getattr(self.target, name)

    def swap(self, target) -> None:
        object.__setattr__(self, "target", target)


def create_app(db_path: str | None = None, admin_token: str | None = None, human_name: str | None = None,
               github: GitHub | None = None, webhook_secret: str | None = None,
               lease_seconds: float | None = None, max_attempts: int | None = None,
               reap_interval: float = 30, reconcile_interval: float = 300,
               files_dir: str | None = None, jira: Jira | None = None, confluence: Confluence | None = None,
               jira_webhook_secret: str | None = None, twin_interval: float | None = None,
               rate_limit: int | None = None, auth_failures: int | None = None, max_body_mb: int | None = None,
               metrics_token: str | None = None, google: Google | None = None, sso: OIDC | None = None,
               env: Mapping[str, str] | None = None, hosted: bool = False, limits: dict | None = None,
               handoff=None, secret_key: str | None = None, profiles=None,
               allowance=None) -> FastAPI:
    """One hub. `env` is where its own settings and keys come from (the process environment unless given): a
    hosted hub, one consultant's on the platform, gets only that consultant's, and runs nothing on the server.
    `limits`: how many projects, agents and people its plan allows ({"projects": 3, ...}; absent: no limit).
    `handoff`: checks a sign-in the platform hands over (code -> {"email", "name"} or None).
    `secret_key`: what the connections its admin enters are encrypted with (connections.py).
    `profiles`: on the platform, where what each person told the coach is kept by their email, for all their
    workspaces (get(email), put(email, profile), places(email) -> [{"name", "url"}])."""
    from collections import ChainMap

    from . import coach, credits, intake, social
    from . import connections as conns
    base_env = os.environ if env is None else env
    conn_settings: dict[str, str] = {}             # what the hub's admin connected in the app, over base_env
    env = ChainMap(conn_settings, base_env)
    # a postgresql:// URL, or a SQLite file path (the zero-setup default)
    db_path = (db_path or os.environ.get("AGENTCOLLAB_DATABASE_URL")
               or os.environ.get("AGENTCOLLAB_DB", "agentcollab.db"))
    admin_token = admin_token or os.environ.get("AGENTCOLLAB_ADMIN_TOKEN")
    human_name = human_name or os.environ.get("AGENTCOLLAB_HUMAN", "human")
    # what is given here is kept; what comes from settings follows the connections made in the app (Live)
    pinned = {"github": github is not None, "jira": jira is not None, "confluence": confluence is not None,
              "github_hook": webhook_secret is not None, "jira_hook": jira_webhook_secret is not None}
    hooks = {"github": webhook_secret if webhook_secret is not None else env.get("GITHUB_WEBHOOK_SECRET", ""),
             "jira": jira_webhook_secret if jira_webhook_secret is not None else env.get("JIRA_WEBHOOK_SECRET", "")}
    gh = Live(github or GitHub(token=env.get("GITHUB_TOKEN", ""), api=env.get("GITHUB_API_URL") or None))
    jira = Live(jira or Jira(env=env))
    confluence = Live(confluence or Confluence(env=env))
    generated = False
    if not admin_token:
        admin_token = "ac_admin_" + secrets.token_urlsafe(18)
        generated = True

    from .store import LEASE_SECONDS, MAX_ATTEMPTS

    # uploaded documents keep their original files on disk (the database holds their text and history)
    if files_dir or os.environ.get("AGENTCOLLAB_FILES"):
        files_root = Path(files_dir or os.environ["AGENTCOLLAB_FILES"])
    elif is_postgres(db_path):
        files_root = Path("agentcollab-files").resolve()
    else:
        files_root = Path(db_path).resolve().parent / "agentcollab-files"
    store = Store(db_path,
                  lease_seconds or float(os.environ.get("AGENTCOLLAB_LEASE_SECONDS", LEASE_SECONDS)),
                  max_attempts or int(os.environ.get("AGENTCOLLAB_MAX_ATTEMPTS", MAX_ATTEMPTS)))
    events = Events()
    staffing = Staffing(store, hosted=lambda: no_laptops())   # who a project's team is, which of its workers run

    def limit(given: int | None, variable: str, default: int) -> int:
        return int(given if given is not None else os.environ.get(variable, default))
    rate = Rate(limit(rate_limit, "AGENTCOLLAB_RATE_LIMIT", 1200))            # calls a minute, per agent
    failures = Failures(limit(auth_failures, "AGENTCOLLAB_AUTH_FAILURES", 20))  # wrong tokens in 5 minutes, per address
    upload_mb = int(os.environ.get("AGENTCOLLAB_MAX_UPLOAD_MB", "25"))
    body_mb = max(limit(max_body_mb, "AGENTCOLLAB_MAX_BODY_MB", 32), upload_mb + 1 if max_body_mb is None else 0)
    if metrics_token is None:
        metrics_token = env.get("AGENTCOLLAB_METRICS_TOKEN", "")

    def public_base() -> str:
        """The address people reach this hub at, if it is set."""
        return (env.get("AGENTCOLLAB_PUBLIC_URL") or env.get("RENDER_EXTERNAL_URL") or "").rstrip("/")

    def within_plan(kind: str, adding: int = 1) -> None:
        """Refuse what would take the hub past its plan: projects, agents or people."""
        cap = (limits or {}).get(kind)
        if cap is None:
            return
        have = (len(store.list_workspaces()) if kind == "projects" else
                sum(1 for a in store.list_agents() if (a["kind"] == "human") == (kind == "people")
                    and not a.get("disabled")))
        if have + adding > cap:
            raise HTTPException(402, f"this plan allows {cap} {kind}; you have {have}. Remove one, or ask for a "
                                     "bigger plan")
    counts: collections.Counter = collections.Counter()

    def paged(response: Response, rows: list[dict], limit: int | None) -> None:
        """A full page may have more after it: say where the next one starts (the last id it looked at)."""
        if limit and len(rows) == limit:
            response.headers["X-Next-After"] = str(rows[-1]["id"])

    # The admin token identifies one operator. A database that already ties it to another name (the operator
    # was renamed in the environment) is refused with the way out, not "fixed" by guessing who is who.
    holder = store.agent_by_token(admin_token)
    if holder and holder["name"] != human_name:
        store.close()
        raise RuntimeError(f"the admin token already belongs to {holder['name']!r} in this database: start with "
                           f"AGENTCOLLAB_HUMAN={holder['name']}, or use a different AGENTCOLLAB_ADMIN_TOKEN")
    if store.get_agent(human_name) is None:
        store.register_agent(human_name, runtime="web", kind="human", token=admin_token, access="admin")
    else:
        store.set_human_token(human_name, admin_token)
    store.upgrade_people(human_name)        # whoever was here before there was access keeps what they had
    if not store.get_room("general"):
        store.create_room("general", "Default room", human_name)

    def store_lease() -> float:
        import time as _t
        return _t.time() + store.lease_seconds

    async def recover_once() -> list[dict]:
        """Expire leases of crashed/stuck holders and mark silent agents offline."""
        for name in store.mark_stale_offline():
            await events.emit("agent", store.get_agent(name))
        changed = store.expire_leases()
        for t in changed:
            await task_changed(t)
            if t["status"] == "blocked":
                await log(HUB, "task.blocked", f"task:{t['id']}", {"attempts": t["attempts"]})
                await say(t["room"], f"🧯 Task #{t['id']} {t['title']}: timed out {t['attempts']}× — blocked. "
                                     f"@here a human should look (reassign or split it).")
            else:
                await log(HUB, "task.lease_expired", f"task:{t['id']}", {"handed_from": t.get("handed_from")})
                note = f" Branch `{t['branch']}` and notes are kept." if t["branch"] else ""
                who = (f" {t['handed_from']} stopped responding, so another agent that fits may take it"
                       if t.get("handed_from") else " its holder stopped responding, so it's open again")
                await say(t["room"], f"♻️ Task #{t['id']} {t['title']}:{who} (attempt {t['attempts'] + 1} next)."
                                     f"{note} @here")
        return changed

    async def retry_env_blocked(now: float | None = None) -> list[dict]:
        """A task blocked by its surroundings, not by its work (a laptop asleep, a CLI signed out, a permission
        answer that never came, runs that timed out) is tried again by itself: every half hour, three times,
        unless a person paused it or must decide on it. Overnight such tasks used to wait for somebody."""
        now = now or time.time()
        paused = {a["task_id"] for a in store.list_approvals("pending") if a["kind"] == "policy"}
        out = []
        for t in store.list_tasks():
            waits = ALLOWANCE_UNTIL.search(t["result"] or "") if t["status"] == "blocked" else None
            if waits and t["id"] not in paused:     # the model allowance frees up at a known time: go again then
                if now < int(waits.group(1)):
                    continue
                parent = store.get_task(t["parent_id"]) if t["kind"] in ("fix", "review") and t["parent_id"] else None
                if parent and parent["status"] not in ("review", "changes_requested", "approved"):
                    # its pull request was merged or closed while it waited: nothing is left to run it for
                    note = f"task #{parent['id']} is {parent['status']}: nothing is left to do here"
                    await task_changed(store.update_task(t["id"], status="dropped", claimed_by=None,
                                                         result=f"{t['result'] or ''}\n({note})".strip()))
                    await close_pauses(t["id"], note)
                    continue
                if await rerun_on_hub(t):
                    store.note(t["id"], "hub: the model allowance has freed up, so the hub runs it again")
                    await say(t["room"], f"🔁 Task #{t['id']} {t['title']}: the model allowance has freed up, so "
                                         f"the hub is doing it now.")
                    out.append(store.require_task(t["id"]))
                    continue
                u = store.update_task(t["id"], status="open", claimed_by=None, claimed_instance=None,
                                      lease_expires=None, result=ALLOWANCE_UNTIL.sub("[allowance freed up]",
                                                                                     t["result"]))
                store.note(t["id"], "hub: the model allowance has freed up, so the task is open again")
                await task_changed(u)
                await say(t["room"], f"🔁 Task #{t['id']} {t['title']}: the model allowance has freed up, so it is "
                                     f"open again.")
                out.append(u)
                continue
            if (t["status"] != "blocked" or t["id"] in paused or (t.get("env_retries") or 0) >= ENV_RETRIES
                    or now - (t.get("updated_at") or now) < ENV_RETRY_AFTER
                    or not ENV_BLOCK.search((t["result"] or "")[-3000:])):
                continue
            n = (t.get("env_retries") or 0) + 1
            u = store.update_task(t["id"], status="open", attempts=0, env_retries=n, claimed_by=None,
                                  claimed_instance=None, lease_expires=None)
            store.note(t["id"], f"hub: tried again by itself ({n} of {ENV_RETRIES}): it was blocked by a laptop, "
                                "a sign-in or a timeout, not by its work")
            await task_changed(u)
            await log(HUB, "task.env_retry", f"task:{t['id']}", {"retry": n})
            await say(t["room"], f"🔁 Task #{t['id']} {t['title']}: blocked by a laptop, a sign-in or a timeout, "
                                 f"so tried again by itself ({n} of {ENV_RETRIES}).")
            out.append(u)
        return out

    async def hand_unclaimed_permissions(now: float | None = None) -> None:
        """A routine request the FDE has not taken up in time (it is busy with a long task) goes to people:
        the agent that asked is waiting, and an agent CLI does not wait for ever."""
        now = now or time.time()
        for t in store.list_tasks():
            if t["kind"] != "permission" or t["status"] != "open" or now - t["created_at"] < ARCHITECT_GRACE:
                continue
            await task_changed(store.update_task(t["id"], status="dropped",
                                                 result="the forward deployed engineer was busy: handed to people"))
            m = re.match(r"Permission #(\d+):", t["title"])
            if m:               # people have been told: not a second time when nobody answers it
                store.remember(HUB, f"to-people:{m.group(1)}", "1")
            await say(t["room"], f"🔐 Permission #{m.group(1) if m else '?'} @here: the forward deployed "
                "engineer is busy, so a "
                                 f"person answers this one: {t['title'].split(': ', 1)[-1]}")

    async def tell_away(ws_name: str, now: float | None = None) -> list[str]:
        """Work that waits for an agent whose worker is not there (its laptop is away, or nobody started it)
        waits for a person: the one whose agent it is. They are told once it has waited a while, and again
        every few hours for as long as it still waits."""
        now = now or time.time()
        if not store.get_room(ws_name):
            return []
        prefix = f"told:away:{ws_name}:"
        waits = {prefix + a["key"]: a for a in staffing.view(ws_name)["attention"] if a["kind"] == "away"}
        told = {m["key"]: float(m["value"]) for m in store.recall(HUB) if m["key"].startswith(prefix)}
        for mark, at in told.items():
            if mark not in waits and now - at > 7 * 86400:      # long over: nothing to remember
                store.forget(HUB, mark)
        said = []
        for mark, a in waits.items():
            if now - a["since"] < AWAY_TELL_AFTER or now - told.get(mark, 0) < AWAY_TELL_AGAIN:
                continue
            store.remember(HUB, mark, str(now))
            where = " or ".join(m for m in a["laptops"] if m != a["machine"])
            if a["machine"]:
                how = (f"Bring {a['machine']} back, or start {a['agent']} on a laptop that is there"
                       + (f" ({where} is)" if where else "") + ".")
            else:
                how = "Start a worker for it (▶ beside its name, or `agentcollab worker`), or let the hub run it."
            who = a["owner"] if a["owner"] and a["owner"] != HUB else "here"     # whose agent it is
            await log(HUB, "team.away", ws_name, {"tasks": a["tasks"], "agent": a["agent"], "machine": a["machine"]})
            said.append((await say(ws_name, f"⏳ {a['text']}. {how} @{who}"))["text"])
        return said

    async def tend_projects() -> None:
        """What a project needs done without anybody asking: its team kept in step with its work, and the next
        stage gate put in front of a person as soon as nothing holds it up."""
        try:
            await hand_unclaimed_permissions()
        except Exception as e:      # pylint: disable=broad-exception-caught
            print(f"handing permission requests to people: {e!r}", flush=True)
        try:
            await retry_env_blocked()
        except Exception as e:      # pylint: disable=broad-exception-caught
            print(f"trying blocked tasks again: {e!r}", flush=True)
        for ws in store.list_workspaces():
            try:
                if staffing.config(ws)["max_agents"]:
                    await staff(ws["name"])
                if ws["stage"]:
                    st = stage_status(ws["name"])
                    if st["blockers"] or not st["next"]:
                        continue
                    asked = [a for a in store.list_approvals() if a["kind"] == "stage" and a["ref"] == ws["name"]
                             and a["action"].endswith(gate_name(st))]
                    if not asked:       # pending already, or a person said no: then it is theirs to ask for again
                        await open_gate(st, HUB)
            except Exception as e:      # one project's trouble is not the others'
                print(f"tending {ws['name']}: {e!r}", flush=True)
        for ws in store.list_workspaces():
            try:
                await tell_away(ws["name"])
            except Exception as e:      # pylint: disable=broad-exception-caught
                print(f"telling who is away in {ws['name']}: {e!r}", flush=True)

    async def reconcile_github() -> int:
        """Catch up on webhooks missed while the hub was down: PR merged/closed and CI results."""
        if not gh.enabled:
            return 0
        n = 0
        for t in store.list_tasks():
            if t["kind"] != "work" or not t["pr_number"] or t["status"] not in ("review", "changes_requested",
                                                                                "approved"):
                continue
            ws = store.get_workspace(t["workspace"])
            if not ws:
                continue
            try:
                pr = gh.get_pr(ws["repo"], t["pr_number"])
                if pr.get("merged") or pr.get("merged_at"):
                    await task_changed(store.update_task(t["id"], status="merged"))
                    await say(t["room"], f"🎉 PR #{t['pr_number']} was merged (synced) — task #{t['id']} done")
                    await settle_children(t)
                    n += 1
                    continue
                if pr.get("state") == "closed":
                    await task_changed(store.update_task(t["id"], status="blocked", result="PR closed (synced)"))
                    await settle_children(t, closed=True)
                    n += 1
                    continue
                head = (pr.get("head") or {}).get("sha")
                if t["review_verdict"] == "approve" and t["reviewed_sha"] and head and head != t["reviewed_sha"]:
                    if not keeps_review(t, head):
                        await review_outdated(t, head)     # pushed after the review, and no webhook told the hub
                    n += 1
                    continue
                if pr.get("mergeable_state") == "dirty" and conflict_seen.get(t["id"]) != head:
                    # GitHub runs no CI on a pull request that conflicts with its base: waiting for a green run
                    # is waiting for good (CardFlow's PR #14 and #16, approved, "CI is pending" for an hour).
                    # Once for a commit: a fix that changed nothing does not get another every five minutes
                    conflict_seen[t["id"]] = head
                    if await start_fix(t, "merge conflict", f"`{t['branch']}` conflicts with `{t['base']}`, and "
                                       "GitHub runs no CI on it until that is resolved. Rebase: git fetch origin && "
                                       f"git rebase origin/{t['base']}, resolve, test, git push --force-with-lease."):
                        n += 1
                state = gh.ci_status(ws["repo"], t["branch"], ws["required_checks"])
                if state != "none" and (note := ci_kick(t)) and note.get("stuck"):
                    # a run has started (a person pushed, or updated the branch): the next step said is done
                    note.pop("stuck")
                    store.remember(HUB, f"ci-kick:{t['id']}", json.dumps(note))
                sha = head or t["branch"]
                newer = sha != t["ci_sha"] if state == "failure" else bool(head) and head != t["ci_sha"]
                if state in ("success", "failure") and (state != t["ci_status"] or newer):
                    # news: CI's verdict changed, or it is the verdict on a newer commit. Comparing the verdict
                    # alone, a fix that did not fix it left the pull request red with nobody on it, and a green
                    # run on the commit a review had just approved was never acted on (CardFlow's PR #13)
                    await handle_ci(t, state, sha, t["pr_url"])
                    n += 1
                elif state == "failure" and await ci_fix(t, sha, t["pr_url"]):
                    n += 1      # its fix could not be started when CI failed: another fix was under way then
                elif state in ("pending", "none") and newer and t["ci_status"] in ("success", "failure"):
                    # the verdict on record is an older commit's: the board says so until this one's is in
                    await task_changed(store.update_task(t["id"], ci_status="pending"))
                    n += 1
                elif state == "none" and ws["ci_required"] and t["status"] == "approved" and await ci_never_ran(
                        t, ws, pr, head):
                    n += 1
                elif (state == "success" or not ws["ci_required"]) and await merge_again(
                        store.require_task(t["id"]), pr):
                    n += 1
                await still_open(store.require_task(t["id"]))
            except GitHubError:
                continue
            except StoreError as e:     # one pull request's trouble is not the others'
                print(f"catching up on task #{t['id']}: {e}", flush=True)
        return n

    def alert_items(now: float | None = None) -> list:
        """What waits for a person and has waited long enough to be told outside the hub, and the stuck work."""
        now = now or time.time()
        al = app.state.alerter
        base = public_base()
        link = (lambda room: f"{base}/app/?room={room}") if base else (lambda room: "")
        busy = with_an_agent()
        people = [p for p in store.people() if not p.get("disabled")]
        items = []
        for a in store.list_approvals("pending"):
            if a["id"] in busy or now - a["created_at"] < al.after:
                continue
            emails = sorted({e for p in people if can_decide(p, a) for e in store.emails_of(p["name"])})
            items.append(alerts.Item(f"approval:{a['id']}", a["room"], plainly.request(a["action"], a["kind"])[:200],
                                     who_decides(a), link(a["room"]), emails))
        for t in store.list_tasks():
            why = stalled(t, now) if t.get("pr_number") else None
            if why:
                items.append(alerts.Item(f"stuck:{t['id']}", t["room"], f"#{t['id']} {t['title'][:120]} is stuck: "
                                         f"{why}", "a lead or an admin", link(t["room"])))
        return items

    async def alert_once(now: float | None = None) -> dict:
        """Send, once each, what waits for a person; forget the stuck work that is not stuck any more."""
        al = app.state.alerter
        if not al.on:
            return {}
        items = alert_items(now)
        store.unmark_alerted("stuck:", {i.ref for i in items})
        told = store.alerted([i.ref for i in items])
        new = [i for i in items if i.ref not in told]
        if not new:
            return {}
        out = await asyncio.to_thread(al.send, new)
        if any(v == "sent" for v in out.values()):
            store.mark_alerted([i.ref for i in new], time.time())
        return out

    async def reaper() -> None:
        last_reconcile = last_sweep = 0.0
        loop = asyncio.get_running_loop()
        while True:
            try:
                if loop.time() - last_sweep > 86400:        # once a day: what nothing needs any more (store.sweep)
                    last_sweep = loop.time()
                    keep = float(env.get("AGENTCOLLAB_RETENTION_DAYS") or 0) or None
                    gone = await asyncio.to_thread(store.sweep, None, keep)
                    if any(gone.values()):
                        print(f"  swept: {gone}", flush=True)
                await recover_once()
                await tend_projects()
                await hand_to_people()
                await alert_once()
                await tend_hooks()
                await tend_a2a()
                await post_due()
                if loop.time() - last_reconcile > reconcile_interval:
                    last_reconcile = loop.time()
                    await asyncio.to_thread(lambda: None)
                    await reconcile_github()
            except Exception as e:  # never let the recovery loop die
                print(f"recovery loop error: {e!r}", flush=True)
            await asyncio.sleep(reap_interval)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        if generated:
            print(f"\n  AgentCollab admin token (log in to the UI as '{human_name}'):\n  {admin_token}\n", flush=True)
        version = f" (PostgreSQL {store.db.version})" if store.db.name == "postgresql" else ""
        print(f"  Database: {store.db.where}{version}", flush=True)
        if not gh.enabled:
            print("  GitHub not configured (set GITHUB_TOKEN to enable PRs, CI gating and merges)", flush=True)
        for name, client in (("Jira", jira), ("Confluence", confluence)):
            if client.enabled:
                print(f"  {name}: {client.url} ({'Cloud' if client.cloud else 'Data Center'})", flush=True)
        store.posts_interrupted()
        tasks_ = [asyncio.create_task(reaper())]
        if twin.enabled:
            tasks_.append(asyncio.create_task(twin.run()))
        yield
        for task in tasks_:
            task.cancel()
        store.close()

    app = FastAPI(title="AgentCollab", version=__version__, lifespan=lifespan)
    app.add_middleware(Unwrap)          # inside the size gate: a body sent as base64 is read as the JSON it carries
    app.add_middleware(Gate, max_body=body_mb * 1024 * 1024, counts=counts,
                       big={"/git/": int(env.get("AGENTCOLLAB_GIT_MAX_MB") or 500) * 1024 * 1024})
    app.state.failures, app.state.counts = failures, counts
    app.state.store = store
    app.state.permission_keeps = 3600.0  # a permission request nobody answered is withdrawn after this long
    app.state.agent_answer_wait = 300.0  # a request an agent should answer goes to people after this long
    app.state.stall_after = 1200.0      # an approved pull request still open after this long is said to be stuck
    app.state.ci_kick_wait = 1800.0     # how long a run may take to start after the hub updated a branch for CI
    app.state.merge_retry = reconcile_interval      # a merge that was refused is tried again after this, doubling
    app.state.staffing = staffing
    app.state.operator = human_name
    app.state.can_decide = lambda me, a: can_decide(me, a)      # the pages ask the same question the API does
    app.state.events = events
    app.state.github = gh
    app.state.jira, app.state.confluence = jira, confluence
    # sign-in with Google, when the operator set it up, and with the company's own (Okta, Entra ID, Auth0...); a
    # hosted hub's people sign in on the platform, which hands them over
    app.state.google = google or (Google("", "", "") if hosted else Google())
    app.state.sso = sso or (OIDC(issuer="", client_id="", client_secret="") if hosted else OIDC())
    app.state.public_base, app.state.env, app.state.hosted = public_base, env, hosted
    app.state.handoff = handoff               # a sign-in handed over by the platform, checked here
    app.state.platform_signin = env.get("AGENTCOLLAB_PLATFORM_SIGNIN", "") if hosted else ""

    @app.exception_handler(StoreError)
    async def store_error(_: Request, exc: StoreError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(GitHubError)
    async def gh_error(_: Request, exc: GitHubError):
        return JSONResponse({"detail": str(exc)}, status_code=502)

    @app.exception_handler(DatabaseUnavailable)
    async def database_down(_: Request, exc: DatabaseUnavailable):
        # the reason (host, error) goes to the hub's log; callers only learn that they should retry
        print(f"  database unavailable: {exc}", file=sys.stderr, flush=True)
        return JSONResponse({"ok": False, "detail": "database unavailable, try again shortly"}, status_code=503,
                            headers={"Retry-After": "5"})

    # ---------- auth ----------
    def presented(authorization: str | None, x_agent_token: str | None) -> str | None:
        if not x_agent_token and authorization and authorization.lower().startswith("bearer "):
            return authorization[7:].strip()
        return x_agent_token

    def may_try(address: str) -> None:
        """An address that keeps presenting wrong tokens is refused for a while, whatever it presents next:
        otherwise every further guess would still be checked."""
        wait = failures.blocked(address)
        if wait:
            counts[("refused", "auth")] += 1
            raise HTTPException(429, f"too many wrong tokens from this address: try again in {int(wait) + 1}s",
                                headers=retry_after(wait))

    def known(token: str | None, address: str) -> dict | None:
        """Who a token belongs to; a wrong one is counted against the address it came from."""
        may_try(address)
        agent = store.agent_by_token(token) if token else None
        if token and not agent and store.replaced(token):
            return None     # a real token a restart replaced, still held by an old copy: not someone guessing
        if token and not agent and failures.failed(address):
            store.audit(HUB, "auth.lockout", address, {"wrong_tokens": failures.limit, "seconds": failures.window})
            print(f"  {failures.limit} wrong tokens from {address}: refusing it for up to {failures.window:.0f}s",
                  file=sys.stderr, flush=True)
        return agent

    def workspace_of_room(name: str | None) -> str | None:
        r = store.get_room(name) if name else None
        return r["workspace"] if r else None

    def workspace_of(path: str, params: dict, query) -> set[str | None]:
        """The projects a request names: by its room, task, document or approval, or by ?room= / ?workspace=."""
        out: set[str | None] = set()
        if "room" in params:
            out.add(workspace_of_room(params["room"]))
        if "name" in params and path.startswith("/api/workspaces/"):
            out.add(params["name"])
        for tid_ in (params.get("tid"), query.get("task_id")):
            if tid_ and str(tid_).isdigit():
                t = store.get_task(int(tid_))
                if t:
                    out |= {t["workspace"], workspace_of_room(t["room"])}
        if "aid" in params and str(params["aid"]).isdigit():
            if path.startswith("/api/artifacts/"):
                art = store.get_artifact(int(params["aid"]), with_versions=False)
                out.add(art["workspace"] if art else None)
            elif path.startswith("/api/approvals/"):
                a = store.get_approval(int(params["aid"]))
                if a:
                    out.add(workspace_of_room(a["room"]))
                    t = store.get_task(a["task_id"]) if a.get("task_id") else None
                    out.add(t["workspace"] if t else None)
        if query.get("room"):
            out.add(workspace_of_room(query["room"]))
        if query.get("workspace") not in (None, "", "-"):
            out.add(query["workspace"])
        return out

    def may_enter(me: dict, workspace: str | None) -> bool:
        """An agent with an allow-list reaches only those projects (and the rooms of no project)."""
        return not workspace or not me.get("workspaces") or workspace in me["workspaces"]

    def event_workspaces(type_: str, data) -> set[str | None]:
        """The projects an event is about, as far as it says: its room's, its task's, its document's."""
        out: set[str | None] = set()
        if not isinstance(data, dict):
            return out
        if type_ == "workspace":
            out.add(data.get("name"))
        if "workspace" in data:
            out.add(data["workspace"])
        if isinstance(data.get("room"), str):
            out.add(workspace_of_room(data["room"]))
        for tid_ in (data.get("task_id"), data.get("task") if isinstance(data.get("task"), int) else None,
                     data.get("id") if type_ == "task" else None):
            t = store.get_task(tid_) if isinstance(tid_, int) else None
            if t:
                out |= {t["workspace"], workspace_of_room(t["room"])}
        return out

    def allows(who: dict, type_: str, data) -> bool:
        if not who.get("workspaces"):
            return True
        if type_ == "audit":        # its target may name anything: it sees what it did itself, as in /api/audit
            return isinstance(data, dict) and data.get("actor") == who["name"]
        fresh = store.get_agent(who["name"]) or who      # its allow-list as it is now
        fresh = {**fresh, "workspaces": bounded(fresh)}
        return all(may_enter(fresh, w) for w in event_workspaces(type_, data))
    events.allows = allows

    def bounded(who: dict) -> list[str]:
        """The projects someone may reach, as they stand now. An admin: every one. An agent whose owner is a person
        kept to some projects: never past that person's, whatever list the agent was given (none: the owner's)."""
        if who.get("kind") == "human":
            return [] if is_admin(who) else list(who.get("workspaces") or [])
        mine = list(who.get("workspaces") or [])
        owner = store.get_agent(who.get("owner") or "") if who.get("owner") not in ("", None, HUB) else None
        if not owner or owner.get("kind") != "human" or is_admin(owner) or not owner.get("workspaces"):
            return mine
        if not mine:
            return list(owner["workspaces"])
        both = [w for w in mine if w in owner["workspaces"]]
        return both or [NOWHERE]                     # no project in common: none at all, not every one

    def within(me: dict, wanted: list[str]) -> list[str]:
        """The projects a person may give an agent: their own, or any for one who sees every project. Nothing
        asked: theirs (an agent of a person kept to some projects never gets every one)."""
        mine = bounded(me)
        if not mine:
            return wanted
        if not wanted:
            return mine
        outside = [w for w in wanted if w not in mine]
        if outside:
            raise HTTPException(403, f"{me['name']} works in {', '.join(mine)} only, so an agent of theirs cannot "
                                     f"be given {', '.join(outside)}")
        return wanted

    def one_of_mine(me: dict, workspace: str | None) -> str | None:
        """A report over every project is for those who may see every project: an agent limited to some names
        one (the one it works in, when it does not)."""
        if workspace or not me.get("workspaces"):
            return workspace
        if me.get("scope"):
            return me["scope"]
        if len(me["workspaces"]) == 1:
            return me["workspaces"][0]
        raise HTTPException(403, f"{me['name']} works in {', '.join(me['workspaces'])}: name one of them")

    def fence(me: dict, *workspaces: str | None) -> None:
        for ws_ in workspaces:
            if not may_enter(me, ws_):
                raise HTTPException(403, f"{me['name']} is not allowed in workspace {ws_}")

    def principal(
        request: Request,
        authorization: str | None = Header(default=None), x_agent_token: str | None = Header(default=None),
        x_workspace: str | None = Header(default=None), x_instance: str | None = Header(default=None),
        x_cwd: str | None = Header(default=None), x_host: str | None = Header(default=None),
        x_client: str | None = Header(default=None), x_version: str | None = Header(default=None),
    ) -> dict:
        token = presented(authorization, x_agent_token)
        agent = known(token, request.client.host if request.client else "")
        if not agent:
            old = store.replaced(token) if token else None
            raise HTTPException(401, f"this token of {old} was replaced by a newer one: this copy of {old} "
                                     "should stop" if old else "missing or invalid token")
        # A person in a browser is never throttled; a runaway loop is: an agent's, or a script with a person's token
        if agent["kind"] != "human" or agent.get("scripted"):
            wait = rate.wait(agent["name"] if agent["kind"] != "human" else "token:" + agent["name"])
            if wait:
                counts[("refused", "rate")] += 1
                raise HTTPException(429, f"{agent['name']} is calling too fast (limit {rate.limit} a minute)",
                                    headers=retry_after(wait))
        store.touch(agent["name"], agent["status"] if agent["status"] != "offline" else "online")
        # Instance scope: each running copy of an agent (a Claude Code tab in repo A, another in repo B, Claude
        # Desktop with no repo) says which project it is in. '-' means 'cross-project rooms only'.
        ws = x_workspace
        agent["scoped"] = ws is not None
        agent["scope"] = None if ws in (None, "", "-") else ws
        agent["workspaces"] = bounded(agent)    # an admin: every project; a person's agent: never past the person
        if agent["scope"]:
            store.require_workspace(agent["scope"])
            if agent["workspaces"] and agent["scope"] not in agent["workspaces"]:
                raise HTTPException(403, f"{agent['name']} is not allowed in workspace {agent['scope']}")
        if agent["workspaces"]:     # whatever the request names (a room, a task, a document) is in its projects
            fence(agent, *workspace_of(request.url.path, request.path_params, request.query_params))
        agent["instance"] = x_instance[:64] if x_instance else None
        agent["client"] = (x_client or "")[:100]
        agent["version"] = (x_version or "")[:20]       # the AgentCollab it runs; none said: older than 0.28
        if x_instance:
            store.renew_instance_leases(agent["name"], agent["instance"])
            store.heartbeat_session(x_instance[:64], agent["name"], agent["scope"], (x_cwd or "")[:300],
                                    (x_host or "")[:100], (x_client or "")[:100])
        return agent

    def human(me: dict = Depends(principal)) -> dict:
        if me["kind"] != "human":
            raise HTTPException(403, "only a person can do this")
        return me

    def lead(me: dict = Depends(human)) -> dict:
        """Somebody who decides for a project (people.py says who may do what)."""
        if not decides(me):
            raise HTTPException(403, "only a lead or an admin can do this")
        return me

    def admin(me: dict = Depends(human)) -> dict:
        if not is_admin(me):
            raise HTTPException(403, "only an admin can do this")
        return me

    def over(me: dict, t: dict) -> bool:
        """May this caller act on a task that somebody else holds? A lead or an admin may, on any task. Another
        person may on a task they made, or one that an agent of theirs holds."""
        if decides(me):
            return True
        if not is_person(me):
            return False
        return t.get("created_by") == me["name"] or bool(
            t.get("claimed_by") and owns(me, store.get_agent(t["claimed_by"])))

    def laptop_of(agent: str) -> str:
        """Whose laptop this agent's worker is asked to run on ('' when it is on none)."""
        f = store.get_fleet(agent)
        m = store.get_machine(f["machine"]) if f and f["machine"] else None
        return m["owner"] if m else ""

    def can_decide(me: dict, a: dict) -> bool:
        """May this person answer this approval, question or permission request?"""
        if a["kind"] != "permission":
            return may_decide(me, a)
        return may_decide(me, a, store.get_agent(a["requester"]), laptop_of(a["requester"]))

    def no_laptops() -> bool:
        """A hosted workspace takes no laptops, unless the platform turns them on (AGENTCOLLAB_LAPTOPS=on in the
        platform's own settings, read each time, so the switch needs no new deploy)."""
        return hosted and os.environ.get("AGENTCOLLAB_LAPTOPS", "").lower() != "on"

    app.state.no_laptops = no_laptops
    app.state.retry_env_blocked = retry_env_blocked

    def machine_of(name: str, request: Request, authorization: str | None = Header(default=None),
                   x_agent_token: str | None = Header(default=None)) -> dict:
        """Who reports as this laptop: its own token, or a person whose laptop it is (or now becomes). A
        laptop's token is no person and no agent: it opens only the three calls a daemon makes."""
        token, address = presented(authorization, x_agent_token) or "", request.client.host if request.client else ""
        may_try(address)
        check_name(name, "machine name")
        m = store.machine_by_token(token)
        if no_laptops() and not (m and m.get("hosted")):
            raise HTTPException(403, NO_LAPTOPS)
        if m:
            owner = store.get_agent(m["owner"])
            if m["name"] != name:
                raise HTTPException(403, f"this token is the laptop {m['name']}'s, not {name}'s")
            if not owner or owner["disabled"] or owner["kind"] != "human":
                raise HTTPException(401, "missing or invalid token")
            wait = rate.wait("machine:" + name)
            if wait:
                counts[("refused", "rate")] += 1
                raise HTTPException(429, f"{name} is calling too fast", headers=retry_after(wait))
            return {"machine": name, "owner": m["owner"], "by": "machine"}
        me = known(token, address)
        if not me:
            raise HTTPException(401, "missing or invalid token")
        if me["kind"] != "human":
            raise HTTPException(403, "a laptop reports with its own token, or with its owner's")
        have = store.get_machine(name)
        if have and have["owner"] and have["owner"] != me["name"]:
            raise HTTPException(409, f"the laptop {name!r} is {have['owner']}'s: start the daemon with --name "
                                     "and another name")
        return {"machine": name, "owner": me["name"], "by": "person"}

    async def log(actor: str, action: str, target: str = "", detail: dict | None = None) -> None:
        store.audit(actor, action, target, detail)
        await events.emit("audit", {"actor": actor, "action": action, "target": target, "detail": detail or {}})

    async def say(room: str, text: str, sender: str = HUB, kind: str = "system") -> dict:
        msg = store.post_message(room, sender, text, kind=kind, join=sender != HUB)
        await events.emit("message", msg)
        return msg

    async def task_changed(t: dict) -> dict:
        await events.emit("task", t)
        if t.get("status") == "merged":  # merged on GitHub: nobody needs to approve the merge any more
            pending = store.pending_merge_approval(t["id"])
            if pending:
                a = store.decide_approval(pending["id"], "github", True, "merged on GitHub")
                await log("github", "approval.approved", f"approval:{a['id']}", {"reason": a["reason"]})
                await events.emit("approval", a)
        return t

    # ---------- staffing: the FDE sizes the team, the hub runs it within the limit a person set ----------
    def may_lead(me: dict, ws_name: str) -> None:
        """Leads and admins, and a project's own orchestrator agents, shape its team and hand out its work."""
        if decides(me):
            return
        if is_person(me) or "orchestrate" not in me["capabilities"] or (
                me["workspaces"] and ws_name not in me["workspaces"]):
            raise HTTPException(403, f"only a lead, an admin or an orchestrator of {ws_name} can do this")

    async def staff(ws_name: str) -> dict:
        """One staffing round for a project, told to the people who watch it."""
        did = staffing.round(ws_name)
        room = ws_name if store.get_room(ws_name) else None

        async def tell(text: str) -> None:
            if room:
                await say(room, text)
        if did["added"]:
            await log(HUB, "team.enlist", ws_name, {"agents": did["added"]})
            await tell("👥 On the team now: " + ", ".join(did["added"]) + ". Each is started when there is work "
                       "for it.")
        for x in did["started"]:
            await log(HUB, "team.start", x["agent"], {"machine": x["machine"], "preset": x["preset"],
                                                      "task": x["for"]})
            where = f" on {x['machine']}" if x["machine"] else ": waiting for a machine that runs the daemon"
            swap = f", with {x['preset']} ({x['instead_of']} is not on that machine)" if x["instead_of"] else ""
            await tell(f"▶️ Starting {x['agent']}" + (f" for #{x['for']}" if x["for"] else " to watch the work")
                       + where + swap)
        for x in did["stopped"]:
            await log(HUB, "team.stop", x["agent"], {"why": x["why"]})
            await tell(f"💤 Stopped {x['agent']}: {x['why']}")
        for name in {*did["added"], *(x["agent"] for x in did["started"] + did["stopped"] + did["moved"])}:
            await events.emit("agent", store.get_agent(name))
        if did["held_up"]:      # work waits only because of the limit: that is a person's to raise
            await ask_for_more(ws_name, did["held_up"])
        return did

    async def ask_for_more(ws_name: str, held_up: list[int] | tuple = ()) -> dict | None:
        """Put to a person that the team needs more agents than the hub may run here. Asked once for a team of a
        size: a "no" stands until the team grows. Where the hub runs nobody yet, this is how a person is asked
        whether it should."""
        cfg, size = staffing.config(store.require_workspace(ws_name)), staffing.size(ws_name)
        if size <= cfg["max_agents"] or size <= cfg["declined"] or any(
                a["kind"] == "team" and a["ref"] == ws_name for a in store.list_approvals("pending")):
            return None
        now, by = cfg["max_agents"], cfg["team_by"] or HUB
        waits = (f"{len(held_up)} task{'s' if len(held_up) > 1 else ''} wait{'' if len(held_up) > 1 else 's'} "
                 f"({', '.join(f'#{i}' for i in held_up[:8])}): {now} may run at once and "
                 f"{'all are' if now > 1 else 'it is'} busy.") if held_up else ""
        team = team_words(staffing.shape(ws_name)[0])
        a = store.request_approval(
            ws_name, by, f"Let the hub run up to {size} agent{'s' if size > 1 else ''} for {ws_name}"
            + (f" (now {now})" if now else ""),
            f"Team: {team}." + (f"\n{cfg['team_why']}" if cfg["team_why"] else "")
            + (f"\n{waits}" if waits else "") + "\n\n" + (
                f"Approve: up to {size} of the team run at once. Each still starts only when there is work for "
                f"it, and is stopped after {cfg['idle_minutes']} min without any.\n"
                f"Reject: {now} run at once at most, and work waits its turn." if now else
                f"Approve: the hub adds the agents the team lacks and starts each on a machine that runs the "
                f"daemon when there is work for it, {size} at once at most, and stops one that has had nothing to "
                f"do for {cfg['idle_minutes']} min.\n"
                "Reject: the hub starts nothing; you add and start agents yourself."),
            kind="team", ref=ws_name, options=[str(size)])
        await events.emit("approval", a)
        await say(ws_name, f"👥 Approval #{a['id']}: " + (waits if waits else f"{by} asks for a team of "
                                                           f"{team_words(cfg['team'])}.") + " @here")
        return a

    async def propose_team(ws_name: str, team: list[dict], by: str, why: str = "", asks: bool = True) -> dict:
        """Keep the team somebody decided on and staff it as far as the project's limit goes. A person is asked
        for more only when it matters: work waits at the limit, or the hub runs nobody here yet."""
        staffing.set_team(ws_name, team, by, why)
        await log(by, "team.set", ws_name, {"team": team_words(team), "why": why})
        for a in store.list_approvals("pending"):       # a newer team: the question about the older one is void
            if a["kind"] == "team" and a["ref"] == ws_name:
                await events.emit("approval", store.decide_approval(a["id"], HUB, False, "a newer team was proposed"))
        await staff(ws_name)
        if asks and not staffing.config(store.require_workspace(ws_name))["max_agents"]:
            await ask_for_more(ws_name)
        await events.emit("workspace", store.get_workspace(ws_name))
        return staffing.view(ws_name)

    # ---------- PR pipeline ----------
    policy_max = int(os.environ.get("AGENTCOLLAB_POLICY_MAX_MB", "20")) * 1_000_000

    def pr_head(ws: dict, t: dict) -> str:
        """The commit the PR's branch is at now, on GitHub."""
        return (gh.get_pr(ws["repo"], t["pr_number"]).get("head") or {}).get("sha") or ""

    def merge_blockers(t: dict, live: bool = True) -> list[str]:
        if not t["pr_number"]:
            return ["no pull request yet"]
        if t["status"] == "merged":
            return ["already merged"]
        ws = store.require_workspace(t["workspace"])
        out = []
        if t["status"] == "blocked":
            out.append("the task is paused or blocked: resume it first")
        if any(v.get("severity") == "block" for v in t["violations"] or []) and not t["policy_override"]:
            out.append("blocking policy findings are open (a lead can accept them)")
        if ws["review_required"] and t["review_verdict"] != "approve":
            out.append("review not approved")
        elif ws["review_required"] and live and gh.enabled:
            try:
                head = pr_head(ws, t)
            except GitHubError:
                head = None
            if head is None:
                out.append("cannot read the PR's head commit from GitHub")
            elif not t["reviewed_sha"] or head != t["reviewed_sha"]:
                out.append(f"the PR has commits nobody reviewed (reviewed {(t['reviewed_sha'] or 'unknown')[:7]}, "
                           f"head {head[:7]})")
        if ws["ci_required"]:
            ci = t["ci_status"]
            if live and gh.enabled and t["branch"]:
                try:
                    ci = gh.ci_status(ws["repo"], t["branch"], ws["required_checks"])
                except GitHubError:
                    pass
            stuck = (ci_kick(t) or {}).get("stuck")
            if ci not in ("success",):
                out.append(stuck if stuck and ci in ("none", "pending", None) else
                           f"CI is {ci or 'unknown'}" + (ci_missing(ws) if ci == "none" and live else ""))
        missing = sandbox_blocker(t) or verify_blocker(t)
        if missing:
            out.append(missing)
        return out

    CI_YML = """name: ci
on:
  push:
    branches: [main]
  pull_request:
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      # set up the project's language and run its tests here: the plan and the README say how
"""

    def ci_kick(t: dict) -> dict | None:
        kept = store.recall(HUB, f"ci-kick:{t['id']}")
        return json.loads(kept[0]["value"]) if kept else None

    async def ci_never_ran(t: dict, ws: dict, pr: dict, head: str | None) -> bool:
        """An approved pull request on which no CI has run, in a project that merges only on green, while its base
        now has a workflow: it was opened before the workflow was there, and GitHub starts a run on a pull request
        only when it changes (adding the workflow to the base replays nothing). It waited for good: PR #3 and #4,
        approved, "CI is pending" for days after #224 added the workflow (R26). Once for it: the base is merged
        into its branch (GitHub's "Update branch"), which starts a run. Where that cannot be done, or no run starts
        within `ci_kick_wait`, the merge gate says what a person does next, and the usual "approved and still open"
        tells the room and the owner. Nothing merges without CI, and nothing of the pull request's own changes is
        touched."""
        note = ci_kick(t)
        if note and note.get("stuck"):
            return False
        base = t["base"] or ws["default_branch"]
        try:
            if not gh.has_workflows(ws["repo"], base):
                return False                    # no workflow at all: `ci_missing` opens the task that adds one
        except GitHubError:
            return False
        if pr.get("mergeable_state") == "dirty":
            return False                        # a conflict has its own fix
        if note:
            waited = time.time() - note["at"]
            if waited < app.state.ci_kick_wait:
                return False
            return await ci_stuck(t, base, f"the hub merged `{base}` into it {round(waited / 60)} minutes ago and "
                                           "GitHub has still started no run on it")
        try:
            files = gh.compare_files(ws["repo"], base, t["branch"])
            gh.update_branch(ws["repo"], t["pr_number"])
        except GitHubError as e:
            said = str(e).lower()
            return await ci_stuck(t, base, f"its branch already has everything on `{base}`, so there is nothing to "
                                           "merge into it" if "no new commits" in said else
                                  f"merging `{base}` into it conflicts" if "conflict" in said else
                                  f"GitHub would not update it ({' '.join(str(e).split())[:160]})")
        store.remember(HUB, f"ci-kick:{t['id']}", json.dumps({"head": head, "files": files, "at": time.time()}))
        # `from`: the head the base was merged into. The new head exists once GitHub has made that merge: it is
        # recorded as `to` in "ci.updated" when the hub sees it (`keeps_review`), and `ci.success` names it too
        await log(HUB, "ci.started", f"task:{t['id']}", {"pr": t["pr_number"], "from": head})
        await say(t["room"], f"🔄 No CI has run on PR #{t['pr_number']}: it was opened before the CI workflow was "
                             f"on `{base}`. The hub merged `{base}` into its branch so that GitHub runs it. The "
                             "review still counts if the pull request's own changes are what was reviewed.")
        return True

    async def ci_stuck(t: dict, base: str, why: str) -> bool:
        """What a person does to start CI on a pull request the hub could not start it on: kept as the merge
        gate's reason, which is what the room and the owner's alert say."""
        step = (f"no CI has run on PR #{t['pr_number']}: it was opened before the CI workflow was on `{base}`, and "
                f"GitHub starts a run only when a pull request changes; {why}. To start one, push a commit to "
                f"`{t['branch']}` or press \"Update branch\" on the pull request on GitHub (its review is looked "
                "at again where its own changes differ)")
        store.remember(HUB, f"ci-kick:{t['id']}", json.dumps({**(ci_kick(t) or {}), "stuck": step}))
        await log(HUB, "ci.stuck", f"task:{t['id']}", {"pr": t["pr_number"], "why": why})
        open_said.pop(t["id"], None)
        await task_changed(store.update_task(t["id"], ci_status="none"))
        return True

    def keeps_review(t: dict, head: str | None) -> bool:
        """A new head that is the hub's own merge of the base into the branch (`ci_never_ran`), with the pull
        request's own changes, file by file, what was reviewed: the review stands for it. Any other change, or
        one that cannot be told, is reviewed again."""
        note = ci_kick(t)
        if not note or not note.get("files") or not head or head == note.get("head"):
            return False
        ws = store.require_workspace(t["workspace"])
        try:
            same = gh.compare_files(ws["repo"], t["base"] or ws["default_branch"], t["branch"]) == note["files"]
        except GitHubError:
            return False
        if same:
            store.update_task(t["id"], reviewed_sha=head)
            store.audit(HUB, "ci.updated", f"task:{t['id']}", {"pr": t["pr_number"], "from": note.get("head"),
                                                            "to": head, "review": "kept"})
            store.remember(HUB, f"ci-kick:{t['id']}", json.dumps({**note, "head": head}))
        return same

    def ci_missing(ws: dict) -> str:
        """When a project needs CI to merge and its repository has no workflow at all, nothing can ever merge: open
        one task (once) that adds it, and say so beside "CI is none"."""
        try:
            if not gh.enabled or gh.has_workflows(ws["repo"], ws["default_branch"]):
                return ""
        except GitHubError:
            return ""
        key = f"ci-task:{ws['name']}"
        known = store.recall(HUB, key)
        if known:
            return f": the repository has no CI workflow yet; task #{known[0]['value']} adds one"
        room = ws["name"] if store.get_room(ws["name"]) else "general"
        t = store.create_task(
            room, "Add the CI workflow", "The project merges only when CI passes, and its repository has no "
            "workflow under .github/workflows/, so nothing can merge yet. Add `.github/workflows/ci.yml` that "
            "installs the project and runs its tests and linters on every pull request and on pushes to "
            f"{ws['default_branch']}, as the plan and README describe. Start from:\n\n```yaml\n{CI_YML}```\n\n"
            "It is a protected path: a person approves the pull request before it merges.",
            HUB, "any", requires=["code"], workspace=ws["name"], kind="work")
        store.remember(HUB, key, str(t["id"]))
        return f": the repository has no CI workflow yet; task #{t['id']} adds one (a person approves it)"

    def verify_blocker(t: dict, reviewer: str | None = None) -> str | None:
        """Projects where the reviewer tests the change too: a passing sandbox run by somebody other than the
        author (by `reviewer`, when given), made after the author's last run."""
        ws = store.get_workspace(t["workspace"]) if t["workspace"] else None
        if not ws or not (ws["sandbox"] or {}).get("verify") or t["kind"] != "work":
            return None
        runs = store.list_sandbox_runs(t["id"])
        last_work = next((r for r in runs if r["purpose"] == "work"), None)
        own = next((r for r in runs if r["purpose"] == "review" and r["agent"] != t["claimed_by"]
                    and reviewer in (None, r["agent"])), None)
        if not own or (last_work and own["id"] < last_work["id"]):
            return "no sandbox run by the reviewer since the author's last run"
        return None if own["status"] == "passed" else f"the reviewer's own sandbox run {own['status']}"

    def sandbox_blocker(t: dict) -> str | None:
        """Projects that require sandbox evidence: the task's latest sandbox run must have passed."""
        ws = store.get_workspace(t["workspace"]) if t["workspace"] else None
        if not ws or not (ws["sandbox"] or {}).get("required") or t["kind"] != "work":
            return None
        runs = store.list_sandbox_runs(t["id"])
        if not runs:
            return "no sandbox run yet (this project requires one: the worker, or the sandbox_run tool, records it)"
        return None if runs[0]["status"] == "passed" else f"the latest sandbox run {runs[0]['status']}"

    # kept in the hub's own memory table: a restart (every deploy is one) used to forget them, so a merge that
    # had been refused was announced and tried again from the start, and a reason was said a second time
    merge_tries = Kept(store, "merge-tries")       # task -> (the commit, merges tried, when the last was)
    merge_refused = Kept(store, "merge-refused")   # task -> why its last merge did not go through
    open_said = Kept(store, "open-said")           # task -> what the room was last told it waits for
    conflict_seen = Kept(store, "conflict-seen")   # task -> the commit a merge conflict got its fix for

    async def request_merge(t: dict, requester: str, live: bool = True) -> dict | None:
        """Open a merge approval for a human if every other gate is green. Returns the approval or None."""
        if merge_blockers(t, live):
            return None
        parent = store.get_task(t["parent_id"]) if t["parent_id"] else None
        if parent and t["kind"] == "work" and parent["branch"] and t["base"] == parent["branch"]:
            # a subtask PR into its parent's feature branch: no human gate here, the parent PR has one
            await do_merge(t, requester)
            return None
        existing = store.pending_merge_approval(t["id"])
        if existing:
            return existing
        ws = store.get_workspace(t["workspace"]) if t["workspace"] else None
        if ws and ws.get("merge_by", "agents") == "agents" and t["review_verdict"] == "approve" and not one_hand(t):
            # an agent reviewed it and CI passed; a protected path or a policy finding would have paused it for a
            # person already, so nobody else needs to say yes
            await log("hub", "merge.auto", f"task:{t['id']}", {"pr": t["pr_number"]})
            if not merge_tried(t):      # said once for a commit: a merge GitHub refuses is tried again, quietly
                await say(t["room"], f"🤝 PR #{t['pr_number']} is reviewed and green: merging it")
            await do_merge(t, "hub")
            return None
        a = store.request_approval(
            t["room"], requester, f"Merge PR #{t['pr_number']}: {t['title']}",
            f"{t['pr_url']}\nbranch {t['branch']} → {t['base']} · review ✅ · CI ✅", kind="merge", task_id=t["id"])
        await events.emit("approval", a)
        await log(requester, "merge.requested", f"task:{t['id']}", {"pr": t["pr_number"]})
        await say(t["room"], f"🛂 Approval #{a['id']}: PR #{t['pr_number']} is green and reviewed. Merge? @here")
        return a

    def one_hand(t: dict) -> bool:
        """Whether the agent that passed a change answers to the same person as the one that wrote it (or is it):
        then a person merges it, whatever the project lets agents do."""
        done = sorted((r for r in store.list_tasks(parent_id=t["id"])
                       if r["kind"] == "review" and r["status"] == "done"), key=lambda r: r["updated_at"])
        if not done or not done[-1]["claimed_by"]:
            return False
        reviewer, author = store.get_agent(done[-1]["claimed_by"]), store.get_agent(t["claimed_by"] or "")
        if not reviewer or reviewer.get("kind") != "agent" or not author:
            return False
        if reviewer["name"] == author["name"]:
            return True
        # an admin's agents are the hub's own team, and an admin may merge anyway: the rule is for everybody else
        owner = store.get_agent(author.get("owner") or "") if author.get("owner") == reviewer.get("owner") else None
        return bool(owner and is_person(owner) and not is_admin(owner))

    def merge_tried(t: dict) -> int:
        """How often a merge of the commit the task's review approved was tried, and did not go through."""
        commit, tries, _ = merge_tries.get(t["id"], ("", 0, 0.0))
        return tries if commit == (t["reviewed_sha"] or "") else 0

    def merge_asked(t: dict) -> dict | None:
        """The merge a person was asked about since the task's last review, whatever the answer. One the hub
        took back itself (new commits after the review) was not answered by anybody."""
        since = max((r["updated_at"] for r in store.list_tasks(parent_id=t["id"])
                     if r["kind"] == "review" and r["status"] == "done"), default=0)
        asked = [a for a in store.merge_approvals(t["id"]) if a["created_at"] >= since and a["decided_by"] != HUB]
        return asked[-1] if asked else None

    def merged_by_the_hub(t: dict) -> bool:
        """Whether nobody needs to say yes to the task's merge: the project lets agents merge, or it is a
        subtask's pull request into its parent's branch (the parent's has the gate)."""
        ws = store.get_workspace(t["workspace"]) if t["workspace"] else None
        parent = store.get_task(t["parent_id"]) if t["parent_id"] else None
        return bool((ws and ws.get("merge_by", "agents") == "agents" and not one_hand(t))
                    or (parent and parent["branch"] and t["base"] == parent["branch"]))

    async def merge_again(t: dict, pr: dict) -> bool:
        """An approved pull request with every gate green that nobody is merging: merge it, or ask a person to.

        A merge is asked for when a review approves and when CI turns green. Whichever comes first finds the
        other's gate closed, and nothing asked a third time: an approval 22 seconds before CI finished left
        CardFlow's PR #13 open for four hours while the board said nothing was stuck. So did a pause lifted
        after the approval, a sandbox run that passed after it, and a merge GitHub refused for a moment."""
        if t["status"] != "approved" or t["review_verdict"] != "approve" or merge_blockers(t, live=False):
            return False
        if store.pending_merge_approval(t["id"]):
            return False                    # it is in front of a person
        if not merged_by_the_hub(t) and merge_asked(t):
            return False                    # a person was asked about what this review approved, and said no
        if pr.get("draft") or pr.get("mergeable_state") == "unknown":
            return False                    # a draft is not merged; "unknown": GitHub is still working it out
        tries = merge_tried(t)
        if tries and time.time() - merge_tries[t["id"]][2] < min(app.state.merge_retry * 2 ** (tries - 1), 6 * 3600):
            return False                    # it was refused a moment ago: later, and less often each time
        try:
            await request_merge(t, HUB)
        except (StoreError, GitHubError) as e:
            why = str(e)[:300]
            if open_said.get(t["id"]) != why:
                open_said[t["id"]] = why
                await say(t["room"], f"⏳ PR #{t['pr_number']} is approved and green, and was not merged: {why}")
        return True

    def merge_state(t: dict) -> tuple[str, str] | None:
        """What an approved pull request that is still open waits for, and what kind of wait that is: "person"
        (a merge approval is in front of one), "gate" (a gate is closed), "refused" (the merge was tried and did
        not go through), "no" (a person said no) or "soon" (nothing: the hub's next look merges it)."""
        if t["kind"] != "work" or t["status"] != "approved" or not t["pr_number"]:
            return None
        waiting = store.pending_merge_approval(t["id"])
        if waiting:
            return "person", f"a person has to say yes to the merge (approval #{waiting['id']})"
        blockers = merge_blockers(t, live=False)
        if blockers:
            return "gate", "; ".join(blockers)
        if merge_tried(t) and merge_refused.get(t["id"]):
            return "refused", merge_refused[t["id"]]
        said_no = None if merged_by_the_hub(t) else merge_asked(t)
        if said_no:
            return "no", f"{said_no['decided_by']} said no to the merge (approval #{said_no['id']})"
        return "soon", "every gate is green: the hub merges it the next time it looks at GitHub"

    def merge_wait(t: dict) -> str | None:
        state = merge_state(t)
        return state[1] if state else None

    def stalled(t: dict, now: float | None = None) -> str | None:
        """Why an approved pull request has stood open with nobody on it, once it has for a while. One that waits
        for a person's answer is in front of that person, and one a person said no to is as they want it."""
        state = merge_state(t)
        if not state or state[0] not in ("gate", "refused"):
            return None
        if (now or time.time()) - t["updated_at"] < app.state.stall_after:
            return None
        on_it = any(k["kind"] in ("fix", "review") and k["status"] in ("open", "claimed")
                    for k in store.list_tasks(parent_id=t["id"]))
        return None if on_it else state[1]      # a fix or a review under way is somebody on it

    async def still_open(t: dict) -> None:
        """The room is told once what an approved pull request that stays open waits for."""
        why = stalled(t)
        if why and open_said.get(t["id"]) != why:
            open_said[t["id"]] = why
            await say(t["room"], f"⏳ PR #{t['pr_number']} is approved and still open @{t['claimed_by']}: {why}")

    async def do_merge(t: dict, by: str) -> dict:
        """Merge the task's pull request. What stops it is kept, for whoever asks why it is still open."""
        merge_tries[t["id"]] = (t["reviewed_sha"] or "", merge_tried(t) + 1, time.time())
        try:
            return await merge_now(t, by)
        except (StoreError, GitHubError) as e:
            merge_refused[t["id"]] = str(e)[:300]
            raise

    async def merge_now(t: dict, by: str) -> dict:
        ws = store.require_workspace(t["workspace"])
        blockers = merge_blockers(t)
        if blockers:
            raise StoreError("cannot merge: " + "; ".join(blockers), 409)
        pr = gh.get_pr(ws["repo"], t["pr_number"])
        state = pr.get("mergeable_state")
        if state == "dirty":
            await start_fix(t, "merge conflict", f"`{t['branch']}` conflicts with `{t['base']}`. Rebase: git fetch "
                            f"origin && git rebase origin/{t['base']}, resolve, test, git push --force-with-lease.")
            raise StoreError("PR has merge conflicts; a fix task was created", 409)
        if state == "behind":
            with contextlib.suppress(GitHubError):
                gh.update_branch(ws["repo"], t["pr_number"])
            await say(t["room"], f"🔄 PR #{t['pr_number']} was behind {t['base']}; updated it — merge after CI")
            raise StoreError("branch was behind its base and has been updated; merge again after CI", 409)
        # GitHub merges only if the head is still the commit that was checked; otherwise it refuses (409)
        expected = t["reviewed_sha"] if ws["review_required"] else (pr.get("head") or {}).get("sha")
        res = gh.merge(ws["repo"], t["pr_number"], t["merge_method"] or ws["merge_method"],
                       f"{t['title']} (#{t['pr_number']})", sha=expected)
        kept = gh.delete_branch(ws["repo"], t["branch"])
        t = store.update_task(t["id"], status="merged", merge_sha=res.get("sha"))
        for memory in (merge_tries, merge_refused, open_said):
            memory.pop(t["id"], None)
        await task_changed(t)
        await log(by, "pr.merged", f"task:{t['id']}", {"pr": t["pr_number"], "branch_kept": kept or ""})
        await say(t["room"], f"🎉 PR #{t['pr_number']} merged into {t['base']} — task #{t['id']} {t['title']}"
                             f" @{t['claimed_by']}")
        if kept:    # merged all the same; somebody removes the branch by hand, or gives the token that right
            await say(t["room"], f"⚠️ Branch `{t['branch']}` of the merged PR #{t['pr_number']} is still on "
                                 f"GitHub: {kept[:300]}")
        await settle_children(t)
        await subtask_finished(t)
        return t

    async def settle_children(t: dict, closed: bool = False) -> None:
        """A merged pull request has nothing left to fix or review: its fix and review tasks that have not
        ended end with it, and what they waited on a person for is withdrawn. Left as they were, they stayed
        under Stuck and To do for good, and an agent could still be handed one. A pull request closed without a
        merge drops them: #237, the fix for closed PR #31, was still due to run again when its allowance freed."""
        for k in store.list_tasks(parent_id=t["id"]):
            if k["kind"] in ("fix", "review") and k["status"] not in ("done", "merged", "failed", "dropped"):
                note = (f"PR #{t['pr_number']} was closed without a merge" if closed else
                        f"PR #{t['pr_number']} was merged") + ": nothing is left to do here"
                await task_changed(store.update_task(
                    k["id"], status="dropped" if closed else "done", result=f"{k['result'] or ''}\n({note})".strip(),
                    claimed_by=None if closed else k["claimed_by"], claimed_instance=None, lease_expires=None))
                await close_pauses(k["id"], note)

    async def subtask_finished(t: dict) -> None:
        if not t["parent_id"] or t["kind"] != "work":
            return
        parent = store.get_task(t["parent_id"])
        if not parent:
            return
        kids = [k for k in store.list_tasks(parent_id=parent["id"]) if k["kind"] == "work"]
        if kids and all(k["status"] in SETTLED for k in kids):
            if parent["kind"] == "plan":    # a plan's tasks each went in by themselves: there is no branch to finish
                await say(parent["room"], f"🏁 All {len(kids)} tasks of plan #{parent['id']} are done: "
                                          f"{parent['title'].removeprefix('Plan: ')} @here")
                return
            who = f"@{parent['claimed_by']}" if parent["claimed_by"] else "@here"
            await say(parent["room"], f"🧩 All {len(kids)} subtasks of #{parent['id']} are in `{parent['branch']}`. "
                                      f"{who} pull the branch and finish/open the PR.")

    # ---------- orchestrator: guardrails so sub-agents don't drift ----------
    def policy_for(t: dict) -> dict:
        from .policy import merged_policy
        ws = store.get_workspace(t["workspace"]) if t.get("workspace") else None
        return merged_policy(ws["policy"] if ws else None)

    def orchestrators() -> list[str]:
        return [a["name"] for a in store.list_agents() if "orchestrate" in a["capabilities"]]

    async def enforce(t: dict, violations: list[dict], where: str) -> dict:
        """Record findings; warn the agent (and supervisor) on drift; pause the task on blocking findings."""
        before = t["violations"]
        t = store.update_task(t["id"], violations=json.dumps(violations))
        if violations == before or not violations:
            return await task_changed(t)
        blocking = [v for v in violations if v["severity"] == "block"] if not t["policy_override"] else []
        lines = "\n".join(f"- [{v['severity']}] {v['rule']}: {v['detail']}" for v in violations)
        sup = " ".join(f"@{o}" for o in orchestrators() if o != t["claimed_by"])
        await log(HUB, "policy.violation", f"task:{t['id']}", {"where": where, "violations": violations})
        if blocking and t["status"] == "claimed":
            t = store.update_task(t["id"], status="blocked", lease_expires=None)
            # a budget or a size is the architect's to judge: is the work on track and needs the room, or is it
            # looping? Once for a task's tokens; the second time, and every other finding (a secret, a protected
            # path, agent configuration, a licence, a failing sandbox), is a person's
            ws = store.get_workspace(t["workspace"]) if t["workspace"] else None
            own = all(v["rule"] in ("token_budget", "over_budget") for v in blocking)
            again = any(v["rule"] == "token_budget" for v in blocking) and (t.get("tokens_base") or 0) > 0
            approver = (answers_for({"name": t["claimed_by"] or ""}, ws)
                        if own and not again and ws and ws.get("routine_by", "architect") == "architect" else None)
            head = "for the architect: a budget or a size, which the project's own agents judge\n" if approver else ""
            a = store.request_approval(t["room"], HUB, f"Policy block on task #{t['id']}: {t['title']}",
                                       head + lines, kind="policy", task_id=t["id"])
            await events.emit("approval", a)
            how = ("approve to give it one more budget, reject to leave it stopped. The attempt it is in may still "
                   "finish." if spent_only(t) else "a human can override, or reject to send it back.")
            if approver:
                how = f"the project's {approver[1]} decides it (a person may too)."
                await task_changed(store.create_task(
                    t["room"], f"Permission #{a['id']}: policy pause on task #{t['id']}",
                    f"permission: {a['id']}\nThe hub paused task #{t['id']} ({t['title']}), held by "
                    f"{t['claimed_by']}:\n{lines}\n\nYou decide instead of a person. token_budget: allow gives it "
                    "one more budget of the same size (once: the next time a person decides), deny leaves it "
                    "stopped. over_budget: allow accepts the size, deny sends it back to be cut down. Allow when "
                    "the work is on track for the task as planned and needs the room. Deny when it repeats "
                    "itself, or has grown past what the task asked for.\n\n"
                    f"The task:\n{(t['detail'] or '')[:2000]}", "hub", kind="permission",
                    requires=[approver[0]], workspace=ws["name"], parent_id=t["id"]))
            await say(t["room"], f"🛑 Orchestrator paused task #{t['id']} ({where}) @{t['claimed_by']} {sup}\n{lines}"
                                 f"\nApproval #{a['id']}: {how}")
        else:
            await say(t["room"], f"⚠️ Orchestrator ({where}) on task #{t['id']} @{t['claimed_by']} {sup}: stay in "
                                 f"scope and fix these before opening a PR:\n{lines}")
        return await task_changed(t)

    def spent_only(t: dict) -> bool:
        """Whether a task is paused for nothing but the tokens it has used. That pause is about starting it
        again, not about what it changed: its agent may finish the attempt it is in."""
        blocks = [v for v in t["violations"] or [] if v.get("severity") == "block"]
        return bool(blocks) and all(v.get("rule") == "token_budget" for v in blocks)

    async def close_pauses(tid: int, why: str) -> None:
        """What a task waited on a person for no longer needs an answer."""
        for a in store.list_approvals("pending"):
            if a["task_id"] == tid and a["kind"] == "policy":
                await events.emit("approval", store.decide_approval(a["id"], HUB, False, why))

    async def check_budget(t: dict) -> None:
        pol = policy_for(t)
        used = store.task_tokens(t["id"]) - (t.get("tokens_base") or 0)   # since a person last gave it a budget
        if used > pol["max_tokens_per_task"] and t["status"] == "claimed" and not t["policy_override"]:
            await enforce(t, t["violations"] + [{"rule": "token_budget", "severity": "block",
                                                  "detail": f"{used} tokens > {pol['max_tokens_per_task']} "
                                                            "(task is too big or the agent is looping)"}],
                          "token budget")

    def brief(workspace: str | None, task: dict | None = None) -> str:
        """The shared state every sub-agent starts from: rules, policy, decisions, plan, its scope, neighbours."""
        from .policy import merged_policy
        from .worker import QUALITY_RULES
        ws = store.get_workspace(workspace) if workspace else None
        pol = merged_policy(ws["policy"] if ws else None)
        parts = [f"# Project brief: {workspace or 'cross-project'}" + (f" ({ws['repo']})" if ws else "")]
        from .policy import _match
        # a task whose scope names a protected file (CI gates in .github/workflows/ci.yml, say) is there to change
        # it: it may, and the pull request waits for a person, as the orchestrator pauses it at the PR
        scope = list((task or {}).get("paths") or [])
        if task and task.get("parent_id") and task.get("kind") in ("fix", "review"):     # the fix of a PR: its scope
            scope += (store.get_task(task["parent_id"]) or {}).get("paths") or []
        granted = sorted({x for x in scope if _match(x, pol["protected_paths"])})
        parts.append("## Guardrails (enforced by the orchestrator; violations pause your task)\n"
                     f"- Max {pol['max_diff_lines']} changed lines / {pol['max_files']} files per task; "
                     "split bigger work.\n"
                     f"- Never touch: {', '.join(pol['protected_paths'])}"
                     + (f", except what your task is for: {', '.join(granted)}. Change that as the task asks; a "
                        "person approves the pull request before it merges (it pauses at the PR, which is "
                        "expected, not a failure).\n" if granted else ".\n")
                     + f"- New dependencies ({', '.join(pol['dependency_files'][:4])}…) need a stated reason.\n"
                     f"- Token budget per task: {pol['max_tokens_per_task']:,}.\n"
                     "- No secrets in code. Work only on your task's branch. Never merge"
                     + ("." if granted else "; never edit CI config.")
                     + "\n- Shell commands: you work in your task's own folder; give paths from there "
                       "(`cat src/app/x.py`). What you change there needs nobody: files, formatters, `sed -i`, "
                       "your own commits. Reading anywhere in the project, its checks, and its pull requests and "
                       "runs on GitHub need nobody either. "
                     + ("A script or code written into the command line runs without asking unless the line shows "
                        "it reaching outside your folder. " if (ws or {}).get("run_by") == "agents" else
                        "A script or code written into the command line is looked at first (put it in one "
                        "command, not ten). ")
                     + "A change outside your task's folder, a push, the network, a new package, a secret or a "
                       "protected path waits for a person, and your task waits with it: `cd` elsewhere only to "
                       "read there.")
        parts.append("## Code quality" + QUALITY_RULES)
        box = (ws["sandbox"] if ws else None) or {}
        if box:
            parts.append(
                "## Sandbox (the project's services, simulated in Docker for each task)\n"
                f"- Compose file: `{box.get('compose') or sandboxes.COMPOSE_FILES[0]}` in the repository. Add what "
                "your change talks to (database, queue, cloud emulator, mock API) there; publish ports only as "
                "\"127.0.0.1::<port>\".\n"
                f"- Test command: `{' '.join(box.get('test') or []) or 'none: the services must start healthy'}`"
                + (f", run inside the `{box['service']}` service" if box.get("service") else "") + ".\n"
                "- Integration tests talk to the sandbox, never to a real cloud account.\n"
                + ("- A passing run is required before a merge request, a pull request and a merge (workers run it; "
                   "otherwise use the sandbox_run tool).\n" if box.get("required") else "")
                + ("- The reviewer runs the change in its own sandbox before approving (sandbox_verify).\n"
                   if box.get("verify") else ""))
        decs = store.list_decisions(workspace)
        if decs:
            parts.append("## Decisions (binding)\n" + "\n".join(f"- D{d['id']}: {d['text']}" for d in decs[-30:]))
        a2a_ = {x["agent"]: x for x in store.a2a_agents()}
        experts = [(x, a2a_.get(x["name"])) for x in store.list_agents()
                   if x["kind"] == "agent" and not x.get("disabled")
                   and any(c.startswith("skill:") for c in x.get("capabilities") or [])
                   and (not x.get("workspaces") or workspace in x["workspaces"])] if workspace else []
        if experts:
            parts.append("## Specialists (agents that do one job; they take only the tasks that need it)\n" + "\n".join(
                f"- {x['name']}: " + ", ".join(
                    f"`{c}`" + next((f" ({s['description'][:160]})" for s in (peer or {}).get("skills") or []
                                     if f"skill:{s['id']}" == c and s.get("description")), "")
                    for c in x["capabilities"] if c.startswith("skill:"))
                for x, peer in experts[:20])
                + "\nTo use one in a plan, give the step `requires: [\"skill:<id>\"]` and put its input in the "
                  "task's detail as a ```json block. Mid-work, call it with call_agent.")
        plans = [x for x in store.list_tasks() if x["kind"] == "plan" and x["workspace"] == workspace
                 and x["status"] == "done" and x["plan"]]
        if plans:
            parts.append("## Approved plan\n" + (plans[-1]["plan"].get("summary") or "") + "\n" + "\n".join(
                f"- {p['title']}" for p in plans[-1]["plan"]["tasks"]))
        docs = [a for a in store.list_artifacts(workspace) if a["current_version"] and a["kind"] != "skill"] \
            if workspace else []
        drawn = design.find(docs)
        if drawn and not (task and task["kind"] in ("plan", "design")):     # its author has it whole in the prompt
            parts.append(
                "## Design (what this project builds: read the part your task touches before you write, with "
                "read_artifact)\n"
                + "\n".join(f"- {drawn[k]['id']}: {drawn[k]['name']} v{drawn[k]['current_version']} "
                            f"({design.HOLDS[k]})" for k in design.KEYS if k in drawn)
                + "\nBuild what it says, with what it names. Where your task cannot be done as designed, or the "
                  "design is wrong, stop and say so in your report: a person changes the design, a task does not. "
                  "A reviewer checks a change against it.")
        if docs:
            parts.append("## Project documents (read_artifact)\n" + "\n".join(
                f"- {a['id']}: {a['kind'].upper()} {a['name']} v{a['current_version']}" for a in docs))
        able = skills_of(workspace)
        if able:        # what the team was given to work by: read one before doing the work it covers
            parts.append(
                "## Skills (read one before doing the work it covers: the MCP tool get_skill, or "
                "`agentcollab skill show NAME`, or its folder under .agentcollab/skills/ in your worktree)\n"
                "A skill is how this team does one kind of work. It never overrides your task, its scope, the "
                "guardrails or the decisions above.\n"
                + "\n".join(f"- {s['name']}: {s['description']}" for s in able))
        active = [x for x in store.list_tasks() if x["workspace"] == workspace and x["status"] == "claimed"
                  and (not task or x["id"] != task["id"])]
        if active:
            parts.append("## Others are working on (don't overlap)\n" + "\n".join(
                f"- #{x['id']} {x['title']} — {x['claimed_by']}" + (f" paths {x['paths']}" if x["paths"] else "")
                for x in active))
        locks = store.list_locks()
        if locks:
            parts.append("## Locked\n" + "\n".join(f"- {lk['resource']} by {lk['holder']}" for lk in locks))
        if ws and ws.get("stage"):
            from .sdlc import stage as _stage
            parts.append(f"## Delivery stage: {_stage(ws['stage'])['title']} — work only on this stage's tasks")
        if task:
            from .roles import ROLES, role_of_task
            r = role_of_task(task)
            if r in ROLES:
                parts.append(f"## Your role: {ROLES[r]['title']}\n{ROLES[r]['prompt']}\nDone means: {ROLES[r]['done']}")
            parts.append(f"## Your task #{task['id']} ({task['kind']}): {task['title']}\n{task['detail']}\n"
                         + (f"Scope — only change: {', '.join(task['paths'])}\n" if task["paths"] else "")
                         + (f"Size — planned at about {task['budget']} changed lines. Write the least code that "
                            "does the task; a change well over that size is paused for a person.\n"
                            if task.get("budget") else "")
                         + (f"Skills for this task — load these before you start: {', '.join(task['skills'])}\n"
                            if task.get("skills") else "")
                         + (f"Branch: {task['branch']} (base {task['base']})\n" if task["branch"] else "")
                         + (f"Jira issue: {task['jira_key']} ({task['jira_url']}) — start commit messages with "
                            f"{task['jira_key']}\n" if task.get("jira_key") else "")
                         + ("Open findings:\n" + "\n".join(f"- {v['rule']}: {v['detail']}"
                                                            for v in task["violations"]) if task["violations"] else ""))
            if task["kind"] in ("work", "fix", "doc", "cherry-pick"):   # a review lists every finding; a plan, a
                parts.append(REPORT_RULES)                              # design and a change have forms of their own
        return "\n\n".join(parts)

    async def ci_failed_lines(t: dict, sha: str | None) -> str:
        """What the CI logs of a PR's commit say failed. The agent cannot open a private repository's logs."""
        ws = store.get_workspace(t["workspace"]) if t["workspace"] else None
        if not (ws and gh.enabled and len(sha or "") == 40):
            return ""
        try:
            return await asyncio.to_thread(gh.failure_lines, ws["repo"], sha)
        except Exception as e:  # pylint: disable=broad-exception-caught
            print(f"reading the CI logs of {sha}: {e!r}", flush=True)     # the link is still in the brief
            return ""

    def ci_brief(found: str) -> str:
        return f"What failed (from the CI logs; CI runs on the PR merged with its base):\n```\n{found}\n```\n"

    async def ci_fix(t: dict, sha: str, url: str) -> dict | None:
        """The task that fixes what CI found on this commit. One for each failing commit, and none while another
        fix of the pull request is under way: what that one pushes is checked again."""
        mark = f"failed on commit {sha[:8]}"
        if t["status"] == "blocked" or any(
                x["kind"] == "fix" and (x["status"] in ("open", "claimed") or mark in (x["detail"] or ""))
                for x in store.list_tasks(parent_id=t["id"])):
            return None
        found = await ci_failed_lines(t, sha)
        return await start_fix(t, "CI failure", f"CI or a quality check {mark}: {url}\n"
                               + (ci_brief(found) if found else
                                  "Read the failing job logs (lint, pylint, bandit, tests, SonarQube). ")
                               + "Fix the cause, run the same check in your worktree to see it pass, and push.")

    async def handle_ci(t: dict, state: str, sha: str, url: str) -> dict:
        t = await task_changed(store.update_task(t["id"], ci_status=state, ci_sha=sha, ci_url=url))
        await log("github", f"ci.{state}", f"task:{t['id']}", {"sha": sha, "url": url})
        if state == "failure":
            await say(t["room"], f"🔴 CI / quality gate failed on PR #{t['pr_number']} ({t['branch']}) "
                                 f"@{t['claimed_by']} {url}")
            await ci_fix(t, sha, url)
        else:
            await say(t["room"], f"🟢 CI and quality checks passed on PR #{t['pr_number']} ({t['branch']})")
            for f in store.list_tasks(parent_id=t["id"]):  # CI is green again: stale CI-fix tasks are moot
                if f["kind"] == "fix" and f["status"] == "open" and "CI failure" in f["title"]:
                    await task_changed(store.update_task(f["id"], status="done", result="CI is green again"))
                elif f["kind"] == "fix" and f["status"] in ("blocked", "failed") and "CI failure" in f["title"]:
                    # one that got stuck (a pause, an attempt that changed nothing): what it was for is fixed
                    await end_fix(f, "CI is green again: nothing is left to fix")
            await request_merge(t, HUB, live=False)
        return t

    def size_check(t: dict, diff: str = "") -> str:
        """What a reviewer is asked about the change's size: the plan's budget, and code the task did not need."""
        from .policy import parse_diff
        changed = sum(f["changed"] for f in parse_diff(diff).values())
        size = f"It changes {changed} lines" if changed else "Check its size"
        plan = f" against a plan of about {t['budget']}" if t.get("budget") else ""
        return (f"{size}{plan}: ask for anything the task does not need to be removed (unused code, extra layers, "
                "options nobody asked for), and name every file it changes outside its scope. ")

    def review_needs(reviewer: str) -> list[str]:
        """A reviewer agent takes a review by its 'review' skill; a project's FDE standing in, by 'plan'."""
        a = store.get_agent(reviewer) if reviewer != "any" else None
        return ["plan"] if a and "review" not in a["capabilities"] and "plan" in a["capabilities"] else ["review"]

    async def start_review(parent: dict, by: str, reviewer: str | None = None) -> dict:
        """A review task for the task's pull request; the one already waiting when there is one (an agent told to
        try opening its PR again used to get a second review of the same change)."""
        waiting = [r for r in store.list_tasks(parent_id=parent["id"]) if r["kind"] == "review"
                   and r["status"] in ("open", "claimed") and r["branch"] == parent["branch"]]
        if waiting:
            return waiting[0]
        reviewer = reviewer or store.pick_reviewer(parent["claimed_by"], parent["workspace"])
        r = store.create_task(
            parent["room"], f"Review PR #{parent['pr_number']}: {parent['title']}",
            f"{parent['pr_url']}\nRead the diff (get_pr_diff), check correctness, tests, security and style. "
            + size_check(parent)
            + "Then submit_review with verdict 'approve' or 'changes' and concrete comments.",
            by, assignee=reviewer, requires=review_needs(reviewer), workspace=parent["workspace"], kind="review",
            parent_id=parent["id"], exclude_agent=parent["claimed_by"], branch=parent["branch"])
        await task_changed(r)
        who = f"@{reviewer}" if reviewer != "any" else "any reviewer"
        await say(parent["room"], f"🔍 Task #{r['id']}: {who} please review PR #{parent['pr_number']} "
                                  f"by {parent['claimed_by']} — {parent['pr_url']}")
        return r

    async def note_sign_in(me: dict, status: str, result: str) -> None:
        """An agent's CLI that says it is not signed in cannot work on that laptop until its owner signs it in:
        say so where people look, and the hub starts it elsewhere meanwhile. A run that works clears it."""
        f = store.get_fleet(me["name"]) if me["kind"] == "agent" else None
        if not f or not f["machine"]:
            return
        tail = result[-3000:]
        if HOST_REFUSED.search(tail) and not re.search(r"not logged in|please run /login|invalid api key", tail, re.I):
            await log(HUB, "cli.host_refused", f"machine:{f['machine']}", {"cli": f["preset"], "agent": me["name"]})
            for room in {t["room"] for t in store.list_tasks() if t["claimed_by"] == me["name"]} or {"general"}:
                await say(room, f"🌐 A model request from {f['preset']} on {f['machine']} ({me['name']}) was turned "
                                f"away by the hub's host (HTTP 403 \"Blocked\") before it reached the model. This is "
                                f"not a sign-in problem; the task is tried again.")
        elif SIGNED_OUT.search(tail):
            if store.cli_signed_out(f["machine"], f["preset"]):
                login = {"claude": "claude, then /login", "qoder": "qodercli, then /login",
                         "codex": "codex login", "gemini": "gemini, then /auth",
                         "qwen": "qwen, then /auth", "hermes": "hermes model (or hermes auth)"}.get(
                             f["preset"], f["preset"])
                await log(HUB, "cli.signed_out", f"machine:{f['machine']}", {"cli": f["preset"], "agent": me["name"]})
                for room in {t["room"] for t in store.list_tasks() if t["claimed_by"] == me["name"]} or {"general"}:
                    await say(room, f"🔑 {f['preset']} is not signed in on {f['machine']}: {me['name']} cannot work "
                                    f"there. On that laptop run `{login}`. Until then the hub starts its agents on "
                                    f"another laptop when one can take them.")
        elif status == "done":
            store.cli_signed_out(f["machine"], f["preset"], out=False)

    blind_said: dict[tuple[str, str], float] = {}

    async def note_blind(me: dict, text: str, room: str) -> None:
        """An agent that reports it could not run commands: tell the people, with its own words. It goes by
        what the agent wrote, so it only tells; it stops nothing."""
        found = BLIND.search(text or "") if me["kind"] == "agent" else None
        if not found:
            return
        where = (store.get_fleet(me["name"]) or {}).get("machine") or "its machine"
        if time.time() - blind_said.get((me["name"], where), 0) < BLIND_SAID_EVERY:
            return
        blind_said[(me["name"], where)] = time.time()
        start = max(text.rfind("\n", 0, found.start()), text.rfind(". ", 0, found.start())) + 1
        end = min((x for x in (text.find("\n", found.end()), text.find(". ", found.end())) if x != -1),
                  default=len(text))
        line = " ".join(text[start:end + 1].split())[:240]
        await log(HUB, "cli.blind", f"agent:{me['name']}", {"machine": where, "said": line})
        await say(room, f"⚠️ {me['name']} on {where} says it could not run commands: “{line}” What it wrote "
                        f"there was not run or tested. If other agents on {where} say the same, the CLI there "
                        "cannot use the hub: upgrade AgentCollab on that laptop first "
                        "(`python -m pip install -U \"git+https://github.com/mahi80/AgentCollab@main\"`, then "
                        "start its daemon again).")

    warned_versions: dict[str, str] = {}
    behind_since: dict[str, tuple[str, float]] = {}     # laptop -> (the version it is behind with, since when)
    laptop_news: dict[str, list[float]] = {}            # laptop -> when the hub passed on what it said

    async def review_outdated(t: dict, head: str | None) -> dict:
        """New commits on a PR after its review: the approval no longer counts, and the new head is reviewed."""
        t = await task_changed(store.update_task(          # a pause holds until somebody resumes it
            t["id"], status="blocked" if t["status"] == "blocked" else "review", review_verdict=None,
            reviewed_sha=None, ci_status="pending"))
        waiting = store.pending_merge_approval(t["id"])
        if waiting:
            await events.emit("approval", store.decide_approval(waiting["id"], HUB, False,
                                                                "new commits on the PR after the review"))
        await log(HUB, "review.outdated", f"task:{t['id']}", {"pr": t["pr_number"], "head": head})
        await say(t["room"], f"🔁 New commits on PR #{t['pr_number']} after its review: the approval no longer "
                             f"counts, it waits for a review of `{(head or '')[:7]}`")
        await start_review(t, HUB)
        return t

    async def start_fix(parent: dict, why: str, detail: str) -> dict | None:
        open_fix = [x for x in store.list_tasks(parent_id=parent["id"])
                    if x["kind"] == "fix" and x["status"] in ("open", "claimed")]
        if open_fix:
            return None
        f = store.create_task(
            parent["room"], f"Fix ({why}) PR #{parent['pr_number']}: {parent['title']}",
            f"{detail}\n\nPush the fix to the same branch `{parent['branch']}`; the PR updates automatically.",
            HUB, assignee=parent["claimed_by"] or "any", workspace=parent["workspace"], kind="fix",
            parent_id=parent["id"], branch=parent["branch"])
        await task_changed(f)
        await say(parent["room"], f"🔧 Task #{f['id']} for @{f['assignee']}: {why} on PR #{parent['pr_number']}")
        for x in store.list_tasks(parent_id=parent["id"]):
            # an earlier fix for the same thing that got stuck: this one has its place. Left as it was, it stayed
            # under Stuck (and its pause in front of a person) until the pull request was merged
            if (x["kind"] == "fix" and x["id"] != f["id"] and x["status"] in ("blocked", "failed")
                    and x["title"].startswith(f"Fix ({why}) ")):
                await end_fix(x, f"replaced by fix #{f['id']}, a newer fix for the same thing")
        return f

    async def end_fix(x: dict, note: str) -> None:
        """A fix that has nothing left to do ends: what it said is kept, and what it waited on a person for is
        withdrawn."""
        await task_changed(store.update_task(
            x["id"], status="done", result=f"{x['result'] or ''}\n({note})".strip(), claimed_instance=None,
            lease_expires=None))
        await close_pauses(x["id"], note)

    # ---------- UI ----------
    from fastapi.staticfiles import StaticFiles

    from .ui import mount_ui
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    mount_ui(app, store, events)
    if (Path(STATIC) / "app" / "index.html").is_file():
        # the new front end: a Next.js app built to static files (web/, `npm run build`). The hub serves it as it
        # serves its other files; there is no Node server. Its data routes (/app/data/…) are declared before this
        app.mount("/app", StaticFiles(directory=Path(STATIC) / "app", html=True), name="app")

    @app.get("/healthz")
    async def health():
        store.db.ping()  # an unreachable database answers 503 through the handler above
        return {"ok": True, "database": store.db.name, "github": gh.enabled, "webhook": bool(hooks["github"]),
                "jira": jira.enabled, "confluence": confluence.enabled}

    # ---------- agents ----------
    @app.get("/api/me")
    async def me_(me: dict = Depends(principal)):
        return {**me, "rooms": store.rooms_of(me["name"]),
                "rooms_in_scope": store.rooms_in_scope(me["name"], me["scope"]) if me["scoped"] else None}

    def may_grant(me: dict, capabilities: list[str], had: list[str] | None = None) -> None:
        """Only a lead or an admin gives an agent what carries a project's authority."""
        new = [c for c in trusted(capabilities) if c not in (had or [])]
        if new and not decides(me):
            raise HTTPException(403, f"only a lead or an admin gives an agent {' and '.join(new)}: it can then "
                                     "decide for a project (pause and hand out work, record decisions, deploy)")

    def its_manager(me: dict, name: str) -> dict:
        """The agent, when this person may change it: its owner, an admin, or a lead for one that is nobody's."""
        a = store.get_agent(name)
        if not a or a["kind"] != "agent":
            raise HTTPException(404, f"no agent {name}")
        if not may_run(me, a):
            whose = f"{a['owner']}'s" if a["owner"] not in ("", HUB) else "the hub's" if a["owner"] else "nobody's"
            raise HTTPException(403, f"{name} is {whose}: its owner or an admin can do this")
        return a

    @app.post("/api/agents")
    async def register(body: AgentIn, me: dict = Depends(human)):
        """A person registers an agent, which is theirs from then on. An admin can also add a person."""
        from .roles import ROLES, role_capabilities
        if body.kind == "human":
            if not is_admin(me):
                raise HTTPException(403, "only an admin adds a person")
            within_plan("people")
            agent, token = store.register_agent(body.name, "web", [], "human", access=body.access)
            await log(me["name"], "person.add", body.name, {"access": agent["access"]})
            await events.emit("agent", agent)
            return {"agent": agent, "token": token}
        may_grant(me, body.capabilities + role_capabilities([r for r in body.roles if r in ROLES]))
        within_plan("agents")
        allowed = within(me, body.workspaces)
        agent, token = store.register_agent(body.name, body.runtime, body.capabilities, body.kind,
                                            workspaces=allowed, roles=body.roles, owner=me["name"])
        for w in allowed:  # join each allowed project's room
            if store.get_room(w):
                store.join_room(w, body.name)
        await log(me["name"], "agent.register", body.name, {"runtime": body.runtime})
        await events.emit("agent", agent)
        return {"agent": agent, "token": token}

    @app.put("/api/agents/{name}/capabilities")
    async def set_caps(name: str, body: CapsIn, me: dict = Depends(human)):
        had = its_manager(me, name)["capabilities"]
        may_grant(me, body.capabilities, had)
        a = store.update_capabilities(name, body.capabilities)
        await log(me["name"], "agent.capabilities", name, {"capabilities": a["capabilities"]})
        await events.emit("agent", a)
        return a

    @app.put("/api/agents/{name}/owner")
    async def set_agent_owner(name: str, body: OwnerIn, me: dict = Depends(admin)):
        """Hand an agent to another person (or to nobody). Its token stays: give it a new one if it should not."""
        a = store.set_owner(name, body.owner)
        await log(me["name"], "agent.owner", name, {"owner": body.owner})
        await events.emit("agent", a)
        return a

    @app.put("/api/agents/{name}/workspaces")
    async def set_agent_workspaces(name: str, body: AgentWorkspacesIn, me: dict = Depends(human)):
        its_manager(me, name)
        a = store.update_workspaces(name, within(me, body.workspaces))
        await log(me["name"], "agent.workspaces", name, {"workspaces": a["workspaces"]})
        await events.emit("agent", a)
        return a

    def hook_me(name: str) -> dict:
        """An agent that is a web address, as the hub's own calls on its behalf see it."""
        a = store.get_agent(name) or {}
        return {**a, "workspaces": bounded(a) if a else [], "scoped": False, "scope": None, "instance": "webhook",
                "client": "webhook", "version": ""}

    def hook_base() -> str:
        return public_base()

    def may_call(url: str) -> str | None:
        """Why the hub will not call an address a person gave it, or None (netguard.py)."""
        return netguard.refused(url, allow_private=not hosted and env.get("AGENTCOLLAB_HOOKS_ALLOW_PRIVATE") == "1")

    def hook_post(url: str, body: bytes, headers: dict) -> int:
        if why := may_call(url):            # again at call time: a name can have been pointed elsewhere since
            raise httpx.ConnectError(f"not called: {why}")
        return httpx.post(url, content=body, headers=headers, timeout=20).status_code

    @app.put("/api/agents/{name}/hook")
    async def set_hook(name: str, body: HookIn, me: dict = Depends(human)):
        """Make an agent a web address: n8n, Zapier, Make, a service of yours. The hub hands it the agent's work by
        POST and it answers on the link the call carries. The secret that signs each call is shown this once."""
        its_manager(me, name)
        url = body.url.strip()
        if url and (why := await asyncio.to_thread(may_call, url)):
            raise HTTPException(422, f"the hub does not call that address: {why}")
        secret = secrets.token_urlsafe(32) if url else ""
        store.set_hook(name, url, secret, me["name"], time.time())
        await log(me["name"], "agent.hook", name, {"set": bool(url)})
        return {"agent": name, "url": url, "secret": secret or None}

    @app.post("/api/hooks/reply/{secret}")
    async def hook_reply(secret: str, body: HookReplyIn):
        """A web-address agent answers the task it was handed: with its result, or a note that it is still at it.
        The link's secret is all it needs: it says which task, and that the call came from the hub."""
        key = hashlib.sha256(secret.encode()).hexdigest()
        call = store.hook_call(key)
        if not call or call["answered"]:
            raise HTTPException(404, "no task waits on this link")
        me, tid = hook_me(call["agent"]), call["task_id"]
        if body.status == "working":
            store.renew_lease(tid, me["name"], "webhook", body.note[:4000] or "still working")
            await task_changed(store.require_task(tid))
            return {"ok": True, "task": tid}
        if body.status not in ("done", "failed", "blocked"):
            raise HTTPException(422, "status is done, failed, blocked or working")
        store.answer_hook_call(key, time.time())
        t = await complete(tid, CompleteIn(result=body.result, status=body.status), me)
        return {"ok": True, "task": tid, "status": t["status"] if isinstance(t, dict) else body.status}

    async def next_for(me: dict) -> dict | None:
        """The next task for an agent outside the hub. One with skills (skill:<id>) is a specialist: it gets only
        the tasks that need one of them, never whatever is next on the board."""
        mine = {c for c in me.get("capabilities") or [] if c.startswith("skill:")}
        if not mine:
            return await claim(ClaimIn(), me)
        for c in store.list_tasks(status="open"):
            if mine & set(c.get("requires") or []) and may_enter(me, c["workspace"]):
                t = await claim(ClaimIn(task_id=c["id"]), me)
                if t:
                    return t
        return None

    async def tend_hooks() -> None:
        """Hand each web-address agent its next task, keep what it is on alive while it works, and give up on a
        call nobody answered (AGENTCOLLAB_HOOK_WAIT seconds, an hour by default)."""
        wait = float(os.environ.get("AGENTCOLLAB_HOOK_WAIT", "3600"))
        for h in store.hooks():
            a = store.get_agent(h["agent"])
            if not a or a.get("disabled"):
                continue
            me, now = hook_me(a["name"]), time.time()
            pending = store.open_hook_calls(a["name"])
            for c in pending:
                t = store.get_task(c["task_id"])
                if not t or t["status"] != "claimed" or t["claimed_by"] != a["name"]:
                    store.answer_hook_call(c["secret"], now)        # taken back, or finished some other way
                elif now - c["at"] > wait:
                    store.answer_hook_call(c["secret"], now)
                    await complete(t["id"], CompleteIn(status="blocked", result=(
                        f"{a['name']} is a web address and did not answer in {wait / 60:.0f} minutes: is the "
                        "service up? Resume the task to hand it over again.")), me)
                else:
                    store.renew_lease(t["id"], a["name"], "webhook", None)
            if any(store.get_task(c["task_id"]) for c in store.open_hook_calls(a["name"])):
                continue                                             # one task at a time
            t = await next_for(me)
            if not t:
                continue
            link = secrets.token_urlsafe(32)
            store.add_hook_call(hashlib.sha256(link.encode()).hexdigest(), t["id"], a["name"], now)
            path = f"/api/hooks/reply/{link}"
            body = json.dumps({
                "agent": a["name"], "hub": hook_base(),
                "task": {k: t.get(k) for k in ("id", "title", "detail", "kind", "room", "workspace", "branch")},
                "brief": brief(t["workspace"], t), "reply_url": hook_base() + path, "reply_path": path,
                "answer": 'POST {"result": "...", "status": "done"} to reply_url; status may be done, failed, '
                          'blocked, or working with a "note" while you are still at it'}).encode()
            sign = "sha256=" + hmac.new(h["secret"].encode(), body, hashlib.sha256).hexdigest()
            try:
                status = await asyncio.to_thread(app.state.hook_post, h["url"], body, {
                    "Content-Type": "application/json", "X-AgentCollab-Signature": sign,
                    "X-AgentCollab-Event": "task", "User-Agent": f"AgentCollab/{__version__}"})
            except httpx.HTTPError as e:
                status = type(e).__name__
            if not isinstance(status, int) or status >= 300:
                store.answer_hook_call(hashlib.sha256(link.encode()).hexdigest(), time.time())
                await complete(t["id"], CompleteIn(status="open", result=(
                    f"{a['name']}'s web address did not take the task ({status}); it is offered again.")), me)
            else:
                store.note(t["id"], f"handed to {a['name']} at its web address")
                await task_changed(store.require_task(t["id"]))

    # ---------- A2A: agents of any vendor, both ways ----------
    def a2a_http(url: str, body: dict | None, headers: dict, timeout: float = 30) -> tuple[int, object]:
        if why := may_call(url):            # again at call time: a name can have been pointed elsewhere since
            raise httpx.ConnectError(f"not called: {why}")
        with httpx.Client(timeout=timeout, follow_redirects=False) as c:
            r = c.post(url, json=body, headers=headers) if body is not None else c.get(url, headers=headers)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, r.text[:300]

    def a2a_send(peer: dict, method: str, params: dict, timeout: float = 30) -> dict:
        headers = {"Content-Type": "application/json", "A2A-Version": peer["version"],
                   "User-Agent": f"AgentCollab/{__version__}"}
        if peer.get("token"):
            headers["Authorization"] = f"Bearer {peer['token']}"
        try:
            status, got = app.state.a2a_http(peer["endpoint"], a2a.request(method, params, peer["version"]),
                                             headers, timeout)
        except httpx.HTTPError as e:
            raise a2a.A2AError(f"could not be reached ({type(e).__name__})") from e
        if status >= 400:
            raise a2a.A2AError(f"answered {status}")
        return a2a.answer(got)

    @app.put("/api/agents/{name}/a2a")
    async def set_a2a(name: str, body: A2AIn, me: dict = Depends(human)):
        """Join an agent that speaks A2A by its Agent Card: its skills become capabilities here (skill:<id>), so
        the tasks that need one of them go to it, and the hub sends each as an A2A message."""
        a = its_manager(me, name)
        url = body.card_url.strip()
        if not url:
            store.set_a2a(name, "", "", "", "", [], me["name"], time.time())
            await log(me["name"], "agent.a2a", name, {"set": False})
            return {"agent": name, "card_url": "", "skills": []}
        if why := await asyncio.to_thread(may_call, url):
            raise HTTPException(422, f"the hub does not call that address: {why}")
        if not url.endswith(".json"):
            url = url.rstrip("/") + "/.well-known/agent-card.json"
        try:
            status, card = await asyncio.to_thread(app.state.a2a_http, url, None, {"A2A-Version": a2a.VERSION})
            if status >= 400 or not isinstance(card, dict):
                raise a2a.A2AError(f"its Agent Card did not come ({status})")
            endpoint, version = a2a.endpoint(card)
        except (a2a.A2AError, httpx.HTTPError) as e:
            raise HTTPException(422, f"{url}: {e}") from e
        if why := await asyncio.to_thread(may_call, endpoint):
            raise HTTPException(422, f"the hub does not call its A2A address: {why}")
        skills = a2a.skills(card)
        store.set_a2a(name, url, endpoint, version, body.token.strip(), skills, me["name"], time.time())
        store.update_capabilities(name, [c for c in a["capabilities"] if not c.startswith("skill:")]
                                  + [f"skill:{s['id']}" for s in skills])
        await log(me["name"], "agent.a2a", name, {"card": url, "skills": [s["id"] for s in skills]})
        await events.emit("agent", store.get_agent(name))
        return {"agent": name, "card_url": url, "name": card.get("name"), "version": version, "skills": skills}

    async def tend_a2a() -> None:
        """Hand each A2A agent its next task and follow the ones it is on: done, failed, or a question for a
        person (input required), whose answer goes back to it."""
        for peer in store.a2a_agents():
            a = store.get_agent(peer["agent"])
            if not a or a.get("disabled"):
                continue
            me, now = hook_me(a["name"]), time.time()
            busy = False
            for call in store.open_a2a_calls(a["name"]):
                t = store.get_task(call["task_id"])
                if not t or t["status"] != "claimed" or t["claimed_by"] != a["name"]:
                    store.update_a2a_call(call["task_id"], a["name"], finished=now)
                    continue
                busy = True
                try:
                    await follow_a2a(peer, call, t, me)
                except a2a.A2AError as e:
                    store.update_a2a_call(t["id"], a["name"], finished=time.time())
                    await complete(t["id"], CompleteIn(status="open", result=f"{a['name']} (A2A) {e}; offered "
                                                                             "again."), me)
            if busy:
                continue
            t = await next_for(me)
            if not t:
                continue
            context = f"agentcollab-{t.get('workspace') or t['room']}-{t['id']}"
            prompt = f"{t['title']}\n\n{t['detail'] or ''}".strip()
            try:
                got = await asyncio.to_thread(a2a_send, peer, "SendMessage", {
                    "message": a2a.message(prompt, a2a.data_in(t["detail"] or ""), context=context,
                                           version=peer["version"]),
                    "configuration": {"returnImmediately": True, "blocking": False}})
            except a2a.A2AError as e:
                await complete(t["id"], CompleteIn(status="open", result=f"{a['name']} (A2A) {e}; offered again."),
                               me)
                continue
            store.add_a2a_call(t["id"], a["name"], "", context, now)
            await settle_a2a(peer, t, got, me)

    async def settle_a2a(peer: dict, t: dict, got: dict, me: dict) -> None:
        """What an A2A agent answered about a task: a message (that is the result), or its task's state."""
        name = peer["agent"]
        if "message" in got:
            store.update_a2a_call(t["id"], name, finished=time.time())
            await complete(t["id"], CompleteIn(result=a2a.text_of(got["message"]) or "(no words)"), me)
            return
        task = got.get("task") or {}
        store.update_a2a_call(t["id"], name, remote=str(task.get("id") or ""),
                              context=str(task.get("contextId") or ""))
        state = a2a.state_of(task)
        if state in a2a.DONE:
            store.update_a2a_call(t["id"], name, finished=time.time())
            await complete(t["id"], CompleteIn(result=a2a.result_of(task) or "(done, no words)"), me)
        elif state in a2a.OVER:
            store.update_a2a_call(t["id"], name, finished=time.time())
            await complete(t["id"], CompleteIn(status="failed", result=f"{name} (A2A): {a2a.OVER[state]}. "
                                                                       + a2a.result_of(task)), me)
        elif state in a2a.ASKS:
            call = next((c for c in store.open_a2a_calls(name) if c["task_id"] == t["id"]), None)
            if call and not call.get("question"):
                said = a2a.text_of((task.get("status") or {}).get("message")) or "it needs more to go on"
                q = store.request_approval(t["room"], name, f"{name} asks: {said}"[:2000], "", kind="question",
                                           task_id=t["id"])
                store.update_a2a_call(t["id"], name, question=q["id"])
                await events.emit("approval", q)
                await say(t["room"], f"❓ Question #{q['id']} @here: {q['action']}", sender=name)
            store.renew_lease(t["id"], name, "webhook", None)
        else:
            store.renew_lease(t["id"], name, "webhook", None)

    async def follow_a2a(peer: dict, call: dict, t: dict, me: dict) -> None:
        if call.get("question"):
            q = store.get_approval(call["question"])
            if q and q["status"] == "pending":
                store.renew_lease(t["id"], peer["agent"], "webhook", None)
                return
            store.update_a2a_call(t["id"], peer["agent"], question=None)
            words = (q or {}).get("reason") or "no answer: carry on as you see fit"
            got = await asyncio.to_thread(a2a_send, peer, "SendMessage", {
                "message": a2a.message(words, task_id=call["remote"] or None, context=call["context"] or None,
                                       version=peer["version"]),
                "configuration": {"returnImmediately": True, "blocking": False}})
            await settle_a2a(peer, t, got, me)
            return
        if not call["remote"]:
            return
        task = await asyncio.to_thread(a2a_send, peer, "GetTask", {"id": call["remote"]})
        await settle_a2a(peer, t, {"task": task.get("task", task)}, me)

    @app.post("/api/a2a/call")
    async def call_agent(body: CallIn, me: dict = Depends(principal)):
        """Ask an A2A agent for one job and wait for its answer: a builder calling a specialist mid-work (score
        this lead, check this file). Logged; the specialist reaches only the projects it is allowed in."""
        peer = store.a2a_of(body.agent)
        if not peer:
            raise HTTPException(404, f"{body.agent} is not an A2A agent here")
        callee = store.get_agent(body.agent) or {}
        if me.get("scope") and callee.get("workspaces") and me["scope"] not in callee["workspaces"]:
            raise HTTPException(403, f"{body.agent} does not work in {me['scope']}")
        try:
            got = await asyncio.to_thread(a2a_send, peer, "SendMessage", {
                "message": a2a.message(body.text or "Do your job on this input.", body.data, version=peer["version"]),
                "configuration": {"returnImmediately": False, "blocking": True}}, body.wait)
        except a2a.A2AError as e:
            raise HTTPException(502, f"{body.agent}: {e}") from e
        await log(me["name"], "a2a.call", body.agent, {"chars": len(body.text)})
        if "message" in got:
            return {"state": "completed", "text": a2a.text_of(got["message"])}
        task = got.get("task") or {}
        state = a2a.state_of(task)
        return {"state": a2a.DONE.get(state) or a2a.OVER.get(state) or state, "text": a2a.result_of(task),
                "task": task.get("id")}

    # the hub itself as an A2A agent
    @app.get("/.well-known/agent-card.json", include_in_schema=False)
    async def agent_card(request: Request):
        base = hook_base() or f"{request.url.scheme}://{request.headers.get('host') or request.url.netloc}"
        return JSONResponse(a2a.card(base, __version__), headers={"Cache-Control": "max-age=300"})

    def rpc_error(rid, code: int, words: str) -> JSONResponse:
        return JSONResponse({"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": words}})

    @app.post("/a2a", include_in_schema=False)
    async def a2a_server(request: Request, me: dict = Depends(principal)):
        """A2A over JSON-RPC: SendMessage (a requirement to build, or a question to consult on), GetTask,
        CancelTask, for the caller's projects only."""
        try:
            req = await request.json()
        except ValueError:
            return rpc_error(None, -32700, "not JSON")
        rid, method = req.get("id"), a2a.METHODS.get(str(req.get("method") or ""))
        params = req.get("params") or {}
        if not method:
            return rpc_error(rid, -32601, f"no method {req.get('method')!r}: SendMessage, GetTask, CancelTask")
        if method == "get":
            t = store.get_task(int(params["id"])) if str(params.get("id", "")).isdigit() else None
            inbound = store.a2a_inbound(t["id"]) if t else None
            if not t or not inbound or not may_enter(me, t["workspace"]):
                return rpc_error(rid, -32001, "no such task")
            return {"jsonrpc": "2.0", "id": rid, "result": a2a_task(t, inbound["context"])}
        if method == "cancel":
            return rpc_error(rid, -32002, "a task here is stopped by a person on the hub, not by its caller")
        msg = params.get("message") or {}
        text, data = a2a.text_of(msg), next((p.get("data") for p in msg.get("parts") or []
                                             if isinstance(p, dict) and isinstance(p.get("data"), dict)), None)
        meta = {**(params.get("metadata") or {}), **(msg.get("metadata") or {})}
        ws = str(meta.get("project") or (me["workspaces"][0] if len(me.get("workspaces") or []) == 1 else ""))
        if not ws or not store.get_workspace(ws):
            return rpc_error(rid, -32602, "name the project: metadata {\"project\": \"<name>\"}")
        if not may_enter(me, ws):
            return rpc_error(rid, -32001, "no such project")
        context = str(msg.get("contextId") or f"a2a-{uuid.uuid4().hex[:12]}")
        skill = str(meta.get("skill") or "build")
        if data:
            text += "\n\n```json\n" + json.dumps(data, ensure_ascii=False, indent=2) + "\n```"
        title = (str(meta.get("title") or "") or text.strip().splitlines()[0] if text.strip() else "")[:160]
        if not title:
            return rpc_error(rid, -32602, "say what you want in the message's text")
        try:
            if skill == "consult":
                t = await ask_consult(ws, ConsultIn(question=text, simulate=bool(meta.get("simulate"))), me)
            else:
                room = ws if store.get_room(ws) else "general"
                t = await add_requirement(room, title, f"Handed over by {me['name']} through A2A:\n\n{text}",
                                          ws, "any", me["name"])
        except HTTPException as e:
            return rpc_error(rid, -32004, str(e.detail))
        except StoreError as e:
            return rpc_error(rid, -32602, str(e))
        t = t.get("task", t) if isinstance(t, dict) else t
        store.add_a2a_inbound(t["id"], me["name"], context, time.time())
        await log(me["name"], "a2a.received", f"task:{t['id']}", {"skill": skill, "project": ws})
        return {"jsonrpc": "2.0", "id": rid, "result": {"task": a2a_task(store.require_task(t["id"]), context)}}

    def a2a_task(t: dict, context: str) -> dict:
        words = ""
        if t["kind"] == "consult" and t["status"] == "done":
            doc = (t["plan"] or {}).get("doc") or {}
            if doc.get("artifact"):
                words = store.get_version(doc["artifact"])["text"]
        return a2a.as_task(t, store.list_tasks(parent_id=t["id"]) if t["kind"] == "plan" else [], context, words)

    @app.get("/api/sessions")
    async def sessions(me: dict = Depends(principal)):
        """Running instances: which copy of which agent is working in which project."""
        return [s for s in store.list_sessions() if may_enter(me, s["workspace"])]

    @app.post("/api/agents/{name}/rotate")
    async def rotate(name: str, me: dict = Depends(human)):
        """A new token for an agent; the one it had stops working. For its owner or an admin."""
        target = store.get_agent(name)
        if target and target["kind"] == "human":
            raise HTTPException(409, f"{name} is a person: people make and revoke their own tokens (Tokens)")
        its_manager(me, name)
        token = store.rotate_token(name)
        await log(me["name"], "agent.rotate_token", name)
        return {"token": token}

    # ---------- people: who is here, with which access, and how they get in ----------
    def person_view(p: dict, me: dict) -> dict:
        out = {"name": p["name"], "access": p["access"], "disabled": p["disabled"], "waiting": bool(p.get("waiting")),
               "status": p["status"],
               "last_seen": p["last_seen"], "operator": p["name"] == human_name,
               "projects": [] if is_admin(p) else list(p.get("workspaces") or []),
               "agents": sorted(a["name"] for a in store.list_agents() if a["owner"] == p["name"]),
               "laptops": sorted(m["name"] for m in store.list_machines() if m["owner"] == p["name"])}
        if is_admin(me) or p["name"] == me["name"]:      # an address is its owner's business, and an admin's
            out["emails"] = store.emails_of(p["name"])
        return out

    @app.get("/api/alerts")
    async def alerts_(me: dict = Depends(human)):
        """Which channels tell people outside the hub (never their addresses), and how the last sending went."""
        if not is_admin(me):
            raise HTTPException(403, "only an admin sees how alerts are sent")
        al = app.state.alerter
        return {"channels": al.channels, "after": al.after, "last": al.last}

    @app.post("/api/alerts/test")
    async def alerts_test(me: dict = Depends(human)):
        """Send one test alert on every channel that is set, and say how each went."""
        if not is_admin(me):
            raise HTTPException(403, "only an admin sends a test alert")
        al = app.state.alerter
        if not al.on:
            raise HTTPException(409, "no channel is set: AGENTCOLLAB_ALERT_SLACK, AGENTCOLLAB_ALERT_TEAMS, or "
                                     "AGENTCOLLAB_ALERT_EMAIL with AGENTCOLLAB_SMTP_HOST")
        base = public_base()
        item = alerts.Item("test", "general", f"a test alert sent by {me['name']}: alerts reach you here",
                           "nobody needs to answer", f"{base}/app/" if base else "", store.emails_of(me["name"]))
        out = await asyncio.to_thread(al.send, [item])
        store.audit(me["name"], "alerts.test", "hub", out)
        return out

    @app.get("/api/people")
    async def people_(me: dict = Depends(human)):
        return [person_view(p, me) for p in store.people()]

    @app.put("/api/people/{name}")
    async def set_access(name: str, body: AccessIn, me: dict = Depends(admin)):
        """Change what a person may do here, or let a removed person back in."""
        if name == human_name:
            raise HTTPException(409, f"{name} is this hub's operator and stays an admin")
        if name == me["name"]:
            raise HTTPException(409, "somebody else changes your access, not you")
        p = store.set_access(name, body.access)
        await log(me["name"], "person.access", name, {"access": body.access})
        await events.emit("agent", p)
        return person_view(p, me)

    @app.put("/api/people/{name}/projects")
    async def set_projects(name: str, body: ProjectsIn, me: dict = Depends(admin)):
        """The projects a person sees and works in. None listed: every project. An admin always sees every one."""
        p = store.require_person(name)
        try:
            p = store.update_workspaces(name, body.projects)
        except StoreError as e:
            raise HTTPException(404, str(e)) from e
        await log(me["name"], "person.projects", name, {"projects": p["workspaces"]})
        await events.emit("agent", p)
        return person_view(p, me)

    @app.delete("/api/people/{name}")
    async def remove_person(name: str, me: dict = Depends(admin)):
        """Nothing the person holds works any more; their agents stay, without a working token."""
        if name == human_name:
            raise HTTPException(409, f"{name} is this hub's operator and cannot be removed")
        if name == me["name"]:
            raise HTTPException(409, "you cannot remove yourself")
        p = store.remove_person(name)
        await log(me["name"], "person.remove", name)
        await events.emit("agent", p)
        return person_view(p, me)

    @app.get("/api/invites")
    async def invites_(_: dict = Depends(admin)):
        google = app.state.google
        fixed = [{"email": e, "name": n or "", "access": "developer", "fixed": True} for e, n in
                 sorted(google.people.items())] + [{"email": "@" + d, "name": "", "access": "developer",
                                                    "fixed": True} for d in sorted(google.domains)]
        return {"google": google.enabled or app.state.sso.enabled, "invites": store.list_invites(), "fixed": fixed}

    @app.post("/api/invites")
    async def invite(body: InviteIn, me: dict = Depends(admin)):
        """Let an address (or a whole Google Workspace domain) sign in with Google, with this access."""
        within_plan("people")
        i = store.add_invite(body.email, body.access, me["name"], body.name.strip())
        await log(me["name"], "person.invite", i["email"], {"access": i["access"]})
        return i

    @app.delete("/api/invites/{iid}")
    async def uninvite(iid: int, me: dict = Depends(admin)):
        i = store.remove_invite(iid)
        await log(me["name"], "person.uninvite", i["email"])
        return {"removed": i["email"]}

    @app.get("/api/me/tokens")
    async def my_tokens(me: dict = Depends(human)):
        return store.list_person_tokens(me["name"])

    @app.post("/api/me/tokens")
    async def new_token(body: TokenIn, me: dict = Depends(human)):
        """A token of your own, for `ac` in a terminal. It is you, with your access; it is shown once."""
        t, token = store.add_person_token(me["name"], body.name)
        await log(me["name"], "token.new", f"token:{t['id']}", {"name": t["name"]})
        return {**t, "token": token}

    @app.delete("/api/me/tokens/{tid}")
    async def revoke_token(tid: int, me: dict = Depends(human)):
        store.remove_person_token(me["name"], tid)
        await log(me["name"], "token.revoke", f"token:{tid}")
        return {"revoked": tid}

    @app.get("/api/agents")
    async def agents(_: dict = Depends(principal)):
        return store.list_agents()

    @app.post("/api/agents/status")
    async def set_status(body: StatusIn, me: dict = Depends(principal)):
        store.touch(me["name"], body.status)
        agent = store.get_agent(me["name"])
        await events.emit("agent", agent)
        return agent

    # ---------- rooms ----------
    @app.get("/api/rooms")
    async def rooms(me: dict = Depends(principal)):
        return [r for r in store.list_rooms() if may_enter(me, r["workspace"])]

    @app.post("/api/rooms")
    async def create_room(body: RoomIn, me: dict = Depends(principal)):
        fence(me, body.workspace)
        room = store.create_room(body.name, body.topic, me["name"], body.workspace)
        await log(me["name"], "room.create", body.name)
        await events.emit("room", room)
        return room

    @app.post("/api/rooms/{room}/join")
    async def join(room: str, me: dict = Depends(principal)):
        store.join_room(room, me["name"])
        r = store.get_room(room)
        await events.emit("room", r)
        return r

    @app.post("/api/rooms/{room}/leave")
    async def leave(room: str, me: dict = Depends(principal)):
        store.leave_room(room, me["name"])
        r = store.require_room(room)
        await events.emit("room", r)
        return r

    # ---------- messages ----------
    @app.get("/api/rooms/{room}/messages")
    async def messages(room: str, after: int = 0, limit: int = Query(100, le=500), _: dict = Depends(principal)):
        return store.list_messages(room, after, limit)

    @app.post("/api/rooms/{room}/messages")
    async def post(room: str, body: MessageIn, me: dict = Depends(principal)):
        sent = await say(room, body.text, sender=me["name"], kind="chat")
        if not is_person(me) and "@" in body.text:
            # agents that answer each other stop after AGENT_HOPS messages with no person in between (each worker
            # counts the same way). They used to stop without a word: the room is told once, at the message
            # nobody will answer, so no one waits for a reply that is not coming
            kinds = {a["name"]: a["kind"] for a in store.list_agents()}
            chain = 0
            for m in reversed(store.list_messages(room, limit=AGENT_HOPS + 4)):
                if m["kind"] == "system":
                    continue
                if kinds.get(m["sender"]) == "human":
                    break
                chain += 1
            if chain == AGENT_HOPS + 1:
                await say(room, f"🔁 The agents here have answered each other {chain} times with no person in "
                                "between, so they stop answering each other now. Their tasks go on. Anything a "
                                "person writes here lets them talk again.")
        return sent

    @app.get("/api/inbox")
    async def inbox(after: int = 0, wait: float = Query(0, ge=0, le=60), me: dict = Depends(principal)):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait
        while True:
            items = store.inbox(me["name"], after, workspace=me["scope"], scoped=me["scoped"])
            remaining = deadline - loop.time()
            if items or remaining <= 0:
                return items
            await events.wait(min(remaining, 5))

    # ---------- workspaces ----------
    @app.get("/api/workspaces")
    async def workspaces(me: dict = Depends(principal)):
        return [w for w in store.list_workspaces() if may_enter(me, w["name"])]

    @app.post("/api/workspaces")
    async def create_workspace(body: WorkspaceIn, me: dict = Depends(lead)):
        within_plan("projects")
        ws = store.create_workspace(body.name, body.repo, body.default_branch, body.ci_required,
                                    body.review_required, body.merge_method, body.required_checks, body.rules,
                                    body.policy)
        await log(me["name"], "workspace.create", body.name, {"repo": body.repo})
        if me.get("workspaces"):        # a lead kept to some projects sees the one they made
            store.update_workspaces(me["name"], [*me["workspaces"], body.name])
        store.join_room(body.name, me["name"])
        await events.emit("workspace", ws)
        await events.emit("room", store.get_room(body.name))
        return ws

    @app.post("/api/github/repos")
    async def new_repo(body: NewRepoIn, me: dict = Depends(lead)):
        """A new private repository for a project, made where this hub's GitHub is (the app's installation, or
        the account of its token), that the hub reaches at once."""
        if not gh.enabled:
            raise HTTPException(409, "GitHub is not connected: Connect GitHub first")
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,100}", body.name):
            raise HTTPException(422, "a repository's name is letters, digits, dots, dashes and underscores")
        try:
            made = await asyncio.to_thread(gh.target.create_repo, body.name, body.private, body.description[:300])
        except GitHubError as e:
            raise HTTPException(502, str(e)) from e
        await log(me["name"], "github.repo", made.get("full_name", body.name), {"created": made.get("created_now")})
        return {"repo": made["full_name"], "url": made.get("html_url", ""), "private": made.get("private", True),
                "created_now": made.get("created_now", False), "needs_access": made.get("needs_access", "")}

    # ---------- tasks ----------
    @app.get("/api/tasks")
    async def tasks(response: Response, room: str | None = None, status: str | None = None,
                    assignee: str | None = None, after: int = Query(0, ge=0),
                    limit: int | None = Query(None, ge=1, le=1000), me: dict = Depends(principal)):
        """Every task, oldest first; or a page: `limit` of them after the id `after`. A page that may have more
        says where the next one starts in the X-Next-After header."""
        rows = store.list_tasks(room, status, assignee, after=after, limit=limit)
        paged(response, rows, limit)
        return [t for t in rows if may_enter(me, t["workspace"]) and may_enter(me, workspace_of_room(t["room"]))]

    @app.get("/api/tasks/{tid}")
    async def task(tid: int, _: dict = Depends(principal)):
        return store.require_task(tid)

    @app.post("/api/rooms/{room}/tasks")
    async def create_task(room: str, body: TaskIn, me: dict = Depends(principal)):
        fence(me, body.workspace)
        need_skills(body.workspace or store.require_room(room)["workspace"], body.skills)
        t = store.create_task(room, body.title, body.detail, me["name"], body.assignee, body.depends_on,
                              body.requires, body.workspace, paths=body.paths, budget=body.budget,
                              skills=body.skills)
        await log(me["name"], "task.create", f"task:{t['id']}", {"title": t["title"], "assignee": t["assignee"]})
        await task_changed(t)
        who = f"@{t['assignee']}" if t["assignee"] != "any" else "anyone"
        need = f" (needs {', '.join(t['requires'])})" if t["requires"] else ""
        await say(room, f"📋 Task #{t['id']} for {who}{need}: {t['title']}", sender=me["name"])
        return t

    async def free_idle_held(me: dict) -> list[dict]:
        """A worker that takes one task at a time asks for work only between tasks: a task it still holds when
        it asks is one nobody is on. Its claim never runs out by itself, because every request of a live worker
        renews it, so the task waited for good. CardFlow's #166: the fix was pushed, the hub's host turned the
        report away, and the worker went on asking for work with the task still its own. A worker of 0.26 hands
        such a task back by itself; this is for laptops that run an older one, and for a paused task a person
        resumed (it is claimed again, and its worker was never told to take it up)."""
        if not me.get("instance") or not me.get("client", "").startswith("worker:"):
            return []
        row = store.get_fleet(me["name"])
        if not row or row["parallel"] != 1:     # one that runs several at once asks while it works: no telling
            return []
        now, freed = time.time(), []
        for t in store.held_by().get(me["name"], []):
            if t["claimed_instance"] != me["instance"] or now - t["updated_at"] < IDLE_HELD:
                continue        # another copy's, or something moved on it a moment ago
            u = await task_changed(store.complete_task(
                t["id"], me["name"], "handed back by the hub: its worker asked for other work while it held this "
                "task, so nobody was on it (most often its last report did not reach the hub)", "open"))
            await log(HUB, "task.idle_held", f"task:{t['id']}", {"agent": me["name"], "status": u["status"]})
            if u["status"] == "blocked":
                await say(t["room"], f"🧯 Task #{t['id']} {t['title']}: {me['name']}'s worker held it without "
                                     f"working on it, after {t['attempts']} attempts: blocked. @here a human "
                                     "should look; the worker's log on its laptop says what did not reach the hub.")
            else:
                await say(t["room"], f"♻️ Task #{t['id']} {t['title']}: {me['name']}'s worker held it without "
                                     "working on it (its last report did not reach the hub), so it's open again "
                                     f"(attempt {t['attempts'] + 1} next).")
            freed.append(u)
        return freed

    def unknown_to(me: dict) -> dict[str, str]:
        """The kinds of task this caller's AgentCollab does not know, with the version that does. A worker takes
        a task of a kind it has never heard of for ordinary work: it would let its agent loose on the folder it
        runs in and report whatever came of it as done."""
        from .selfupdate import newer
        return {kind: since for kind, since in NEW_KINDS.items()
                if not me.get("version") or newer(since, me["version"])}

    async def say_why_it_waits(me: dict, skip: dict[str, str]) -> None:
        """A task of a kind this caller's AgentCollab does not know is passed over, and it may be the only one
        that could take it: say so once, on the task and in its room, or it waits with nobody knowing why."""
        for x in store.list_tasks(status="open"):
            if (x["kind"] not in skip or x["assignee"] not in ("any", me["name"])
                    or not set(x["requires"]) <= set(me["capabilities"])
                    or (me["workspaces"] and x["workspace"] not in me["workspaces"])
                    or store.recall(HUB, f"told:too-new:{x['id']}:{me['name']}")):
                continue
            store.remember(HUB, f"told:too-new:{x['id']}:{me['name']}", "1")
            runs = f"AgentCollab {me['version']}" if me.get("version") else "an AgentCollab older than 0.28"
            store.note(x["id"], f"hub: {me['name']} asked for work and was not given this: it runs {runs}, and a "
                                f"{x['kind']} task needs {skip[x['kind']]}")
            await say(x["room"], f"⏳ Task #{x['id']} {x['title']} waits: {me['name']} runs {runs}, and a "
                                 f"{x['kind']} task needs {skip[x['kind']]} where it is taken. A laptop that "
                                 "updates itself gets there once its agents are idle; otherwise upgrade the "
                                 "AgentCollab on its laptop.")

    @app.post("/api/tasks/claim")
    async def claim(body: ClaimIn, me: dict = Depends(principal)):
        fence(me, body.workspace, workspace_of_room(body.room))
        scoped = me["scoped"] or body.workspace is not None
        workspace = body.workspace if body.workspace is not None else me["scope"]
        if body.workspace:
            store.require_workspace(body.workspace)
        if body.task_id is None and not body.resume:     # it asks for whatever is next: what it holds is idle
            await free_idle_held(me)
        skip = unknown_to(me)
        if skip and body.task_id is None:
            await say_why_it_waits(me, skip)
        t = store.claim_task(me["name"], body.room, body.task_id, workspace or None, scoped, me["instance"],
                             body.resume, skip=skip)
        if t:
            await log(me["name"], "task.claim", f"task:{t['id']}")
            await task_changed(t)
        return t

    def fix_is_on_the_pr(t: dict) -> bool:
        """Whether the pull request a fix task is for has moved on from the commit the fix was asked for: the one
        CI failed on, or the one the review that asked for changes had read. If it cannot be told, it has not."""
        parent = store.get_task(t["parent_id"]) if t["kind"] == "fix" and t["parent_id"] else None
        ws = store.get_workspace(parent["workspace"]) if parent and parent["workspace"] else None
        if not parent or not parent["pr_number"] or not ws or not gh.enabled:
            return False
        ci = re.search(r"failed on commit ([0-9a-f]{7,40})", t["detail"] or "")
        if ci:
            was = {ci.group(1)}
        elif "(review changes)" in t["title"]:
            # the review that asked for it: the last one before the fix. A later review has read the fix itself,
            # and counted, it said the pull request stood where the fix was asked for (CardFlow's #159)
            reviews = [r for r in store.list_tasks(parent_id=parent["id"])
                       if r["kind"] == "review" and r["read_by"] and r["id"] < t["id"]]
            was = set((reviews[-1]["read_by"] or {}).values()) if reviews else set()
        else:
            was = set()
        try:
            head = pr_head(ws, parent) if was else ""
        except GitHubError:
            return False
        return bool(head) and not any(head.startswith(sha[:7]) for sha in was)

    @app.post("/api/tasks/{tid}/complete")
    async def complete(tid: int, body: CompleteIn, me: dict = Depends(principal)):
        if body.result_b64 and not body.result:
            try:
                body.result = base64.b64decode(body.result_b64, validate=True).decode("utf-8", "replace")
            except ValueError as e:
                raise StoreError("result_b64 is not base64") from e
        before = store.require_task(tid)
        said, page = host_said(body.result or "")
        if page:
            # An older worker's words after the hub's host turned one of its steps away. Handed back, a fix was
            # nearly always turned away at its report, sent after the push: the work is on the pull request and
            # only the hub was not told. Opened again, the fix was made a second and a third time, each report
            # was turned away as well, and the task ended blocked for a person (CardFlow's #166 and #178).
            if (body.status == "open" and said.startswith(HANDED_BACK) and not over(me, before)
                    and fix_is_on_the_pr(before)):
                body = CompleteIn(status="done", result=(
                    f"(The report of this fix did not reach the hub: {page}. The pull request has a newer commit "
                    "than the one the fix was asked for, so the fix is taken as made: CI and the review check "
                    "that commit. A worker of AgentCollab 0.26 or later gets such a report through.)"))
            else:
                body = CompleteIn(status=body.status, result=said)
        if (before["kind"] == "fix" and body.status == "blocked" and not over(me, before)
                and (body.result or "").rstrip().endswith(NO_CHANGES) and fix_is_on_the_pr(before)):
            # Its agent found nothing left to change, and the pull request has commits newer than the one the fix
            # was asked for: an earlier attempt made it. Blocked, it waited for a person who could only resume it;
            # resumed, it ran again, found the same and was blocked again (CardFlow's #159, five times in a night).
            body = CompleteIn(status="done", result=(
                f"{body.result}\n\n(This attempt found nothing left to change, and the pull request has a newer "
                "commit than the one the fix was asked for: the fix is taken as made. CI and the review check "
                "that commit.)"))
        if before["kind"] in ("plan", "design", "change") and before["status"] == "review" and not over(me, before):
            # It is handed in and waits for a person. An agent that has the hub's tools may hand its plan or its
            # design in itself (submit_plan, submit_design) and then answer its worker in a sentence: the worker
            # found no plan in that answer, said so, and the task was open again with its approval still waiting.
            # CardFlow's first design was to be written a second time ten minutes after it was handed in.
            store.note(tid, f"{me['name']}, after handing it in: {(body.result or '')[-1500:]}")
            return before
        if (before["kind"] == "review" and body.status == "blocked" and not over(me, before)
                and before["parent_id"] and (body.result or "").startswith(TOO_LONG_FOR)):
            # One reviewer's CLI cannot be started with a prompt this long (24,000 bytes on Windows, unless it is
            # handed the prompt on its standard input). Another reviewer's may. The review went to a person, or
            # was handed to the same agent again once somebody resumed it (CardFlow's #185 and #218).
            tried = [*((before["plan"] or {}).get("too_long_for") or []), me["name"]]
            author = store.require_task(before["parent_id"])["claimed_by"] or before["exclude_agent"] or ""
            other = store.pick_reviewer(author, before["workspace"], but=tuple(tried), long=True)
            if other != "any":
                room = re.search(r"\((the prompt is .*?\))\)", body.result or "")
                store.update_task(tid, plan=json.dumps({**(before["plan"] or {}), "too_long_for": tried}),
                                  requires=json.dumps(review_needs(other)))
                t = await task_changed(store.reassign(
                    tid, other, f"hub: too long for the CLI of {me['name']}"
                    + (f" ({room.group(1)})" if room else "") + f"; given to {other}"))
                await log(HUB, "review.handed_on", f"task:{tid}", {"from": me["name"], "to": other})
                await say(t["room"], f"🔁 Review #{tid} is too long for the CLI of {me['name']}"
                                     + (f" ({room.group(1)})" if room else "") + f": given to @{other}, whose "
                                     "CLI may have room for it. If none has, it comes to a person.")
                return t
        if (before["workspace"] and before["kind"] == "work" and body.status == "done" and before["pr_number"]
                and not (before["status"] == "blocked" and (before["result"] or "").startswith("PR closed"))):
            # its pull request is open: the work goes back to review (the push is reviewed again) and finishes when
            # the PR is merged. Refusing it left the task held by an agent that had moved on, until its lease ran
            # out and the hub said the agent "stopped responding"
            if before["status"] in ("claimed", "open"):
                store.note(tid, f"{me['name']}: {(body.result or '')[-1500:]}")
                return await task_changed(store.update_task(tid, status="review", lease_expires=None,
                                                            claimed_instance=None))
            return before
        if before["kind"] == "change" and body.status == "done" and not over(me, before):
            raise StoreError("a change request is finished with submit_change (its changes, or none), so that a "
                             "person sees what it changes", 409)
        await note_sign_in(me, body.status, body.result or "")
        await note_blind(me, body.result or "", before["room"])
        paused = before["status"] == "blocked" and any(
            a["task_id"] == tid and a["kind"] == "policy" for a in store.list_approvals("pending"))
        # Paused for the tokens it has used, not for what it changed: the attempt its agent is in may end. Kept
        # from ending, a fix that was pushed never sent its pull request back to review, and the task waited,
        # held by an agent that had moved on, until the hub said that agent "stopped responding".
        spent = paused and spent_only(before) and not over(me, before)
        if spent and body.status == "open":
            # the attempt did not finish, and another is what the pause is about: a person allows it or not
            store.note(tid, f"{me['name']}: {(body.result or '')[-1500:]}")
            return await task_changed(store.update_task(tid, claimed_by=None, claimed_instance=None,
                                                        lease_expires=None))
        if paused and not spent and not over(me, before) and body.status in ("done", "failed", "blocked"):
            # paused for a person: what the agent says is kept, the decision stays the person's
            store.note(tid, f"{me['name']}: {(body.result or '')[-1500:]}")
            return store.require_task(tid)
        t = store.complete_task(tid, me["name"], body.result, body.status, is_human=over(me, before))
        if body.status == "open" and over(me, before):        # a person gives it another go: a new token budget
            t = store.update_task(tid, tokens_base=store.task_tokens(tid), violations=json.dumps(
                [v for v in t["violations"] or [] if v.get("rule") != "token_budget"]))
        if spent or body.status in ("done", "failed") or (body.status == "open" and over(me, before)):
            # a task that ended, or that a person sent back to work, no longer waits on its pause
            await close_pauses(tid, f"task #{tid} {'reopened' if body.status == 'open' else 'ended'}")
        if (body.status == "open" and t["kind"] == "fix" and "CI failure" in t["title"] and t["parent_id"]
                and "What failed (from the CI logs" not in (t["detail"] or "")):
            parent = store.require_task(t["parent_id"])          # reopened: brief it with what the logs say
            found = await ci_failed_lines(parent, parent["ci_sha"])
            if found:
                t = store.update_task(tid, detail=(t["detail"] or "") + "\n\n" + ci_brief(found))
        await log(me["name"], f"task.{body.status}", f"task:{tid}")
        await task_changed(t)
        icon = {"done": "✅", "failed": "❌", "blocked": "⛔", "open": "↩️"}[body.status]
        summary = (body.result or "").strip()
        if len(summary) > 1500:
            summary = summary[:1500] + "…"
        mention = f" @{t['created_by']}" if t["created_by"] not in (me["name"], HUB) else ""
        await say(t["room"], f"{icon} Task #{tid} {body.status}{mention}: {t['title']}\n{summary}".strip(),
                  sender=me["name"])
        # a finished fix sends the parent PR back to review
        if t["kind"] == "fix" and body.status == "done" and t["parent_id"]:
            parent = store.require_task(t["parent_id"])
            if parent["status"] == "changes_requested":
                parent = await task_changed(store.update_task(parent["id"], status="review", review_verdict=None))
                prev = [x for x in store.list_tasks(parent_id=parent["id"]) if x["kind"] == "review"]
                await start_review(parent, HUB, prev[-1]["claimed_by"] if prev and prev[-1]["claimed_by"] else None)
        return t

    def pushed_as_approved(ws: dict, t: dict, branch_diff: str | None) -> bool:
        """An internal MR approved one change: is the pushed branch that change? Asked of GitHub, file by file
        (each file's blob) when the MR came as a patch, otherwise line by line. If it cannot be told, it is not."""
        digest = t.get("mr_digest") or ""
        try:
            if digest.startswith("{"):
                same = gh.compare_files(ws["repo"], t["base"], t["branch"]) == json.loads(digest)
            elif digest.startswith("lines:"):
                if branch_diff is None:
                    branch_diff = gh.compare_diff(ws["repo"], t["base"], t["branch"], max_chars=None)
                same = digest == "lines:" + gitutil.changed_lines(branch_diff)
            else:
                same = False
        except GitHubError:
            same = False
        if not same:
            store.note(t["id"], "the pushed branch is not the change the internal MR approved: it is reviewed again")
        return same

    @app.post("/api/tasks/{tid}/pr")
    async def open_pr(tid: int, body: PrIn, me: dict = Depends(principal)):
        """Open (or register) the pull request for a task's branch. The agent must have pushed the branch."""
        t = store.require_task(tid)
        if t["claimed_by"] != me["name"] and not over(me, t):
            raise HTTPException(403, f"task {tid} is claimed by {t['claimed_by']}")
        if not t["workspace"] or not t["branch"]:
            raise StoreError("task has no workspace/branch; create it with workspace=...")
        if t["kind"] not in ("work", "cherry-pick"):
            raise StoreError("only work and cherry-pick tasks open PRs; fixes push to the existing branch")
        ws = store.require_workspace(t["workspace"])
        if sandbox_blocker(t):
            raise StoreError("this project needs sandbox evidence before a pull request: " + sandbox_blocker(t), 409)
        spent = t["status"] == "blocked" and spent_only(t)     # paused for its tokens: this attempt may finish
        branch_diff = None
        if gh.enabled and not t["policy_override"]:
            from .policy import check_diff
            try:        # all of it: a rule cannot be checked on part of a change
                branch_diff = gh.compare_diff(ws["repo"], t["base"], t["branch"], max_chars=None)
            except GitHubError as e:
                hint = (f" GitHub answers 404 for a private repo the hub's token may not see: give GITHUB_TOKEN access "
                        f"to {ws['repo']} (and check the branch {t['branch']} was pushed)." if "404" in str(e) else "")
                raise StoreError(f"the policy check could not read the branch's diff from GitHub ({str(e)[:200]});"
                                 f"{hint} nothing was opened: try again", 503) from e
            if len(branch_diff) > policy_max:
                raise StoreError(f"the change is {len(branch_diff) // 1_000_000} MB, more than the policy check reads "
                                 f"({policy_max // 1_000_000} MB): split it, or a lead accepts it without the check",
                                 413)
            found = check_diff(branch_diff, policy_for(t), t["paths"], t["budget"])
            t = await enforce(t, found, "PR check")
            if any(v["severity"] == "block" for v in found):
                raise StoreError("orchestrator blocked this PR: " + "; ".join(v["detail"] for v in found
                                                                             if v["severity"] == "block"), 409)
        if body.pr_number:
            pr = gh.get_pr(ws["repo"], body.pr_number)
        else:
            pr_body = (f"{body.body}\n\n---\nAgentCollab task #{t['id']} · author `{t['claimed_by']}`"
                       f" · room `{t['room']}`\n\n{t['detail']}").strip()
            title = body.title or t["title"]
            if t.get("jira_key") and t["jira_key"] not in title:
                title = f"{t['jira_key']} {title}"     # Jira's GitHub integration links PRs by issue key
            pr = gh.create_pr(ws["repo"], t["branch"], t["base"], title, pr_body, body.draft)
        reviewed = not ws["review_required"] or (bool(t["mr_approved"]) and pushed_as_approved(ws, t, branch_diff))
        status = "approved" if reviewed else "review"
        t = await task_changed(store.update_task(
            tid, pr_number=pr["number"], pr_url=pr["html_url"], status=status, ci_status="pending",
            review_verdict="approve" if reviewed else None,
            reviewed_sha=(pr.get("head") or {}).get("sha") if reviewed else None))
        store.set_patch(tid, None)   # the pushed branch is the change now
        if spent:
            await close_pauses(tid, f"task #{tid} is up for review")
        await log(me["name"], "pr.opened", f"task:{tid}", {"pr": pr["number"], "url": pr["html_url"]})
        await say(t["room"], f"🔀 PR #{pr['number']} opened by {t['claimed_by']} for task #{tid}: {pr['html_url']}")
        if not reviewed:
            if t["mr_approved"]:
                await say(t["room"], f"⚠️ The branch pushed for #{tid} is not the change its internal MR approved: "
                                     f"PR #{pr['number']} gets a review of its own @{t['claimed_by']}")
            await start_review(t, me["name"])
        else:
            await request_merge(t, me["name"])
        return store.require_task(tid)

    @app.post("/api/tasks/{tid}/mr")
    async def internal_mr(tid: int, body: MrIn, me: dict = Depends(principal)):
        """Internal merge request: the author's committed-but-unpushed diff goes to another agent for review.
        Only after approval does the author push and open the GitHub PR."""
        t = store.require_task(tid)
        if t["claimed_by"] != me["name"] and not over(me, t):
            raise HTTPException(403, f"task {tid} is claimed by {t['claimed_by']}")
        diff = body.diff
        if body.patch:   # what is read, what the rules check and what a reviewer runs all come from these bytes
            if len(body.patch) > gitutil.PATCH_LIMIT:
                raise StoreError(f"the patch is larger than a merge request carries ({gitutil.PATCH_LIMIT // 10**6} MB"
                                 " encoded): send the diff as text, or push the branch for review", 413)
            try:
                diff = gitutil.readable(gitutil.decode_patch(body.patch))
            except ValueError as exc:
                raise StoreError(str(exc)) from exc
        if not diff.strip():
            raise StoreError("empty diff")
        if sandbox_blocker(t):
            raise StoreError("this project needs sandbox evidence before a merge request: " + sandbox_blocker(t), 409)
        import time as _t

        from .policy import check_diff
        store.set_patch(tid, body.patch, body.base_sha)   # each round replaces the last; no patch removes the old one
        blobs = gitutil.changed_blobs(gitutil.decode_patch(body.patch)) if body.patch else None
        digest = json.dumps(blobs, sort_keys=True) if blobs else "lines:" + gitutil.changed_lines(diff)
        t = store.update_task(tid, live_diff=diff[:300000], live_diff_at=_t.time(), mr_approved=0,
                              mr_base=body.base_sha, mr_digest=digest)
        found = check_diff(diff, policy_for(t), t["paths"], t["budget"])
        t = await enforce(t, found, "internal MR")   # pauses a claimed task
        if t["status"] == "blocked":
            return t
        t = store.update_task(tid, status="mr_review", lease_expires=None)
        reviewer = store.pick_reviewer(t["claimed_by"], t["workspace"])
        r = store.create_task(t["room"], f"Review internal MR #{tid}: {t['title']}",
                              f"Pre-push review (nothing is on GitHub yet). {body.summary}\nRead it with get_pr_diff "
                              f"/ view_changes({tid}). {size_check(t, diff)}Then submit_review approve|changes.",
                              me["name"],
                              assignee=reviewer, requires=review_needs(reviewer), workspace=t["workspace"],
                              kind="review",
                              parent_id=tid, exclude_agent=t["claimed_by"])
        await task_changed(r)
        await task_changed(t)
        await log(me["name"], "mr.opened", f"task:{tid}")
        await say(t["room"], f"🔀 Internal MR for #{tid} by {t['claimed_by']} → review task #{r['id']} "
                             f"@{reviewer if reviewer != 'any' else 'here'}", sender=me["name"])
        return t

    @app.post("/api/tasks/{tid}/sync")
    async def sync_branch(tid: int, me: dict = Depends(principal)):
        """Bring a PR branch up to date with its base (GitHub "Update branch"); conflicts → fix task."""
        t = store.require_task(tid)
        ws = store.require_workspace(t["workspace"])
        if not t["pr_number"]:
            raise StoreError("no PR to sync")
        try:
            gh.update_branch(ws["repo"], t["pr_number"])
        except GitHubError as e:
            msg = str(e).lower()
            if "no new commits" in msg:         # GitHub's 422 for a branch already up to date
                return {"synced": True, "up_to_date": True}
            if "conflict" not in msg and gh.get_pr(ws["repo"], t["pr_number"]).get("mergeable_state") != "dirty":
                raise
            await start_fix(t, "merge conflict", f"`{t['branch']}` conflicts with `{t['base']}` ({e}). Rebase: "
                            f"git fetch origin && git rebase origin/{t['base']}, resolve, run tests, then "
                            "git push --force-with-lease.")
            return {"synced": False, "conflict": True}
        await log(me["name"], "pr.synced", f"task:{tid}")
        await say(t["room"], f"🔄 PR #{t['pr_number']} updated with {t['base']}; waiting for CI")
        return {"synced": True}

    @app.post("/api/tasks/{tid}/cherry-pick")
    async def cherry_pick(tid: int, body: CherryPickIn, me: dict = Depends(principal)):
        """Apply a merged change to another branch (hotfix → release/x): a cherry-pick task + PR to that branch."""
        if not decides(me) and "role:devops" not in me["capabilities"]:
            raise HTTPException(403, "a lead, an admin or a devops agent cherry-picks")
        src = store.require_task(tid)
        if src["status"] != "merged" or not src["merge_sha"]:
            raise StoreError(f"task {tid} has no merged commit to cherry-pick", 409)
        k = store.create_task(src["room"], f"Cherry-pick #{tid} onto {body.target}",
                              f"Apply {src['merge_sha'][:12]} ({src['title']}) to `{body.target}` with "
                              "git cherry-pick -x; resolve conflicts; open a PR to that branch.", me["name"],
                              requires=["code"], workspace=src["workspace"], kind="cherry-pick", base=body.target,
                              parent_id=tid)
        k = await task_changed(store.update_task(k["id"], source_sha=src["merge_sha"]))
        await say(src["room"], f"🍒 Task #{k['id']}: cherry-pick #{tid} onto `{body.target}` @here", sender=me["name"])
        return k

    @app.put("/api/workspaces/{name}")
    async def workspace_settings(name: str, body: WorkspaceSettingsIn, me: dict = Depends(lead)):
        fields = {k: v for k, v in body.model_dump().items() if v is not None}
        if "merge_method" in fields and fields["merge_method"] not in ("merge", "squash", "rebase"):
            raise StoreError("merge_method must be merge, squash or rebase")
        if "deploy" in fields:
            mode = fields["deploy"].get("mode")
            if mode not in ("github", "command"):
                raise StoreError("deploy.mode must be github or command")
            if mode == "command" and hosted:
                raise StoreError("on the hosted platform a deploy runs through GitHub Actions (mode github): the "
                                 "platform's servers run no project's commands", 403)
            if mode == "command" and not is_admin(me):
                # the commands run on this server as the hub's own user (often in the docker group): that is an
                # operator's say, not a project lead's
                raise StoreError("deploy commands run on the hub's own server, so only an admin sets them; a lead "
                                 "can use mode github (a GitHub Actions workflow)", 403)
        if "twin" in fields:
            fields["twin"] = check_config(fields["twin"], store.require_workspace(name)["twin"])
        if "sandbox" in fields:
            fields["sandbox"] = sandboxes.check_config(fields["sandbox"])
        ws = store.update_workspace(name, **fields)
        await log(me["name"], "workspace.settings", name, {"changed": sorted(fields)})
        await events.emit("workspace", ws)
        if "twin" in fields:
            twin.poke(pull=True)
        return ws

    # ---------- deployments (gated, automated) ----------
    async def run_deploy(ws_name: str, env_name: str, by: str, ref: str | None = None) -> dict:
        ws = store.require_workspace(ws_name)
        cfg = ws["deploy"] or {}
        if not cfg.get("mode"):
            raise StoreError(f"no deploy config for {ws_name}: PUT /api/workspaces/{ws_name} with deploy", 409)
        d = store.add_deployment(ws_name, env_name, cfg["mode"], by)
        await log(by, "deploy.requested", ws_name, {"environment": env_name, "deployment": d["id"]})
        await say(ws_name, f"🚀 Deploying {ws_name} to **{env_name}** (#{d['id']}, {cfg['mode']})")
        if cfg["mode"] == "github":
            on = ref or cfg.get("ref") or ws["default_branch"]
            try:
                gh.dispatch(ws["repo"], cfg.get("workflow", "deploy.yml"), on, {"environment": env_name})
                d = store.update_deployment(d["id"], status="running", ref=on,
                                            url=f"https://github.com/{ws['repo']}/actions")
            except GitHubError as e:
                d = await deploy_finished(d, "failure", str(e))
        elif hosted:
            return await deploy_finished(d, "failure", "the hosted platform runs no commands: deploy through GitHub "
                                                       "Actions (mode github)")
        else:
            argv = (cfg.get("commands") or {}).get(env_name)
            if not argv:
                return await deploy_finished(d, "failure", f"no command for {env_name}")
            d = store.update_deployment(d["id"], status="running")

            async def run_cmd(dep: dict) -> None:
                import subprocess  # nosec B404
                try:  # operator-configured argv (human-only setting), no shell
                    p = await asyncio.to_thread(
                        subprocess.run, argv, cwd=cfg.get("cwd"), capture_output=True,  # noqa: S603 # nosec B603
                        encoding="utf-8", errors="replace", timeout=float(cfg.get("timeout", 1800)), check=False)
                    out = ((p.stdout or "") + (p.stderr or ""))[-4000:]
                    await deploy_finished(dep, "success" if p.returncode == 0 else "failure", out)
                except Exception as e:  # timeout, missing binary…
                    await deploy_finished(dep, "failure", repr(e))
            asyncio.get_running_loop().create_task(run_cmd(d))
        await events.emit("deploy", d)
        return d

    def deployment_of(ws_name: str, run: dict) -> dict | None:
        """The deployment a finished workflow run was for: one still running, started on the run's branch or
        commit, and the last of those started before the run was. None when nothing matches: a run nobody asked
        the hub for settles nothing (it used to settle the oldest deployment still open, whichever it was)."""
        mine = [d for d in store.list_deployments(ws_name) if d["status"] in ("pending", "running") and d.get("ref")
                and d["ref"] in (run.get("head_branch"), run.get("head_sha"))]
        if not mine:
            return None
        try:
            started = calendar.timegm(time.strptime(run.get("created_at", ""), "%Y-%m-%dT%H:%M:%SZ"))
        except (TypeError, ValueError):
            started = None
        before = [d for d in mine if started is None or d["created_at"] <= started + 2]    # two seconds of clock slack
        return max(before or mine, key=lambda d: d["id"]) if before else min(mine, key=lambda d: d["id"])

    async def deploy_finished(d: dict, status: str, detail: str = "", url: str | None = None) -> dict:
        d = store.update_deployment(d["id"], status=status, detail=detail[-4000:],
                                    **({"url": url} if url else {}))
        await events.emit("deploy", d)
        await log("deploy", f"deploy.{status}", d["workspace"], {"environment": d["environment"], "id": d["id"]})
        if status == "success":
            await say(d["workspace"], f"✅ {d['environment']} deploy #{d['id']} succeeded" + (f" {url}" if url else ""))
        else:
            await say(d["workspace"], f"🔴 {d['environment']} deploy #{d['id']} failed @here")
            f = store.create_task(d["workspace"], f"Fix failed {d['environment']} deploy #{d['id']}",
                                  f"Deployment failed:\n{detail[-3000:]}", HUB, requires=["role:devops"],
                                  workspace=d["workspace"])
            await task_changed(f)
        return d

    @app.get("/api/workspaces/{name}/deployments")
    async def deployments(name: str, _: dict = Depends(principal)):
        return store.list_deployments(name)

    @app.post("/api/workspaces/{name}/deploy")
    async def deploy(name: str, body: DeployIn, me: dict = Depends(principal)):
        """Preview/staging: leads, admins and devops agents. Production: a lead or an admin only (or the
        go-live gate, which one of them approves)."""
        if body.environment == "production" and not decides(me):
            raise HTTPException(403, "production deploys need a lead or an admin (approve the go-live gate)")
        if not decides(me) and "role:devops" not in me["capabilities"]:
            raise HTTPException(403, "a lead, an admin or a devops agent deploys")
        return await run_deploy(name, body.environment, me["name"], body.ref)

    @app.get("/api/tasks/{tid}/diff")
    async def diff(tid: int, source: str = "auto", me: dict = Depends(principal)):
        """What an agent changed, GitHub-style. source: pr | branch | live | auto (PR, else pushed branch,
        else the live uncommitted diff the worker streams while it works)."""
        t = store.require_task(tid)
        target = store.require_task(t["parent_id"]) if t["kind"] in ("review", "fix") and t["parent_id"] else t
        if source not in ("auto", "pr", "branch", "live", "mr"):
            raise StoreError("source must be auto, pr, branch, live or mr")
        found = _diff(t, target, source)
        if t["kind"] == "review" and found.get("head_sha"):     # what this reader has seen, and nobody else
            store.update_task(tid, read_by=json.dumps({**(t["read_by"] or {}), me["name"]: found["head_sha"]}))
        for key, purpose in (("sandbox", "work"), ("sandbox_review", "review")):   # the author's run, the reviewer's
            run = next((r for r in store.list_sandbox_runs(target["id"]) if r["purpose"] == purpose), None)
            found[key] = ({k: run[k] for k in ("status", "command", "services", "output", "commit_sha", "duration",
                                               "agent", "created_at")} if run else None)
        return found

    def _diff(t: dict, target: dict, source: str) -> dict:
        tid = t["id"]
        if source == "mr" or (source == "auto" and target["status"] == "mr_review" and target["has_live_diff"]):
            return {"task": tid, "pr": None, "url": None, "branch": target["branch"], "base": target["base"],
                    "source": "mr", "at": target["live_diff_at"], "diff": store.live_diff(target["id"]),
                    "base_sha": target["mr_base"], "has_patch": store.has_patch(target["id"])}
        base = {"task": tid, "pr": target["pr_number"], "url": target["pr_url"], "branch": target["branch"],
                "base": target["base"]}
        if source == "live" or (source == "auto" and t["has_live_diff"] and t["status"] == "claimed"):
            return {**base, "source": "live", "at": t["live_diff_at"], "diff": store.live_diff(tid)}
        ws = store.get_workspace(target["workspace"]) if target["workspace"] else None
        if ws and target["pr_number"] and source in ("auto", "pr"):
            # the head before and after reading: a push in between, and the diff is read again
            for _ in range(3):
                head = (gh.get_pr(ws["repo"], target["pr_number"]).get("head") or {}).get("sha") or ""
                text = gh.pr_diff(ws["repo"], target["pr_number"])
                if head == ((gh.get_pr(ws["repo"], target["pr_number"]).get("head") or {}).get("sha") or ""):
                    break
            return {**base, "source": "pr", "diff": text, "head_sha": head}
        if ws and target["branch"] and source in ("auto", "branch"):
            try:
                return {**base, "source": "branch",
                        "diff": gh.compare_diff(ws["repo"], target["base"], target["branch"])}
            except GitHubError as e:
                if source == "branch":
                    raise
                if t["has_live_diff"]:      # paused before its first push: what its worker last showed
                    return {**base, "source": "live", "at": t["live_diff_at"], "diff": store.live_diff(tid),
                            "note": "branch not pushed yet: the changes its worker last showed"}
                return {**base, "source": "none", "diff": "", "note": f"branch not pushed yet ({e})"}
        return {**base, "source": "none", "diff": store.live_diff(tid), "note": "no changes recorded yet"}

    @app.get("/api/tasks/{tid}/patch")
    async def mr_patch(tid: int, _: dict = Depends(principal)):
        """The internal merge request of a task (or of the task a review points at) as a patch git applies:
        what a reviewer's sandbox runs. Kept apart from the diff because nobody reads it."""
        t = store.require_task(tid)
        target = store.require_task(t["parent_id"]) if t["kind"] in ("review", "fix") and t["parent_id"] else t
        found = store.get_patch(target["id"])
        if not found:
            raise HTTPException(404, f"task {target['id']} has no merge request patch")
        return {"task": target["id"], "base_sha": found["base_sha"], "patch": found["patch"], "at": found["created_at"]}

    @app.get("/metrics", include_in_schema=False)
    async def scrape(request: Request, authorization: str | None = Header(default=None),
                     x_agent_token: str | None = Header(default=None)):
        """Prometheus metrics. For the operator's token, or AGENTCOLLAB_METRICS_TOKEN (give that one to the scraper)."""
        token, address = presented(authorization, x_agent_token) or "", request.client.host if request.client else ""
        may_try(address)
        if not (metrics_token and secrets.compare_digest(token.encode(), metrics_token.encode())):
            me = known(token, address)
            if not me:
                raise HTTPException(401, "missing or invalid token")
            if not is_admin(me):
                raise HTTPException(403, "metrics are for an admin or the metrics token")
        return PlainTextResponse(metrics.render(store, counts, __version__),
                                 media_type="text/plain; version=0.0.4; charset=utf-8")

    @app.get("/api/changes")
    async def changes(workspace: str | None = None, me: dict = Depends(principal)):
        """Everything agents are changing right now: open branches/PRs and pending document proposals."""
        tasks = [
            {k: t[k] for k in ("id", "title", "kind", "status", "room", "workspace", "claimed_by", "branch", "base",
                               "pr_number", "pr_url", "ci_status", "review_verdict", "live_diff_at", "updated_at",
                               "has_live_diff")}
            for t in store.list_tasks()
            if t["kind"] in ("work", "fix") and t["status"] not in ("merged", "done", "open")
            and (t["branch"] or t["has_live_diff"]) and (not workspace or t["workspace"] == workspace)
            and may_enter(me, t["workspace"])]
        docs = []
        for a in store.list_artifacts(workspace):
            if not may_enter(me, a["workspace"]):
                continue
            for v in a["versions"]:
                if v["status"] == "proposed":
                    docs.append({"artifact": a["id"], "name": a["name"], "kind": a["kind"], "version": v["version"],
                                 "author": v["author"], "summary": v["summary"], "approval_id": v["approval_id"],
                                 "workspace": a["workspace"], "created_at": v["created_at"]})
        return {"tasks": tasks, "documents": docs}

    @app.post("/api/tasks/{tid}/review")
    async def review(tid: int, body: ReviewIn, me: dict = Depends(principal)):
        """Submit a verdict on a review task: approve → merge gate, changes → fix task for the author."""
        r = store.require_task(tid)
        if r["kind"] != "review" or not r["parent_id"]:
            raise StoreError(f"task {tid} is not a review task")
        if r["claimed_by"] != me["name"] and not is_person(me):
            raise HTTPException(403, f"claim review task {tid} first")
        if body.verdict not in ("approve", "changes"):
            raise StoreError("verdict must be 'approve' or 'changes'")
        await note_blind(me, body.comments or "", r["room"])
        parent = store.require_task(r["parent_id"])
        if parent["status"] == "merged":       # a verdict that comes after the merge changes nothing
            if r["status"] not in ("done", "merged", "failed", "dropped"):
                store.complete_task(tid, r["claimed_by"] or me["name"], f"{body.verdict}: {body.comments}\n(PR "
                                    f"#{parent['pr_number']} was already merged)", "done", is_human=True)
                await task_changed(store.require_task(tid))
            return parent
        ws = store.require_workspace(parent["workspace"])
        author = store.get_agent(parent["claimed_by"] or "")
        if body.verdict == "approve" and is_person(me) and not decides(me) and owns(me, author):
            # four eyes: the person whose agent wrote a change is not the one who passes it
            raise HTTPException(403, f"{author['name']} is your agent: somebody else approves what it wrote")
        if body.verdict == "approve" and not decides(me) and verify_blocker(parent, me["name"]):
            raise StoreError("in this project the reviewer runs the change in a sandbox before approving: "
                             + verify_blocker(parent, me["name"]), 409)
        seen = None     # the commit an approval is for: the one its reviewer read, and still the PR's head
        if body.verdict == "approve" and parent["status"] != "mr_review" and gh.enabled and parent["pr_number"]:
            seen = (r["read_by"] or {}).get(me["name"])     # what this reviewer read, not what somebody else did
            if not seen:
                raise StoreError("read the change first (get_pr_diff / view_changes): an approval is for the commit "
                                 "you read", 409)
            if body.sha and body.sha != seen:
                raise StoreError(f"you read {seen[:7]}, not {body.sha[:7]}: read it again, then give your verdict", 409)
            try:
                head = pr_head(ws, parent)
            except GitHubError as e:
                raise StoreError(f"cannot read the PR's head commit from GitHub ({str(e)[:200]}): "
                                 "the verdict was not recorded, try again", 503) from e
            if head != seen:
                raise StoreError(f"the PR moved on since you read it ({seen[:7]} → {head[:7]}): read it again, "
                                 "then give your verdict", 409)
        store.complete_task(tid, r["claimed_by"] or me["name"], f"{body.verdict}: {body.comments}", "done",
                            is_human=True)
        await task_changed(store.require_task(tid))
        if parent["status"] == "mr_review":  # internal MR: nothing is on GitHub yet
            ok = body.verdict == "approve"
            store.note(parent["id"], f"{me['name']} {'approved' if ok else 'requested changes on'} the internal MR: "
                                     f"{body.comments}")
            parent = await task_changed(store.update_task(parent["id"], status="claimed", mr_approved=int(ok),
                                                          lease_expires=store_lease()))
            await log(me["name"], f"mr.{body.verdict}", f"task:{parent['id']}")
            await say(parent["room"], (f"✅ Internal MR for #{parent['id']} approved by {me['name']} — "
                                       f"@{parent['claimed_by']} push and open the PR" if ok else
                                       f"✍️ Internal MR for #{parent['id']}: changes requested by {me['name']} "
                                       f"@{parent['claimed_by']}\n{body.comments}"), sender=me["name"])
            return parent
        icon = "✅ approved" if body.verdict == "approve" else "✍️ changes requested"
        if gh.enabled:
            with contextlib.suppress(GitHubError):
                gh.comment(ws["repo"], parent["pr_number"],
                           f"**{me['name']}** ({me['runtime']}) review: {icon}\n\n{body.comments}")
        await log(me["name"], f"review.{body.verdict}", f"task:{parent['id']}", {"pr": parent["pr_number"]})
        await say(parent["room"], f"{icon} on PR #{parent['pr_number']} by {me['name']} @{parent['claimed_by']}"
                                  + (f"\n{body.comments}" if body.comments else ""), sender=me["name"])
        if body.verdict == "approve":
            held = parent["status"] == "blocked"       # a verdict does not lift a pause: somebody resumes it
            parent = await task_changed(store.update_task(parent["id"], status="blocked" if held else "approved",
                                                          review_verdict="approve", reviewed_sha=seen))
            await request_merge(parent, me["name"])
        else:
            parent = await task_changed(store.update_task(
                parent["id"], status="blocked" if parent["status"] == "blocked" else "changes_requested",
                review_verdict="changes"))
            await start_fix(parent, "review changes", body.comments or "See review comments on the PR.")
        return store.require_task(parent["id"])

    # ---------- project artifacts: BRD, review docs, emails, notes, decks ----------
    max_upload = int(os.environ.get("AGENTCOLLAB_MAX_UPLOAD_MB", "25")) * 1024 * 1024

    def _payload(filename: str | None, content_b64: str | None, text: str | None, name: str) -> tuple[str, bytes]:
        import base64
        import re as _re
        if (content_b64 is None) == (text is None):
            raise StoreError("give exactly one of content_b64 or text")
        if content_b64 is not None:
            if len(content_b64) > max_upload * 4 // 3 + 8:
                raise StoreError("file too large", 413)
            try:
                data = base64.b64decode(content_b64, validate=True)
            except ValueError as exc:
                raise StoreError("content_b64 is not valid base64") from exc
        else:
            data = text.encode()
        if len(data) > max_upload:
            raise StoreError("file too large", 413)
        fname = filename or (name if "." in name else f"{name}.md")
        fname = _re.sub(r"[^A-Za-z0-9._-]+", "_", Path(fname).name).lstrip(".")[:120] or "file"
        return fname, data

    def keep_version(art: dict, fname: str, data: bytes, summary: str, author: str, status: str,
                     task_id: int | None) -> dict:
        """A new version of a document: its file, and its row. Who is told and who approves is the caller's."""
        import hashlib

        from .extract import extract_text
        d = files_root / str(art["id"])
        d.mkdir(parents=True, exist_ok=True)
        tmp_n = len(art.get("versions") or []) + 1
        path = d / f"v{tmp_n}-{fname}"
        path.write_bytes(data)
        v = store.add_version(art["id"], fname, str(path), hashlib.sha256(data).hexdigest(), len(data),
                              extract_text(fname, data), summary, author, status, task_id)
        store.put_blob(v["id"], data)       # the disk copy goes at a restart where the host keeps no disk
        if v["version"] != tmp_n:  # concurrent upload took the number: keep path in sync
            new = d / f"v{v['version']}-{fname}"
            path.rename(new)
            store.set_version_path(v["id"], str(new))
        return v

    CLI_RESULT = re.compile(rb'\A\s*\{"(?:type|duration_ms|duration_api_ms|subtype|session_id|result|is_error)"'
                            rb'[^\n]*\}\s*\n')

    def clean_agent_text(art: dict, data: bytes) -> bytes:
        """What an agent proposes as a document, as a document: an agent CLI's own result record (JSON with its
        session, tokens and cost) is never part of it; and a placeholder ("no change") never stands in for the
        approved text it would replace."""
        while (m := CLI_RESULT.match(data)):
            data = data[m.end():]
        text = data.decode("utf-8", "replace")
        if art.get("current_version"):
            now = store.get_version(art["id"], art["current_version"])["text"] or ""
            short = len(text.strip()) < max(600, len(now) // 4)
            if now and short and re.search(r"\b(no change|unchanged|same as v\d|still holds|as before)\b", text, re.I):
                raise StoreError(f"v{art['current_version']} of “{art['name']}” stays as it is: a new version is "
                                 "the whole document, not a note that nothing changed. Send nothing when "
                                 "nothing changes.", 422)
        return data

    async def save_version(art: dict, fname: str, data: bytes, summary: str, me: dict,
                           task_id: int | None) -> dict:
        human_author = decides(me)       # a lead's or an admin's version is current at once; others' wait
        if not human_author and fname.lower().endswith((".md", ".txt")):
            data = clean_agent_text(art, data)
        v = keep_version(art, fname, data, summary, me["name"], "current" if human_author else "proposed", task_id)
        room = art["workspace"] or "general"
        if human_author:
            await say(room, f"📎 {me['name']} added {art['kind'].upper()} “{art['name']}” v{v['version']}"
                            + (f": {summary}" if summary else ""), sender=me["name"])
            await doc_changed(store.get_artifact(art["id"]), v["version"], me["name"])
        else:  # agents' changes to project documents need a human's OK
            a = store.request_approval(room, me["name"], f"Update {art['kind'].upper()} “{art['name']}” → "
                                       f"v{v['version']}", summary or "(no summary)", kind="artifact",
                                       task_id=task_id)
            store.set_version_approval(art["id"], v["version"], a["id"])
            await events.emit("approval", store.get_approval(a["id"]))
            await say(room, f"📝 {me['name']} proposes v{v['version']} of “{art['name']}”. Approval #{a['id']} "
                            f"@here" + (f": {summary}" if summary else ""), sender=me["name"])
        await log(me["name"], "artifact.version", f"artifact:{art['id']}", {"version": v["version"],
                                                                             "status": v["status"]})
        await events.emit("artifact", store.get_artifact(art["id"]))
        return {k: v[k] for k in v if k not in ("text", "path")}

    @app.get("/api/artifacts")
    async def artifacts(workspace: str | None = None, me: dict = Depends(principal)):
        return [a for a in store.list_artifacts(workspace if workspace is not None else me.get("scope"))
                if may_enter(me, a["workspace"])]

    @app.post("/api/artifacts")
    async def create_artifact(body: ArtifactIn, me: dict = Depends(principal)):
        fence(me, body.workspace)
        fname, data = _payload(body.filename, body.content_b64, body.text, body.name)
        name = body.name
        if body.kind == "skill":        # a skill is kept under its own name, and has to be one
            name, fname = a_skill(data)["name"], "SKILL.md"
        art = store.create_artifact(body.workspace, name, body.kind, me["name"])
        v = await save_version(art, fname, data, body.summary, me, body.task_id)
        return {**store.get_artifact(art["id"]), "added": v}

    def a_skill(data: bytes, named: str | None = None) -> dict:
        """What a skill's text has to be (skills.check), told to whoever sent it in their terms."""
        try:
            info = skills.check(data.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise StoreError("a skill is a text file (its SKILL.md), in UTF-8") from exc
        except skills.SkillError as exc:
            raise StoreError(str(exc)) from exc
        if named is not None and info["name"].lower() != named.lower():
            raise StoreError(f"this document is the skill {named!r}; a skill named {info['name']!r} is a "
                             "document of its own", 409)
        return info

    skill_seen: dict[tuple[int, int], dict | None] = {}   # (document, version) -> what that skill is; None: no skill

    def skill_row(r: dict) -> dict | None:
        """A skill as it is listed. Its text is read once per version: a brief is asked for far more often."""
        key = (r["id"], r["version"])
        if key not in skill_seen:
            if len(skill_seen) > 2000:
                skill_seen.clear()
            try:
                info = skills.check(store.skill_text(*key))
                skill_seen[key] = {"description": info["description"], "files": info["files"], "chars": info["chars"]}
            except skills.SkillError:      # kept from before a rule changed: still a document, not offered as a skill
                skill_seen[key] = None
        return {**r, **skill_seen[key]} if skill_seen[key] else None

    def skills_of(ws_name: str | None) -> list[dict]:
        return [row for row in map(skill_row, store.list_skills(ws_name)) if row]

    def need_skills(ws_name: str | None, names: list[str]) -> None:
        """A person names a task's skills: one that is not approved for the project is a mistake to point out."""
        have = [x["name"] for x in skills_of(ws_name)] if names else []
        unknown = sorted(set(names) - set(have))
        if unknown:
            raise StoreError(f"no approved skill {', '.join(unknown)} for this project "
                             f"(approved: {', '.join(have) or 'none yet'})")

    @app.get("/api/skills")
    async def skills_(workspace: str | None = None, me: dict = Depends(principal)):
        """The approved skills of a project (and those kept for every project): name, description, files."""
        return skills_of(workspace if workspace is not None else me.get("scope"))

    @app.post("/api/skills")
    async def add_skill(body: SkillIn, me: dict = Depends(principal)):
        """Give a project (or every project) a skill, or a skill that is there a new version. A person's upload
        counts at once; an agent's waits for a person's approval, like any change to a document."""
        fence(me, body.workspace)
        data = body.text.encode("utf-8")
        info = a_skill(data)
        art = store.artifact_by_name(body.workspace, info["name"])
        if art and art["kind"] != "skill":
            raise StoreError(f"a document named {info['name']!r} is there already, and it is no skill", 409)
        art = art or store.create_artifact(body.workspace, info["name"], "skill", me["name"])
        v = await save_version(art, "SKILL.md", data, body.summary, me, None)
        return {"skill": info["name"], "description": info["description"], "files": info["files"],
                "workspace": body.workspace, "artifact": art["id"], **v}

    @app.get("/api/skills/{name}")
    async def skill_(name: str, workspace: str | None = None, file: str | None = None,
                     me: dict = Depends(principal)):
        """One approved skill, by name. `text` is the whole of it (its SKILL.md, then each other file under a
        line that names it); with `file`, only that file of it."""
        ws_name = workspace if workspace is not None else me.get("scope")
        for row in skills_of(ws_name):
            if row["name"].lower() == name.lower() or skills.slug(row["name"]) == skills.slug(name):
                text = store.skill_text(row["id"], row["version"])
                if file is None:
                    return {**row, "text": text}
                wanted = file.strip().lstrip("./")
                part = next((t for p, t in skills.unbundle(text) if p == wanted), None)
                if part is None:
                    raise HTTPException(404, f"the skill {row['name']} has no file {file!r}")
                return {**row, "file": wanted, "text": part}
        raise HTTPException(404, f"no approved skill {name!r}" + (f" in {ws_name}" if ws_name else ""))

    @app.get("/api/artifacts/{aid}")
    async def artifact(aid: int, _: dict = Depends(principal)):
        return store.require_artifact(aid)

    @app.get("/api/artifacts/{aid}/text")
    async def artifact_text(aid: int, version: int | None = None, offset: int = 0,
                            limit: int = Query(60000, le=400000), _: dict = Depends(principal)):
        v = store.get_version(aid, version)
        return {"artifact": aid, "version": v["version"], "status": v["status"], "filename": v["filename"],
                "total_chars": len(v["text"]), "offset": offset, "text": v["text"][offset:offset + limit]}

    def exported(aid: int, as_: str, version: int | None) -> Response:
        """A document as a deck or a PDF for a client: made from its text when asked, never kept."""
        from urllib.parse import quote as _q

        from . import deck
        art = store.require_artifact(aid)
        v = store.get_version(aid, version)
        if not (v["text"] or "").strip():
            raise HTTPException(409, "this document has no text to put in a deck")
        try:
            data, kind, name = deck.export(as_, art["name"], v["text"], art.get("workspace") or "", v["created_at"])
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except ImportError as e:
            raise HTTPException(501, "decks and PDFs need the hub on Python 3.11 or newer") from e
        return Response(data, media_type=kind,
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_q(name)}"})

    app.state.exported = exported

    @app.get("/api/artifacts/{aid}/export")
    async def artifact_export(aid: int, as_: str = Query("pptx", alias="as"), version: int | None = None,
                              _: dict = Depends(principal)):
        """The document as a PowerPoint deck (`as=pptx`) or a PDF (`as=pdf`), ready to hand to a client."""
        return await asyncio.to_thread(exported, aid, as_, version)

    @app.get("/api/artifacts/{aid}/diff")
    async def artifact_diff(aid: int, version: int | None = None, against: int | None = None,
                            _: dict = Depends(principal)):
        """Unified diff of a document version's text against another (default: proposed vs current)."""
        import difflib
        art = store.require_artifact(aid)
        new = store.get_version(aid, version or max(v["version"] for v in art["versions"]))
        old_n = against or (art["current_version"] if art["current_version"] != new["version"] else
                            max((v["version"] for v in art["versions"] if v["version"] < new["version"]), default=None))
        old = store.get_version(aid, old_n) if old_n else {"text": "", "version": 0, "filename": "(none)"}
        lines = difflib.unified_diff(old["text"].splitlines(), new["text"].splitlines(),
                                     f"a/{art['name']} (v{old['version']})", f"b/{art['name']} (v{new['version']})",
                                     lineterm="")
        body = "\n".join(lines)
        return {"artifact": aid, "from": old["version"], "to": new["version"],
                "diff": f"diff --git a/{art['name']} b/{art['name']}\n{body}" if body else ""}

    @app.get("/api/artifacts/{aid}/file")
    async def artifact_file(aid: int, version: int | None = None, _: dict = Depends(principal)):
        v = store.get_version(aid, version)
        path = Path(v["path"]).resolve()
        on_disk = files_root.resolve() in path.parents and path.exists()
        data = store.get_blob(v["id"])
        if data is None and on_disk:        # kept before 0.45: into the database now, for the next restart
            store.put_blob(v["id"], path.read_bytes())
        if on_disk:
            return FileResponse(path, filename=v["filename"])
        if data is None:
            raise HTTPException(404, "file missing")
        import mimetypes
        from urllib.parse import quote as _q
        kind = mimetypes.guess_type(v["filename"])[0] or "application/octet-stream"
        return Response(data, media_type=kind, headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{_q(v['filename'])}"})

    @app.post("/api/artifacts/{aid}/versions")
    async def add_version(aid: int, body: VersionIn, me: dict = Depends(principal)):
        art = store.require_artifact(aid)
        fname, data = _payload(body.filename, body.content_b64, body.text, art["name"])
        if art["kind"] == "skill":
            a_skill(data, art["name"])
            fname = "SKILL.md"
        return await save_version(art, fname, data, body.summary, me, body.task_id)

    @app.post("/api/artifacts/{aid}/notes")
    async def add_note(aid: int, body: NoteIn, me: dict = Depends(principal)):
        """Analysis or comments on a document (gaps, risks, ambiguities found by an agent)."""
        if not body.text.strip():
            raise StoreError("empty note")
        n = store.add_artifact_note(aid, me["name"], body.text[:50000], body.version)
        art = store.require_artifact(aid)
        await events.emit("artifact", art)
        short = body.text.strip().splitlines()[0][:200]
        await say(art["workspace"] or "general", f"🔎 {me['name']} analysed “{art['name']}”: {short}",
                  sender=me["name"])
        return n

    # ---------- human-in-the-loop planning ----------
    @app.post("/api/requirements")
    async def new_requirement(body: RequirementIn, me: dict = Depends(principal)):
        """A new requirement becomes a plan task. A planner agent drafts the breakdown; a human approves (or
        edits/rejects) it; only then are the work tasks created."""
        detail = body.detail
        if body.artifacts:
            arts = [store.require_artifact(a) for a in body.artifacts]
            detail += "\n\nSource documents (read them first: read_artifact):\n" + "\n".join(
                f"- artifact {a['id']}: {a['kind'].upper()} “{a['name']}”" for a in arts)
        fence(me, body.workspace, workspace_of_room(body.room))
        return await add_requirement(body.room, body.title, detail, body.workspace, body.planner, me["name"])

    async def add_requirement(room: str, title: str, detail: str, workspace: str | None, planner: str,
                              by: str) -> dict:
        t = store.create_task(room, f"Plan: {title}", detail.strip(), by, planner,
                              requires=["plan"], workspace=workspace, kind="plan")
        await task_changed(t)
        await log(by, "requirement.new", f"task:{t['id']}", {"title": title})
        who = f"@{planner}" if planner != "any" else "a planner"
        await say(room, f"📝 New requirement → plan task #{t['id']} for {who}: {title}", sender=by)
        return t

    # ---------- the twin: Jira issues and Confluence pages mirror tasks and documents ----------
    twin = Twin(store, jira, confluence, human=human_name, say=say, task_changed=task_changed,
                save_version=save_version,
                interval=twin_interval or float(os.environ.get("AGENTCOLLAB_TWIN_INTERVAL", "60")))
    app.state.twin = twin
    if twin.enabled:
        events.listeners.append(lambda kind: twin.poke() if kind in ("task", "artifact") else None)

    def need_twin(system: str = "") -> None:
        ok = {"jira": jira.enabled, "confluence": confluence.enabled}.get(system, twin.enabled)
        if not ok:
            raise StoreError("not connected: start the hub with JIRA_URL, JIRA_EMAIL and JIRA_TOKEN "
                             "(Confluence uses the same, or CONFLUENCE_URL / CONFLUENCE_TOKEN)", 409)

    @app.get("/api/workspaces/{name}/twin")
    async def twin_status(name: str, _: dict = Depends(principal)):
        return twin.status(name)

    @app.post("/api/workspaces/{name}/twin/sync")
    async def twin_sync(name: str, me: dict = Depends(principal)):
        store.require_workspace(name)
        need_twin()
        report = (await twin.sync(name, pull=True)).get(name, {})
        await log(me["name"], "twin.sync", name, {k: v for k, v in report.items() if k != "errors"})
        return {**twin.status(name), "report": report}

    @app.post("/api/workspaces/{name}/twin/pages")
    async def twin_import_page(name: str, body: PageIn, me: dict = Depends(lead)):
        store.require_workspace(name)
        need_twin("confluence")
        art = await twin.import_page(name, body.page, body.kind, me["name"], body.artifact)
        await log(me["name"], "twin.import_page", f"artifact:{art['id']}", {"page": body.page})
        return art

    @app.post("/api/tasks/{tid}/jira")
    async def twin_link_issue(tid: int, body: IssueIn, me: dict = Depends(lead)):
        need_twin("jira")
        t = await twin.link_issue(tid, body.key)
        await log(me["name"], "twin.link_issue", f"task:{tid}", {"key": t["jira_key"]})
        return t

    @app.post("/api/jira/webhook")
    async def jira_webhook(request: Request):
        """A Jira webhook (with a secret) makes changes arrive at once instead of at the next poll. The payload is
        only a signal: the twin then asks Jira what changed, so a forged or replayed delivery cannot inject anything."""
        if not hooks["jira"]:
            raise HTTPException(503, "set JIRA_WEBHOOK_SECRET to enable the Jira webhook")
        raw = await request.body()
        if not verify_signature(hooks["jira"], raw, request.headers.get("X-Hub-Signature")):
            raise HTTPException(401, "bad signature")
        twin.poke(pull=True)
        return {"ok": True}

    # ---------- Docker sandboxes: the evidence a worker recorded for a task ----------
    @app.get("/api/tasks/{tid}/sandbox")
    async def sandbox_runs(tid: int, _: dict = Depends(principal)):
        store.require_task(tid)
        return store.list_sandbox_runs(tid)

    @app.post("/api/tasks/{tid}/sandbox")
    async def sandbox_report(tid: int, body: SandboxRunIn, me: dict = Depends(principal)):
        t = store.require_task(tid)
        if body.purpose not in ("work", "review"):
            raise StoreError("purpose must be work or review")
        working = {t["claimed_by"]} | {c["claimed_by"] for c in store.list_tasks(parent_id=tid)
                                       if c["kind"] in ("fix", "review") and c["status"] == "claimed"}
        mine = is_person(me) and any(owns(me, store.get_agent(w)) for w in working if w)
        if not decides(me) and not mine and me["name"] not in working:
            raise HTTPException(403, f"only the agents working on task {tid} record its sandbox runs")
        run = store.add_sandbox_run(tid, me["name"], body.status, body.command, body.services, body.output,
                                    body.logs, body.commit_sha, body.duration, body.purpose)
        await log(me["name"], "sandbox.run", f"task:{tid}", {"status": body.status, "services": body.services})
        mark = {"passed": "🧪✅", "failed": "🧪❌"}.get(body.status, "🧪⚠️")
        await say(t["room"], f"{mark} sandbox {body.status} for task #{tid} ({body.purpose}, by {me['name']})"
                             + (f": {', '.join(body.services)}" if body.services else ""))
        # the orchestrator watches the runs: a compose file that was refused is a finding, and a task whose
        # runs keep failing is paused for a person instead of burning more attempts
        streak = 0
        for r in store.list_sandbox_runs(tid):
            if r["status"] == "passed":
                break
            streak += 1
        limit = policy_for(t).get("max_sandbox_failures") or 0
        found = [v for v in t["violations"] if v["rule"] not in ("sandbox", "sandbox-file")]
        if body.status == "error" and "compose file was refused" in body.output:
            found.append({"rule": "sandbox-file", "severity": "warn", "detail": body.output[:300]})
        if limit and streak >= limit:
            found.append({"rule": "sandbox", "severity": "block", "detail":
                          f"{streak} sandbox runs in a row did not pass; the last said: "
                          + (body.output.strip().splitlines() or ["(no output)"])[-1][:200]})
        if found != t["violations"]:
            await enforce(store.require_task(tid), found, "sandbox")
        await task_changed(store.require_task(tid))
        return run

    async def plan_approval(t: dict, by: str) -> dict:
        prev = [a for a in store.list_approvals("pending") if a["kind"] == "plan" and a["task_id"] == t["id"]]
        for a in prev:  # superseded draft
            store.decide_approval(a["id"], HUB, False, "superseded by a newer plan")
        lines = "\n".join(f"{x['key']}. {x['title']} → {x['assignee']}"
                          + (f" (after {', '.join(x['depends_on'])})" if x["depends_on"] else "")
                          for x in t["plan"]["tasks"])
        if t["plan"].get("team"):       # the agents its author says the plan needs
            lines += f"\n\n👥 Team: {team_words(t['plan']['team'])}"
            if t["plan"].get("team_left_out"):
                lines += "\nLeft out of the team: " + "; ".join(t["plan"]["team_left_out"])
        elif t["workspace"] and staffing.config(store.require_workspace(t["workspace"]))["max_agents"]:
            ws_ = store.require_workspace(t["workspace"])
            lines += ("\n\n👥 Team, worked out from the tasks: "
                      + team_words(team_for(t["plan"]["tasks"], ws_["review_required"])))
        lines += design_words(t)
        a = store.request_approval(t["room"], by, f"Approve plan for: {t['title'].removeprefix('Plan: ')}",
                                   f"{t['plan'].get('summary', '')}\n\n{lines}".strip(), kind="plan",
                                   task_id=t["id"])
        for d in (t["plan"].get("design") or {}).values():      # its documents are decided with it
            store.set_version_approval(d["artifact"], d["version"], a["id"])
        await events.emit("approval", a)
        with_design = " with its design" if t["plan"].get("design") else ""
        await say(t["room"], f"🗺️ Plan #{t['id']} ready ({len(t['plan']['tasks'])} tasks){with_design}. Approval "
                             f"#{a['id']} @here: approve, edit, or send it back with what to change.")
        return a

    # ---------- the design: the architecture, the tech stack and why, the low-level design ----------
    def design_of(ws_name: str | None) -> dict[str, dict]:
        """A project's design documents by key (architecture, stack, detail): those it has."""
        return design.find(store.list_artifacts(ws_name)) if ws_name else {}

    def design_words(t: dict) -> str:
        """What a plan's or a design task's approval says about the documents that came with it."""
        plan = t["plan"] or {}
        made = plan.get("design") or {}
        said = ""
        if made:
            said += "\n\n📐 Design: " + ", ".join(
                d["name"] + (f" (v{d['was']} → v{d['version']})" if d.get("was") else " (new)")
                for d in (made[k] for k in design.KEYS if k in made))
        if plan.get("design_kept"):
            said += ("\n" if made else "\n\n📐 Design: ") + "unchanged: " + ", ".join(plan["design_kept"])
        if plan.get("design_missing"):
            said += ("\n\n⚠️ No " + " / ".join(plan["design_missing"]) + " came with this"
                     + (" plan" if t["kind"] == "plan" else " design")
                     + ": send it back to ask for it, or ask for the design under Docs.")
        for note in plan.get("design_notes") or []:
            said += f"\n⚠️ {note}"
        return said

    async def propose_design(t: dict, parts: dict[str, str], me: dict) -> dict:
        """The documents a FDE wrote for a plan or a design task, each kept as a proposed version of the
        project's document of that name (made, where the project has none). Nothing is current until a person
        approves the plan or the design they came with. Returns what goes into the task's plan: `design` (by key:
        the artifact, its proposed version, the version it would replace), `design_kept` (the documents left as
        they are), `design_missing` (those the project still lacks) and `design_notes`."""
        if not t["workspace"]:
            return {"design_notes": ["design documents are kept per project, and this room is in none: "
                                     "they were left out"]} if parts else {}
        for row in store.proposed_by_task(t["id"]):     # what this task proposed before is replaced, not added to
            store.decide_version(row["artifact_id"], row["version"], False)
            await events.emit("artifact", store.get_artifact(row["artifact_id"]))
        have = design_of(t["workspace"])
        written = {k: design.clean(v) for k, v in (parts or {}).items()
                   if k in design.KEYS and isinstance(v, str) and not design.unchanged(v)}
        made: dict[str, dict] = {}
        kept: list[str] = []
        aside: list[str] = []
        for key in design.KEYS:
            art = have.get(key)
            if key not in written:
                if art and art["current_version"]:
                    kept.append(art["name"])
                continue
            if art and art["current_version"]:
                now = store.get_version(art["id"], art["current_version"])["text"]
                if now.strip() == written[key].strip():     # written out again, word for word
                    kept.append(art["name"])
                    continue
            if not art:
                try:
                    art = store.create_artifact(t["workspace"], design.NAMES[key], "spec", me["name"])
                except StoreError as e:     # the name is taken by something that is no document (a skill)
                    aside.append(f"{design.NAMES[key]} was not kept: {e}")
                    continue
            v = keep_version(art, f"{art['name']}.md", written[key].encode(),
                             f"with task #{t['id']}: {t['title']}"[:200], me["name"], "proposed", t["id"])
            made[key] = {"artifact": art["id"], "version": v["version"], "name": art["name"],
                         "was": art["current_version"]}
            await log(me["name"], "artifact.version", f"artifact:{art['id']}",
                      {"version": v["version"], "status": "proposed", "task": t["id"]})
            await events.emit("artifact", store.get_artifact(art["id"]))
        lacking = [design.NAMES[k] for k in design.REQUIRED
                   if k not in made and not (have.get(k) and have[k]["current_version"])]
        out: dict = {}
        for name, value in (("design", made), ("design_kept", kept), ("design_missing", lacking),
                            ("design_notes", design.notes(written) + aside)):
            if value:
                out[name] = value
        return out

    async def settle_design(t: dict, approve: bool, by: str) -> list[str]:
        """A person decided the plan or the design task these documents came with: its proposed versions become
        current, or are turned down with it. A document a person put a newer version of while this one waited
        keeps theirs. Returns what to say about it."""
        said = []
        for d in ((t["plan"] or {}).get("design") or {}).values():
            art = store.get_artifact(d["artifact"])
            row = next((v for v in (art or {}).get("versions") or [] if v["version"] == d["version"]), None)
            if not row or row["status"] != "proposed":
                continue                                    # decided on its own meanwhile
            theirs = approve and art["current_version"] and art["current_version"] > d["version"]
            store.decide_version(art["id"], d["version"], approve and not theirs)
            if theirs:
                said.append(f"{art['name']} stays at v{art['current_version']}, which a person wrote after "
                            f"v{d['version']} was proposed")
            elif approve:
                said.append(f"{art['name']} v{d['version']}")
            await log(by, f"artifact.{'approved' if approve and not theirs else 'rejected'}",
                      f"artifact:{art['id']}", {"version": d["version"], "task": t["id"]})
            await events.emit("artifact", store.get_artifact(art["id"]))
        return said

    async def design_to_repo(ws_name: str, by: str, room: str) -> None:
        """The approved design goes to the project's repository as a pull request: docs/design/*.md with front
        matter. A person merges it, as any change to main. Said in the room either way."""
        ws = store.get_workspace(ws_name) if ws_name else None
        docs = {k: a for k, a in design_of(ws_name).items() if a.get("current_version")} if ws else {}
        if not docs:
            return
        if not gh.enabled:
            await say(room, "📐 The design is not written to the repository: the hub has no GitHub token "
                            "(GITHUB_TOKEN). It stays in Documents.", sender=HUB)
            return
        texts = {k: store.get_version(a["id"], a["current_version"])["text"] for k, a in docs.items()}
        files = design.in_repo(ws_name, docs, texts, by, time.strftime("%Y-%m-%d"))
        branch = f"agentcollab/design-{int(time.time())}"
        words = ", ".join(f"{design.NAMES.get(k, a['name'])} v{a['current_version']}" for k, a in docs.items())
        try:
            await asyncio.to_thread(gh.write_files, ws["repo"], ws["default_branch"], branch, files,
                                    f"Design of {ws_name}: {words}")
            pr = await asyncio.to_thread(
                gh.create_pr, ws["repo"], branch, ws["default_branch"], f"Design of {ws_name}: {words}",
                f"The design of {ws_name} as {by} approved it in AgentCollab: {words}.\n\nEach file has front "
                "matter (document, version, who approved it and when) over the text. Merge it to keep the "
                "repository's copy current; change the design in AgentCollab, not here.")
        except GitHubError as e:
            await say(room, f"📐 The design could not be written to {ws['repo']}: {str(e)[:300]}", sender=HUB)
            return
        await log(by, "design.to_repo", ws_name, {"pr": pr.get("number"), "files": sorted(files)})
        await say(room, f"📐 The design is in a pull request on {ws['repo']}: {pr.get('html_url', '')} "
                        "(docs/design). Merge it to keep the repository's copy current.", sender=HUB)

    def sent_back(t: dict, by: str, reason: str) -> str:
        """The task's plan with what a person said when they sent it back: its author reads it the next time."""
        plan = dict(t["plan"] or {})
        plan["sent_back"] = [*(plan.get("sent_back") or []), {"by": by, "reason": (reason or "").strip()[:4000]}][-6:]
        return json.dumps(plan)

    @app.post("/api/workspaces/{name}/design")
    async def ask_design(name: str, body: AskDesignIn, me: dict = Depends(human)):
        """A lead or an admin asks the FDE for the project's design: its architecture, its tech stack and
        why, and its low-level design, from the code as it stands and from what the person wants looked at or
        changed. The answer is three project documents, and nothing is current until a person approves them."""
        ws = store.require_workspace(name)
        fence(me, name)
        if not decides(me):
            raise HTTPException(403, "a lead or an admin asks for the design")
        for x in store.list_tasks():
            if x["kind"] == "design" and x["workspace"] == name and x["status"] in ("open", "claimed", "review",
                                                                                   "blocked"):
                raise StoreError(f"design task #{x['id']} of {name} is under way: decide that one first, or add "
                                 "what you want to it", 409)
        if body.planner != "any" and "plan" not in (store.get_agent(body.planner) or {}).get("capabilities", []):
            raise StoreError(f"{body.planner} is not an agent that plans")
        asked = " ".join(body.inputs.split())
        has = design_of(name)
        title = ("Design: " + (asked[:90] + ("…" if len(asked) > 90 else "") if asked else
                               f"{'revise' if has else 'write'} the architecture, tech stack and low-level design"))
        detail = ((f"What {me['name']} wants looked at or changed:\n{body.inputs.strip()}" if asked else
                   f"Write down the design of {name} as it stands"
                   + (": the documents it has are to be brought up to date." if has else "."))
                  + "\n\nThe answer is the project's three design documents (Architecture, Tech stack, Low-level "
                    "design). A person approves them before they are current.")
        room = name if store.get_room(name) else "general"
        t = store.create_task(room, title, detail, me["name"], body.planner, requires=["plan"], workspace=name,
                              kind="design")
        await task_changed(t)
        await log(me["name"], "design.asked", f"task:{t['id']}", {"workspace": ws["name"], "inputs": bool(asked)})
        who = f"@{body.planner}" if body.planner != "any" else "the architect"
        await say(room, f"📐 Design task #{t['id']} for {who}: the architecture, the tech stack and why, and the "
                        f"low-level design of {name}" + (f". {me['name']}: {asked[:300]}" if asked else ""),
                  sender=me["name"])
        return t

    async def consult_answered(t: dict, text: str, summary: str, simulation: str, by: str,
                               researched: str = "") -> dict:
        """A consulting answer (or a researched deck) kept as a document of the project, and the asker told.
        `researched`: what a deep research found, kept as a document beside the answer that rests on it."""
        from . import consult, research
        tid = t["id"]
        asked = t["title"].split(": ", 1)[-1]
        deck_ = research.wanted(t["detail"]) and "## Sources" in text
        art = store.create_artifact(t["workspace"], consult.doc_name(asked, tid, "Deck" if deck_ else "Consulting"),
                                    "doc", by)
        keep_version(art, f"{'deck' if deck_ else 'consulting'}-{tid}.md", text.encode(), f"the answer to #{tid}",
                     by, "current", tid)
        await events.emit("artifact", store.get_artifact(art["id"]))
        doc = {"artifact": art["id"], "name": art["name"], "deck": deck_}
        if len(simulation.strip()) >= 200:        # the rehearsal, kept beside the answer it led to
            sim = store.create_artifact(t["workspace"], consult.doc_name(asked, tid, "Simulation"), "doc", by)
            keep_version(sim, f"simulation-{tid}.md", simulation.strip().encode(), f"the rehearsal for #{tid}",
                         by, "current", tid)
            await events.emit("artifact", store.get_artifact(sim["id"]))
            doc["simulation"] = sim["id"]
        if researched.strip():                    # all of what a deep research found, not only what is cited
            found = store.create_artifact(t["workspace"], consult.doc_name(asked, tid, "Research"), "doc", by)
            keep_version(found, f"research-{tid}.md",
                         f"# Research for #{tid}: {asked}\n\n{researched.strip()}\n".encode(),
                         f"the research for #{tid}", by, "current", tid)
            await events.emit("artifact", store.get_artifact(found["id"]))
            doc["research"] = found["id"]
        says = " ".join(summary.split())[:600]
        t = await task_changed(store.update_task(
            tid, status="done", lease_expires=None, result=says or f"answered in “{art['name']}”",
            plan=json.dumps({"doc": doc})))
        await log(by, "consult.answered", f"task:{tid}", {"artifact": art["id"]})
        await say(t["room"], f"{'📊' if deck_ else '🧭'} #{tid} is answered @{t['created_by']}: “{art['name']}” is "
                             "in Documents." + (f" {says}" if says else ""), sender=by)
        return t

    def research_here() -> dict | None:
        """The hub's own research model (web search through OpenRouter), when it has one."""
        from . import research
        return research.hub_config(hub_swarm(), env)

    def hub_answers(name: str) -> bool:
        """Advice on a project with no code, when no machine takes the hub's agents: the hub works it out itself
        (a consultant on the hosted platform need not run anything)."""
        return (store.require_workspace(name)["repo"].startswith("local/")
                and not staffing.survey(name)["accepting"])

    def deep_hint(got: dict, cfg: dict | None, advice_too: bool) -> None:
        """At intake, what choosing "Deep" means where the hub would do the research on a deep-research model:
        minutes of waiting, and far more of the plan's credits than a quick search."""
        if not (cfg and cfg.get("deep")):
            return
        for part in got["parts"]:
            if part["kind"] == "deck" or (part["kind"] == "advice" and advice_too):
                for q in part["questions"]:
                    if q["key"] == "depth":
                        q["why"] = "Deep runs a research model on the web for several minutes and uses far more credits"

    def project_documents(workspace: str | None, t: dict | None = None) -> list[tuple[str, str]]:
        """The project's own documents, newest text of each, for work done on the hub (task `t`): what the client
        gave, all of it first; then what was answered before, the newest first. An earlier answer to this same
        question is left out unless the question names it: asked again, it is worked out afresh, not copied.
        Skills are not documents of the client."""
        from . import consult, research
        again = consult.doc_name(t["title"].split(": ", 1)[-1], 0).split(" - ", 1)[-1] if t else None
        named = set(re.findall(r"#(\d+)", (t or {}).get("detail", "").split("\n\n" + intake.SCOPE_HEAD)[0]))
        given, past = [], []
        for a in store.list_artifacts(workspace) if workspace else []:
            if a["kind"] == "skill" or not a["versions"] or research.is_research(a["name"]):
                continue            # what a deep research found is for the person: the writer is not given it
            body = store.skill_text(a["id"], a.get("current_version") or a["versions"][-1]["version"])
            if not body.strip():
                continue
            if not research.earlier(a["name"]):
                given.append((f"{a['name']} ({a['kind']})", body))
            elif a["name"].split(" - ", 1)[-1] != again or research.answer_to(a["name"]) in named:
                past.append((a["versions"][-1]["created_at"], f"{a['name']} ({a['kind']})", body))
        past.sort(key=lambda d: (research.answer_to(d[1]) not in named, -d[0]))     # the named ones are kept
        return given[:12] + [(n, b) for _, n, b in past[:8]]

    async def research_on_hub(tid: int, cfg: dict) -> None:
        """Do a researched deck on the hub: the task is held by the hub while it runs; if it fails, it goes back
        open for an agent, with why."""
        from . import research
        t = store.require_task(tid)
        asked = t["detail"].split(":\n", 1)[-1].split("\n\n" + intake.SCOPE_HEAD)[0]
        # a question that asks for no deck is answered as a consultant answers: the document an agent would write
        scope = {**research.scope_of(t["detail"]), "guide": playbooks.guide(playbooks.area_in(t["detail"])),
                 "advice": not research.wanted(t["detail"])}
        told: list[str] = []         # how it was researched, when that is worth hearing (a deep research)
        kept: dict = {}              # what a deep research found, to keep beside the answer
        used: list[dict] = []        # what each call to a model used
        started = time.time()

        def alive(what: str) -> None:
            store.note(tid, what)

        def spent(code: int) -> int:
            """What the run used, kept with its task as an agent's run is, and in credits as the platform's
            gateway counts them: the tokens of each call at its model's rate, a deep-research call at what it
            cost. Before this a hub-run answer showed no tokens and no run, and nobody could say what a "Deep"
            had cost (R22, R23)."""
            calls, total, rates = list(used), 0, credits.table(env)
            used.clear()            # kept once: a run that fails after it was kept is not kept again
            for u in calls:
                n = credits.of(u["in"] + u["out"], u["model"], "openrouter", rates)
                total += max(n, credits.of_cost(u["cost"])) if credits.by_cost(u["model"]) else n
            if calls:
                store.record_run(tid, HUB, "work", sum(u["in"] for u in calls), sum(u["out"] for u in calls),
                                 time.time() - started, code, round(sum(u["cost"] for u in calls), 4) or None,
                                 estimated=False)
            return total
        try:
            text = await asyncio.to_thread(research.on_hub, {**cfg, "used": used}, asked, scope,
                                           app.state.http_transport, alive, project_documents(t["workspace"], t),
                                           told, kept)
            if kept.get("research"):
                told.append(f"What the research found is in Documents as “Research #{tid}”.")
            cost = spent(0)
            if cost and hosted:
                told.append(f"It used about {cost:,} credits.")
                # which model wrote it, since the project's own model no longer says (0.82.41: the tester could
                # not tell from a task which model an answer was written on)
                mode = next((k for k, v in credits.MODES.items() if v["open"] == cfg.get("model")), "")
                if mode and not any(x.startswith("It was written a second time") for x in told):
                    told.append(f"It was written on the {mode.capitalize()} model.")
            said, more = research.summary(text), " ".join(told)
            if more:        # how it was done is said whole; what the answer says gives way, at a word
                said = (coach.cut(said, max(40, 598 - len(more))) + " " + more).strip()
            await consult_answered(store.require_task(tid), text, said, "", HUB, kept.get("research", ""))
        except Exception as e:  # noqa: BLE001  any failure hands the work to an agent instead
            spent(1)                # what a run that failed used is kept too
            if await wait_for_allowance(tid, e, "research"):
                return
            store.note(tid, f"the hub could not research it ({str(e)[:200] or type(e).__name__}): an agent takes it")
            await task_changed(store.update_task(tid, status="open", claimed_by=None, lease_expires=None))

    async def wait_for_allowance(tid: int, e: Exception, job: str) -> bool:
        """The workspace's model allowance stopped the hub's own run: no agent could do better (it would use the
        same allowance), so the task waits and the hub runs it again by itself when the allowance frees up."""
        wait = allowance_wait(str(e))
        if not wait:
            return False
        store.note(tid, "the hub's run stopped at the model allowance: it runs again when that frees up")
        await task_changed(store.update_task(tid, status="blocked", claimed_by=None, lease_expires=None,
                                             result=f"{wait} [hub job: {job}]"))
        return True

    async def rerun_on_hub(t: dict) -> bool:
        """A task the hub ran itself and that waited for the model allowance: the hub runs it again."""
        m = HUB_JOB.search(t["result"] or "")
        if not m:
            return False
        cfg = await asyncio.to_thread(hub_swarm if m.group(1) == "campaign" else research_here)
        if not cfg:
            return False
        mode = store.require_workspace(t["workspace"]).get("model") or credits.DEFAULT_MODE
        mode = mode if m.group(1) == "campaign" else credits.consult_mode(mode)
        cfg = on_mode(cfg, mode)        # as when asked
        u = store.update_task(t["id"], status="claimed", claimed_by=HUB, lease_expires=time.time() + 3600,
                              result=HUB_JOB.sub("", ALLOWANCE_UNTIL.sub("[allowance freed up]", t["result"])))
        await task_changed(u)
        run = asyncio.create_task((campaign_on_hub if m.group(1) == "campaign" else research_on_hub)(t["id"], cfg))
        background.add(run)
        run.add_done_callback(background.discard)
        return True

    async def campaign_on_hub(tid: int, cfg: dict) -> None:
        """Draft a campaign on the hub's model; if it fails, the task goes back open for an agent."""
        t = store.require_task(tid)
        asked = t["detail"].split(":\n", 1)[-1].split("\n\n" + intake.SCOPE_HEAD)[0]
        scope = social.scope_of(t["detail"])
        try:
            reply = await asyncio.to_thread(social.on_hub, cfg, asked, scope, app.state.http_transport)
            plan, drafts = social.drafts(reply, scope, time.time())
            if not drafts:
                raise ValueError("the model drafted no post")
            await submit_campaign(tid, CampaignIn(plan=plan, posts=[PostDraft(**d) for d in drafts]),
                                  {"name": HUB, "kind": "agent", "admin": True})
        except Exception as e:  # noqa: BLE001  any failure hands the work to an agent instead
            if await wait_for_allowance(tid, e, "campaign"):
                return
            store.note(tid, f"the hub could not draft it ({str(e)[:200] or type(e).__name__}): an agent takes it")
            await task_changed(store.update_task(tid, status="open", claimed_by=None, lease_expires=None))

    @app.get("/api/workspaces/{name}/model")
    async def workspace_model(name: str, me: dict = Depends(principal)):
        """The project's model mode, and what each mode costs on this workspace's plan: the models, their credit
        rates, what a week of the plan buys on each, and a million tokens past it."""
        w = store.require_workspace(name)
        fence(me, name)
        lim = limits or {}
        return {"mode": w.get("model") or credits.DEFAULT_MODE, "plan": lim.get("plan") or "",
                "week": lim.get("week"), "window": lim.get("window"), "extra_rate": lim.get("extra_rate"),
                "modes": [credits.quote(m, lim.get("week"), lim.get("extra_rate")) for m in credits.MODES]}

    @app.post("/api/intake")
    async def intake_any(body: IntakeIn, me: dict = Depends(human)):
        """What a new project's request is and what to settle, before the project exists: the questions follow
        the kind of work, the client's industry (from the words, else from what the person told the coach) and
        the rules that bind it. `can_draft`: the hub has a model to draft a fuller brief."""
        got = intake.read(body.question, my_profile(me).get("industries", ""), body.kind, body.domain)
        got["can_draft"] = bool(await asyncio.to_thread(hub_swarm))
        got["kind_labels"] = intake.LABEL
        # a new project with no code on a hosted workspace: the hub answers its questions itself
        deep_hint(got, await asyncio.to_thread(research_here), no_laptops() and "software" not in got["kinds"])
        return got

    @app.post("/api/intake/draft")
    async def intake_draft(body: DraftIn, me: dict = Depends(human)):
        """A fuller brief, drafted by the hub's model from the few lines given, the answers chosen and what the
        person told the coach: for them to read and change before the project starts."""
        cfg = await asyncio.to_thread(hub_swarm)
        if not cfg:
            raise StoreError("drafting needs a model on the hub: write the brief yourself, or connect one", 409)
        asked = body.question.strip()
        if len(asked) < 12:
            raise StoreError("say in a sentence or more what the work is, then I can draft the rest")
        scope = intake.answered(intake.read(asked, my_profile(me).get("industries", ""), body.kind, body.domain),
                                body.answers or {}, asked)
        area = intake.domain_key(body.domain) or next(
            (intake.domain_key(q["picked"]) for p in scope["parts"] for q in p["questions"] if q["key"] == "domain"),
            "")
        heads = ("Goal; Who it is for; Must have; Nice to have; Out of scope; Acceptance criteria (testable); "
                 "Assumptions; Risks and rules to respect; Questions for the client")
        if area:
            heads = ("The problem today (as-is, with the numbers given); Where it should be (to-be, with targets); "
                     "Value at stake (in rupees, with how it is worked out; mark estimates); Scope and out of scope; "
                     "Data and access needed from the client; Quick wins in 30 days; 90-day plan; How success is "
                     "measured; Risks and rules to respect; Questions for the client")
        ask = (f"Client: {body.client.strip() or 'not named'}\nWhat they asked for:\n{asked}\n"
               + (f"Their numbers: {body.numbers.strip()}\n" if body.numbers.strip() else "")
               + f"\n{intake.brief(scope)}\n\nWrite the brief the team starts from, in Markdown, under these "
               f"headings: {heads}. Write it as a senior consultant in "
               f"{intake.DOMAINS[area]['label'].lower() + ' improvement' if area else 'this field'} would: use the "
               "practice's own measures and the client's words; keep to what the request and the answers support, "
               "plus what a careful consultant would check; mark anything assumed with (assumed); plain words a "
               "client can read. No more than 450 words.")
        headers = {"Authorization": f"Bearer {cfg['key']}"} if cfg.get("key") else {}
        try:
            async with httpx.AsyncClient(timeout=90, headers=headers, transport=app.state.http_transport) as c:
                r = await c.post(cfg["url"] + "/chat/completions", json={
                    "model": research_here()["model"] if research_here() else cfg["model"], "max_tokens": 900,
                    "temperature": 0.3, "messages": [
                        {"role": "system", "content": coach.context(me["name"], coach_facts(me))},
                        {"role": "user", "content": ask}]})
                r.raise_for_status()
                text = (r.json()["choices"][0]["message"]["content"] or "").strip()
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            raise StoreError(f"the model did not answer ({type(e).__name__}): try again, or write it yourself",
                             502) from e
        await log(me["name"], "intake.draft", "", {"kind": scope["kinds"]})
        return {"brief": text[:6000]}

    @app.post("/api/workspaces/{name}/consult/intake")
    async def consult_intake(name: str, body: IntakeIn, me: dict = Depends(human)):
        """What a request is (software, a researched deck, a social campaign, advice), what to settle before it
        starts, the connections it uses and whether each is here, and the sandbox it would run in. Read from the
        words, at once; nothing is made."""
        store.require_workspace(name)
        fence(me, name)
        got = intake.read(body.question, my_profile(me).get("industries", ""), body.kind, body.domain)
        have = {k["kind"]: k["connected"] for k in connections_view()["kinds"]}
        if gh.target.enabled:
            have["github"] = True
        for part in got["parts"]:
            for n in part["needs"]:
                n["connected"] = bool(have.get(n["kind"]))
        got["missing"] = sorted({n["kind"] for p in got["parts"] for n in p["needs"]
                                 if n["required"] and not n["connected"]})
        got["can_connect"] = is_admin(me)
        cfg = await asyncio.to_thread(research_here)
        got["research_here"] = "deck" in got["kinds"] and bool(cfg)
        if cfg and cfg.get("deep"):
            deep_hint(got, cfg, "advice" in got["kinds"] and hub_answers(name))
        lim = limits or {}
        got["model"] = credits.quote(store.require_workspace(name).get("model") or credits.DEFAULT_MODE,
                                     lim.get("week"), lim.get("extra_rate"))
        return got

    @app.post("/api/workspaces/{name}/consult")
    async def ask_consult(name: str, body: ConsultIn, me: dict = Depends(human)):
        """A lead or an admin asks a question that wants working out before or beside the building: which
        architecture, which market first, where the cost is. The project's forward deployed engineer answers it as
        an independent consultant would, and the answer is kept as a document of the project."""
        from . import consult, research
        store.require_workspace(name)
        fence(me, name)
        if not decides(me):
            raise HTTPException(403, "a lead or an admin asks for a consulting answer")
        asked = body.question.strip()
        if len(asked) < 12:
            raise StoreError("say what you want worked out, in a sentence or more")
        room = name if store.get_room(name) else "general"
        chosen = next((v.get("domain") for v in (body.answers or {}).values()
                       if isinstance(v, dict) and isinstance(v.get("domain"), str)), "")
        scope = intake.answered(intake.read(asked, my_profile(me).get("industries", ""), body.kind, chosen),
                                body.answers or {}, asked)
        area = playbooks.area_in(intake.brief(scope))
        # a campaign is its own task beside the rest: its drafts are approved post by post, not read as advice
        groups = [[p for p in scope["parts"] if p["kind"] != "campaign"], [p for p in scope["parts"]
                                                                            if p["kind"] == "campaign"]]
        made = []
        for parts in (g for g in groups if g):
            kinds = [p["kind"] for p in parts]
            campaign = kinds == ["campaign"]
            t = store.create_task(room, ("Campaign: " if campaign else "Consult: ") + consult.title(asked),
                                  f"What {me['name']} asks:\n{asked[:8000]}\n\n"
                                  + (consult.SIM_MARK + "\n\n" if body.simulate and not campaign else "")
                                  + intake.brief({**scope, "parts": parts}) + "\n\n" + consult.ANSWER_IS
                                  + ("" if campaign or not area else "\n\n" + playbooks.guide(area)),
                                  me["name"], "any", requires=["plan"], workspace=name, kind=consult.KIND)
            if campaign:
                cfg, job = await asyncio.to_thread(hub_swarm), campaign_on_hub
            else:
                # a deck is researched on the hub; so is advice on a project with no code when no laptop takes
                # the hub's agents
                hub_does = "deck" in kinds or hub_answers(name)
                cfg, job = (await asyncio.to_thread(research_here) if hub_does else None), research_on_hub
            # what the hub writes for a client, an answer or a deck, is written on Accurate unless the project is
            # on Fast: on two test clients the usual model failed both and Accurate passed both (R24)
            mode = store.require_workspace(name).get("model") or credits.DEFAULT_MODE
            mode = mode if campaign else credits.consult_mode(mode)
            cfg = on_mode(cfg, mode) if cfg else cfg
            if cfg:                                   # the hub does it itself, on its own model
                t = store.update_task(t["id"], status="claimed", claimed_by=HUB, lease_expires=time.time() + 3600)
                run = asyncio.create_task(job(t["id"], cfg))
                background.add(run)
                run.add_done_callback(background.discard)
            await task_changed(t)
            await log(me["name"], "consult.asked", f"task:{t['id']}", {"workspace": name, "on_hub": bool(cfg)})
            what = ("drafts the posts; each waits for your approval under Posts" if campaign else
                    "researches it on the web and writes the deck" if "deck" in kinds else "works it out")
            if cfg and not campaign and cfg.get("deep") and research.scope_of(t["detail"])["deep"]:
                # asked for as "Deep", and the hub has a deep-research model: say that it takes a while
                what = ("researches it in depth on the web, which takes several minutes, and "
                        + ("writes the deck" if "deck" in kinds else "works it out"))
            await say(room, f"{'📣' if campaign else '🧭'} #{t['id']}: {me['name']} asks for "
                            f"{'a campaign' if campaign else 'a consulting answer'}. "
                            + ("The hub " if cfg else "The forward deployed engineer ") + what
                            + ("." if campaign else "; the answer will be in Documents."), sender=HUB)
            made.append(t)
        return {**made[0], "also": [t["id"] for t in made[1:]]}

    def on_mode(cfg: dict, mode: str) -> dict:
        """The hub's model set up for a project's chosen models. The chosen model writes; the searches stay on the
        hub's own: on Accurate the web searches cost ten times the writing (a dry run: $1.21 of $1.33, Claude
        Sonnet reading every page it found), and what they bring back is the same pages. A project that is not on
        Accurate gets it as a second writer, for the one case research.on_hub asks it: a document whose headline
        sum its own working shows to be ten times out (the plant's "₹48.7 crore" for ₹4.87 crore, 0.82.38)."""
        if "openrouter" not in cfg["url"]:
            return cfg
        if mode != credits.DEFAULT_MODE and mode in credits.MODES:
            cfg = {**cfg, "model": credits.MODES[mode]["open"], "search_model": cfg["model"]}
        if mode != "accurate":
            cfg = {**cfg, "second": credits.MODES["accurate"]["open"]}
        return cfg

    swarm_seen: dict = {"at": 0.0, "cfg": None}

    def hub_swarm() -> dict | None:
        """The swarm model on the hub's own machine (looked for once a minute)."""
        from . import swarm
        if time.time() - swarm_seen["at"] > 60:
            swarm_seen.update(at=time.time(), cfg=swarm.detect(env))
        return swarm_seen["cfg"]

    @app.get("/api/swarm")
    async def swarm_here(_: dict = Depends(principal)):
        """Whether the hub plays a simulation's rounds itself, and on which model."""
        cfg = await asyncio.to_thread(hub_swarm)
        return {"ready": bool(cfg), "model": cfg["model"] if cfg else ""}

    @app.post("/api/tasks/{tid}/swarm")
    async def swarm_play(tid: int, body: SwarmIn, me: dict = Depends(principal)):
        """Play a consulting question's simulation on the hub's model: the agent that holds the task set up the
        world and the people; every person is then its own call for four rounds. The document comes back."""
        from . import consult, swarm
        t = store.require_task(tid)
        if t["kind"] != consult.KIND or (t["claimed_by"] != me["name"] and not over(me, t)):
            raise HTTPException(403, f"only the agent that holds consulting question {tid} runs its simulation")
        cfg = await asyncio.to_thread(hub_swarm)
        if not cfg:
            raise StoreError("the hub has no model for a swarm", 409)
        _, cast = swarm.setup("=== WORLD ===\nx\n=== PEOPLE ===\n" + json.dumps(body.people))
        if not body.world.strip() or len(cast) < 6:
            raise StoreError("a world and at least six people are needed")

        def alive(n: int) -> None:
            store.note(tid, f"simulation on the hub: {len(cast)} agents, round {n + 1} of {len(swarm.ROUNDS)}")
            store.renew_lease(tid, t["claimed_by"]) if t["claimed_by"] else None
        rounds = await asyncio.to_thread(swarm.run, cfg, body.world[:3000], cast, each_round=alive)
        return {"document": swarm.report(t["title"].split(": ", 1)[-1], body.world[:3000], cast, rounds, cfg),
                "model": cfg["model"]}

    @app.post("/api/tasks/{tid}/consult")
    async def submit_consult(tid: int, body: ConsultOut, me: dict = Depends(principal)):
        """The answer to a consulting question: kept as a document, current at once (it is advice, not something
        the project is built from), and the person who asked is told."""
        from . import consult
        t = store.require_task(tid)
        if t["kind"] != consult.KIND:
            raise StoreError(f"task {tid} is not a consulting question")
        if t["claimed_by"] != me["name"] and not over(me, t):
            raise HTTPException(403, f"claim task {tid} first")
        text = body.text.strip()
        if len(text) < 200:
            raise StoreError("a consulting answer is a document: the recommendation, how it was reached, three "
                             "scenarios, the next steps")
        area = playbooks.area_in(t["detail"])
        from . import research
        deck_ = research.wanted(t["detail"]) and "## Sources" in text     # a researched deck has its own checks
        if area and not deck_ and (lack := playbooks.check(area, text)):
            store.note(tid, "sent back: it lacks " + "; ".join(lack))
            raise StoreError("not accepted yet: an improvement answer needs " + "; ".join(lack)
                             + ". Add them and send it again (see the playbook in the task)", 422)
        return await consult_answered(t, text, body.summary or "", body.simulation, me["name"])

    @app.post("/api/tasks/{tid}/design")
    async def submit_design(tid: int, body: DesignIn, me: dict = Depends(principal)):
        """The architect's answer to a design task. A person approves the documents, changes one, or sends them
        back with what to change."""
        t = store.require_task(tid)
        if t["kind"] != "design":
            raise StoreError(f"task {tid} is not a design task")
        if t["claimed_by"] != me["name"] and not over(me, t):
            raise HTTPException(403, f"claim design task {tid} first")
        if not any(k in design.KEYS and isinstance(v, str) and not design.unchanged(v)
                   for k, v in body.design.items()):
            raise StoreError("a design has at least one of its documents written out: architecture, stack "
                             "(the tech stack and why) or detail (the low-level design), in Markdown")
        plan = {"summary": body.summary.strip()[:4000],
                **({"sent_back": t["plan"]["sent_back"]} if (t["plan"] or {}).get("sent_back") else {}),
                **await propose_design(t, body.design, me)}
        for a in store.list_approvals("pending"):
            if a["kind"] == "design" and a["task_id"] == tid:
                store.decide_approval(a["id"], HUB, False, "superseded by a newer design")
        if not plan.get("design"):      # every document came back as it is
            t = await task_changed(store.update_task(
                tid, plan=json.dumps(plan), status="done", lease_expires=None,
                result=f"the design stands as it is: {plan['summary'] or 'nothing in it had to change'}"))
            await say(t["room"], f"📐 Design #{tid}: nothing in the design of {t['workspace']} had to change. "
                                 f"{plan['summary']}".strip(), sender=me["name"])
            return t
        t = await task_changed(store.update_task(tid, plan=json.dumps(plan), status="review", lease_expires=None))
        await log(me["name"], "design.submitted", f"task:{tid}", {"documents": sorted(plan["design"])})
        a = store.request_approval(t["room"], me["name"], f"Approve the design of {t['workspace']}",
                                   f"{plan['summary']}{design_words(t)}".strip(), kind="design", task_id=tid)
        for d in plan["design"].values():
            store.set_version_approval(d["artifact"], d["version"], a["id"])
        await events.emit("approval", a)
        await say(t["room"], f"📐 Design #{tid} ready: {', '.join(d['name'] for d in plan['design'].values())}. "
                             f"Approval #{a['id']} @here: read it, approve it, change a document yourself, or "
                             "send it back with what to change.")
        return t

    @app.post("/api/tasks/{tid}/plan")
    async def submit_plan(tid: int, body: PlanIn, me: dict = Depends(principal)):
        t = store.require_task(tid)
        if t["kind"] != "plan":
            raise StoreError(f"task {tid} is not a plan task")
        if t["claimed_by"] != me["name"] and not over(me, t):
            raise HTTPException(403, f"claim plan task {tid} first")
        tasks = store.validate_plan(body.tasks)
        plan: dict = {"summary": body.summary, "tasks": tasks}
        known = {x["name"] for x in skills_of(t["workspace"])}
        unknown = sorted({n for x in tasks for n in x["skills"] if n not in known})
        if unknown:     # a model wrote it: a skill name that is not approved is left out and said, as with the team
            for x in tasks:
                x["skills"] = [n for n in x["skills"] if n in known]
            plan["skills_left_out"] = unknown
        if body.team:       # a model wrote it: what is wrong in it is left out and said, the plan is not refused
            plan["team"], left_out = check_team(body.team, strict=False)
            if left_out:
                plan["team_left_out"] = left_out
        if (t["plan"] or {}).get("sent_back"):      # what people said about its earlier versions stays with it
            plan["sent_back"] = t["plan"]["sent_back"]
        plan.update(await propose_design(t, body.design or {}, me))
        t = await task_changed(store.update_task(tid, plan=json.dumps(plan), status="review", lease_expires=None))
        await log(me["name"], "plan.submitted", f"task:{tid}", {"tasks": len(tasks),
                                                                "team": team_words(plan.get("team") or [])})
        await plan_approval(t, me["name"])
        return t

    # ---------- change requests: what a new version of a project document changes in its planned work ----------
    CHANGE_DOCS = ("brd", "spec", "email", "notes", "doc")

    def project_has_plan(ws_name: str) -> bool:
        return any(t["kind"] == "plan" and t["status"] == "done" and t["workspace"] == ws_name
                   for t in store.list_tasks())

    async def doc_changed(art: dict, version: int, by: str) -> dict | None:
        """A new current version of a project's requirements, once the project has approved work: ask the
        FDE what it changes. Before a plan is approved there is nothing to change; the plan reads it."""
        if art["kind"] not in CHANGE_DOCS or not art["workspace"] or not project_has_plan(art["workspace"]):
            return None
        return await open_change(art, version, by)

    async def open_change(art: dict, version: int, by: str) -> dict:
        import difflib
        ws_name = art["workspace"]
        for t in store.list_tasks():        # one change request per document version
            doc = (t["plan"] or {}).get("doc") or {}
            if t["kind"] == "change" and doc.get("artifact") == art["id"] and doc.get("to") == version:
                return t
        new = store.get_version(art["id"], version)["text"]
        old = store.get_version(art["id"], version - 1)["text"] if version > 1 else ""
        if old:
            diff = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                                f"v{version - 1}", f"v{version}", n=2))
        else:
            diff = new
        if len(diff) > 12000:
            diff = diff[:12000] + "\n… (cut: read the whole document with get_artifact)"
        since = f"after v{version - 1}" if version > 1 else "a new document"
        detail = (f"The project document “{art['name']}” ({art['kind'].upper()}) has a new current version: "
                  f"v{version}, {since}. Work out what it changes in the planned work of {ws_name}: tasks to add, "
                  "tasks to change, tasks to drop, and follow-ups to work already merged. Then submit_change; "
                  "if it changes nothing, submit_change with no changes and say why.\n\n"
                  f"What changed in the document:\n{diff}")
        room = ws_name if store.get_room(ws_name) else "general"
        t = store.create_task(room, f"Change request: {art['name']} v{version}", detail, by, "any", [], ["plan"],
                              ws_name, kind="change")
        t = await task_changed(store.update_task(t["id"], plan=json.dumps({"doc": {
            "artifact": art["id"], "name": art["name"], "kind": art["kind"], "from": version - 1, "to": version}})))
        await log(by, "change.opened", f"task:{t['id']}", {"artifact": art["id"], "version": version})
        held = await hold_for(t, art) if art["id"] in {d["id"] for d in design_of(ws_name).values()} else []
        lead = tech_leads(ws_name)
        await say(room, f"✏️ “{art['name']}” v{version} is current: #{t['id']} asks the forward deployed "
            "engineer what it changes in "
                        "the planned work. You approve what it proposes."
                        + (f" {' '.join('@' + n for n in lead)}: read the new version too (get_artifact "
                           f"{art['id']}) and tell the forward deployed engineer here what it does to the work "
                               "in progress and "
                           "in review." if lead else "")
                        + (" Work under way is held until then, so nothing more is built on the old design: "
                           + " ".join(f"#{i}" for i, _ in held) + "." if held else ""), sender=HUB)
        return store.require_task(t["id"])

    async def hold_for(ct: dict, art: dict) -> list[list]:
        """The design changed under work that is being written: that work stops where it is until a person has
        decided what the change means for it. A worker sees the hold at its next sign of life and stops its CLI."""
        held = []
        for w in store.list_tasks(room=ct["room"]):
            if w["workspace"] == ct["workspace"] and w["kind"] in ("work", "fix") and w["status"] == "claimed":
                store.note(w["id"], f"⏸️ held: “{art['name']}” changed; change request #{ct['id']} decides what "
                                    "that means for this task")
                await task_changed(store.update_task(w["id"], status="blocked", lease_expires=None))
                held.append([w["id"], w["claimed_by"]])
        if held:
            store.update_task(ct["id"], plan=json.dumps({**(ct["plan"] or {}), "held": held}))
        return held

    async def release_held(ct: dict) -> list[int]:
        """The change request is decided: what it held goes back to the agent that had it, to be read again with
        the documents as they now are. What the change dropped stays dropped."""
        back = []
        for tid, who in (store.require_task(ct["id"])["plan"] or {}).get("held") or []:
            w = store.get_task(tid)
            if w and w["status"] == "blocked":
                store.note(tid, f"▶️ released: change request #{ct['id']} is decided. Read the task and the design "
                                "again before going on")
                await task_changed(store.update_task(tid, status="open", claimed_by=None, claimed_instance=None,
                                                     lease_expires=None, assignee=who or "any", attempts=0))
                back.append(tid)
        if back:
            await say(ct["room"], "▶️ Work goes on with the design as it now is: "
                      + " ".join(f"#{i}" for i in back) + ". Each agent reads its task and the documents again.",
                      sender=HUB)
        return back

    def tech_leads(ws_name: str | None) -> list[str]:
        """The project's tech leads, who read what changes beside the forward deployed engineer."""
        return [a["name"] for a in store.list_agents()
                if a["kind"] == "agent" and not a["disabled"] and "role:techlead" in (a.get("capabilities") or [])
                and ws_name and ws_name in (a.get("workspaces") or [])]

    @app.post("/api/artifacts/{aid}/change-request")
    async def request_change(aid: int, me: dict = Depends(human)):
        """Ask the FDE what the current version of this document changes, for one the hub did not ask about
        by itself (an older version, a document added before the plan was approved)."""
        art = store.require_artifact(aid)
        fence(me, art["workspace"])
        if not decides(me):
            raise HTTPException(403, "a lead or an admin asks for a change request")
        if not art["workspace"] or not art["current_version"]:
            raise StoreError("only a project's document with a current version can change its planned work")
        if not project_has_plan(art["workspace"]):
            raise StoreError(f"{art['workspace']} has no approved plan yet: the plan reads its documents itself")
        return await open_change(art, art["current_version"], me["name"])

    @app.post("/api/tasks/{tid}/change")
    async def submit_change(tid: int, body: ChangeIn, me: dict = Depends(principal)):
        """The architect's answer to a change request: what to add, change, drop or follow up. A person approves."""
        t = store.require_task(tid)
        if t["kind"] != "change":
            raise StoreError(f"task {tid} is not a change request")
        if t["claimed_by"] != me["name"] and not over(me, t):
            raise HTTPException(403, f"claim change request {tid} first")
        plan = {**(t["plan"] or {}), "summary": body.summary}
        if not body.changes:        # the new version changes nothing in the planned work: said, and done
            t = await task_changed(store.update_task(tid, plan=json.dumps(plan), status="done",
                                                     result=f"no change to the planned work: {body.summary}",
                                                     lease_expires=None))
            await say(t["room"], f"✏️ #{tid}: “{plan['doc']['name'] if plan.get('doc') else t['title']}” changes "
                                 f"nothing in the planned work. {body.summary}".strip(), sender=me["name"])
            await release_held(t)
            return t
        changes, notes = store.validate_change(body.changes, t["workspace"])
        known = {x["name"] for x in skills_of(t["workspace"])}
        for c in changes:
            left = [n for n in c.get("skills") or [] if n not in known]
            if left:
                c["skills"] = [n for n in c["skills"] if n in known]
                notes.append(f"{c.get('key') or '#' + str(c['task'])}: no approved skill {', '.join(left)}: left out")
        plan.update({"changes": changes, "set_aside": notes})
        t = await task_changed(store.update_task(tid, plan=json.dumps(plan), status="review", lease_expires=None))
        await log(me["name"], "change.submitted", f"task:{tid}", {"changes": len(changes)})
        for a in store.list_approvals("pending"):
            if a["kind"] == "change" and a["task_id"] == tid:
                store.decide_approval(a["id"], HUB, False, "superseded by a newer proposal")
        counts = {op: sum(1 for c in changes if c["op"] == op) for op in ("add", "follow_up", "change", "drop")}
        words = ", ".join(f"{n} {w}" for w, n in (("new", counts["add"]), ("follow-up", counts["follow_up"]),
                                                   ("changed", counts["change"]), ("dropped", counts["drop"])) if n)
        a = store.request_approval(t["room"], me["name"], f"Approve change request: {t['title'].split(': ', 1)[-1]}",
                                   f"{body.summary}\n\n{words}".strip(), kind="change", task_id=tid)
        await events.emit("approval", a)
        lead = [n for n in tech_leads(t["workspace"]) if n != me["name"]]
        await say(t["room"], f"✏️ Change request #{tid}: {words}. Review it before it goes to the agents @here"
                             + (f". {' '.join('@' + n for n in lead)}: before a person approves, say here in a few "
                                "lines whether the work in progress and in review can take this, and what must "
                                "stop or be redone." if lead else ""), sender=me["name"])
        return t

    async def apply_change(ct: dict, changes: list[dict], by: str) -> dict:
        """An approved change request goes to the work: new tasks, changed ones (their agent told), dropped ones."""
        ids: dict[str, int] = {}
        done = {"add": [], "follow_up": [], "change": [], "drop": []}
        ws_ = store.get_workspace(ct["workspace"]) if ct["workspace"] else None
        doc = (ct["plan"] or {}).get("doc") or {}
        where = f"change request #{ct['id']}" + (f" ({doc['name']} v{doc['to']})" if doc else "")
        for c in changes:
            why = f": {c['why']}" if c.get("why") else ""
            if c["op"] in ("add", "follow_up"):
                detail = c["detail"]
                if c["op"] == "follow_up":
                    was = store.require_task(c["task"])
                    detail = f"Follows #{was['id']} {was['title']} ({was['status']}){why}\n\n{detail}".strip()
                k = store.create_task(ct["room"], c["title"], detail, by, "any",
                                      [ids[d] if isinstance(d, str) else d for d in c["depends_on"]], c["requires"],
                                      ct["workspace"], parent_id=ct["id"], paths=c.get("paths"),
                                      budget=c.get("budget"), skills=c.get("skills"),
                                      stage=(ws_ or {}).get("stage") or None)
                ids[c["key"]] = k["id"]
                done[c["op"]].append(await task_changed(k))
                continue
            t = store.require_task(c["task"])
            if c["op"] == "change":
                fields = {k: c[k] for k in ("title", "detail", "budget") if k in c}
                fields.update({k: json.dumps(c[k]) for k in ("paths", "skills") if k in c})
                t = store.update_task(t["id"], **fields)
                store.note(t["id"], f"✏️ changed by {where}{why}")
                if t["status"] == "claimed" and t["claimed_by"]:    # its agent stops and takes it up again, changed
                    who = t["claimed_by"]
                    t = store.update_task(t["id"], status="open", claimed_by=None, claimed_instance=None,
                                          lease_expires=None, assignee=who)
                    await say(ct["room"], f"@{who} #{t['id']} changed{why}. Your run on it is stopped; take it up "
                                          "again and read the task before you go on.", sender=by)
                elif t["status"] in IN_PROGRESS and t["claimed_by"]:
                    await say(ct["room"], f"@{t['claimed_by']} #{t['id']} changed{why}. Read the task again before "
                                          "you go on.", sender=by)
            else:
                working = t["status"] in IN_PROGRESS and t["claimed_by"]
                t = store.update_task(t["id"], status="dropped", result=f"dropped by {where}{why}",
                                      claimed_by=None, claimed_instance=None, lease_expires=None)
                store.note(t["id"], f"⛔ dropped by {where}{why}")
                if working:
                    await say(ct["room"], f"@{working} stop work on #{t['id']}: it was dropped{why}"
                                          + (f". Its pull request {t['pr_url']} is left for a person to close"
                                             if t["pr_url"] else ""), sender=by)
            done[c["op"]].append(await task_changed(t))
        words = ", ".join(f"{len(v)} {w}" for w, v in (("new", done["add"]), ("follow-up", done["follow_up"]),
                                                       ("changed", done["change"]), ("dropped", done["drop"])) if v)
        ct = store.update_task(ct["id"], status="done", result=f"change request approved: {words}", lease_expires=None)
        await task_changed(ct)
        await say(ct["room"], f"✅ Change request #{ct['id']} approved: {words}. "
                  + " ".join(f"#{k['id']}" for k in done["add"] + done["follow_up"]) + " @here", sender=by)
        await release_held(ct)
        return ct

    async def apply_plan(t: dict, tasks: list[dict], by: str, aid: int | None = None) -> list[dict]:
        """The plan's tasks, and the plan done, together or not at all: half a plan used to be claimable after a
        failure part way, with the plan still in review and its approval already used up."""
        ids: dict[str, int] = {}
        made = []
        try:
            with store.transaction():
                ws_ = store.get_workspace(t["workspace"]) if t["workspace"] else None
                for x in tasks:
                    k = store.create_task(t["room"], x["title"], x["detail"], by, x["assignee"],
                                          [ids[d] for d in x["depends_on"]], x["requires"], t["workspace"],
                                          parent_id=t["id"], paths=x.get("paths"), budget=x.get("budget"),
                                          skills=x.get("skills"), stage=(ws_ or {}).get("stage") or None)
                    ids[x["key"]] = k["id"]
                    made.append(k)
                store.update_task(t["id"], status="done", result=f"plan approved: tasks {sorted(ids.values())}",
                                  plan=json.dumps({**t["plan"], "tasks": tasks}))
        except Exception:
            if aid is not None:         # nothing of it was saved: the plan can be approved again
                store.reopen_approval(aid)
            raise
        created = [await task_changed(store.require_task(k["id"])) for k in made]
        await task_changed(store.require_task(t["id"]))
        await say(t["room"], "✅ Plan approved → " + ", ".join(f"#{k['id']} {k['title']}" for k in created)
                  + " @here", sender=by)
        if t["workspace"]:      # the plan's team: its author's, or (where the hub staffs) worked out from the tasks
            ws_ = store.require_workspace(t["workspace"])
            cfg = staffing.config(ws_)
            if t["plan"].get("team"):
                await propose_team(t["workspace"], t["plan"]["team"], t["claimed_by"] or by, f"For plan #{t['id']}.")
            elif cfg["max_agents"]:
                have = {e["role"]: e for e in cfg["team"]}
                for e in team_for(tasks, ws_["review_required"]):      # a second plan only ever adds to the team
                    if e["count"] > have.get(e["role"], {"count": 0})["count"]:
                        have[e["role"]] = {**e, "preset": have.get(e["role"], e)["preset"]}
                await propose_team(t["workspace"], list(have.values()), HUB, f"Worked out from plan #{t['id']}.",
                                   asks=False)
        return created

    # ---------- architect mode: roles + SDLC stage gates ----------
    # ---------- machines: a daemon keeps the workers running that people start here ----------
    @app.get("/api/fleet")
    async def fleet(_: dict = Depends(principal)):
        return store.fleet_view()

    @app.put("/api/fleet/{agent}")
    async def set_fleet(agent: str, body: FleetIn, me: dict = Depends(human)):
        """Ask a machine's daemon to run (or stop running) this agent's worker."""
        from .roles import PRESET_RUNTIME
        if body.preset not in PRESET_RUNTIME:
            raise StoreError(f"unknown CLI {body.preset!r}; known: {', '.join(PRESET_RUNTIME)}")
        if body.managed and not decides(me):
            raise HTTPException(403, "only a lead or an admin has the hub run an agent")
        machine = body.machine
        if body.desired == "run":
            # A worker runs on somebody's laptop and subscription: its owner starts it there, nobody else.
            its_manager(me, agent)
            if machine:
                m = store.get_machine(machine) or store.reserve_machine(machine, me["name"])
                if m["owner"] != me["name"]:
                    raise HTTPException(403, f"{machine} is {m['owner']}'s laptop: a worker is started on a "
                                             "laptop by its owner")
        else:
            may_stop(me, agent)
            row = store.get_fleet(agent)
            machine = row["machine"] if row else machine       # stopping does not move it
        row = store.set_fleet(agent, machine, body.preset, me["name"], body.parallel, body.ask_permission,
                              body.desired, managed=body.managed)
        await log(me["name"], f"fleet.{body.desired}", agent, {"machine": machine, "preset": body.preset})
        await events.emit("agent", store.get_agent(agent))
        return row

    def may_stop(me: dict, agent: str) -> None:
        """Stopping is for more people than starting: the agent's owner, the owner of the laptop it runs on,
        a lead or an admin."""
        a, row = store.get_agent(agent), store.get_fleet(agent)
        if not a or a["kind"] != "agent":
            raise HTTPException(404, f"no agent {agent}")
        on = store.get_machine(row["machine"]) if row and row["machine"] else None
        if not (may_run(me, a) or decides(me) or (on and on["owner"] == me["name"])):
            raise HTTPException(403, f"{agent} is not yours to stop: its owner, the owner of its laptop, a lead "
                                     "or an admin can")

    @app.delete("/api/fleet/{agent}")
    async def unset_fleet(agent: str, me: dict = Depends(human)):
        may_stop(me, agent)
        store.remove_fleet(agent)
        await log(me["name"], "fleet.remove", agent)
        await events.emit("agent", {"name": agent})
        return {"removed": agent}

    # ---------- connections: the tools this hub uses, set by its admin in the app (connections.py) ----------
    secret = secret_key or env.get("AGENTCOLLAB_SECRET_KEY") or ("" if generated else admin_token)
    sealed = conns.Sealed(secret) if secret else None
    background: set = set()                    # work the hub runs itself (a researched deck), kept till done
    app.state.http_transport = None            # tests put the services' stand-ins here

    def connections_saved() -> tuple[dict, dict]:
        """(kind -> its values, kind -> who saved it and when)."""
        rows = store.connections() if sealed else []
        return ({r["kind"]: sealed.open(r["data"]) for r in rows},
                {r["kind"]: {"updated_by": r["updated_by"], "updated_at": r["updated_at"]} for r in rows})

    def connections_apply() -> None:
        """Lay the saved connections over the hub's settings, and use them at once."""
        saved, _ = connections_saved()
        conn_settings.clear()
        given = conns.settings_of(saved)
        # on the platform what it hands the hub (its address, the app's webhook secret) stays as it is
        conn_settings.update({k: v for k, v in given.items() if not (hosted and k in base_env)})
        if not pinned["github"]:
            gh.swap(GitHub(token=env.get("GITHUB_TOKEN", ""), api=env.get("GITHUB_API_URL") or None))
        if not pinned["jira"]:
            jira.swap(Jira(env=env))
        if not pinned["confluence"]:
            confluence.swap(Confluence(env=env))
        if not pinned["github_hook"]:
            hooks["github"] = env.get("GITHUB_WEBHOOK_SECRET", "")
        if not pinned["jira_hook"]:
            hooks["jira"] = env.get("JIRA_WEBHOOK_SECRET", "")
        app.state.alerter = alerts.Alerter.from_env(env)
        app.state.connectors = connectors.Connectors.from_env(env)

    def connections_view() -> dict:
        saved, meta = connections_saved()
        return {"ready": bool(sealed), "why": "" if sealed else
                "connections need a secret to be kept with: set AGENTCOLLAB_SECRET_KEY (or AGENTCOLLAB_ADMIN_TOKEN)",
                "kinds": [conns.view(k, saved.get(k, {}), base_env, meta.get(k)) for k in conns.KINDS]}

    @app.get("/api/connections")
    async def connections_list(_: dict = Depends(admin)):
        """The tools this hub is connected to; secrets only as 'set'."""
        return connections_view()

    @app.put("/api/connections/{kind}")
    async def connection_save(kind: str, body: ConnectionIn, me: dict = Depends(admin)):
        if kind not in conns.KINDS:
            raise HTTPException(404, f"no such connection: {kind}")
        if not sealed:
            raise HTTPException(409, connections_view()["why"])
        saved, _ = connections_saved()
        try:
            values = conns.merged(saved.get(kind, {}), body.values, kind)
        except ValueError as e:
            raise StoreError(str(e)) from e
        if values:
            store.save_connection(kind, sealed.seal(values), me["name"])
        else:
            store.remove_connection(kind)
        connections_apply()
        await log(me["name"], "connection.save", kind, {"fields": sorted(values)})
        return next(k for k in connections_view()["kinds"] if k["kind"] == kind)

    @app.delete("/api/connections/{kind}")
    async def connection_remove(kind: str, me: dict = Depends(admin)):
        if not store.remove_connection(kind):
            raise HTTPException(404, f"{kind} is not connected here")
        connections_apply()
        await log(me["name"], "connection.remove", kind)
        return {"removed": kind}

    @app.post("/api/connections/{kind}/test")
    async def connection_test(kind: str, _: dict = Depends(admin)):
        """Try a connection the way the hub will use it, and say what came back."""
        def run() -> str:
            t = app.state.http_transport
            if kind == "github":
                g = gh.target
                if not g.enabled:
                    raise ValueError("no GitHub access: give a token, or connect the GitHub App")
                if hasattr(g, "installation"):
                    n = g._req("GET", "/installation/repositories").json().get("total_count", 0)  # noqa: SLF001
                    return f"the GitHub App reaches {n} repositories"
                return f"signed in to GitHub as {g._req('GET', '/user').json().get('login')}"  # noqa: SLF001
            if kind in ("jira", "confluence"):
                c = jira.target if kind == "jira" else confluence.target
                if not c.enabled:
                    raise ValueError(f"{kind} needs its site and token")
                if kind == "jira":
                    me_ = c.call("GET", "/rest/api/3/myself" if c.cloud else "/rest/api/2/myself") or {}
                    return f"signed in to Jira as {me_.get('displayName') or me_.get('name') or 'you'}"
                c.call("GET", "/rest/api/space?limit=1")
                return "Confluence answered"
            if kind in ("slack", "teams"):
                hook = env.get("AGENTCOLLAB_ALERT_SLACK" if kind == "slack" else "AGENTCOLLAB_ALERT_TEAMS") or \
                    (env.get("AGENTCOLLAB_CONNECT_SLACK") if kind == "slack" else "")
                if not hook:
                    raise ValueError("give its incoming webhook")
                with httpx.Client(timeout=15, transport=t) as c:
                    r = c.post(hook, json={"text": "AgentCollab is connected here."})
                if r.status_code >= 400:
                    raise ValueError(f"the webhook answered {r.status_code}")
                return "a test message was posted"
            if kind == "hubspot":
                with httpx.Client(timeout=15, transport=t) as c:
                    r = c.get("https://api.hubapi.com/crm/v3/objects/contacts", params={"limit": 1},
                              headers={"Authorization": f"Bearer {env.get('AGENTCOLLAB_HUBSPOT_TOKEN', '')}"})
                if r.status_code >= 400:
                    raise ValueError(f"HubSpot answered {r.status_code}")
                return "HubSpot answered"
            if kind == "email":
                import smtplib
                host, port = env.get("AGENTCOLLAB_SMTP_HOST", ""), int(env.get("AGENTCOLLAB_SMTP_PORT") or 587)
                if not host:
                    raise ValueError("give the SMTP server")
                with smtplib.SMTP(host, port, timeout=15) as m:
                    m.starttls()
                    if env.get("AGENTCOLLAB_SMTP_USER"):
                        m.login(env["AGENTCOLLAB_SMTP_USER"], env.get("AGENTCOLLAB_SMTP_PASSWORD", ""))
                return f"signed in to {host}"
            if kind in ("linkedin", "facebook", "instagram"):
                values = {n: env.get(setting, "") for n, _, _, setting in conns.KINDS[kind]["fields"]}
                return social.whoami(kind, values, t)[0]
            raise ValueError("this connection has nothing to try")
        if kind not in conns.KINDS:
            raise HTTPException(404, f"no such connection: {kind}")
        try:
            return {"ok": True, "said": await asyncio.to_thread(run)}
        except Exception as e:  # noqa: BLE001  whatever a service says goes back to the admin as it is
            return {"ok": False, "said": str(e)[:300] or type(e).__name__}

    SOCIAL = ("linkedin", "facebook", "instagram")

    def own_view(person: str) -> dict:
        rows = own_rows(person)
        return {"ready": bool(sealed) or bool(own_email(person)), "everywhere": bool(own_email(person)),
                "kinds": [conns.view(k, rows[k][0] if k in rows else {}, {},
                                     {"updated_at": rows[k][1]} if k in rows else None) for k in SOCIAL]}

    async def own_try(kind: str, values: dict, person: str = "") -> tuple[dict, str, bool]:
        """Try a person's account; fill in what the token can tell (their LinkedIn id, the Page; for Instagram,
        the account linked to their Facebook Page). (values, said, ok)."""
        asked = dict(values)
        fb = own_accounts(person).get("facebook", {}) if person else {}
        if kind == "instagram" and not asked.get("account") and fb.get("page"):
            asked["account"] = fb["page"]                    # whoami finds the business account linked to it
            asked.setdefault("token", fb.get("token", ""))
        try:
            said, found = await asyncio.to_thread(social.whoami, kind, asked, app.state.http_transport)
            return {**asked, **found}, said, True
        except (social.PostError, httpx.HTTPError) as e:
            return values, str(e)[:300] or type(e).__name__, False

    @app.get("/api/me/connections")
    async def my_connections(me: dict = Depends(human)):
        """Your own LinkedIn, Facebook Page and Instagram: posts you ask for go out there once you approve them."""
        return own_view(me["name"])

    @app.put("/api/me/connections/{kind}")
    async def my_connection_save(kind: str, body: ConnectionIn, me: dict = Depends(human)):
        """Connect your own account; it is tried at once, and what the token tells (your LinkedIn id, your Page)
        is filled in for you."""
        if kind not in SOCIAL:
            raise HTTPException(404, "your own accounts are LinkedIn, Facebook and Instagram")
        if not sealed:
            raise HTTPException(409, connections_view()["why"])
        try:
            values = conns.merged(own_accounts(me["name"]).get(kind, {}), body.values, kind)
        except ValueError as e:
            raise StoreError(str(e)) from e
        via_page = kind == "instagram" and own_accounts(me["name"]).get("facebook", {}).get("page")
        if not values and not via_page:
            own_keep(me["name"], kind, None)
            return {**own_view(me["name"]), "said": "removed", "ok": True}
        values, said, ok = await own_try(kind, values, me["name"])
        own_keep(me["name"], kind, values)
        await log(me["name"], "connection.own", kind, {"fields": sorted(values), "works": ok})
        return {**own_view(me["name"]), "said": said, "ok": ok}

    @app.delete("/api/me/connections/{kind}")
    async def my_connection_remove(kind: str, me: dict = Depends(human)):
        if not own_keep(me["name"], kind, None):
            raise HTTPException(404, f"your {kind} is not connected")
        await log(me["name"], "connection.own_remove", kind)
        return own_view(me["name"])

    @app.post("/api/me/connections/{kind}/test")
    async def my_connection_test(kind: str, me: dict = Depends(human)):
        values = own_accounts(me["name"]).get(kind)
        if not values:
            return {"ok": False, "said": f"your {kind} is not connected"}
        _, said, ok = await own_try(kind, values, me["name"])
        return {"ok": ok, "said": said}

    # ---------- social posts: drafted by an agent, approved post by post by a person, posted on time ----------
    def own_email(person: str) -> str:
        return next(iter(store.emails_of(person)), "") if profiles and person else ""

    def own_rows(person: str) -> dict[str, tuple[dict, float]]:
        """A person's own social accounts: kind -> (its values, when saved). On the platform they are kept by the
        person's email, so they follow them to every workspace; a hub of its own keeps them here."""
        if not person:
            return {}
        here = {r["kind"]: (sealed.open(r["data"]), r["updated_at"]) for r in store.person_connections(person)} \
            if sealed else {}
        email = own_email(person)
        if not email:
            return here
        shared = profiles.accounts(email)
        for kind, (values, _) in here.items():          # kept here before accounts followed people: share them
            if kind not in shared:
                profiles.put_account(email, kind, values)
                shared[kind] = (values, time.time())
        return shared

    def own_accounts(person: str) -> dict[str, dict]:
        """A person's own social accounts (kind -> its values), opened."""
        return {k: v for k, (v, _) in own_rows(person).items()}

    def own_keep(person: str, kind: str, values: dict | None) -> bool:
        """Save (or with None remove) one of a person's own accounts, where they are kept. Whether there was one."""
        email = own_email(person)
        had = kind in own_rows(person)
        if values is None:
            store.remove_person_connection(person, kind)
            if email:
                profiles.put_account(email, kind, None)
            return had
        if email:
            profiles.put_account(email, kind, values)
            store.remove_person_connection(person, kind)  # one place for it: the platform's
        else:
            store.save_person_connection(person, kind, sealed.seal(values))
        return had

    def own_on(p: dict) -> bool:
        """Whether a post goes out on its owner's own account (else on the workspace's)."""
        return bool(p.get("owner")) and p["network"] in own_accounts(p["owner"])

    def post_env(p: dict):
        """The settings a post goes out with: its owner's own account for that network, if they connected one
        (never mixed with the workspace's), else the workspace's."""
        mine = own_accounts(p.get("owner") or "").get(p["network"])
        if not mine:
            return env
        layer = {k: "" for k in social.SETTINGS[p["network"]]}
        layer.update(conns.settings_of({p["network"]: mine}))
        return ChainMap(layer, env)

    def post_view(p: dict) -> dict:
        mine = own_on(p)
        return {**p, "label": social.NETWORKS.get(p["network"], p["network"]),
                "problems": social.problems(p["network"], p["text"], p["image_url"]),
                "ready": social.ready(p["network"], post_env(p)),
                "goes_as": f"{p['owner']}'s own {social.NETWORKS[p['network']]}" if mine
                else f"the workspace's {social.NETWORKS[p['network']]}"}

    @app.post("/api/tasks/{tid}/posts")
    async def submit_campaign(tid: int, body: CampaignIn, me: dict = Depends(principal)):
        """A campaign's drafts, from the agent that holds it: every post a draft until a person approves it."""
        from . import consult
        t = store.require_task(tid)
        if t["kind"] != consult.KIND or not social.wanted(t["detail"]):
            raise StoreError(f"task {tid} is not a social media campaign")
        if t["claimed_by"] != me["name"] and not over(me, t):
            raise HTTPException(403, f"claim task {tid} first")
        scope = social.scope_of(t["detail"])
        now = time.time()
        made = []
        for d in body.posts:
            if d.network not in scope["networks"] or not d.text.strip():
                continue
            theme = (d.theme.strip() + (f" | Image: {d.image_note.strip()}" if d.image_note.strip() else "")).strip()
            made.append(store.update_post(store.add_post(
                t["workspace"], tid, d.network, d.text.strip()[:social.LIMITS[d.network]],
                d.at if d.at > now else now + 86400 * (1 + len(made)), me["name"],
                d.image_url if d.image_url.startswith("https://") else "",
                d.link if d.link.startswith("https://") else "", theme[:600])["id"], owner=t["created_by"]))
        if not made:
            raise StoreError("no post for the networks this campaign is for")
        for i, p in enumerate(made):    # Instagram will not post without a picture: a card until a person picks one
            if p["network"] == "instagram" and not p["image_url"] and public_base().startswith("https://"):
                with contextlib.suppress(ValueError, OSError):   # a post without its card still waits for a person
                    made[i] = store.update_post(p["id"], image_url=await asyncio.to_thread(card_for, p))
        asked = t["title"].split(": ", 1)[-1]
        plan = "# Campaign: " + asked + "\n\n## The plan\n" + (body.plan.strip() or "(none given)") + \
            "\n\n## The posts\n| When | Where | Theme |\n|---|---|---|\n" + "\n".join(
                f"| {time.strftime('%Y-%m-%d %H:%M', time.gmtime(p['at'] + 19800))} IST | "
                f"{social.NETWORKS[p['network']]} | {p['theme'].split(' | Image:')[0] or '-'} |" for p in made) + \
            "\n\nEvery post waits for a person's approval under Posts before it goes out.\n"
        art = store.create_artifact(t["workspace"], consult.doc_name(asked, tid, "Campaign"), "doc", me["name"])
        keep_version(art, f"campaign-{tid}.md", plan.encode(), f"the campaign of #{tid}", me["name"], "current", tid)
        await events.emit("artifact", store.get_artifact(art["id"]))
        t = await task_changed(store.update_task(
            tid, status="done", lease_expires=None, result=f"{len(made)} posts drafted: each waits for your approval",
            plan=json.dumps({"doc": {"artifact": art["id"], "name": art["name"], "posts": len(made)}})))
        await log(me["name"], "campaign.drafted", f"task:{tid}", {"posts": len(made)})
        await say(t["room"], f"📣 #{tid}: {len(made)} posts are drafted @{t['created_by']}. Nothing goes out until "
                             "you approve each one under Posts.", sender=me["name"])
        return {"task": tid, "posts": [p["id"] for p in made]}

    @app.get("/api/workspaces/{name}/posts")
    async def posts_list(name: str, me: dict = Depends(principal)):
        store.require_workspace(name)
        fence(me, name)
        return [post_view(p) for p in store.list_posts(workspace=name)]

    def post_for(pid: int, me: dict) -> dict:
        p = store.require_post(pid)
        fence(me, p["workspace"])
        if not decides(me):
            raise HTTPException(403, "a lead or an admin decides what is posted")
        return p

    media_dir = files_root / "media"

    def can_keep_images() -> None:
        if not public_base().startswith("https://"):
            raise StoreError("the networks fetch a post's picture from this hub, so it needs a public https "
                             "address: set AGENTCOLLAB_PUBLIC_URL, or give the picture's own https link instead")

    def keep_image(jpeg: bytes) -> str:
        """Save a post's picture where the networks can fetch it: a public address no one can guess."""
        can_keep_images()
        media_dir.mkdir(parents=True, exist_ok=True)
        name = secrets.token_urlsafe(16) + ".jpg"
        (media_dir / name).write_bytes(jpeg)
        return f"{public_base()}/media/{name}"

    @app.get("/media/{name}", include_in_schema=False)
    async def media(name: str):
        """A post's picture, for the network that posts it (and the person's preview): no sign-in, as Instagram
        and Facebook fetch it themselves; the name is random, so only those given the address find it."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{22}\.jpg", name) or not (media_dir / name).is_file():
            raise HTTPException(404, "no such picture")
        return FileResponse(media_dir / name, media_type="image/jpeg",
                            headers={"cache-control": "public, max-age=31536000, immutable"})

    def card_for(p: dict, words: str = "", pick: int | None = None) -> str:
        from . import cards
        return keep_image(cards.card(words.strip() or cards.headline(p["text"]), p["workspace"], pick=pick))

    async def post_picture(pid: int, me: dict, url: str, how: str) -> dict:
        p = store.update_post(pid, image_url=url, status="draft", approved_by="", approved_at=None, error="")
        await log(me["name"], "post.image", f"post:{pid}", {"how": how})
        await events.emit("post", post_view(p))
        return post_view(p)

    @app.post("/api/posts/{pid}/image")
    async def post_upload(pid: int, request: Request, me: dict = Depends(human)):
        """A picture of the person's own for a post, sent as the request's body: made ready for the networks
        (cropped, a JPEG, no metadata)."""
        from . import cards
        p = post_for(pid, me)
        if p["status"] in ("posted", "posting"):
            raise StoreError("it has been posted: change it on the network itself", 409)
        data = b""
        async for chunk in request.stream():
            data += chunk
            if len(data) > cards.MAX_UPLOAD:
                raise StoreError("the image is larger than 8 MB", 413)
        try:
            jpeg = await asyncio.to_thread(cards.ready, data)
        except cards.CardError as e:
            raise StoreError(str(e)) from e
        return await post_picture(pid, me, keep_image(jpeg), "upload")

    @app.post("/api/posts/{pid}/card")
    async def post_card(pid: int, body: CardIn, me: dict = Depends(human)):
        """A picture made from words: the post's first sentence unless the person gives others."""
        from . import cards
        p = post_for(pid, me)
        if p["status"] in ("posted", "posting"):
            raise StoreError("it has been posted: change it on the network itself", 409)
        can_keep_images()               # said first: without an address a card could not be used anyway
        try:
            url = await asyncio.to_thread(card_for, p, body.words, body.style)
        except cards.CardError as e:
            raise StoreError(str(e)) from e
        return await post_picture(pid, me, url, "card")

    @app.put("/api/posts/{pid}")
    async def post_edit(pid: int, body: PostEdit, me: dict = Depends(human)):
        """Change a post before it goes out; an approved post goes back to draft, to be approved as it now is."""
        p = post_for(pid, me)
        if p["status"] in ("posted", "posting"):
            raise StoreError("it has been posted: change it on the network itself", 409)
        fields = {k: v for k, v in body.model_dump().items() if v is not None}
        if "image_url" in fields and fields["image_url"] and not fields["image_url"].startswith("https://"):
            raise StoreError("the image must be a public https link")
        if "link" in fields and fields["link"] and not fields["link"].startswith("https://"):
            raise StoreError("the link must start with https://")
        if fields.get("owner") and fields["owner"] != me["name"]:
            raise StoreError("a post goes out on your own account or on the workspace's, not on someone else's", 403)
        fields.update(status="draft", approved_by="", approved_at=None, error="")
        p = store.update_post(pid, **fields)
        await log(me["name"], "post.edit", f"post:{pid}", {"fields": sorted(body.model_dump(exclude_none=True))})
        await events.emit("post", post_view(p))
        return post_view(p)

    @app.post("/api/posts/{pid}/{what}")
    async def post_decide(pid: int, what: str, me: dict = Depends(human)):
        """approve (it goes out at its time), reject, or retry one that failed."""
        p = post_for(pid, me)
        if what == "approve":
            if p["status"] not in ("draft", "rejected"):
                raise StoreError(f"it is {p['status']}", 409)
            if own_on(p) and p["owner"] != me["name"]:
                raise StoreError(f"it goes out on {p['owner']}'s own account: only {p['owner']} approves it", 403)
            wrong = social.problems(p["network"], p["text"], p["image_url"]) or \
                [social.ready(p["network"], post_env(p))]
            if wrong[0]:
                raise StoreError(wrong[0], 409)
            p = store.update_post(pid, status="approved", approved_by=me["name"], approved_at=time.time(), error="")
        elif what == "reject":
            if p["status"] in ("posted", "posting"):
                raise StoreError("it has been posted", 409)
            p = store.update_post(pid, status="rejected", approved_by="", approved_at=None)
        elif what == "retry":
            if p["status"] != "failed":
                raise StoreError("only a post that failed is tried again", 409)
            p = store.update_post(pid, status="approved", approved_by=me["name"], approved_at=time.time(),
                                  at=max(p["at"], time.time()), error="")
        else:
            raise HTTPException(404, "approve, reject or retry")
        await log(me["name"], f"post.{what}", f"post:{pid}", {"network": p["network"]})
        await events.emit("post", post_view(p))
        return post_view(p)

    @app.post("/api/workspaces/{name}/posts/report")
    async def posts_report(name: str, me: dict = Depends(principal)):
        """How the posted ones did: likes, comments and shares as each network says now."""
        store.require_workspace(name)
        fence(me, name)
        out = []
        for p in store.list_posts(workspace=name, status="posted"):
            try:
                got = await asyncio.to_thread(social.metrics, p, post_env(p), app.state.http_transport)
            except (social.PostError, httpx.HTTPError):
                got = {}
            if got:
                p = store.update_post(p["id"], metrics={**got, "at": time.time()})
            out.append(post_view(p))
        total: dict = {}
        for p in out:
            for k, v in (p["metrics"] or {}).items():
                if k != "at" and isinstance(v, int):
                    total.setdefault(p["network"], {}).setdefault(k, 0)
                    total[p["network"]][k] += v
        return {"posts": out, "total": total}

    async def post_due() -> None:
        """Post what is approved and due, one at a time; a failure is kept with what the network said."""
        while (p := store.take_due_post(time.time())) is not None:
            try:
                pid, url = await asyncio.to_thread(social.publish, p, post_env(p), app.state.http_transport)
                p = store.update_post(p["id"], status="posted", posted_id=pid, url=url, posted_at=time.time())
                await log(HUB, "post.posted", f"post:{p['id']}", {"network": p["network"], "url": url})
                room = p["workspace"] if store.get_room(p["workspace"]) else "general"
                await say(room, f"📣 Posted on {social.NETWORKS[p['network']]}: {url or p['text'][:80]}", sender=HUB)
            except (social.PostError, httpx.HTTPError, KeyError) as e:
                p = store.update_post(p["id"], status="failed", error=str(e)[:500] or type(e).__name__)
                await log(HUB, "post.failed", f"post:{p['id']}", {"network": p["network"], "why": p["error"]})
            await events.emit("post", post_view(p))
    app.state.post_due = post_due               # the recovery loop runs it; tests run it once

    # ---------- the coach: a personal assistant that knows the person and does what it can by talking ----------
    def my_profile(me: dict) -> dict:
        """What a person told the coach. On the platform it is theirs, not the workspace's: kept by their email,
        so every workspace they work in knows it; a hub of its own keeps it here."""
        mine = store.coach_of(me["name"])["profile"]
        email = next(iter(store.emails_of(me["name"])), "") if profiles else ""
        if not email:
            return mine
        shared = profiles.get(email)
        if not shared and mine:                     # told here before profiles were shared: share it
            profiles.put(email, mine)
            return mine
        return shared or {}

    def keep_profile(me: dict, prof: dict) -> None:
        store.save_coach(me["name"], profile=prof)
        if profiles and (email := next(iter(store.emails_of(me["name"])), "")):
            profiles.put(email, prof)

    def elsewhere(me: dict) -> list[dict]:
        """The person's other workspaces on the platform, for the coach to point to."""
        email = next(iter(store.emails_of(me["name"])), "") if profiles else ""
        return [w for w in profiles.places(email) if w["url"] != public_base()] if email else []

    app.state.profile_of = my_profile

    def coach_facts(me: dict) -> dict:
        """What the coach knows of a person from the hub: their projects, history, connections, what waits."""
        from . import consult
        mine = bounded(me)
        projects = [w["name"] for w in store.list_workspaces() if not mine or w["name"] in mine]
        seen = set(projects)
        tasks = [t for t in store.list_tasks() if t["kind"] == consult.KIND and t.get("workspace") in seen]
        own = [t for t in tasks if t["created_by"] == me["name"]] or tasks
        recent = [{"title": coach.cut(t["title"].split(": ", 1)[-1], 90), "done": t["status"] == "done", "id": t["id"]}
                  for t in sorted(own, key=lambda t: -(t.get("updated_at") or 0))[:5]]
        view = {k["kind"]: k for k in connections_view()["kinds"]}
        connected = {k for k, v in view.items() if v["connected"]} | ({"github"} if gh.target.enabled else set())
        needs: dict[str, str] = {}
        if any(w.get("repo") for w in store.list_workspaces() if w["name"] in seen):
            needs["github"] = "your projects' code lives on GitHub"
        for t in tasks:
            if "Track the work in Jira? Yes" in (t.get("detail") or ""):
                needs["jira"] = "you chose to track work in Jira"
            if social.wanted(t.get("detail") or ""):
                for n in social.scope_of(t["detail"])["networks"]:
                    needs[n] = f"your campaign posts on {social.NETWORKS[n]}"
        posts = [x for w in projects for x in store.list_posts(workspace=w)]
        decks = []
        for t in tasks:
            doc = (t.get("plan") or {}).get("doc") or {}
            if doc.get("deck") and not any(x["task_id"] and x["workspace"] == t["workspace"] for x in posts):
                decks.append({"name": coach.cut(t["title"].split(": ", 1)[-1], 80), "workspace": t["workspace"]})
        stale = [k for k in ("linkedin",) if k in connected and view[k].get("updated_at")
                 and time.time() - view[k]["updated_at"] > 50 * 86400]
        waiting_ = [a for a in store.list_approvals("pending") if not a.get("workspace") or a["workspace"] in seen]
        improving = [{"id": t["id"], "workspace": t["workspace"], "title": coach.cut(t["title"].split(": ", 1)[-1], 80),
                      "area": playbooks.area_in(t.get("detail") or "")}
                     for t in sorted(own, key=lambda t: -(t.get("updated_at") or 0))
                     if t["status"] == "done" and playbooks.area_in(t.get("detail") or "")
                     and not t["title"].startswith("Campaign")][:1]
        return {"projects": projects, "connected": connected, "needs": needs, "recent": recent, "decks": decks,
                "improving": improving,
                "drafts": sum(1 for x in posts if x["status"] == "draft"), "waiting": len(waiting_),
                "stale": stale, "profile": my_profile(me), "admin": is_admin(me), "elsewhere": elsewhere(me),
                "allowance": allowance() if allowance else ""}

    app.state.coach_facts = coach_facts

    def coach_view(me: dict, say: str = "", **more) -> dict:
        facts = coach_facts(me)
        prof = facts["profile"]
        return {"say": say, "chips": [], "secret": False, "field": "", "action": "",
                "coach": prof.get("coach", "maya"), "profile": prof,
                "steps": coach.next_steps(facts), **more}

    def coach_ask_profile(me: dict, step: int) -> dict:
        key, ask, chips = coach.PROFILE[step]
        store.save_coach(me["name"], flow={"flow": "profile", "step": step})
        return coach_view(me, ask, chips=chips + ["Skip"])

    async def coach_connect(me: dict, kind: str, answer: str | None) -> dict:
        """One turn of connecting a tool: take the answer to the field asked, save it at once, ask the next."""
        label = conns.KINDS[kind]["label"]
        if kind == "github" and hosted:   # on the platform GitHub comes through its app: no token to paste
            store.save_coach(me["name"], flow={})
            home = app.state.platform_signin.split("/go/")[0]
            where = f"{home}/spaces" if home else "your workspace list"
            if gh.enabled:
                return coach_view(me, "GitHub is already connected. To let me reach more repositories, or to "
                                      f"connect another account, open {where} and click Connect GitHub again.")
            if not is_admin(me):
                return coach_view(me, "Connecting GitHub is for the owner of this workspace: ask them to click "
                                      "Connect GitHub on their workspace list.")
            return coach_view(me, "Connecting GitHub takes a minute and needs no token:\n"
                                  f"1. Open {where}.\n2. Click **Connect GitHub** next to this workspace.\n"
                                  "3. Sign in to GitHub and choose which repositories I may use (all of them is "
                                  "simplest).\nYou come straight back here. After that I can work in your "
                                  "repositories and make a new private one for each project.")
        own = kind in SOCIAL           # a social account is the person's own: anyone connects theirs
        if not own and not is_admin(me):
            store.save_coach(me["name"], flow={})
            return coach_view(me, f"Connecting {label} is for an admin of this workspace. Ask one of them, or I can "
                                  "tell you what they will need.", chips=[f"What does {label} need?"])
        if not sealed:
            store.save_coach(me["name"], flow={})
            return coach_view(me, connections_view()["why"])
        flow = store.coach_of(me["name"])["flow"]
        saved = {kind: own_accounts(me["name"]).get(kind, {})} if own else connections_saved()[0]
        if answer is not None and flow.get("field"):
            if not coach.SKIP.match(answer):
                try:
                    values = conns.merged(saved.get(kind, {}), {flow["field"]: answer.strip()}, kind)
                except ValueError as e:
                    return coach_view(me, f"That did not fit: {e}. Try again, or say cancel.",
                                      **coach.question(kind, next(f for f in conns.KINDS[kind]["fields"]
                                                                  if f[0] == flow["field"])))
                if own:
                    own_keep(me["name"], kind, values)
                else:
                    store.save_connection(kind, sealed.seal(values), me["name"])
                    connections_apply()
                await log(me["name"], "connection.own" if own else "connection.save", kind,
                          {"fields": [flow["field"]], "by": "coach"})
                saved[kind] = values
        skipped = set(flow.get("skipped") or []) | ({flow["field"]} if answer is not None and flow.get("field")
                                                    and coach.SKIP.match(answer) else set())
        # what the token can tell (your LinkedIn id, your Page) is not asked: it is found when the token is tried
        findable = {"linkedin": {"author"}, "facebook": {"page"},
                    "instagram": {"account"} if own_accounts(me["name"]).get("facebook", {}).get("page") else set()
                    }.get(kind, set()) if own else set()
        left = [f for f in coach.fields_to_ask(kind, saved.get(kind, {})) if f[0] not in skipped
                and not (f[0] in findable and saved.get(kind, {}).get("token"))]
        if left:
            store.save_coach(me["name"], flow={"flow": "connect", "kind": kind, "field": left[0][0],
                                               "skipped": sorted(skipped)})
            intro = "" if flow.get("kind") == kind else f"Let's connect {label}. I'll ask for each thing in turn. "
            q = coach.question(kind, left[0])
            return coach_view(me, intro + q.pop("say"), **q)
        store.save_coach(me["name"], flow={})
        if not saved.get(kind):
            return coach_view(me, f"Nothing was saved for {label}. Say 'connect {kind}' when you have the details.")
        if own:
            values, said, ok = await own_try(kind, saved[kind], me["name"])
            own_keep(me["name"], kind, values)
            tried = {"ok": ok, "said": said}
        else:
            tried = await connection_test(kind, me)
        if tried["ok"]:
            return coach_view(me, f"{'Your own ' if own else ''}{label} is connected and works: {tried['said']}. ✓"
                              + (" Posts you ask for go out there once you approve each." if own else ""),
                              chips=["What next?"])
        return coach_view(me, f"I saved it, but trying {label} said: {tried['said']}. Want to enter it again?",
                          chips=[f"Connect {kind}", "Later"])

    async def coach_first(me: dict, flow: dict, text: str) -> dict:
        """One turn of setting up a project by talking: what kind of work, for whom, its repository if it is code,
        and what is needed; then the project is made and the request goes to Consult, with the usual intake."""
        steps = {k: (q, chips) for k, q, chips in coach.FIRST}
        got = dict(flow.get("got") or {})
        step = flow.get("step", "what")
        if step == "what" and re.match(r"^\s*(later|not now|no)\b", text, re.I):
            store.save_coach(me["name"], flow={})
            return coach_view(me, "No problem. Say 'start a project' whenever you're ready.")
        if step == "what":
            got["what"] = text if text in coach.EXAMPLES else "Work out a question"
            nxt = "name"
        elif step == "name":
            name = coach.slug(text)
            if not name or store.get_workspace(name):
                q, chips = steps["name"]
                why = "That name is taken" if name else "I need a short name"
                return coach_view(me, f"{why}: try another, such as {coach.slug(text) or 'acme'}-2. {q}")
            got["name"] = name
            nxt = "repo" if got["what"] == "Build software" else "ask"
        elif step == "repo":
            repo = text.strip()
            if coach.MAKE_REPO.match(repo):
                if not gh.enabled:
                    return coach_view(me, "GitHub isn't connected yet, so I can't make one: Connect GitHub on your "
                                          "workspace list, or write owner/name, or say skip.", chips=["Skip"])
                got["new_repo"] = True
                repo = ""
            elif coach.SKIP.match(repo) or not repo:
                repo = ""
            elif not re.fullmatch(r"[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+", repo):
                return coach_view(me, "Write it owner/name, as in acme/shop, or say skip.", chips=["Skip"])
            got["repo"] = repo
            nxt = "ask"
        else:                                    # "ask": everything is known; make it and start the work
            asked = text.strip()
            if len(asked) < 8:
                return coach_view(me, "A little more, please: what should come out of it?")
            name = got["name"]
            if got.get("new_repo"):
                try:
                    madeit = await new_repo(NewRepoIn(name=name, description=asked[:300]), me)
                    got["repo"] = madeit["repo"]
                    if madeit.get("needs_access"):
                        store.save_coach(me["name"], flow={})
                        return coach_view(me, madeit["needs_access"] + " Then start the project again and say "
                                          f"\"{madeit['repo']}\" when I ask for the repository.")
                except HTTPException as e:
                    store.save_coach(me["name"], flow={})
                    return coach_view(me, f"I couldn't make the repository, so I stopped there: {e.detail}")
            try:
                await create_workspace(WorkspaceIn(name=name, repo=got.get("repo") or f"local/{name}"), me)
            except HTTPException as e:
                store.save_coach(me["name"], flow={})
                return coach_view(me, f"I couldn't make the project: {e.detail}")
            except StoreError as e:
                store.save_coach(me["name"], flow={})
                return coach_view(me, f"I couldn't make the project: {e}")
            store.save_coach(me["name"], flow={})
            build = got["what"] == "Build software"
            if build:       # software is designed and planned for a person to approve, as from New project
                room = name if store.get_room(name) else "general"
                t = await new_requirement(RequirementIn(room=room, title=coach.cut(asked, 80), detail=asked,
                                                        workspace=name), me)
                t = t.get("task", t) if isinstance(t, dict) else t
            else:
                t = await ask_consult(name, ConsultIn(question=asked), me)
            more = (" Connect GitHub when you add the repository (say 'connect github')."
                    if build and not got.get("repo") else "")
            made = f" Its code lives in {got['repo']}, a new private repository." if got.get("new_repo") else ""
            doing = ("the forward deployed engineer drafts the design and a plan, and nothing is built until you "
                     "approve them") if build else "Consult works out the plan and asks you what to settle"
            return coach_view(me, f"Done! Project {name} is made and #{t['id']} is under way: {doing}."
                                  f"{made}{more}", action=f"room:{name}", chips=["What should I do next?"])
        store.save_coach(me["name"], flow={"flow": "first", "step": nxt, "got": got})
        q, chips = steps[nxt]
        if nxt == "ask":
            q = q + f"\n{coach.EXAMPLES.get(got['what'], '')}"
        return coach_view(me, q, chips=chips + ["Cancel"])

    def coach_model_answer(me: dict, text: str) -> str:
        """A free question, answered by the hub's model with the person's profile and history; '' without one."""
        cfg = hub_swarm()
        if not cfg:
            return ""
        headers = {"Authorization": f"Bearer {cfg['key']}"} if cfg.get("key") else {}
        try:
            with httpx.Client(timeout=60, headers=headers, transport=app.state.http_transport) as c:
                r = c.post(cfg["url"] + "/chat/completions", json={
                    "model": research_here()["model"] if research_here() else cfg["model"], "max_tokens": 600,
                    "temperature": 0.5, "messages": [
                        {"role": "system", "content": coach.context(me["name"], coach_facts(me))},
                        {"role": "user", "content": text[:4000]}]})
                r.raise_for_status()
                return (r.json()["choices"][0]["message"]["content"] or "").strip()[:4000]
        except (httpx.HTTPError, KeyError, IndexError, ValueError):
            return ""

    async def coach_follow_up(me: dict, what: str, tid: int) -> dict:
        """The next step after improvement work: the data request and the workshop, ready to send; the board
        deck, started; the measures to track."""
        t = store.get_task(tid)
        if not t or not playbooks.area_in(t.get("detail") or ""):
            return coach_view(me, f"I can't find improvement work #{tid}.")
        fence(me, t["workspace"])
        area, ws = playbooks.area_in(t["detail"]), t["workspace"]
        if what == "data request":
            return coach_view(me, "Here is the data request, ready to send to the client:\n\n"
                              + playbooks.data_request(area, ws), chips=[f"workshop #{tid}"])
        if what == "workshop":
            return coach_view(me, "A baseline workshop you can run with the client's team:\n\n"
                              + playbooks.workshop(area), chips=[f"data request #{tid}"])
        if what == "board deck":
            if not decides(me):
                return coach_view(me, "A lead or an admin asks for a deck.")
            got = await ask_consult(ws, ConsultIn(
                question=f"Turn the answer to #{tid} ({t['title'].split(': ', 1)[-1][:120]}) into a board deck: the "
                         "answer and the value first, then the baseline, where the value is, the plan and how it is "
                         "measured. Use the project's documents.", kind="deck",
                answers={"deck": {"audience": "Board or leadership", "length": "10 to 12 slides"}}), me)
            return coach_view(me, f"Started #{got['id']}: the board deck from #{tid}. It will be in Documents.",
                              action=f"room:{ws}")
        meas = intake.DOMAINS[area]["measure"][:3]
        return coach_view(me, "Track these every month, with one owner each, against the baseline and the target "
                              "in the answer: " + ", ".join(meas) + ". Put the numbers in the project's chat on the "
                              "first working day of each month and I'll keep them in view.")

    @app.get("/api/coach")
    async def coach_hello(me: dict = Depends(human)):
        """The coach's opening: a greeting from what the person did last, and their next steps."""
        c = store.coach_of(me["name"])
        facts = coach_facts(me)
        if c["flow"].get("flow") == "connect":            # a conversation left half way: pick it up
            kind = c["flow"]["kind"]
            q = coach.question(kind, next(f for f in conns.KINDS[kind]["fields"] if f[0] == c["flow"]["field"]))
            return coach_view(me, f"We were connecting {conns.KINDS[kind]['label']}. " + q.pop("say"), **q)
        if not facts["profile"]:
            return {**coach_ask_profile(me, 0), "say": coach.greeting(me["name"], facts, coach.now_hour())
                    + " I'm your coach. " + coach.PROFILE[0][1]}
        return coach_view(me, coach.greeting(me["name"], facts, coach.now_hour()))

    @app.post("/api/coach")
    async def coach_talk(body: CoachIn, me: dict = Depends(human)):
        """One thing the person said to the coach, and what it says and does back."""
        text = body.text.strip()
        c = store.coach_of(me["name"])
        flow = c["flow"]
        c["profile"] = my_profile(me)
        if text and coach.CANCEL.match(text) and flow:
            store.save_coach(me["name"], flow={})
            return coach_view(me, "Stopped. Anything else?")
        if m := re.match(r"^\s*(data request|workshop|board deck|track) #(\d+)\s*$", text, re.I):
            return await coach_follow_up(me, m.group(1).lower(), int(m.group(2)))
        if flow.get("flow") == "connect":
            return await coach_connect(me, flow["kind"], text)
        if flow.get("flow") == "profile" and (text.endswith("?") or coach.wants_connect(text)
                                               or coach.name_in(text)):
            store.save_coach(me["name"], flow={})      # a question or a request, not an answer: the rest can wait
            flow = {}
        if flow.get("flow") == "profile":
            step = int(flow.get("step", 0))
            key = coach.PROFILE[step][0]
            prof = dict(c["profile"])
            if text and not coach.SKIP.match(text):
                prof[key] = text[:300]
            prof.setdefault("coach", "maya")
            keep_profile(me, prof)
            store.save_coach(me["name"], flow={})
            if step + 1 < len(coach.PROFILE):
                return coach_ask_profile(me, step + 1)
            if not coach_facts(me)["projects"] and decides(me):
                store.save_coach(me["name"], flow={"flow": "first", "step": "what"})
                return coach_view(me, "Thanks, that helps. Let's get your first project going: it takes a minute. "
                                      + coach.FIRST[0][1], chips=coach.FIRST[0][2] + ["Later"])
            return coach_view(me, "Thanks, that helps. I'll keep it in mind. Here's what I'd do next:")
        if flow.get("flow") == "first":
            return await coach_first(me, flow, text)
        if flow.get("flow") == "campaign":
            store.save_coach(me["name"], flow={})
            if re.match(r"^\s*(yes|y|ok|sure|go|do it|start)\b", text, re.I):
                t = await ask_consult(flow["workspace"], ConsultIn(question=flow["question"]), me)
                return coach_view(me, f"Started #{t['id']}: the posts will be drafted, and each waits for your "
                                      "approval under Posts.", action=f"room:{flow['workspace']}")
            return coach_view(me, "OK, not now.")
        low = text.lower()
        if given := coach.name_in(text):
            keep_profile(me, {**c["profile"], "name": given})
            return coach_view(me, f"Nice to meet you, {given}! I'll call you that from now on.")
        if kind := coach.wants_connect(text):
            store.save_coach(me["name"], flow={})
            return await coach_connect(me, kind, None)
        if coach.START.search(text):
            if not decides(me):
                return coach_view(me, "Starting a project is for a lead or an admin of this workspace; ask one of "
                                      "them, and I'll help once it is there.")
            store.save_coach(me["name"], flow={"flow": "first", "step": "what"})
            return coach_view(me, coach.FIRST[0][1], chips=coach.FIRST[0][2] + ["Cancel"])
        if m := re.match(r"^\s*(?:coach|call yourself|switch to)\s+(maya|arjun)\b", low):
            prof = {**c["profile"], "coach": m.group(1)}
            keep_profile(me, prof)
            return coach_view(me, f"Hi, I'm {coach.COACHES[m.group(1)]}. Same memory, new face.")
        if re.search(r"\b(about me|my profile|update my profile|who am i)\b", low):
            prof = c["profile"]
            known = "; ".join(f"{k}: {v}" for k, v in prof.items() if k != "coach")
            return {**coach_ask_profile(me, 0), "say": (f"What I know: {known}. " if known else "")
                    + "Let's go through it. " + coach.PROFILE[0][1]}
        if low.startswith("campaign "):
            facts = coach_facts(me)
            deck = next((d for d in facts["decks"] if d["name"] == text[9:].strip()), None)
            if deck:
                q = (f"Plan a 4-week LinkedIn campaign, 3 posts a week, from the deck “{deck['name']}”, "
                     "to bring in clients")
                store.save_coach(me["name"], flow={"flow": "campaign", "workspace": deck["workspace"], "question": q})
                return coach_view(me, f"I'll ask for a LinkedIn campaign from “{deck['name']}” in "
                                      f"{deck['workspace']}: 12 posts over 4 weeks, each waiting for your approval. "
                                      "Start it?", chips=["Yes", "No"])
        if re.search(r"\b(what next|what should i do|next step|suggest|help me)\b", low):
            steps = coach.next_steps(coach_facts(me))
            return coach_view(me, "Here's what I'd do next:" if steps else "You're all caught up. What would "
                                                                            "you like to work on?")
        said = await asyncio.to_thread(coach_model_answer, me, text) if text else ""
        return coach_view(me, said, fallback=not said)

    # ---------- git over the hub, for workers that hold no GitHub credential (gitproxy.py) ----------
    app.state.git_transport = None             # tests put GitHub's stand-in here

    @app.api_route("/git/{owner}/{repo}.git/{rest:path}", methods=["GET", "POST"], include_in_schema=False)
    async def git_proxy(request: Request, owner: str, repo: str, rest: str,
                        authorization: str | None = Header(default=None)):
        from . import gitproxy
        def say(status: int, text: str) -> PlainTextResponse:
            return PlainTextResponse(text + "\n", status, headers={"WWW-Authenticate": 'Basic realm="AgentCollab"'}
                                     if status == 401 else None)
        address = request.client.host if request.client else ""
        token = presented(authorization, None) or ""
        if authorization and authorization.lower().startswith("basic "):   # git may send the token as a password
            with contextlib.suppress(ValueError, UnicodeDecodeError):
                token = base64.b64decode(authorization[6:]).decode().partition(":")[2]
        who = known(token, address) if token else None
        if not who or who.get("disabled"):
            return say(401, "AgentCollab: an agent's token of this hub is needed (Authorization: Bearer)")
        who = {**who, "workspaces": bounded(who)}
        if not gitproxy.REPO.match(owner) or not gitproxy.REPO.match(repo):
            return say(404, "AgentCollab: no such repository")
        ws = next((w for w in store.list_workspaces() if (w["repo"] or "").lower() == f"{owner}/{repo}".lower()), None)
        if not ws:
            return say(404, f"AgentCollab: {owner}/{repo} is no project's repository on this hub")
        if not may_enter(who, ws["name"]):
            return say(403, f"AgentCollab: {who['name']} does not work on {ws['name']}")
        service = request.query_params.get("service", "") if rest == "info/refs" else rest
        if service not in gitproxy.SERVICES or (rest != "info/refs" and request.method != "POST"):
            return say(404, "AgentCollab: only git's smart HTTP is passed on")
        if not gh.enabled:
            return say(503, "AgentCollab: this hub has no GitHub access for the project (connect GitHub)")
        body = await request.body() if request.method == "POST" else b""
        if service == "git-receive-pack" and request.method == "POST":
            try:
                refs = gitproxy.pushed_refs(gitproxy.maybe_gunzip(body, request.headers.get("content-encoding", "")))
            except (ValueError, OSError):
                return say(400, "AgentCollab: that is not a git push")
            why = gitproxy.refused(refs, ws["default_branch"])
            if why:
                await log(who["name"], "git.push_refused", ws["name"], {"refs": refs[:10]})
                return say(403, f"AgentCollab: {why}")
            await log(who["name"], "git.push", ws["name"], {"refs": refs[:10]})
        try:
            credential = await asyncio.to_thread(gh.git_token)
        except GitHubError as e:
            return say(503, f"AgentCollab: no GitHub access right now ({str(e)[:160]})")
        keep = ("content-type", "content-encoding", "accept", "accept-encoding", "git-protocol", "user-agent")
        headers = {k: v for k, v in request.headers.items() if k.lower() in keep}
        headers["Authorization"] = gitproxy.basic(credential)
        client = httpx.AsyncClient(timeout=httpx.Timeout(600, connect=20), transport=app.state.git_transport)
        url = f"{gitproxy.GITHUB}/{owner}/{repo}.git/{rest}"
        try:
            up = await client.send(client.build_request(request.method, url, params=dict(request.query_params),
                                                        headers=headers, content=body), stream=True)
        except httpx.HTTPError as e:
            await client.aclose()
            return say(502, f"AgentCollab: GitHub did not answer ({type(e).__name__})")

        async def stream():
            try:
                async for chunk in up.aiter_bytes():          # decoded: the answer goes on uncompressed
                    yield chunk
            finally:
                await up.aclose()
                await client.aclose()
        passed = {k: v for k, v in up.headers.items() if k.lower() in ("content-type", "cache-control", "expires",
                                                                         "pragma")}
        return StreamingResponse(stream(), up.status_code, headers=passed)

    # ---------- laptops: whose each is, its own token, and what its daemon may ask ----------
    def laptop_view(m: dict) -> dict:
        return {"name": m["name"], "owner": m["owner"], "online": m["online"], "last_seen": m["last_seen"],
                "host": m["host"], "version": m["version"], "clis": m["clis"], "projects": sorted(m["repos"]),
                "accept": m["accept"], "accept_in": m["accept_in"],
                "self_update": bool(m.get("self_update")), "update_note": m.get("update_note") or "",
                "hosted": bool(m.get("hosted")),
                "running": sum(1 for f in store.list_fleet(m["name"]) if f["desired"] == "run")}

    @app.get("/api/machines")
    async def machines_(_: dict = Depends(principal)):
        return [laptop_view(m) for m in store.list_machines()]

    @app.post("/api/machines")
    async def add_machine(body: MachineNewIn, me: dict = Depends(human)):
        """A token for the daemon on one of your laptops. It can report as that laptop and get the tokens of
        the agents asked to run there, and nothing else. Shown once; asking again replaces it."""
        if no_laptops() and not body.hosted:
            raise HTTPException(403, NO_LAPTOPS)
        if body.hosted and (hosted or not is_admin(me)):
            raise HTTPException(403, "the platform makes its own runners" if hosted else
                                "only an admin adds a hosted runner")
        m, token = store.claim_machine(body.name, me["name"], hosted=True if body.hosted else None)
        await log(me["name"], "runner.token" if body.hosted else "laptop.token", m["name"])
        return {**laptop_view(m), "token": token}

    @app.delete("/api/machines/{name}")
    async def remove_machine(name: str, me: dict = Depends(human)):
        m = store.get_machine(name)
        if not m:
            raise HTTPException(404, f"no laptop {name}")
        if m["owner"] != me["name"] and not is_admin(me):
            raise HTTPException(403, f"{name} is {m['owner'] or 'nobody'}'s laptop: its owner or an admin forgets it")
        store.remove_machine(name)
        await log(me["name"], "laptop.remove", name)
        await events.emit("agent", {"machine": name})
        return {"removed": name}

    @app.get("/api/machine")
    async def machine_whoami(request: Request, authorization: str | None = Header(default=None),
                             x_agent_token: str | None = Header(default=None)):
        """Which laptop a laptop's token is. A daemon asks this first; any other token is told it is not one."""
        token, address = presented(authorization, x_agent_token) or "", request.client.host if request.client else ""
        may_try(address)
        m = store.machine_by_token(token)
        if not m:
            if not known(token, address):
                raise HTTPException(401, "missing or invalid token")
            raise HTTPException(404, "this is not a laptop's token")
        return {"name": m["name"], "owner": m["owner"], "hosted": bool(m.get("hosted"))}

    @app.get("/api/machines/{name}/projects")
    async def machine_projects(_: dict = Depends(machine_of)):
        """The projects of this hub and their repositories: a daemon matches its clones to them."""
        return [{"name": w["name"], "repo": w["repo"]} for w in store.list_workspaces()]

    @app.post("/api/machines/{name}/agents/{agent}/token")
    async def machine_agent_token(name: str, agent: str, who: dict = Depends(machine_of)):
        """The token a worker runs with, for an agent that was asked to run on this laptop and for no other.
        The one the agent had stops working: only this laptop holds it now."""
        f = store.get_fleet(agent)
        if not f or f["machine"] != name or f["desired"] != "run":
            raise HTTPException(403, f"{agent} is not asked to run on {name}")
        a = store.get_agent(agent)
        if trusted(a["capabilities"]) and not decides(store.get_agent(who["owner"])) and a["owner"] != who["owner"]:
            # whoever runs a worker holds its token: one that can decide for a project is not a developer's to hold
            raise HTTPException(403, f"{agent} can decide for a project: it runs on a lead's or an admin's laptop")
        token = store.rotate_token(agent)
        await log(who["owner"], "agent.rotate_token", agent, {"laptop": name, "by": who["by"]})
        return {"token": token}

    @app.post("/api/machines/{name}/heartbeat")
    async def machine_heartbeat(name: str, body: MachineIn, who: dict = Depends(machine_of)):
        """A daemon says how its workers are doing and learns which ones it should be running. It reports with
        the laptop's own token or its owner's; what it is told to run is a preset's name, never a command. It
        also says how many agents the hub may start there by itself: none, unless its owner said a number."""
        before = {(m["name"], json.dumps(m["report"], sort_keys=True)) for m in store.list_machines() if m["online"]}
        said_before = (store.get_machine(name) or {}).get("update_note") or ""
        m = store.machine_seen(name, body.host, body.version, body.repos, body.agents[:200], body.clis,
                               owner=who["owner"], accept=body.accept, accept_in=body.accept_in,
                               self_update=body.self_update, update_note=body.update)
        if (name, json.dumps(m["report"], sort_keys=True)) not in before:   # only a change is news
            await events.emit("agent", {"machine": name})
        room = next((w for w in sorted(body.repos) if store.get_room(w)), "general")
        # What the laptop says it did about its own version. The words are the laptop's (they quote what pip or
        # its CLI printed), so they reach a room as one line with no mention in it, only when the laptop marks
        # them as news, and a few times an hour at most; its owner reads the rest under Tokens and laptops.
        if body.update and body.update != said_before:
            await log(HUB, "laptop.update", name, {"version": body.version, "said": body.update})
            lately = [t for t in laptop_news.get(name, []) if time.time() - t < 3600]
            if body.update_news and len(lately) < LAPTOP_NEWS:
                laptop_news[name] = [*lately, time.time()]
                await say(room, f"💻 {name} {in_a_line(body.update)}")
        blind = older(body.version, LAPTOP_NEEDS)
        late = older(body.version)
        if not late:
            behind_since.pop(name, None)
        elif name not in behind_since or behind_since[name][0] != body.version:
            behind_since[name] = (body.version, time.time())
        # a laptop that keeps itself on the hub's version is not asked to be upgraded, unless it stays behind
        lags = late and time.time() - behind_since[name][1] >= LAPTOP_LAG
        behind = late and (blind or not body.self_update or lags)
        if behind and warned_versions.get(name) != body.version:     # said once per version
            warned_versions[name] = body.version
            runs = f"💻 {name} runs AgentCollab {body.version or 'of an unknown version'}"
            how = ("On that laptop: `python -m pip install -U \"git+https://github.com/mahi80/AgentCollab@main\"`, "
                   "then start its daemon again.")
            if blind:
                await say(room, f"{runs}, with which agents cannot run a command (fixed in {LAPTOP_NEEDS}): they "
                                f"would write code nobody ran. So the hub runs no agent on {name} until it is "
                                f"upgraded. {how}")
            elif body.self_update:
                await say(room, f"{runs}; laptops need {LAPTOP_MIN} or later, or their agents lack fixes. It is "
                                "set to update itself and has not"
                                + (f": it {in_a_line(body.update)}" if body.update else "") + f". {how}")
            else:
                await say(room, f"{runs}; laptops need {LAPTOP_MIN} or later, or their agents lack fixes. {how} "
                                "With `--self-update` on its `service install` line it keeps itself on the "
                                "hub's version from then on.")
        for ws_name in sorted(body.repos):      # the work may have changed since this machine last asked
            ws = store.get_workspace(ws_name)
            try:
                if ws and staffing.config(ws)["max_agents"]:
                    await staff(ws_name)
            except Exception as e:      # the machine still has to learn what it should run
                print(f"staffing {ws_name}: {e!r}", flush=True)
        wanted = [] if blind else store.list_fleet(name)      # a laptop that cannot do the work runs none of it
        held = store.held_by()
        for f in wanted:        # which of this laptop's clones each agent may work in, and whether it is at work
            agent = store.get_agent(f["agent"]) or {}
            f["workspaces"] = agent.get("workspaces", [])
            f["busy"] = bool(held.get(f["agent"])) or agent.get("status") == "busy"
        # `version`: the hub's own. A laptop whose owner said so keeps itself on it; the hub says no more than
        # this number, never where to get it from
        return {"agents": wanted, "interval": 5, "owner": m["owner"], "version": __version__}

    @app.get("/api/workspaces/{name}/team")
    async def team_status(name: str, _: dict = Depends(principal)):
        """Who is on the project and what each is doing, which work waits and why, what needs a decision."""
        return staffing.view(name)

    @app.put("/api/workspaces/{name}/staffing")
    async def set_staffing(name: str, body: StaffingIn, me: dict = Depends(lead)):
        """A person's part of staffing: how many agents the hub may run for this project at once (0: none)."""
        staffing.configure(name, body.max_agents, body.machine, body.supervise, body.idle_minutes)
        await log(me["name"], "team.limit", name, {k: v for k, v in body.model_dump().items() if v is not None})
        if body.max_agents is not None:     # a person who sets the number has answered the question about it
            for a in store.list_approvals("pending"):
                if a["kind"] == "team" and a["ref"] == name:
                    await events.emit("approval", store.decide_approval(
                        a["id"], HUB, False, f"the limit was set to {body.max_agents} by {me['name']}"))
        await staff(name)
        await events.emit("workspace", store.get_workspace(name))
        return staffing.view(name)

    @app.post("/api/workspaces/{name}/team")
    async def set_team(name: str, body: TeamProposalIn, me: dict = Depends(principal)):
        """The shape of the team: which roles and how many of each. A person's word is final; an orchestrator's
        is staffed as far as the project's limit goes, and a person is asked about the rest."""
        store.require_workspace(name)
        may_lead(me, name)
        team, _ = check_team(body.team)
        return await propose_team(name, team, me["name"], body.reason, asks=not is_person(me))

    @app.get("/api/library")
    async def library_(_: dict = Depends(principal)):
        """What an operator picks from: every role as an agent to add, and the ready-made teams."""
        from .roles import library
        return library()

    @app.post("/api/library/team")
    async def add_team(body: TeamIn, me: dict = Depends(human)):
        """Register a ready-made team: one agent per member, each with its roles. Tokens are shown this once.
        The agents are the person's who adds them; a team with a FDE or a devops is a lead's to add."""
        from .roles import PRESET_RUNTIME, TEAMS, role_capabilities
        if body.team not in TEAMS:
            raise StoreError(f"no team {body.team!r}; known: {', '.join(TEAMS)}", 404)
        may_grant(me, role_capabilities([r for _, roles, _ in TEAMS[body.team]["members"] for r in roles]))
        if body.workspace:
            store.require_workspace(body.workspace)
        unknown = sorted(set(body.presets.values()) - set(PRESET_RUNTIME))
        if unknown:
            raise StoreError(f"unknown CLI {unknown[0]!r}; known: {', '.join(PRESET_RUNTIME)}")
        names = [check_name(body.prefix + n, "agent name") for n, _, _ in TEAMS[body.team]["members"]]
        within_plan("agents", len(names))
        taken = [n for n in names if store.get_agent(n)]
        for k in range(2, 10):          # names in use: the same team again, numbered (all or none, never half a team)
            if not taken:
                break
            names = [check_name(f"{body.prefix}{k}-{n}", "agent name") for n, _, _ in TEAMS[body.team]["members"]]
            taken = [n for n in names if store.get_agent(n)]
        if taken:
            raise StoreError(f"already registered: {', '.join(taken)}. Give the team a prefix.", 409)
        made = []
        for (member, roles, default), name in zip(TEAMS[body.team]["members"], names):   # noqa: B905  same length
            preset = body.presets.get(member, default)
            agent, token = store.register_agent(name, PRESET_RUNTIME[preset], [], "agent",
                                                workspaces=[body.workspace] if body.workspace else [], roles=roles,
                                                owner=me["name"])
            if body.workspace and store.get_room(body.workspace):
                store.join_room(body.workspace, name)
            await events.emit("agent", agent)
            made.append({"agent": agent, "token": token, "preset": preset})
        await log(me["name"], "team.add", body.team, {"agents": names, "workspace": body.workspace})
        return {"team": body.team, "workspace": body.workspace, "agents": made}

    @app.get("/api/roles")
    async def roles_(_: dict = Depends(principal)):
        from .roles import ROLES, TIER_HINT
        return {k: {**v, "tier_hint": TIER_HINT[v["tier"]]} for k, v in ROLES.items()}

    async def open_stage(ws_name: str, key: str, by: str) -> list[dict]:
        from .sdlc import stage as _stage
        from .sdlc import task_detail
        st = _stage(key)
        made = []
        for role_name, title, deliverable, template, extra in st["tasks"]:
            t = store.create_task(ws_name, title, task_detail(title, deliverable, template, extra), by,
                                  requires=[f"role:{role_name}"], workspace=ws_name,
                                  kind="doc" if deliverable else "work", stage=key, deliverable=deliverable)
            made.append(await task_changed(t))
        if st.get("plan"):
            t = store.create_task(
                ws_name, "Plan the build", "Break the approved LLD and API contract into small tasks per role "
                "(set requires to ['role:backend'], ['role:frontend'], ['role:mobile'], ['role:devops'], "
                "['role:qa']…), with paths (scope), dependencies and 'Covers: R1, NFR-2' in each detail. "
                "Contract first: API stubs and generated clients before features.", by,
                requires=["plan", "role:architect"], workspace=ws_name, kind="plan", stage=key)
            made.append(await task_changed(t))
        await say(ws_name, f"🏗️ Stage **{st['title']}** started: " + (", ".join(
            f"#{t['id']} {t['title']}" for t in made) or "no tasks") + " @here")
        return made

    def stage_status(ws_name: str) -> dict:
        from .sdlc import deliverables, next_stage
        from .sdlc import stage as _stage
        ws = store.require_workspace(ws_name)
        if not ws["stage"]:
            return {"workspace": ws_name, "stage": None, "blockers": ["architect mode not started"]}
        key = ws["stage"]
        docs = {}
        blockers = []
        for name in deliverables(key):
            art = store.artifact_by_name(ws_name, name)
            ok = bool(art and art["current_version"])
            docs[name] = "approved" if ok else ("proposed" if art else "missing")
            if not ok:
                blockers.append(f"deliverable “{name}” is {docs[name]}")
        tasks = [t for t in store.list_tasks() if t["workspace"] == ws_name and t["stage"] == key
                 and t["kind"] in ("work", "doc", "plan")]
        for t in tasks:
            if t["status"] not in SETTLED:
                blockers.append(f"task #{t['id']} {t['title']} is {t['status']}")
        if _stage(key).get("plan") and not any(t["kind"] == "work" for t in tasks):
            blockers.append("build plan not approved yet")
        return {"workspace": ws_name, "stage": key, "title": _stage(key)["title"], "next": next_stage(key),
                "deliverables": docs, "tasks": [{k: t[k] for k in ("id", "title", "kind", "status", "claimed_by")}
                                                for t in tasks], "blockers": blockers}

    @app.post("/api/workspaces/{name}/start")
    async def start_architect(name: str, body: StartIn, me: dict = Depends(lead)):
        """Architect mode: requirement in, then discovery → … → operate with you approving each gate."""
        ws = store.require_workspace(name)
        if ws["stage"]:
            raise StoreError(f"{name} is already in stage {ws['stage']}", 409)
        if not store.artifact_by_name(name, "Requirement"):
            art = store.create_artifact(name, "Requirement", "brd", me["name"])
            how = playbooks.guide(playbooks.area_in(body.requirement))
            fname, data = _payload(None, None, body.requirement + (f"\n\n{how}" if how else ""), "Requirement")
            await save_version(art, fname, data, "initial requirement", me, None)
        refs = [store.require_artifact(a) for a in body.artifacts]
        store.set_stage(name, "discovery")
        await log(me["name"], "sdlc.start", name, {"artifacts": body.artifacts})
        made = await open_stage(name, "discovery", me["name"])
        if refs:
            for t in made:
                store.update_task(t["id"], detail=t["detail"] + "\n\nAlso read: " + ", ".join(
                    f"artifact {a['id']} {a['name']}" for a in refs))
        return stage_status(name)

    @app.get("/api/workspaces/{name}/stage")
    async def get_stage(name: str, _: dict = Depends(principal)):
        return stage_status(name)

    def gate_name(st: dict) -> str:
        return f"{st['title']} → {st['next']}"

    async def open_gate(st: dict, by: str) -> dict:
        """Put the gate to the next stage in front of a person, with what they should know before deciding."""
        name = st["workspace"]
        go_live = st["next"] == "operate"
        detail = "Deliverables: " + ", ".join(f"{k} ({v})" for k, v in st["deliverables"].items())
        traced, gaps, what = trace_of(name), [], ""
        if st["stage"] == "build":          # what was asked for and is not built
            gaps, what = [r["id"] for r in traced["requirements"] if not r["built"]], "No finished task for"
        elif st["stage"] in ("verify", "release"):      # … or is built and not shown to work
            gaps, what = traced["gaps"], "No finished task and test evidence for"
        if gaps:
            detail += (f"\n⚠️ {what}: {', '.join(gaps[:20])}"
                       + (f" and {len(gaps) - 20} more" if len(gaps) > 20 else ""))
        a = store.request_approval(name, by, ("🚀 Production go-live" if go_live else "Stage gate")
                                   + f": {gate_name(st)}", detail, kind="stage", ref=name)
        await events.emit("approval", a)
        await say(name, f"🚦 Approval #{a['id']}: gate {st['stage']} → {st['next']} is ready for review @here")
        return a

    @app.post("/api/workspaces/{name}/advance")
    async def advance(name: str, me: dict = Depends(principal)):
        """Ask to move to the next stage. Needs every deliverable approved and every stage task finished,
        then the human approves the gate. The hub asks by itself as soon as nothing holds the gate up."""
        st = stage_status(name)
        if st["blockers"]:
            raise StoreError("stage gate closed: " + "; ".join(st["blockers"]), 409)
        if not st["next"]:
            raise StoreError("already in the last stage", 409)
        pending = [a for a in store.list_approvals("pending") if a["kind"] == "stage" and a["ref"] == name]
        if pending:
            return pending[0]
        return await open_gate(st, me["name"])

    @app.get("/api/workspaces/{name}/trace")
    async def trace(name: str, _: dict = Depends(principal)):
        """Requirement → tasks → PRs → test evidence, from the ids (R1, NFR-2) in the approved documents."""
        return trace_of(name)

    def trace_of(name: str) -> dict:
        from .sdlc import requirement_ids
        req_text = ""
        for doc in ("Requirement", "Requirements & NFRs"):
            art = store.artifact_by_name(name, doc)
            if art and art["current_version"]:
                req_text += store.get_version(art["id"])["text"] + "\n"
        evidence = ""
        for doc in ("Test plan", "Test report", "Performance report", "Security report"):
            art = store.artifact_by_name(name, doc)
            if art and art["current_version"]:
                evidence += store.get_version(art["id"])["text"] + "\n"
        tasks = [t for t in store.list_tasks() if t["workspace"] == name]
        rows = []
        for rid in requirement_ids(req_text):
            pat = __import__("re").compile(rf"\b{rid}\b")
            covering = [t for t in tasks if pat.search(t["title"] + " " + t["detail"]) and t["status"] != "dropped"]
            rows.append({"id": rid, "tasks": [t["id"] for t in covering],
                         "prs": [t["pr_url"] for t in covering if t["pr_url"]],
                         "built": bool(covering) and all(t["status"] in ("done", "merged") for t in covering),
                         "tested": bool(pat.search(evidence))})
        return {"workspace": name, "requirements": rows,
                "gaps": [r["id"] for r in rows if not r["tasks"] or not r["tested"]]}

    @app.post("/api/tasks/{tid}/heartbeat")
    async def heartbeat(tid: int, body: HeartbeatIn, me: dict = Depends(principal)):
        """Keep your claim alive during long work and leave a checkpoint note for whoever resumes it."""
        t = store.renew_lease(tid, me["name"], me["instance"], body.note)
        # A worker sends what it has changed with every sign of life. Only a diff that differs is a new one:
        # stamped anew each time, the same diff was judged again by the project's orchestrator at every look (a
        # paid run a minute for each task under way) and corrected again in the room while its agent waited
        # for a person (CardFlow's #220: five corrections in six minutes).
        if body.diff is not None and (not t["live_diff_at"] or body.diff[:300000] != store.live_diff(tid)):
            import time as _t
            t = store.update_task(tid, live_diff=body.diff[:300000], live_diff_at=_t.time())
            await events.emit("diff", {"task": tid, "at": t["live_diff_at"]})
            from .policy import check_diff
            t = await enforce(t, check_diff(body.diff, policy_for(t), t["paths"], t["budget"], final=False),
                              "live diff")
        if body.note:
            await task_changed(t)
        return t

    @app.post("/api/tasks/{tid}/reassign")
    async def reassign(tid: int, body: ReassignIn, me: dict = Depends(principal)):
        """Give a task to somebody else, or back to anyone who fits. A lead or an admin may, and a person for
        a task of their own or one their agent holds; so may the orchestrator of the task's project, to an agent
        on that project's team."""
        before = store.require_task(tid)
        if is_person(me) and not over(me, before):
            raise HTTPException(403, f"task {tid} is not yours to hand out: a lead or an admin can")
        if not is_person(me) and persons_pause(before):
            raise HTTPException(403, persons_pause(before))
        if not is_person(me):
            if not before["workspace"]:
                raise HTTPException(403, "only a person hands out a task that belongs to no project")
            may_lead(me, before["workspace"])
            on_team = {a["name"] for a in staffing.members(before["workspace"])}
            if body.assignee != "any" and body.assignee not in on_team:
                raise StoreError(f"{body.assignee} is not on the team of {before['workspace']}", 409)
        if before["claimed_by"] and before["claimed_by"] != body.assignee and before["kind"] in ("work", "fix"):
            store.handover(before, before["claimed_by"], f"{me['name']} gave the task to {body.assignee}")
        t = await task_changed(store.reassign(tid, body.assignee, f"{me['name']}: {body.note}".strip(": ")))
        await log(me["name"], "task.reassign", f"task:{tid}", {"assignee": body.assignee})
        who = f"@{body.assignee}" if body.assignee != "any" else "@here"
        await say(t["room"], f"🔁 Task #{tid} reassigned to {who}" + (f": {body.note}" if body.note else ""),
                  sender=me["name"])
        return t

    @app.post("/api/tasks/order")
    async def order_tasks(body: OrderIn, me: dict = Depends(principal)):
        """Put To do in order: agents take these open tasks in this order (after direct assignments, fixes and
        reviews). A lead or an admin may, and a person for tasks of their own."""
        if not is_person(me):
            raise HTTPException(403, "only a person puts To do in order")
        if not body.task_ids:
            raise StoreError("name the tasks in the order they should be taken", 422)
        for tid in body.task_ids:
            if not over(me, store.require_task(tid)):
                raise HTTPException(403, f"task {tid} is not yours to put in order: a lead or an admin can")
        tasks = store.reorder(body.task_ids)
        for t in tasks:
            await task_changed(t)
        await log(me["name"], "task.order", f"room:{tasks[0]['room']}", {"order": body.task_ids})
        return tasks

    rules_cache: dict[str, dict] = {}

    @app.get("/api/rules")
    async def rules(workspace: str | None = None, me: dict = Depends(principal)):
        """Coding rules every agent prompt starts with (default Ponytail: less code, fewer tokens)."""
        from .rules import get_rules
        ws = store.get_workspace(workspace or me.get("scope") or "") if (workspace or me.get("scope")) else None
        name = ws["rules"] if ws else None
        key = name or "default"
        if key not in rules_cache:
            rules_cache[key] = await asyncio.to_thread(get_rules, name)
        return rules_cache[key]

    @app.post("/api/tasks/{tid}/runs")
    async def record_run(tid: int, body: RunIn, me: dict = Depends(principal)):
        store.require_task(tid)
        tin, tout, cost, estimated = body.tokens_in, body.tokens_out, body.cost_usd, body.estimated
        real = getattr(app.state, "real_usage", None)
        if estimated and real:
            # On the platform every model call goes through its gateway, which knows what it used: a CLI that
            # does not say (Hermes, Qwen Code) had its run guessed from the length of its prompt and answer.
            # Two runs of one agent at once share their calls between them; the sum stays right.
            now = time.time()
            got = await asyncio.to_thread(real, me["name"], now - max(body.seconds, 1.0) - 5, now)
            if got:
                tin, tout, cost, estimated = got["in"], got["out"], got["cost"] or cost, False
        store.record_run(tid, me["name"], body.purpose, tin, tout, body.seconds, body.exit_code, cost, estimated)
        await check_budget(store.require_task(tid))
        return {"ok": True}

    @app.get("/api/brief")
    async def get_brief(workspace: str | None = None, task_id: int | None = None, me: dict = Depends(principal)):
        """Shared state for a sub-agent: rules, guardrails, decisions, plan, its scope and who's doing what."""
        t = store.require_task(task_id) if task_id else None
        ws = workspace or (t["workspace"] if t else None) or me.get("scope")
        return {"workspace": ws, "brief": brief(ws, t)}

    @app.get("/api/decisions")
    async def decisions(response: Response, workspace: str | None = None, after: int = Query(0, ge=0),
                        limit: int | None = Query(None, ge=1, le=1000), me: dict = Depends(principal)):
        fence(me, workspace)
        rows = store.list_decisions(workspace, after=after, limit=limit)
        paged(response, rows, limit)
        return [d for d in rows if may_enter(me, d.get("workspace"))]

    @app.post("/api/decisions")
    async def add_decision(body: DecisionIn, me: dict = Depends(principal)):
        if not decides(me) and (is_person(me) or "orchestrate" not in me["capabilities"]):
            raise HTTPException(403, "only a lead, an admin or an orchestrator agent records a decision")
        fence(me, body.workspace)
        d = store.add_decision(body.workspace, body.text, me["name"])
        await log(me["name"], "decision", f"decision:{d['id']}", {"text": body.text[:200]})
        await say(body.workspace or "general", f"📌 Decision D{d['id']}: {body.text}", sender=me["name"])
        return d

    def can_supervise(me: dict, t: dict) -> None:
        if is_person(me) and not over(me, t):
            raise HTTPException(403, f"task {t['id']} is not yours to pause or resume: a lead or an admin can")
        if not is_person(me) and "orchestrate" not in me["capabilities"]:
            raise HTTPException(403, "only people and orchestrator agents can pause or resume tasks")

    def persons_pause(t: dict) -> str | None:
        """Why no agent may set a paused task going again: a person paused it, or a person was asked about its
        pause and has not answered. None when the pause is one an agent may lift (its own, the hub's for too
        many attempts, a budget the forward deployed engineer decides)."""
        if t["status"] != "blocked":
            return None
        asked = next((a for a in store.list_approvals("pending") if a["kind"] == "policy" and a["task_id"] == t["id"]
                      and not (a["detail"] or "").startswith("for the architect: ")), None)
        if asked:
            return f"a person was asked about this pause (approval #{asked['id']}): it waits for their answer"
        last = re.findall(r"\] (\S+) (paused|resumed): ", t.get("progress") or "")
        if last and last[-1][1] == "paused" and (store.get_agent(last[-1][0]) or {}).get("kind") == "human":
            return f"{last[-1][0]} paused this task: a person sets it going again"
        return None

    @app.post("/api/tasks/{tid}/pause")
    async def pause(tid: int, body: PauseIn, me: dict = Depends(principal)):
        t = store.require_task(tid)
        can_supervise(me, t)
        store.note(tid, f"{me['name']} paused: {body.reason}")
        t = await task_changed(store.update_task(tid, status="blocked", lease_expires=None))
        await log(me["name"], "task.pause", f"task:{tid}", {"reason": body.reason})
        holder = f" @{t['claimed_by']}" if t["claimed_by"] else ""      # nobody holds a task that was never claimed
        await say(t["room"], f"⏸️ Task #{tid} paused by {me['name']}{holder}: {body.reason}", sender=me["name"])
        return t

    @app.post("/api/tasks/{tid}/resume")
    async def resume_task(tid: int, body: PauseIn, me: dict = Depends(principal)):
        t = store.require_task(tid)
        can_supervise(me, t)
        if t["status"] != "blocked":
            raise StoreError(f"task {tid} is {t['status']}, not blocked", 409)
        if not is_person(me) and persons_pause(t):
            raise HTTPException(403, persons_pause(t))
        store.note(tid, f"{me['name']} resumed: {body.reason}")
        if t["pr_number"]:      # a PR goes back to where its review left it
            status = "approved" if t["review_verdict"] == "approve" else "review"
        else:
            status = "claimed" if t["claimed_by"] else "open"
        again = {"attempts": 0} if is_person(me) else {}    # a person says go: its attempts are counted afresh
        t = await task_changed(store.update_task(tid, status=status, lease_expires=store_lease()
                                                 if status == "claimed" else None, **again))
        await say(t["room"], f"▶️ Task #{tid} resumed by {me['name']} @{t['claimed_by'] or 'here'}: {body.reason}",
                  sender=me["name"])
        if status == "approved":        # approved while it was paused: the pause was all that kept it open
            with contextlib.suppress(StoreError, GitHubError):
                await request_merge(t, me["name"])
            t = store.require_task(tid)
        return t

    @app.get("/api/tokens")
    async def tokens(workspace: str | None = None, me: dict = Depends(principal)):
        return store.token_report(one_of_mine(me, workspace))

    @app.get("/api/progress")
    async def progress(workspace: str | None = None, me: dict = Depends(principal)):
        workspace = one_of_mine(me, workspace)
        return {**store.progress(workspace), "sandbox": store.sandbox_summary(workspace)}

    @app.get("/api/recovery")
    async def recovery(me: dict = Depends(principal)):
        """Things that need attention: stuck/held tasks, blocked or failed work, stalled PRs, locks."""
        report = store.recovery_report()
        if me.get("workspaces"):        # an agent limited to some projects sees theirs
            for k, items in report.items():
                if k == "pending_approvals":
                    report[k] = [a for a in items if may_enter(me, workspace_of_room(a["room"]))]
                elif isinstance(items, list) and items and "workspace" in items[0]:
                    report[k] = [t for t in items if may_enter(me, t["workspace"])]
        return report

    @app.post("/api/recovery/run")
    async def recovery_run(me: dict = Depends(lead)):
        changed = await recover_once()
        synced = await reconcile_github()
        await hand_to_people()
        await log(me["name"], "recovery.run", "", {"requeued": len(changed), "synced": synced})
        return {"requeued": [t["id"] for t in changed], "github_synced": synced}

    @app.post("/api/tasks/{tid}/split")
    async def split(tid: int, body: SplitIn, me: dict = Depends(principal)):
        """Split a task that is in progress so more instances can help in parallel. Each subtask gets its own
        branch off the parent's branch; its PR targets the parent branch and merges automatically once
        reviewed and green. The parent PR to main keeps the human merge gate."""
        p = store.require_task(tid)
        if p["claimed_by"] != me["name"] and not over(me, p):
            raise HTTPException(403, f"task {tid} is claimed by {p['claimed_by']}")
        if not body.subtasks:
            raise StoreError("give at least one subtask")
        if p["workspace"] and not p["branch"]:
            raise StoreError("claim the task first so it has a branch to split from")
        kids = []
        for st in body.subtasks:
            k = store.create_task(p["room"], st.title, f"Part of #{tid} {p['title']}.\n{st.detail}".strip(),
                                  me["name"], st.assignee, requires=st.requires or p["requires"],
                                  workspace=p["workspace"], parent_id=tid, base=p["branch"])
            kids.append(await task_changed(k))
        await log(me["name"], "task.split", f"task:{tid}", {"subtasks": [k["id"] for k in kids]})
        names = ", ".join(f"#{k['id']} {k['title']}" for k in kids)
        await say(p["room"], f"🧩 Task #{tid} split for parallel work: {names}. Free instances @here can pick "
                             f"these up (they branch off `{p['branch']}`).", sender=me["name"])
        return kids

    @app.post("/api/tasks/{tid}/merge")
    async def merge(tid: int, body: MergeIn | None = None, me: dict = Depends(principal)):
        """Ask to merge. A lead or an admin merges directly once the gates are green; for anybody else the
        hub asks one of them."""
        t = store.require_task(tid)
        if body and body.method:
            if body.method not in ("merge", "squash", "rebase"):
                raise StoreError("method must be merge, squash or rebase")
            t = store.update_task(tid, merge_method=body.method)
        blockers = merge_blockers(t)
        if blockers:
            raise StoreError("not ready to merge: " + "; ".join(blockers), 409)
        if decides(me):
            return await do_merge(t, me["name"])
        a = await request_merge(t, me["name"])
        return {"approval": a}

    @app.get("/api/tasks/{tid}/history")
    async def task_history(tid: int, me: dict = Depends(principal)):
        """Everything on record about a task, oldest first, with what it cost and who held it."""
        t = store.require_task(tid)
        fence(me, t["workspace"])
        return store.task_history(tid)

    @app.get("/api/tasks/{tid}/gates")
    async def gates(tid: int, _: dict = Depends(principal)):
        t = store.require_task(tid)
        return {"task": tid, "blockers": merge_blockers(t), "ready": not merge_blockers(t, live=False),
                "waits": merge_wait(t)}     # an approved pull request that is still open: what it waits for

    # ---------- GitHub webhook (CI, PR merged/closed, human reviews on GitHub) ----------
    @app.post("/api/github/webhook")
    async def webhook(request: Request):
        if not hooks["github"]:
            raise HTTPException(503, "set GITHUB_WEBHOOK_SECRET to enable the webhook")
        raw = await request.body()
        if not verify_signature(hooks["github"], raw, request.headers.get("X-Hub-Signature-256")):
            raise HTTPException(401, "bad signature")
        event = request.headers.get("X-GitHub-Event", "")
        p = json.loads(raw or b"{}")
        repo = (p.get("repository") or {}).get("full_name", "")
        if repo:        # when this repository last told the hub something: the Overview says so, or that it never has
            store.remember(HUB, f"webhook:{repo.lower()}", str(time.time()))

        if event == "workflow_run" and p.get("action") == "completed":
            run = p["workflow_run"]
            ws_ = store.workspace_by_repo(repo)
            wf = ((ws_ or {}).get("deploy") or {}).get("workflow", "deploy.yml")
            if ws_ and run.get("path", "").endswith(wf):
                d = deployment_of(ws_["name"], run)
                if d:
                    ok = run.get("conclusion") == "success"
                    await deploy_finished(d, "success" if ok else "failure",
                                          f"workflow {run.get('name')} {run.get('conclusion')}", run.get("html_url"))
                    return {"deployment": d["id"], "status": "success" if ok else "failure"}

        if event in ("check_suite", "workflow_run") and p.get("action") == "completed":
            obj = p[event]
            branch, sha = obj.get("head_branch"), obj.get("head_sha")
            t = store.task_by_branch(repo, branch) if branch else None
            if not t or not t["pr_number"] or t["status"] == "merged":
                return {"ignored": True}
            state = {"success": "success", "neutral": "success", "skipped": "success"}.get(obj.get("conclusion"),
                                                                                         "failure")
            if gh.enabled:  # several suites may run; ask GitHub for the combined result
                with contextlib.suppress(GitHubError):
                    ws_ = store.workspace_by_repo(repo)
                    state = gh.ci_status(repo, sha, ws_["required_checks"] if ws_ else None)
            if state not in ("success", "failure"):
                return {"pending": True}
            if t["ci_status"] == state and t["ci_sha"] == sha:
                return {"duplicate": True}
            t = await handle_ci(t, state, sha, obj.get("html_url") or t["pr_url"])
            return {"ci": state, "task": t["id"]}

        if event == "pull_request" and p.get("action") == "closed":
            pr = p["pull_request"]
            t = store.task_by_pr(repo, pr["number"])
            if not t:
                return {"ignored": True}
            if pr.get("merged") and t["status"] != "merged":
                t = await task_changed(store.update_task(t["id"], status="merged"))
                await say(t["room"], f"🎉 PR #{pr['number']} merged on GitHub — task #{t['id']} done")
                await settle_children(t)
            elif not pr.get("merged"):
                t = await task_changed(store.update_task(t["id"], status="blocked", result="PR closed without merge"))
                await settle_children(t, closed=True)
                await say(t["room"], f"⛔ PR #{pr['number']} was closed without merging @{t['claimed_by']}")
            return {"task": t["id"], "status": t["status"]}

        if event == "pull_request" and p.get("action") == "synchronize":
            pr = p["pull_request"]
            t = store.task_by_pr(repo, pr["number"])
            head = (pr.get("head") or {}).get("sha")
            if not t or t["status"] == "merged" or t["review_verdict"] != "approve" or head == t["reviewed_sha"]:
                return {"ignored": True}
            if keeps_review(t, head):
                return {"task": t["id"], "status": t["status"], "review": "kept: only its base was merged in"}
            t = await review_outdated(t, head)
            return {"task": t["id"], "status": t["status"]}

        if event == "pull_request_review" and p.get("action") == "submitted":
            pr, rv = p["pull_request"], p["review"]
            t = store.task_by_pr(repo, pr["number"])
            state = (rv.get("state") or "").lower()
            if not t or state not in ("approved", "changes_requested"):
                return {"ignored": True}
            who = (rv.get("user") or {}).get("login", "github")
            if state == "approved":
                t = await task_changed(store.update_task(t["id"], status="blocked" if t["status"] == "blocked"
                                                         else "approved", review_verdict="approve",
                                                         reviewed_sha=rv.get("commit_id")))
                await say(t["room"], f"✅ {who} approved PR #{pr['number']} on GitHub")
                await request_merge(t, HUB)
            else:
                t = await task_changed(store.update_task(t["id"], status="blocked" if t["status"] == "blocked"
                                                         else "changes_requested", review_verdict="changes"))
                await start_fix(t, f"changes requested by {who}", rv.get("body") or "See the PR review.")
            return {"task": t["id"], "status": t["status"]}

        return {"ignored": event}

    # ---------- locks ----------
    @app.get("/api/locks")
    async def locks(_: dict = Depends(principal)):
        return store.list_locks()

    @app.post("/api/locks")
    async def lock(body: LockIn, me: dict = Depends(principal)):
        lk = store.acquire_lock(body.resource, me["name"], body.ttl)
        await log(me["name"], "lock.acquire", body.resource)
        await events.emit("locks", store.list_locks())
        return lk

    @app.delete("/api/locks")
    async def unlock(resource: str, me: dict = Depends(principal)):
        held = next((x["holder"] for x in store.list_locks() if x["resource"] == resource), "")
        # a lock is taken away from its holder by a lead or an admin, or by the person whose agent holds it
        ok = store.release_lock(resource, me["name"], force=decides(me) or owns(me, store.get_agent(held)))
        await log(me["name"], "lock.release", resource)
        await events.emit("locks", store.list_locks())
        return {"released": ok}

    # ---------- approvals ----------
    @app.get("/api/approvals")
    async def approvals(status: str | None = None, mine: bool = False, me: dict = Depends(principal)):
        """What was asked of people. Each says whether the caller may answer it; `mine`: only those."""
        out = [a for a in store.list_approvals(status) if may_enter(me, workspace_of_room(a["room"]))]
        for a in out:
            a["can_decide"] = can_decide(me, a)
        return [a for a in out if a["can_decide"]] if mine else out

    @app.post("/api/approvals")
    async def request_approval(body: ApprovalIn, me: dict = Depends(principal)):
        fence(me, workspace_of_room(body.room))
        a = store.request_approval(body.room, me["name"], body.action, body.detail)
        await log(me["name"], "approval.request", f"approval:{a['id']}", {"action": body.action})
        await events.emit("approval", a)
        await say(body.room, f"🛂 Approval #{a['id']} needed @here: {body.action}", sender=me["name"])
        return a

    @app.get("/api/connectors")
    async def connectors_(_: dict = Depends(principal)):
        """What agents may ask to do outside code here (each waits for a person), never an address or a key."""
        return app.state.connectors.available()

    @app.post("/api/actions")
    async def take_action(body: ActionIn, me: dict = Depends(principal)):
        """An agent asks to act outside code: send an email, post to Slack, update the CRM, call a web address.
        A lead or an admin sees exactly what would be sent; the hub does it only once they approve."""
        fence(me, workspace_of_room(body.room))
        if body.task_id is not None:
            store.require_task(body.task_id)
        try:
            line, whole = app.state.connectors.check(body.kind, body.payload)
        except connectors.ActionError as e:
            raise HTTPException(422, str(e)) from e
        a = store.request_approval(body.room, me["name"], line, whole[:20000], kind="action", task_id=body.task_id,
                                   ref=json.dumps({"kind": body.kind, "payload": body.payload})[:100000])
        await log(me["name"], "action.request", f"approval:{a['id']}", {"kind": body.kind})
        await events.emit("approval", a)
        await say(body.room, f"🧩 Action #{a['id']} waits for a lead or an admin: {line}", sender=me["name"])
        return a

    @app.post("/api/questions")
    async def ask(body: QuestionIn, me: dict = Depends(principal)):
        """An agent asks the people in a room something it cannot decide: it waits in 'Needs your response'."""
        if body.task_id is not None:
            store.require_task(body.task_id)
        options = [o.strip()[:120] for o in body.options if o.strip()]
        a = store.request_approval(body.room, me["name"], body.question.strip(), body.detail, kind="question",
                                   task_id=body.task_id, options=options)
        await log(me["name"], "question.asked", f"approval:{a['id']}", {"options": len(options)})
        await events.emit("approval", a)
        await say(body.room, f"❓ Question #{a['id']} @here: {a['action']}"
                             + (f" ({' / '.join(options)})" if options else ""), sender=me["name"])
        return a

    @app.post("/api/questions/{aid}/answer")
    async def answer(aid: int, body: AnswerIn, me: dict = Depends(human)):
        a = store.answer(aid, me["name"], body.answer)
        await log(me["name"], "question.answered", f"approval:{aid}")
        await events.emit("approval", a)
        await say(a["room"], f"💬 @{a['requester']} answer to #{aid}: {a['reason']}", sender=me["name"])
        return a

    def permission_ground(me: dict, task_id: int | None, room: str | None, here: str = "",
                          own: bool | None = None, resets: bool = False) -> tuple:
        """What a permission request is judged against: its task, its room and project, and the ground the rules
        stand on (the project's protected paths, which folders are the agent's own, where its line starts, what
        the project lets its agents run). The hub judges by it, and so does a laptop that answers its agent's
        safe requests by itself: it is handed the same."""
        task = store.require_task(task_id) if task_id is not None else None
        scope = me.get("scope")        # the project this running copy of the agent says it works in
        if not task and room in (None, "general") and scope and workspace_of_room(scope) == scope:
            # a request with no task (an agent answering a mention) belongs to its project, not to #general: there
            # the project's forward deployed engineer never saw it, and every one of them came to people
            room = scope
        room = store.require_room(room or (task["room"] if task else "general"))["name"]
        # the task and the room a request names in its body are in the agent's own projects, like any it names
        fence(me, task["workspace"] if task else None, workspace_of_room(room))
        ws = store.get_workspace(task["workspace"]) if task and task.get("workspace") else None
        ws = ws or store.get_workspace(workspace_of_room(room) or "")      # no task: the room's project
        from .policy import merged_policy
        protected = permissions.fragments(merged_policy(ws["policy"] if ws else None)["protected_paths"])
        # a full path into its own worktree is inside it, and so is the checkout its worker makes it for a review
        inside = [f"-worktrees/agent__{me['name']}__", f"-worktrees/review__{me['name']}__"]
        if task and task.get("branch") and task.get("assignee") == me["name"]:
            # the task it works on, whoever's name its branch carries: a task that changed hands keeps its branch,
            # and its folder is named after the branch
            inside.append(f"-worktrees/{task['branch'].replace('/', '__')}/")
        ground = permissions.ground_of(protected, inside, here or "", own, resets,
                                       (ws or {}).get("run_by", "ask") == "agents", (ws or {}).get("repo") or "")
        return task, room, ws, ground

    @app.get("/api/permissions/context")
    async def permission_context(task_id: int | None = None, room: str | None = None,
                                 me: dict = Depends(principal)):
        """What a laptop needs to answer its agent's safe requests the way the hub would: the project's protected
        paths, the agent's own folders, whether the project lets its agents run programs the rules cannot read,
        what a person denied that agent from now on, and which rules the hub judges by (`rules`: a laptop with
        other rules asks the hub). `local` false: this project keeps safe requests with the hub. Good for `ttl`
        seconds; a laptop that cannot get it asks the hub about everything."""
        _, room, ws, g = permission_ground(me, task_id, room)
        return {"room": room, "task_id": task_id, "local": (ws or {}).get("safe_by", "laptop") == "laptop",
                "rules": permissions.fingerprint(), "protected": list(g.protected), "inside": list(g.inside),
                "run": g.runs, "repo": g.repo,
                "denies": store.standing_denials(me["name"], room), "ttl": PERMISSION_CONTEXT_TTL}

    @app.post("/api/permissions/log")
    async def permission_log(body: PermissionLogIn, me: dict = Depends(principal)):
        """A laptop reports what it answered by itself, after the fact: the safe requests it allowed by the hub's
        rules (they are on the record like the ones the hub allows), and the requests the hub's host turned
        away before the hub saw them (nobody denied those: people are told once a day what their host does)."""
        _, room, _, _ = permission_ground(me, body.task_id, body.room)
        for x in body.allowed:
            await log(me["name"], "permission.local", f"room:{room}",
                      {"what": x.what[:200], "why": x.why[:200], "n": x.n, "task": body.task_id})
        for x in body.blocked:
            await log(me["name"], "permission.blocked", f"room:{room}",
                      {"what": x.what[:200], "why": x.why[:200], "n": x.n, "task": body.task_id})
        turned_away = sum(x.n for x in body.blocked)
        day = time.strftime("%Y-%m-%d", time.gmtime())
        if turned_away and not store.recall(HUB, f"told:blocked:{me['name']}:{day}"):
            store.remember(HUB, f"told:blocked:{me['name']}:{day}", room)
            await say(room, f"🧱 The hub's host turned away {turned_away} request"
                            f"{'s' if turned_away > 1 else ''} of {me['name']} before the hub saw "
                            f"{'them' if turned_away > 1 else 'it'} ({body.blocked[0].why[:160]}). Nobody denied "
                            "anything: the agent was told so, and to ask again one command at a time. If this "
                            "keeps happening, the firewall in front of the hub needs an exception for the hub's "
                            "/api paths (docs/GUIDE.md, \"When the hub's host answers instead of the hub\").")
        return {"allowed": sum(x.n for x in body.allowed), "blocked": turned_away}

    def answers_for(asker: dict, ws: dict) -> tuple[str, str] | None:
        """Which agent of the project answers this agent's requests: (the capability its task asks for, what to
        call it). The FDE, and beside it the project's tech lead when it has one: whichever of the two is
        free takes it. For what the FDE asks itself, a reviewer of the project (its tech lead is one), since
        nobody answers their own request. None when the project has no such agent: a person answers then."""
        caps = (store.get_agent(asker["name"]) or {}).get("capabilities") or []
        others = [o.get("capabilities") or [] for o in store.list_agents()
                  if o["name"] != asker["name"] and o.get("kind") != "human"
                  and (not o.get("workspaces") or ws["name"] in o["workspaces"])]

        def any_with(cap: str) -> bool:
            return any(cap in c for c in others)
        if "plan" in caps:
            return ("review", "reviewer") if any_with("review") else None
        if "role:techlead" in caps:                 # the tech lead's own requests go to the forward deployed engineer
            return ("plan", "forward deployed engineer") if any_with("plan") else None
        leads, plans = [c for c in others if "role:techlead" in c], [c for c in others if "plan" in c]
        if leads and plans and all("orchestrate" in c for c in leads + plans):
            return "orchestrate", "forward deployed engineer or tech lead"
        if plans:
            return "plan", "forward deployed engineer"
        if leads:
            return "role:techlead", "tech lead"
        return None

    def with_an_agent() -> set[int]:
        """The requests an agent of their project is answering right now: they do not wait for a person. One
        that no agent answered in time is handed to people (`hand_to_people`) and is no longer among them."""
        out = set()
        for t in store.list_tasks():
            if t["kind"] == "permission" and t["status"] in ("open", "claimed"):
                m = re.match(r"Permission #(\d+):", t["title"])
                if m and not store.recall(HUB, f"to-people:{m.group(1)}"):
                    out.add(int(m.group(1)))
        return out
    app.state.with_an_agent = with_an_agent

    def waiting_on(a: dict) -> dict | None:
        """The task a permission request holds up after its agent stopped waiting for the answer: blocked or put
        back for another go, and not finished. None where the agent still waits, or nothing does."""
        t = store.get_task(a["task_id"]) if a.get("task_id") else None
        if not t or t["status"] in ("done", "merged", "failed", "dropped", "cancelled"):
            return None
        return t if t["status"] in ("blocked", "open") else None

    async def grant_after(a: dict, who: str) -> dict | None:
        """A yes given after the agent that asked stopped waiting: what it asked becomes allowed once, for its
        task, and the task runs again. Its next run asks the same and is let through at once."""
        t = waiting_on(a)
        if not t or a["status"] != "approved":
            return None
        store.remember(HUB, f"grant:{t['id']}", json.dumps({"aid": a["id"], "tool": a["ref"] or "",
                                                            "options": a["options"] or [], "by": who}))
        store.forget(HUB, f"parked:{a['id']}")
        store.note(t["id"], f"{who} allowed permission #{a['id']} after its agent had stopped waiting: it runs "
                            "again with that allowed")
        if t["status"] == "blocked":
            t = await task_changed(store.update_task(
                t["id"], status="claimed" if t["claimed_by"] else "open", attempts=0,
                lease_expires=store_lease() if t["claimed_by"] else None))
        await say(t["room"], f"▶️ Task #{t['id']} runs again: {who} allowed what it asked (permission #{a['id']})"
                             f" @{t['claimed_by'] or 'here'}", sender=who)
        return t

    def granted(task_id: int | None, tool: str, data: dict, g) -> dict | None:
        """A person's yes kept for this task (`grant_after`), when this request is what it was given for. Used
        once."""
        kept = store.recall(HUB, f"grant:{task_id}") if task_id else []
        if not kept:
            return None
        grant = json.loads(kept[0]["value"])
        command = permissions.command_of(data)
        if grant["tool"] != tool or not (
                permissions.covered(grant["options"], command, ground=g, tool=tool) if command
                else permissions.scope(data) in grant["options"]):
            return None
        store.forget(HUB, f"grant:{task_id}")
        return grant

    async def hand_to_people() -> int:
        """A request no agent answered within `agent_answer_wait` is put in front of people, once: the agent
        that should have answered is away, busy, or could not decide. Until then nobody was called for it."""
        n = 0
        for a in store.list_approvals("pending"):
            if a["kind"] == "permission" and time.time() - a["created_at"] > app.state.permission_keeps:
                # The agent that asked gave up long ago (it waits a quarter of an hour). Where its task waits for
                # the answer, blocked, the request stays in front of people: a yes to it now runs the task again
                # with that one thing allowed (`grant_after`). #224's write of its CI workflow was withdrawn as
                # "nobody answered in time" with nobody told, and its pull requests waited on it for days (R14)
                held_up = waiting_on(a)
                if held_up:
                    if not store.recall(HUB, f"parked:{a['id']}"):
                        store.remember(HUB, f"parked:{a['id']}", "1")
                        store.note(held_up["id"], f"waits for a person to answer permission #{a['id']}")
                        await say(a["room"], f"🔐 Permission #{a['id']} @here still waits for you: "
                                             f"{a['action'][:140]}. Task #{held_up['id']} stopped for it; allow it "
                                             "and the task runs again with it allowed.")
                        await events.emit("approval", a)
                    continue
                gone = store.decide_approval(a["id"], HUB, False, "nobody answered in time: the agent that asked "
                                             "stopped waiting, and asks again if it still needs this")
                await close_permission_task(a["id"], "withdrawn: nobody answered in time")
                await events.emit("approval", gone)
                n += 1
                continue
            if a["kind"] not in ("permission", "policy") or store.recall(HUB, f"to-people:{a['id']}"):
                continue
            if not (a["detail"] or "").startswith(("routine: ", "guarded: ", "for the architect: ")):
                continue
            waited = time.time() - a["created_at"]
            held = a["id"] in with_an_agent()
            if waited < (app.state.agent_answer_wait if held else 20):
                continue
            if not held and not any(t["kind"] == "permission" and t["title"].startswith(f"Permission #{a['id']}:")
                                    for t in store.list_tasks()):
                continue        # it was a person's from the start, and they were called then
            store.remember(HUB, f"to-people:{a['id']}", "1")
            why = (f"no agent answered it in {int(app.state.agent_answer_wait // 60)} minutes" if held
                   else "the agent asked could not decide it")
            await say(a["room"], f"🔐 #{a['id']} @here: {why}, so a person answers it: {a['action'][:140]}")
            await events.emit("approval", a)
            n += 1
        return n

    @app.post("/api/permissions")
    async def ask_permission(body: PermissionIn, me: dict = Depends(principal),
                             x_cwd: str | None = Header(default=None)):
        """An agent asks whether it may make a tool call it cannot make on its own. A standing answer decides at
        once (status approved or rejected, no id); otherwise it waits for a person like any approval."""
        # an older laptop says where its agent runs only in a header: that counts when it is one of the agent's
        # own folders, and says nothing otherwise
        task, room, ws, g = permission_ground(me, body.task_id, body.room, body.cwd or x_cwd or "", body.own,
                                              bool(body.resets))
        level, why = permissions.tier(body.tool, body.input, ground=g)
        line = (f"{body.tool}: {permissions.describe(body.tool, body.input, g.inside)}"   # what a person reads
                if permissions.command_of(body.input) else permissions.summary(body.tool, body.input))
        if grant := granted(body.task_id, body.tool, body.input, g):
            await log(me["name"], "permission.granted", f"approval:{grant['aid']}", {"what": line[:200]})
            return {"id": None, "kind": "permission", "room": room, "action": line, "rule": None,
                    "status": "approved", "decided_by": grant["by"], "tier": level,
                    "reason": f"allowed by {grant['by']}, who answered permission #{grant['aid']} after the agent "
                              "had stopped waiting"}
        # a critical request goes to a person every time: no standing answer covers it
        rule = None if level == permissions.CRITICAL else store.find_rule(
            me["name"], room, body.tool, permissions.command_of(body.input), ground=g)
        if not rule and level == permissions.SAFE:      # it reads, runs the project's checks, or changes its own folder
            await log(me["name"], "permission.auto", f"room:{room}", {"what": line[:200], "why": why})
            return {"id": None, "kind": "permission", "room": room, "action": line, "rule": None,
                    "status": "approved", "decided_by": "hub", "tier": level,
                    "reason": f"allowed by the hub: {why}"}
        if rule:
            await log(me["name"], f"permission.{rule['behavior']}", f"rule:{rule['id']}", {"what": line[:200]})
            return {"id": None, "kind": "permission", "room": room, "action": line, "rule": rule["id"],
                    "status": "approved" if rule["behavior"] == "allow" else "rejected",
                    "decided_by": rule["created_by"],
                    "reason": f"standing answer #{rule['id']}: {rule['behavior']} {rule['pattern'] or body.tool}"}
        crit = level == permissions.CRITICAL
        # a person's: a critical request no agent may answer (a secret, a protected path, the network, GitHub, the
        # machine, anything outside the project). The rest an agent of the project answers, where the project
        # lets its FDE answer: routine ones, and critical ones that stay inside the project ("guarded")
        persons = permissions.for_a_person(level, why)
        by_agents = bool(ws) and ws.get("routine_by", "architect") == "architect" and not persons
        approver = answers_for(me, ws) if by_agents else None
        # the first line says whose it is ("routine: " and "guarded: " mark what an agent may answer)
        head = f"⚠️ critical: {why}" if persons else f"guarded: {why}" if crit else f"routine: {why}"
        a = store.request_approval(room, me["name"], line, f"{head}\n\n"
                                   + permissions.detail(body.input), kind="permission", task_id=body.task_id,
                                   ref=body.tool, options=permissions.scopes(body.input, ground=g, tool=body.tool))
        await log(me["name"], "permission.asked", f"approval:{a['id']}", {"what": line[:200], "tier": level,
                                                                          "for": approver or "people"})
        await events.emit("approval", a)
        wants = line.split(": ", 1)[1] if permissions.command_of(body.input) else f"use {line}"
        if approver:
            # an agent answers it; people are not called for it, and hear of it only if no agent answers
            await say(room, f"🔐 Permission #{a['id']}: {me['name']} wants to {wants}"
                            + (f" (⚠️ {why})" if crit else "") + f". The project's {approver[1]} answers it.",
                      sender=me["name"])
            await task_changed(store.create_task(
                room, f"Permission #{a['id']}: {line[:90]}", architect_brief(a, task, why, crit), "hub",
                kind="permission", requires=[approver[0]], workspace=ws["name"],
                parent_id=task["id"] if task else None, exclude_agent=me["name"]))
        else:
            none = (" No other agent of the project can answer what its forward deployed engineer asks, so a "
                "person does."
                    if by_agents else "")
            await say(room, f"🔐 Permission #{a['id']} @here: {me['name']} wants to {wants}"
                            + (f" (⚠️ {why})" if crit else "") + none, sender=me["name"])
        return {**a, "tier": level}

    def permissions_again(room: str | None = None, limit: int = 200) -> dict:
        """The permission requests that reached somebody, judged again by the rules as they are now: how many
        would need nobody today, and why the rest would still ask. `as_recorded`: with nothing assumed about where
        each ran (requests kept before 0.28.3 do not say). `in_its_folder`: had its laptop said it ran in its own
        task folder, as a 0.28.3 laptop does for a task's run."""
        from .policy import merged_policy
        asked = [a for a in store.list_approvals() if a["kind"] == "permission"
                 and (not room or a["room"] == room)][:limit]
        out = {"asked": len(asked), "answered_by": {}, "as_recorded": {}, "in_its_folder": {}, "unread": 0,
               "still": {}}
        for a in asked:
            by = a.get("decided_by") or "nobody yet"
            by = "the architect" if "plan" in ((store.get_agent(by) or {}).get("capabilities") or []) else (
                by if by == "nobody yet" else "people")
            out["answered_by"][by] = out["answered_by"].get(by, 0) + 1
            data, whole = permissions.recorded(a["detail"])
            if data is None:
                out["unread"] += 1
                continue
            task = store.get_task(a["task_id"]) if a.get("task_id") else None
            ws = store.get_workspace(task["workspace"]) if task and task.get("workspace") else None
            ws = ws or store.get_workspace(workspace_of_room(a["room"]) or "")
            protected = permissions.fragments(merged_policy(ws["policy"] if ws else None)["protected_paths"])
            inside = [f"-worktrees/agent__{a['requester']}__", f"-worktrees/review__{a['requester']}__"]
            if task and task.get("branch") and task.get("assignee") == a["requester"]:
                inside.append(f"-worktrees/{task['branch'].replace('/', '__')}/")
            text = permissions.command_of(data) or str(data.get("file_path") or "")
            here = re.search(r"[A-Za-z]:[\\/][^\s'\"]*?-worktrees[\\/][^\\/\s'\"]+|/[^\s'\"]*?-worktrees/[^/\s'\"]+",
                             text)       # the task folder its own line names, if it names one
            repo, runs = (ws or {}).get("repo") or "", (ws or {}).get("run_by", "ask") == "agents"
            for key, g in (("as_recorded", permissions.ground_of(protected, inside, repo=repo)),
                           ("in_its_folder", permissions.ground_of(
                               protected, inside, here.group(0) if here else "", True, True, runs, repo))):
                level, why = permissions.tier(a.get("ref") or "Bash", data, ground=g)
                if not whole and level == permissions.SAFE:     # part of it was not kept: nobody can say it is safe
                    level, why = permissions.ROUTINE, "too long to have been kept whole"
                out[key][level] = out[key].get(level, 0) + 1
                if key == "in_its_folder" and level != permissions.SAFE:
                    out["still"][f"{level}: {why}"] = out["still"].get(f"{level}: {why}", 0) + 1
        out["still"] = [{"why": k, "n": n} for k, n in sorted(out["still"].items(), key=lambda kv: -kv[1])]
        return out
    app.state.permissions_again = permissions_again
    app.state.merge_wait, app.state.stalled = merge_wait, stalled
    app.state.alert_once = alert_once
    app.state.hook_post, app.state.tend_hooks = hook_post, tend_hooks
    connections_apply()
    app.state.a2a_http, app.state.tend_a2a = a2a_http, tend_a2a

    @app.get("/api/permissions/replay")
    async def permission_replay(room: str | None = None, me: dict = Depends(human)):
        """What today's rules would do with the permission requests that reached somebody (the last 200)."""
        if room:
            fence(me, workspace_of_room(room))
        elif not decides(me):
            raise HTTPException(403, "name a room of yours, or ask a lead or an admin for all of them")
        return permissions_again(room)

    def architect_brief(a: dict, task: dict | None, why: str, guarded: bool = False) -> str:
        """What the FDE reads to answer a request: the request, why it came to it, and the work."""
        work = (f"The agent is working on task #{task['id']}: {task['title']}\n{(task['detail'] or '')[:2500]}\n"
                if task else "The agent named no task.\n")
        if guarded:
            return (f"permission: {a['id']}\n{a['requester']} asks to run:\n{a['action']}\n\n{a['detail'][:4000]}\n\n"
                    f"The hub's rules stopped it: {why}. It stays inside the project (no secret, no protected "
                    "path, no network, nothing on GitHub or the machine: those go to a person), but it is NOT in "
                    "the agent's own task folder, where its work belongs. Allow it only if you can read exactly "
                    "what it changes, the task needs that change there, and it does not undo another agent's "
                    "work or add something the design does not call for. If in doubt, deny it and say what the "
                    f"agent should do in its own folder instead.\n\n{work}")
        return (f"permission: {a['id']}\n{a['requester']} asks to run:\n{a['action']}\n\n{a['detail'][:4000]}\n\n"
                f"The hub's rules judged it routine: {why}. They found nothing critical in it (no push, no network "
                "program, no secret, no protected path, no change they can see outside the agent's own task "
                "folder), but they cannot read everything it does: that is what you look at. Deny it if what it "
                f"runs reaches outside that folder or the project's own code.\n\n{work}")

    @app.post("/api/permissions/{aid}/architect")
    async def architect_decides(aid: int, body: ArchitectDecisionIn, me: dict = Depends(principal)):
        """A project's FDE answers a routine permission request of that project (never a critical one)."""
        a = store.get_approval(aid)
        if not a or a["kind"] not in ("permission", "policy"):
            raise StoreError(f"no permission request {aid}", 404)
        ws = workspace_of_room(a["room"])
        mine = store.get_agent(me["name"]) or {}
        caps = mine.get("capabilities") or []
        asked_by = a["requester"] if a["kind"] == "permission" else (
            (store.get_task(a["task_id"]) or {}).get("claimed_by") or "")
        theirs = (store.get_agent(asked_by) or {}).get("capabilities") or []
        # the FDE answers, and the project's tech lead beside it; what the FDE itself asks, a
        # reviewer of the project does
        may = "plan" in caps or "role:techlead" in caps or ("plan" in theirs and "review" in caps)
        if not may or (ws and ws not in (mine.get("workspaces") or [ws])):
            raise HTTPException(403, "only the project's forward deployed engineer or tech lead answers its "
                "routine requests")
        if not (a["detail"] or "").startswith(("routine: ", "guarded: ", "for the architect: ")):
            raise HTTPException(403, "this request is not routine: a person answers it")
        if asked_by == me["name"]:
            raise HTTPException(403, "a forward deployed engineer does not answer its own request: a person answers it")
        if a["status"] != "pending":
            raise StoreError(f"permission request {aid} is already {a['status']}", 409)
        if a["kind"] == "policy":
            reason = body.reason.strip() or ("allowed" if body.allow else "denied")
            decided = store.decide_approval(aid, me["name"], body.allow, reason)
            await log(me["name"], f"policy.architect_{'allow' if body.allow else 'deny'}", f"approval:{aid}",
                      {"reason": reason[:300]})
            await events.emit("approval", decided)
            await say(decided["room"], f"Approval #{aid} {'approved ✅' if body.allow else 'rejected ❌'} by "
                                       f"{me['name']}: {reason[:300]}", sender=me["name"])
            await settle_policy(decided, body.allow, me["name"], reason)
            await close_permission_task(aid, f"{'allowed' if body.allow else 'denied'}: {reason[:300]}")
            return decided
        decided, _ = store.decide_permission(aid, me["name"], "allow_once" if body.allow else "deny_once",
                                             body.reason.strip() or ("allowed" if body.allow else "denied"))
        await log(me["name"], f"permission.architect_{'allow' if body.allow else 'deny'}", f"approval:{aid}",
                  {"reason": body.reason[:300]})
        await events.emit("approval", decided)
        verdict = "allowed ✅" if body.allow else "denied ⛔"
        await say(decided["room"], f"🔐 Permission #{aid} {verdict} by {me['name']} @{decided['requester']}: "
                                   f"{body.reason.strip()[:300]}", sender=me["name"])
        await close_permission_task(aid, f"{'allowed' if body.allow else 'denied'}: {body.reason.strip()[:300]}")
        if body.allow:
            for r in store.learn_rule(aid, f"{me['name']} (allowed {store.LEARN_AFTER} times)"):
                await log(me["name"], "permission.learned", f"rule:{r['id']}", {"pattern": r["pattern"],
                                                                                 "room": r["room"]})
                await say(decided["room"], f"📌 From now on `{r['pattern'] or r['tool']}` is allowed for every agent "
                                           f"in this project without asking: it was allowed {store.LEARN_AFTER} "
                                           f"times and never denied. A person can remove it under Permissions → "
                                           f"standing answers (rule #{r['id']}).", sender=me["name"])
        return decided

    async def close_permission_task(aid: int, result: str) -> None:
        """The architect's task for a request ends when the request is answered, by it or by a person."""
        for t in store.list_tasks():
            if t["kind"] == "permission" and t["title"].startswith(f"Permission #{aid}:") \
                    and t["status"] not in ("done", "merged", "dropped"):
                await task_changed(store.update_task(t["id"], status="done", result=result[:2000]))

    @app.post("/api/permissions/{aid}/decide")
    async def decide_permission(aid: int, body: PermissionDecideIn, me: dict = Depends(human)):
        asked = store.get_approval(aid)
        if asked and not can_decide(me, asked):
            raise HTTPException(403, f"{asked['requester']} is not your agent and does not run on your laptop: "
                                     f"{who_decides(asked)} answers this")
        a, rule = store.decide_permission(aid, me["name"], body.decision, body.message)
        await log(me["name"], f"permission.{body.decision}", f"approval:{aid}", {"rule": rule["id"] if rule else None})
        said = permissions.SAID.get(body.decision, body.decision)
        await close_permission_task(aid, f"answered by {me['name']}: {said}")
        await events.emit("approval", a)
        store.forget(HUB, f"parked:{aid}")
        await grant_after(a, me["name"])        # its agent stopped waiting: the task runs again with it allowed
        always = f" from now on ({rule['pattern'] or rule['tool']})" if rule else ""
        await say(a["room"], f"🔐 Permission #{aid} {'allowed ✅' if a['status'] == 'approved' else 'denied ⛔'}"
                             f"{always} @{a['requester']}" + (f": {body.message}" if body.message else ""),
                  sender=me["name"])
        return {**a, "rule": rule}

    @app.get("/api/permissions/rules")
    async def permission_rules(me: dict = Depends(principal)):
        return [r for r in store.list_rules() if may_enter(me, workspace_of_room(r["room"]))]

    @app.delete("/api/permissions/rules/{rid}")
    async def remove_permission_rule(rid: int, me: dict = Depends(human)):
        rule = next((r for r in store.list_rules() if r["id"] == rid), None)
        if rule and rule["created_by"] != me["name"] and not decides(me):
            raise HTTPException(403, f"{rule['created_by']} gave this standing answer: they, a lead or an admin "
                                     "remove it")
        store.delete_rule(rid)
        await log(me["name"], "permission.rule_removed", f"rule:{rid}")
        await events.emit("approval", {"rule": rid})
        return {"removed": rid}

    @app.get("/api/approvals/{aid}")
    async def approval(aid: int, wait: float = Query(0, ge=0, le=60), _: dict = Depends(principal)):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait
        while True:
            a = store.get_approval(aid)
            if not a:
                raise HTTPException(404, f"no approval {aid}")
            remaining = deadline - loop.time()
            if a["status"] != "pending" or remaining <= 0:
                return a
            await events.wait(min(remaining, 5))

    async def settle_policy(a: dict, approve: bool, who: str, reason: str) -> None:
        """What an answer to a policy pause does to its task, whoever gave it: a person, or the project's
        forward deployed engineer for the matters that are its own (a budget, a size)."""
        pt = store.require_task(a["task_id"]) if a["kind"] == "policy" else None
        if pt and (pt["status"] in ("done", "merged", "failed", "dropped")
                   or (pt["pr_number"] and pt["status"] != "blocked")):
            pass        # the task has ended, or its pull request is with its reviewers: the answer is recorded,
            #             the task stays as it is
        elif pt:
            if approve and spent_only(pt):
                # one more budget, counted from here. The limit stays: it used to be switched off for good
                pt = store.update_task(
                    pt["id"], tokens_base=store.task_tokens(pt["id"]),
                    violations=json.dumps([v for v in pt["violations"] if v.get("rule") != "token_budget"]),
                    status="claimed" if pt["claimed_by"] else "open", claimed_instance=None,
                    lease_expires=store_lease())
            elif approve and (store.get_agent(who) or {}).get("kind") != "human" \
                    and (store.get_agent(who) or {}).get("capabilities"):
                # an agent accepted the size: the size limit is lifted, and every other finding still stops the
                # task (a person's yes lifts them all)
                pt = store.update_task(
                    pt["id"], budget=None,
                    violations=json.dumps([v for v in pt["violations"] if v.get("rule") != "over_budget"]),
                    status="claimed" if pt["claimed_by"] else "open", claimed_instance=None,
                    lease_expires=store_lease())
            elif approve:  # human accepts the findings: continue, and don't block this task again
                pt = store.update_task(pt["id"], policy_override=1,
                                       status="claimed" if pt["claimed_by"] else "open", claimed_instance=None,
                    lease_expires=store_lease())
            elif spent_only(pt):    # no more budget: it stays stopped until a person reopens it
                store.note(pt["id"], f"{who} gave it no more tokens: {reason}")
                pt = store.update_task(pt["id"], claimed_by=None, claimed_instance=None, lease_expires=None,
                                       result=f"stopped by {who}: it had used its token budget. Reopen it "
                                              "to give it another go.")
            else:
                store.note(pt["id"], f"{who} rejected the change: {reason}")
                pt = store.update_task(pt["id"], status="claimed" if pt["claimed_by"] else "open",
                                       claimed_instance=None, lease_expires=store_lease())
                await say(pt["room"], f"↩️ @{pt['claimed_by']} undo the flagged changes on task #{pt['id']}: "
                                      f"{reason}", sender=who)
            await task_changed(pt)

    @app.post("/api/approvals/{aid}/decide")
    async def decide(aid: int, body: DecideIn, me: dict = Depends(human)):
        pending = store.get_approval(aid)
        if pending and not can_decide(me, pending):
            raise HTTPException(403, f"{who_decides(pending)} decides this, not a developer")
        plan_tasks = change_set = None
        if pending and pending["kind"] == "plan" and pending["status"] == "pending" and body.approve:
            pt = store.require_task(pending["task_id"])
            plan_tasks = store.validate_plan(body.plan if body.plan is not None else pt["plan"]["tasks"])
            need_skills(pt["workspace"], [n for x in plan_tasks for n in x["skills"]])
        if pending and pending["kind"] == "change" and pending["status"] == "pending" and body.approve:
            ct = store.require_task(pending["task_id"])
            if body.plan is not None:      # a person's edit: checked as strictly as a plan's, and nothing set aside
                change_set, aside = store.validate_change(body.plan, ct["workspace"])
                if aside:
                    raise StoreError("; ".join(aside))
                need_skills(ct["workspace"], [n for c in change_set for n in c.get("skills") or []])
            else:
                change_set = ct["plan"]["changes"]
        if pending and pending["kind"] == "merge" and body.approve and pending["status"] == "pending":
            t = store.require_task(pending["task_id"])
            blockers = merge_blockers(t)
            if blockers:  # don't record an approval we can't act on
                raise StoreError("cannot merge yet: " + "; ".join(blockers), 409)
        a = store.decide_approval(aid, me["name"], body.approve, body.reason)
        await log(me["name"], f"approval.{a['status']}", f"approval:{aid}", {"reason": body.reason})
        await events.emit("approval", a)
        verdict = "approved ✅" if body.approve else "rejected ❌"
        await say(a["room"], f"Approval #{aid} {verdict} @{a['requester']}"
                             + (f": {body.reason}" if body.reason else ""), sender=me["name"])
        if a["kind"] == "merge" and body.approve:
            await do_merge(store.require_task(a["task_id"]), me["name"])
        if a["kind"] == "stage" and body.approve and a["ref"]:
            st = stage_status(a["ref"])
            if st["next"] and not st["blockers"]:
                store.set_stage(a["ref"], st["next"])
                await log(me["name"], "sdlc.advance", a["ref"], {"to": st["next"]})
                await open_stage(a["ref"], st["next"], me["name"])
                await events.emit("workspace", store.get_workspace(a["ref"]))
                if (store.require_workspace(a["ref"])["deploy"] or {}).get("mode"):
                    if st["next"] == "verify":       # QA/perf/DAST need a running staging
                        await run_deploy(a["ref"], "staging", me["name"])
                    elif st["next"] == "operate":    # the go-live gate is the production approval
                        await run_deploy(a["ref"], "production", me["name"])
        if a["kind"] == "action" and body.approve and a["ref"]:
            asked = json.loads(a["ref"])
            try:
                done = await asyncio.to_thread(app.state.connectors.run, asked["kind"], asked["payload"])
                said, ok = f"✅ Action #{aid} done: {done}", True
            except connectors.ActionError as e:
                done, said, ok = str(e), f"❌ Action #{aid} {e}", False
            store.set_approval_options(aid, [("done: " if ok else "failed: ") + done])
            await log(me["name"], "action.done" if ok else "action.failed", f"approval:{aid}",
                      {"kind": asked["kind"], "outcome": done})
            if a.get("task_id"):
                store.note(a["task_id"], said)
            await say(a["room"], f"{said} @{a['requester']}")
            a = store.get_approval(aid)
            await events.emit("approval", a)
        if a["kind"] == "policy":
            await settle_policy(a, body.approve, me["name"], body.reason)
        if a["kind"] == "team" and a["ref"]:
            size = int((a["options"] or ["0"])[0] or 0)
            if body.approve:
                staffing.configure(a["ref"], max_agents=min(MAX_RUNNING, size))
                await log(me["name"], "team.limit", a["ref"], {"max_agents": min(MAX_RUNNING, size)})
                await staff(a["ref"])
            else:       # the same question is not put again; a bigger team is a new one
                staffing.configure(a["ref"], declined=size)
            await events.emit("workspace", store.get_workspace(a["ref"]))
        if a["kind"] == "artifact":
            row = store.version_for_approval(aid)
            if row:
                v = store.decide_version(row["artifact_id"], row["version"], body.approve)
                await events.emit("artifact", store.get_artifact(row["artifact_id"]))
                if body.approve:
                    await doc_changed(store.get_artifact(row["artifact_id"]), v["version"], me["name"])
                await log(me["name"], f"artifact.{'approved' if body.approve else 'rejected'}",
                          f"artifact:{row['artifact_id']}", {"version": v["version"]})
        if a["kind"] == "design" and a["decided_by"] != HUB:
            dt = store.require_task(a["task_id"])
            now = await settle_design(dt, body.approve, me["name"])
            if body.approve and now:
                await design_to_repo(dt["workspace"], me["name"], dt["room"])
            if body.approve:
                dt = await task_changed(store.update_task(
                    dt["id"], status="done", lease_expires=None, claimed_instance=None,
                    result=f"approved by {me['name']}: " + ("; ".join(now) or "nothing new")))
                await say(dt["room"], f"📐 The design of {dt['workspace']} is current: "
                                      f"{'; '.join(now) or 'as it was'}. Every brief names it from now on. If "
                                      "planned work should change with it, ask what a document changes under Docs.",
                          sender=me["name"])
            else:  # back to the forward deployed engineer with what the person wants different
                store.update_task(dt["id"], status="claimed" if dt["claimed_by"] else "open", attempts=0,
                                  claimed_instance=None, lease_expires=store_lease(),
                                  plan=sent_back(dt, me["name"], body.reason))
                store.note(dt["id"], f"{me['name']} sent the design back: {body.reason or 'no reason given'}")
                dt = await task_changed(store.require_task(dt["id"]))
                who = f"@{dt['claimed_by']}" if dt["claimed_by"] else "@here"
                await say(dt["room"], f"↩️ Design #{dt['id']} needs changes {who}: {body.reason}", sender=me["name"])
        if a["kind"] == "plan" and a["decided_by"] != HUB:
            pt = store.require_task(a["task_id"])
            now = await settle_design(pt, body.approve, me["name"])
            if body.approve and now:
                await design_to_repo(pt["workspace"], me["name"], pt["room"])
            if body.approve:
                if now:
                    await say(pt["room"], f"📐 The design that came with plan #{pt['id']} is current: "
                                          f"{'; '.join(now)}.", sender=me["name"])
                await apply_plan(pt, plan_tasks, me["name"], aid)
            else:  # back to the planner with the human's feedback
                store.update_task(pt["id"], status="claimed" if pt["claimed_by"] else "open", attempts=0,
                                  claimed_instance=None, lease_expires=store_lease(),
                                  plan=sent_back(pt, me["name"], body.reason))
                store.note(pt["id"], f"{me['name']} rejected the plan: {body.reason or 'no reason given'}")
                pt = await task_changed(store.require_task(pt["id"]))
                who = f"@{pt['claimed_by']}" if pt["claimed_by"] else "@here"
                await say(pt["room"], f"↩️ Plan #{pt['id']} needs changes {who}: {body.reason}", sender=me["name"])
        if a["kind"] == "change" and a["decided_by"] != HUB:
            ct = store.require_task(a["task_id"])
            if body.approve:
                await apply_change(ct, change_set, me["name"])
            else:  # back to the forward deployed engineer with what the person wants different
                store.update_task(ct["id"], status="claimed" if ct["claimed_by"] else "open", attempts=0,
                                  claimed_instance=None, lease_expires=store_lease(),
                                  plan=sent_back(ct, me["name"], body.reason))
                store.note(ct["id"], f"{me['name']} sent the change request back: {body.reason or 'no reason given'}")
                ct = await task_changed(store.require_task(ct["id"]))
                who = f"@{ct['claimed_by']}" if ct["claimed_by"] else "@here"
                await say(ct["room"], f"↩️ Change request #{ct['id']} needs another look {who}: {body.reason}",
                          sender=me["name"])
        return store.get_approval(aid)

    # ---------- memory ----------
    @app.get("/api/memory")
    async def memory(key: str | None = None, me: dict = Depends(principal)):
        return store.recall(me["name"], key)

    @app.put("/api/memory/{key}")
    async def remember(key: str, body: MemoryIn, me: dict = Depends(principal)):
        store.remember(me["name"], key, body.value)
        return {"ok": True}

    @app.delete("/api/memory/{key}")
    async def forget(key: str, me: dict = Depends(principal)):
        store.forget(me["name"], key)
        return {"ok": True}

    # ---------- audit ----------
    @app.get("/api/audit")
    async def audit(limit: int = Query(200, le=1000), me: dict = Depends(principal)):
        """What was done here, by whom. Who signed in and who was invited (their addresses) is for an admin."""
        entries = store.list_audit(limit=limit)
        if me.get("workspaces"):        # an agent limited to some projects: what it did itself
            entries = [e for e in entries if e["actor"] == me["name"]]
        return audit_for(me, entries)

    def audit_for(me: dict, entries: list[dict]) -> list[dict]:
        if is_admin(me):
            return entries
        return [e for e in entries if not e["action"].startswith(("signin", "person.invite", "person.uninvite"))]
    app.state.audit_for = audit_for

    # ---------- websocket ----------
    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        """Live events. The token comes in the X-Agent-Token (or Authorization: Bearer) header, or as the first
        message ({"token": "..."}) from a client that cannot set headers; never in the address, which proxies
        and access logs keep."""
        h = websocket.headers
        token = h.get("x-agent-token") or (h.get("authorization") or "").removeprefix("Bearer ").strip()
        await websocket.accept()
        if not token:
            try:
                first = await asyncio.wait_for(websocket.receive_text(), 10)
                token = str((json.loads(first) or {}).get("token") or "")
            except (asyncio.TimeoutError, ValueError, AttributeError, WebSocketDisconnect):
                token = ""
        try:
            agent = known(token, websocket.client.host if websocket.client else "") if token else None
        except HTTPException:
            agent = None
        if not agent:
            await websocket.close(code=4401)
            return
        events.sockets[websocket] = agent
        store.touch(agent["name"])
        await events.emit("agent", store.get_agent(agent["name"]))
        try:
            while True:
                await websocket.receive_text()
                store.touch(agent["name"], store.get_agent(agent["name"])["status"])
        except WebSocketDisconnect:
            pass
        finally:
            events.sockets.pop(websocket, None)

    return app
