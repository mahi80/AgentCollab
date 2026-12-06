"""What agents ask and what the hub records, said the way a person would say it.

A request arrives as a tool and its input ("Bash: git check-ignore -v src/x.json"), a standing answer as a tool and
a pattern ("Bash · pip wheel"), a line of the record as a code ("permission.architect_allow"). All three are exact
and none is read at a glance. Here each gets one plain line; the exact words stay beside it for whoever wants them.
"""
import re

# what the first words of a command do, most specific first
_DOES = (
    (r"git push", "push to GitHub"), (r"git (commit|add|stash|restore|checkout|switch|merge|rebase|cherry-pick)",
                                      "change the state of its git checkout"),
    (r"git worktree", "set up a folder for a task"), (r"git ", "look at the repository"),
    (r"gh (pr|run|api|release|issue|workflow)", "talk to GitHub"),
    (r"(curl|wget|http|nc|ssh|scp)\b", "reach the network"),
    (r"(uv run |python3? -m |py -m )?pytest", "run the tests"), (r"(npm|pnpm|yarn) (run )?test", "run the tests"),
    (r"(uv run |python3? -m )?(ruff|pylint|bandit|mypy|flake8|black|isort|pip-audit|gitleaks|eslint|tsc)\b",
     "run the code checks"),
    (r"(uv )?pip (install|wheel|download)|uv (sync|add)|(npm|pnpm|yarn) (install|add|ci)|apt(-get)? |brew ",
     "install packages"),
    (r"(uv )?pip (list|show|freeze)|npm (ls|list)", "list what is installed"),
    (r"(ls|cat|head|tail|grep|rg|find|wc|sort|uniq|stat|file|tree|pwd|which|echo|diff|jq)\b", "read files"),
    (r"sed -n|awk ", "read files"), (r"sed -i|perl -pi", "edit a file in place"),
    (r"(rm|rmdir|del)\b", "delete files"), (r"(mv|cp|mkdir|touch|chmod|ln)\b", "move or create files"),
    (r"alembic|psql|mysql|sqlite3|flyway", "work on a database"), (r"docker|podman|kubectl|helm", "run containers"),
    (r"(terraform|aws|az|gcloud)\b", "change cloud resources"),
    (r"make\b|npm run|uv run|tox\b|nox\b", "run a build step"),
    (r"python3?\b|py\b|node\b|bash\b|sh\b", "run a script"),
)
# the first word of a step the hub has already said in words
_VERBS = {"look", "run", "write", "create", "push", "edit", "read", "open", "search", "list", "check", "install",
          "delete", "start", "stop", "test", "reach", "fetch", "pull", "commit", "format", "lint", "build", "remove",
          "move", "copy", "rename", "download", "upload"}
_RECORD = {
    "agent.register": "registered an agent", "agent.rotate_token": "gave an agent a new token",
    "agent.capabilities": "changed what an agent can do", "agent.owner": "changed whose an agent is",
    "agent.workspaces": "changed which projects an agent works in",
    "approval.request": "asked for an approval", "approval.approved": "approved a request",
    "approval.rejected": "rejected a request", "artifact.version": "saved a new version of a document",
    "change.opened": "a changed document opened a change request", "change.submitted": "proposed what a change means",
    "consult.asked": "asked for a consulting answer", "consult.answered": "answered a consulting question",
    "decision": "recorded a project decision", "deploy.requested": "asked for a deployment",
    "design.asked": "asked for the design", "design.submitted": "handed in the design",
    "fleet.remove": "took an agent off a laptop", "laptop.remove": "removed a laptop",
    "laptop.token": "made a token for a laptop", "laptop.update": "a laptop updated itself",
    "lock.acquire": "locked a resource", "lock.release": "released a lock",
    "merge.auto": "the hub merged a pull request by the project's rule", "merge.requested": "asked for a merge",
    "mr.opened": "sent a change for review before pushing", "permission.asked": "asked whether a command may run",
    "permission.auto": "a standing answer covered a request", "permission.blocked": "a command was refused",
    "permission.local": "a laptop's own rule answered a request",
    "permission.rule_removed": "took back a standing answer",
    "permission.allow_always": "allowed a command from now on",
    "permission.allow_once": "allowed a command once", "permission.deny_once": "refused a command once",
    "permission.deny_always": "refused a command from now on",
    "permission.architect_allow": "the forward deployed engineer or tech lead allowed a routine request",
    "permission.architect_deny": "the forward deployed engineer or tech lead refused a routine request",
    "person.access": "changed a person's access", "person.add": "added a person", "person.invite": "invited a person",
    "person.remove": "removed a person", "person.uninvite": "took back an invitation",
    "plan.submitted": "handed in a plan", "policy.violation": "a change broke a project rule",
    "pr.merged": "a pull request was merged", "pr.opened": "opened a pull request",
    "pr.synced": "brought a pull request up to date", "question.asked": "asked a question",
    "question.answered": "answered a question", "recovery.run": "the hub put stuck work back in line",
    "requirement.new": "added a requirement", "review.approve": "approved a change in review",
    "review.changes": "asked for changes in review", "room.create": "made a room",
    "sandbox.run": "ran a change in its sandbox", "sdlc.advance": "moved the project to its next stage",
    "sdlc.start": "started the project in stages", "ci.success": "CI passed", "ci.failure": "CI failed",
    "task.claim": "took a task", "task.create": "made a task", "task.done": "finished a task",
    "task.blocked": "a task was paused", "task.order": "changed the order of To do", "task.pause": "paused a task",
    "task.resume": "resumed a task", "task.reassign": "gave a task to someone else", "task.split": "split a task",
    "team.add": "added agents to the team", "team.limit": "changed how many agents may run",
    "team.set": "set the team", "team.stop": "stopped an agent", "team.start": "started an agent",
    "token.new": "made a sign-in token", "token.revoke": "revoked a token",
    "twin.import_page": "brought a Confluence page in", "twin.link_issue": "linked a Jira issue",
    "twin.sync": "mirrored to Jira and Confluence", "workspace.create": "made a project",
    "workspace.settings": "changed the project's settings",
}


def _one(part: str) -> str:
    part = part.strip()
    for _ in range(4):          # what stands in front of the program: a loop's words, a variable, a wrapper
        part = re.sub(r"^(cd \S+|[A-Za-z_][A-Za-z0-9_]*=\S*|sudo|time|rtk|proxy|env|do|then|else|\(|\{)\s+", "", part)
    if re.match(r"(for|while|until|if|elif|case|select)\b", part):
        return "run a loop of commands" if re.match(r"(for|while|until)\b", part) else "run a command"
    if part in ("cd", "rtk", "proxy", "env"):
        return {"cd": "move between folders"}.get(part, f"run commands through {part}")
    for pattern, does in _DOES:
        if re.match(pattern, part):
            return does
    word = part.split()[0] if part.split() else ""
    return f"run {word}" if re.fullmatch(r"[\w.+-]{1,24}", word) else "run a command"


def command(text: str) -> str:
    """What a shell command does, in a few words: its parts (&&, ;, |) each named once, in their order."""
    said: list[str] = []
    for part in re.split(r"\s*(?:&&|\|\||;|\|)\s*", text or ""):
        if part.strip() and not re.fullmatch(r"cd \S+|done|fi|esac|\)|\}|[A-Z_][A-Z0-9_]*", part.strip()):
            does = _one(part)
            if does not in said:
                said.append(does)
    return ", then ".join(said[:3]) + (" and more" if len(said) > 3 else "") if said else "run a command"


def request(action: str, kind: str = "permission") -> str:
    """One plain line for what a request asks. A permission's action is 'Tool: what'; anything else is already
    a sentence somebody wrote."""
    if kind != "permission" or ": " not in (action or ""):
        return action or ""
    tool, what = action.split(": ", 1)
    if tool == "Bash":      # the hub has already put some steps in words ("look at the code"): those stay
        said: list[str] = []
        for piece in re.split(r",? then ", what):
            piece = re.sub(r"^reach the network \(.*\)$", "reach the network", piece.strip())
            if not piece:
                continue
            if piece.split()[0] in _VERBS:
                does = piece if len(piece) <= 80 else piece[:78] + "…"
                steps = [does]
            else:
                steps = command(piece).removesuffix(" and more").split(", then ")
            said.extend(x for x in steps if x not in said)
        return "Wants to " + (", then ".join(said[:3]) + (" and more" if len(said) > 3 else "") if said
                              else "run a command")
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return f"Wants to change the file {what.split()[0]}" if what else "Wants to change a file"
    if tool in ("Read", "Glob", "Grep"):
        return "Wants to read files"
    if tool in ("PowerShell", "Shell", "Cmd"):
        return "Wants to " + command(what)
    if tool in ("WebFetch", "WebSearch"):
        return "Wants to look something up on the web"
    return f"Wants to use {tool.replace('mcp__', '').replace('__', ': ')}"


def rule(behavior: str, tool: str, pattern: str) -> str:
    """A standing answer as a sentence: what its agent may always, or may never, do."""
    may = "May always" if behavior == "allow" else "May never"
    if tool == "Bash":
        return f"{may} {command(pattern)}" if pattern else f"{may} run commands"
    return f"{may} {request(f'{tool}: {pattern or chr(42)}')[9:]}".replace("change the file *", "change files")


def record(action: str) -> str:
    """A line of the hub's record as words."""
    return _RECORD.get(action) or action.replace(".", ": ", 1).replace("_", " ")
