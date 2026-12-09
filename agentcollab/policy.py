"""Orchestrator policy engine: deterministic guardrails the hub applies to every agent's changes, so sub-agents
can't drift out of scope, leak secrets, touch protected files or burn unlimited tokens."""

from __future__ import annotations

import fnmatch
import re

DEFAULT_POLICY: dict = {
    "max_diff_lines": 800,            # changed lines per task/PR; split bigger work
    "max_files": 30,
    "protected_paths": [".github/workflows/*", ".env*", "*.pem", "*.key", "*id_rsa*", "**/secrets/**",
                        "infra/prod/**"],
    "dependency_files": ["requirements*.txt", "pyproject.toml", "package.json", "package-lock.json",
                         "poetry.lock", "go.mod", "Cargo.toml", "pom.xml", "build.gradle*"],
    # What an agent CLI takes from the repository and acts on without asking: hooks, MCP servers, permissions
    # and standing instructions. An agent that changes these changes what the next agent does.
    # `.agents/` is where skill installers (skills.sh) put a project's skills, and several CLIs read it.
    "agent_config": [".claude/*", "*/.claude/*", ".codex/*", "*/.codex/*", ".gemini/*", "*/.gemini/*",
                     ".qwen/*", "*/.qwen/*", ".cursor/*", "*/.cursor/*", ".agents/*", "*/.agents/*",
                     ".qoder/*", "*/.qoder/*", ".opencode/*", "*/.opencode/*", "opencode.json", "opencode.jsonc",
                     ".github/copilot-instructions.md", ".github/instructions/*", "skills-lock.json",
                     ".mcp.json", ".cursorrules", "CLAUDE.md", "AGENTS.md", "GEMINI.md", "QWEN.md"],
    # All runs of a task since a person last gave it a budget. What is counted includes what the CLI reads back
    # from its cache at every step, so one run of an agent that uses its tools is several hundred thousand (a
    # one-line fix on CardFlow: 437,000). At 400,000 every task was paused after its first working run.
    "max_tokens_per_task": 5_000_000,
    "enforce_task_paths": True,       # when a task lists paths, changes elsewhere are drift
    "budget_slack": 1.5,              # a task over its planned size times this (and 20 lines over) pauses; 0 = off
    "max_sandbox_failures": 3,        # sandbox runs in a row that may fail before the task is paused (0 = never)
}

SECRET_PATTERNS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS access key"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "private key"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"), "GitHub token"),
    (re.compile(r"xox[abpr]-[A-Za-z0-9-]{10,}"), "Slack token"),
    (re.compile(r"sk-[A-Za-z0-9_-]{32,}"), "API secret key"),
    (re.compile(r"AccountKey=[A-Za-z0-9+/=]{40,}"), "Azure storage key"),
    (re.compile(r"""(?i)(password|passwd|secret|api_?key|token)\s*[:=]\s*['"][^'"\s]{8,}['"]"""),
     "hardcoded credential"),
]


LOCK_FILES = {"uv.lock", "poetry.lock", "Pipfile.lock", "pdm.lock", "package-lock.json", "yarn.lock",
              "pnpm-lock.yaml", "bun.lockb", "Cargo.lock", "go.sum", "Gemfile.lock", "composer.lock", "flake.lock"}
TEST_PATHS = re.compile(r"(^|/)(tests?|__tests__|spec|fixtures|testdata)/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.\w+$"
                        r"|\.(test|spec)\.\w+$")


def is_test(path: str) -> bool:
    return bool(TEST_PATHS.search(path))


def _hide(line: str, found: re.Match) -> str:
    """The line a credential was found on, with the value's middle taken out."""
    value = re.search(r"""['"]([^'"\s]{8,})['"]""", found.group(0))
    text = line.strip()
    if value:
        text = text.replace(value.group(1), value.group(1)[:2] + "…" + value.group(1)[-1:])
    return text[:120].replace("`", "'")


# A licence is accepted by a person. An agent that writes the acceptance into the repository has done it for them.
# Matches the setting being made (a YAML or env line, `-e`, an inline mapping), not text that only mentions it.
LICENCE_ACCEPTED = re.compile(
    r"""(?i)(?:^\s*(?:-\s*)?(?:export\s+|ENV\s+|ARG\s+)?["']?|(?:-e|--env)[\s=]+["']?|[\[{,]\s*["']?)"""
    r"""ACCEPT_EULA["']?\s*[:=]\s*["']?(?:y|yes|true|1)\b""")


def merged_policy(overrides: dict | None) -> dict:
    p = dict(DEFAULT_POLICY)
    p.update({k: v for k, v in (overrides or {}).items() if k in DEFAULT_POLICY})
    return p


def _match(path: str, patterns: list[str]) -> bool:
    """Does the path, or its file name, fit one of the patterns? Letter case does not count: macOS and Windows
    open `claude.md` when a program asks for `CLAUDE.md`, and the hub answers the same on every system."""
    path = path.lower()
    name = path.rsplit("/", 1)[-1]
    # a folder ("tests/", "src/app") covers everything in it
    pats = [q for pat in patterns for q in ([pat.lower()] + ([pat.lower().rstrip("/") + "/*"]
                                                            if pat.endswith("/") or "*" not in pat else []))]
    return any(fnmatch.fnmatchcase(path, pat) or fnmatch.fnmatchcase(name, pat) for pat in pats)


def parse_diff(diff: str) -> dict:
    """Files touched and added lines per file from a unified diff."""
    files: dict[str, dict] = {}
    cur = None
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            line = line.rstrip("\r")      # a diff pasted with CRLF line ends still names its files
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            cur = m.group(2) if m else line[11:]
            files[cur] = {"added": [], "changed": 0}
        elif cur and line.startswith("+") and not line.startswith("+++"):
            files[cur]["added"].append(line[1:])
            files[cur]["changed"] += 1
        elif cur and line.startswith("-") and not line.startswith("---"):
            files[cur]["changed"] += 1
    return files


NOT_CODE = ["docs/*", "*.md", "openapi*.yaml", "openapi*.yml", "openapi*.json", "*.openapi.yaml", "*.openapi.yml",
            "*.schema.json", "*.proto", "*.graphql"]


def over_budget(changed: int, budget: int | None, policy: dict) -> bool:
    """Is a change well over the size its task was planned at? Small budgets get 20 lines of room."""
    slack = policy["budget_slack"]
    return bool(budget and slack) and changed > max(budget * slack, budget + 20)


def check_diff(diff: str, policy: dict, task_paths: list[str] | None = None, budget: int | None = None,
               final: bool = True) -> list[dict]:
    """Violations in a diff. severity 'block' stops the agent (human must decide); 'warn' asks it to correct.
    `budget`: the task's planned size in changed lines. Well over it blocks a change put up for review (`final`)
    and warns while the work is still being written."""
    out: list[dict] = []
    files = parse_diff(diff or "")
    # a lock file is written by a tool, not by the agent: CardFlow's uv.lock made a 300-line task read as 1,812;
    # an approved contract or a document copied in is not code the task wrote (a 600-line OpenAPI file alone blocked
    # a 450-line scaffold): the size a task was planned at is its code
    total = sum(f["changed"] for path, f in files.items() if path.rsplit("/", 1)[-1] not in LOCK_FILES
                and not _match(path, NOT_CODE))
    if over_budget(total, budget, policy):
        out.append({"rule": "over_budget", "severity": "block" if final else "warn",
                    "detail": f"{total} changed lines, planned at about {budget}: remove what the task does not "
                              "need (unused code, extra layers, options nobody asked for), or a lead accepts the "
                              "size"})
    if total > policy["max_diff_lines"]:
        out.append({"rule": "diff_too_large", "severity": "warn",
                    "detail": f"{total} changed lines > {policy['max_diff_lines']}: split the task"})
    if len(files) > policy["max_files"]:
        out.append({"rule": "too_many_files", "severity": "warn",
                    "detail": f"{len(files)} files > {policy['max_files']}"})
    for path, f in files.items():
        if _match(path, policy["protected_paths"]):
            out.append({"rule": "protected_path", "severity": "block", "detail": f"{path} is protected"})
        if _match(path, policy["agent_config"]):
            out.append({"rule": "agent_config", "severity": "block",
                        "detail": f"{path} configures or instructs agent CLIs (hooks, MCP servers, permissions, "
                                  "standing instructions): a change to it is a person's decision"})
        if _match(path, policy["dependency_files"]):
            out.append({"rule": "dependency_change", "severity": "warn",
                        "detail": f"{path} changed: new dependencies need a reason (Ponytail: reuse first)"})
        if task_paths and policy["enforce_task_paths"] and not _match(path, task_paths):
            out.append({"rule": "out_of_scope", "severity": "warn",
                        "detail": f"{path} is outside this task's paths {task_paths}"})
        for line in f["added"]:
            for rx, what in SECRET_PATTERNS:
                found = rx.search(line)
                if found:
                    # a key has a shape nobody writes by hand. `password = "..."` in a test is nearly always the
                    # test's own: it stopped four of CardFlow's web tasks in a day until a person said yes. There
                    # it is shown to the reviewer and stops nothing. The line comes with it, its value hidden:
                    # the diff it was found in is not always there to look at
                    named = what == "hardcoded credential"
                    shown = _hide(line, found) if named else ""
                    out.append({"rule": "secret", "severity": "warn" if named and is_test(path) else "block",
                                "detail": f"possible {what} in {path}" + (f": `{shown}`" if shown else "")
                                          + (" (a test file: check it is the test's own)"
                                             if named and is_test(path) else "")})
                    break
        if any(LICENCE_ACCEPTED.search(line) for line in f["added"]):
            out.append({"rule": "licence_accepted", "severity": "block",
                        "detail": f"{path} accepts a licence (ACCEPT_EULA): that is a person's decision. Leave it "
                                  "to the environment the sandbox is started from"})
    return out
