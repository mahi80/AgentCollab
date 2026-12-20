"""What clients send the hub: the request bodies of its API, each field's free text capped by its name.
Moved out of hub.py (0.82.55), which re-exports every name here."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from . import skills
from .staffing import MAX_RUNNING
from .store import MAX_BUDGET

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
