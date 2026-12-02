"""Permission requests: an agent asks before a tool call it may not make on its own (a shell command, an edit
outside its mode); a person allows or denies it, once or from now on.

What is here is the judgement that has to be the same everywhere: the one line a person reads, and how far
"always" reaches. An allow reaches a command that is the pattern or continues it, never one that chains
another command behind it; a deny reaches every part of a chained command."""

from __future__ import annotations

import json
import re
import shlex

DECISIONS = ("allow_once", "allow_always", "deny_once", "deny_always")
SAID = {"allow_once": "allowed once", "allow_always": "allowed from now on", "deny_once": "denied",
        "deny_always": "denied from now on"}
CHAINS = re.compile(r"&&|\|\||[;|`\n<>]|\$\(")       # where one shell command hands over to another
PARTS = re.compile(r"&&|\|\||[;|\n]")
NAMED = ("file_path", "path", "notebook_path", "url", "pattern", "query")


def command_of(data: dict) -> str:
    """The shell command in a tool's input, if that is what the tool runs."""
    command = data.get("command")
    if isinstance(command, list):
        command = shlex.join(str(x) for x in command)
    return command.strip() if isinstance(command, str) else ""


def summary(tool: str, data: dict) -> str:
    """One line for a person: the tool, and the command or the file it is about."""
    about = command_of(data) or next((str(data[k]) for k in NAMED if data.get(k)), "")
    return f"{tool}: {about[:300]}" if about else tool


def detail(data: dict, limit: int = 4000) -> str:
    """The tool's input for a person to read: long values cut, the whole kept short."""
    short = {k: (v[:1500] + f"… ({len(v)} characters)" if isinstance(v, str) and len(v) > 1500 else v)
             for k, v in data.items()}
    text = json.dumps(short, indent=1, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "\n…"


def scope(data: dict) -> str:
    """How far "always" reaches for this request. A command: its program and subcommand ("git push"). A command
    that chains others, or cannot be read: only itself. Any other tool: every use of that tool ("")."""
    command = command_of(data)
    if not command or CHAINS.search(command):
        return command
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    head = words[:1]
    if len(words) > 1 and re.fullmatch(r"[A-Za-z][\w:.\-]*", words[1]):
        head.append(words[1])
    return " ".join(head) or command


def allows(pattern: str, command: str) -> bool:
    if not pattern or command == pattern:
        return True
    return not CHAINS.search(command) and command.startswith(pattern + " ")


def denies(pattern: str, command: str) -> bool:
    if not pattern or command == pattern:
        return True
    return any(p == pattern or p.startswith(pattern + " ") for p in (x.strip() for x in PARTS.split(command)))


# ---- what a command does, so most requests need nobody: safe ones the hub allows, critical ones go to a person,
# routine ones to whoever answers routine requests for the project (its architect, or its people) ----
SAFE, ROUTINE, CRITICAL = "safe", "routine", "critical"
LOOK = {   # programs that only read (each part of a command is judged alone; their own options cannot write)
    "ls", "dir", "cat", "head", "tail", "wc", "tree", "pwd", "echo", "type", "printf", "true", "stat", "file", "du",
    "grep", "egrep", "fgrep", "rg", "ag", "findstr", "read", "less", "more", "sort", "uniq", "cut", "nl", "diff",
    "get-childitem", "gci", "get-content", "gc", "select-string", "sls", "select-object", "select", "where-object",
    "where", "?", "sort-object", "measure-object", "measure", "format-table", "ft", "format-list", "fl", "out-string",
    "write-output", "write-host", "get-location", "test-path", "resolve-path", "get-item", "gi", "get-filehash",
    "compare-object", "group-object", "convertfrom-json", "convertto-json", "out-host", "cd", "set-location",
    "push-location", "pop-location", "which", "where.exe", "get-command", "gcm",
}
GIT_LOOK = {"status", "log", "diff", "show", "ls-files", "rev-parse", "blame", "grep", "describe", "shortlog",
            "ls-tree", "cat-file", "rev-list", "name-rev", "whatchanged", "reflog", "merge-base", "count-objects"}
GIT_CRITICAL = {"push", "credential", "filter-branch", "filter-repo", "gc", "prune", "update-ref", "replace"}
CHECKS = {   # the project's own checks: they read the code and report
    "pytest": None, "py.test": None, "mypy": None, "pyright": None, "flake8": None, "pylint": None, "bandit": None,
    "pyflakes": None, "pycodestyle": None, "pydocstyle": None, "vulture": None, "radon": None, "coverage": {"report"},
    "ruff": {"check", "--check"}, "black": {"--check"}, "isort": {"--check", "--check-only", "-c"}, "eslint": None,
    "tsc": {"--noEmit"}, "go": {"test", "vet"}, "cargo": {"test", "check", "clippy"}, "npm": {"test"},
    "yarn": {"test"}, "pnpm": {"test"}, "dotnet": {"test"}, "mvn": {"test"}, "gradle": {"test"},
}
FIXES = {"--fix", "--write", "-w", "--unsafe-fixes", "--in-place", "-i"}    # a check that writes is no longer one
NETWORK = {"curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm", "ssh", "scp", "sftp", "ftp",
           "nc", "ncat", "netcat", "telnet", "start-bitstransfer", "rsync", "certutil", "bitsadmin"}
SYSTEM = {"sudo", "su", "doas", "runas", "chown", "set-executionpolicy", "reg", "regedit", "new-itemproperty",
          "set-itemproperty", "remove-itemproperty", "schtasks", "sc", "sc.exe", "net", "netsh", "start-process",
          "stop-process", "kill", "pkill", "killall", "taskkill", "shutdown", "restart-computer", "stop-computer",
          "format", "diskpart", "setx", "crontab", "systemctl", "service", "launchctl", "mount", "umount", "mkfs",
          "dd", "iptables", "useradd", "usermod", "passwd", "invoke-expression", "iex", "add-mppreference"}
SECRETS = re.compile(r"(^|[\\/\s'\"])(\.env(\.\w+)?|\.ssh|id_rsa|id_ed25519|\.aws|\.azure|\.kube|\.npmrc|\.pypirc|"
                     r"\.netrc|\.git-credentials|credentials?(\.json)?|secrets?(\.\w+)?|\.pgpass)([\\/\s'\"]|$)"
                     r"|\$env:|\benv:|\bprintenv\b|\[environment\]::", re.I)
INSTALLERS = {"pip", "pip3", "uv", "npm", "pnpm", "yarn", "poetry", "pipenv", "conda", "gem", "cargo", "go",
              "apt", "apt-get", "brew", "choco", "winget", "scoop", "pipx"}
REDIRECT_OK = re.compile(r"^\d?>&\d$|^\d?>\s*(/dev/null|\$null|nul)$", re.I)
WRAPPERS = (("rtk",), ("uv", "run"), ("poetry", "run"), ("pipenv", "run"), ("npx",), ("python", "-m"),
            ("python3", "-m"), ("py", "-m"), ("python.exe", "-m"), ("&",))


def split_parts(command: str) -> list[str]:
    """The commands a shell line runs: split at ; && || | and new lines, but not inside quotes or { } blocks."""
    out, cur, quote, depth, i = [], [], "", 0, 0
    while i < len(command):
        ch = command[i]
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
            cur.append(ch)
        elif ch in "{(":
            depth += 1
            cur.append(ch)
        elif ch in "})":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif depth == 0 and (command.startswith("&&", i) or command.startswith("||", i)):
            out.append("".join(cur))
            cur, i = [], i + 2
            continue
        elif depth == 0 and ch in ";|\n":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    return [p.strip() for p in out if p.strip()]


def _words(part: str) -> list[str]:
    """The words of one command. A Windows path keeps its backslashes, and `> file` is one word, as `>file` is."""
    try:
        words = shlex.split(part, posix="\\" not in part)
    except ValueError:
        words = part.split()
    words = [w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "'\"" else w for w in words]
    out: list[str] = []
    for w in words:
        if out and re.fullmatch(r"\d?>>?", out[-1]):
            out[-1] += w
        else:
            out.append(w)
    return out


def _unwrap(words: list[str]) -> list[str]:
    changed = True
    while changed and words:
        changed = False
        for w in WRAPPERS:
            if [x.lower() for x in words[:len(w)]] == list(w) and len(words) > len(w):
                words, changed = words[len(w):], True
    return words


def _outside(arg: str) -> bool:
    """A path that leaves the worktree: absolute, the home folder, or up past it."""
    a = arg.strip("'\"")
    if a.lower() in ("/dev/null", "nul", "$null") or a.startswith("-"):
        return False
    return (a.startswith(("/", "~")) or bool(re.match(r"^\\\\[A-Za-z0-9][\w.-]*\\", a))
            or bool(re.match(r"^[A-Za-z]:[\\/]", a))
            or any(seg == ".." for seg in re.split(r"[\\/]", a)))


def part_tier(part: str, protected: tuple[str, ...] = ()) -> tuple[str, str]:
    """One command of a line: safe (reads, or the project's checks), routine (changes inside the worktree), or
    critical (a person, always), with why."""
    if SECRETS.search(part):
        return CRITICAL, "it reads secrets or environment variables"
    if "`" in part or "$(" in part:
        return ROUTINE, "it runs a command inside another"
    words = _unwrap(_words(part))
    if not words:
        return SAFE, "nothing to run"
    redirects = [w for w in words if re.match(r"^\d?>>?", w) or w in (">", ">>")]
    writes = any(not REDIRECT_OK.match(w) for w in redirects)
    prog = words[0].lower().removesuffix(".exe")
    args = [w for w in words[1:] if not re.match(r"^\d?>", w)]
    sub = next((a.lower() for a in args if not a.startswith("-")), "")
    flags = {a.lower() for a in args if a.startswith("-")}
    touches_protected = any(p and p in part.replace("\\", "/") for p in protected)
    filters = {"where-object", "where", "?", "select-object", "select", "sort-object", "sort", "format-table", "ft",
               "format-list", "fl", "measure-object", "measure", "group-object", "out-string", "head", "tail", "wc"}
    outside = prog not in filters and any(_outside(a) for a in args)      # a filter's words are patterns, not paths
    if prog in NETWORK:
        return CRITICAL, f"{prog} reaches the network"
    if prog in SYSTEM:
        return CRITICAL, f"{prog} changes the machine, not the project"
    if prog in ("rm", "del", "rmdir", "rd", "remove-item", "ri", "erase", "unlink") and (outside or "/" == sub):
        return CRITICAL, "it deletes outside the worktree"
    if prog in INSTALLERS and sub in ("install", "i", "add", "sync", "ci"):
        names = [a for a in args[[x.lower() for x in args].index(sub) + 1:]
                 if not a.startswith("-") and not re.fullmatch(r"\.|\.\[[\w,-]+\]|['\"]?\.\[[\w,-]+\]['\"]?", a)
                 and not a.startswith(("requirements", "./", ".\\")) and a not in ("pip",)]
        if names and not (prog == "pip" and flags & {"-r", "--requirement"}):
            return CRITICAL, f"it installs packages the plan may not declare ({', '.join(names[:3])})"
        return ROUTINE, "it installs the project's declared dependencies"
    if prog == "git":
        if sub in GIT_CRITICAL or (sub == "remote" and len(args) > 1 and args[1].lower() not in ("-v", "show")):
            return CRITICAL, f"git {sub} reaches past the worktree"
        if sub == "config" and not flags & {"--get", "--list", "-l", "--get-all"}:
            return CRITICAL, "git config changes how git works"
        if sub in GIT_LOOK and not outside and not writes:
            return SAFE, "git, reading only"
        if sub == "branch" and not flags & {"-d", "-D", "-m", "-M", "--delete", "--move", "-f", "--force"} \
                and len([a for a in args if not a.startswith("-")]) <= 1:
            return SAFE, "git, reading only"
        if touches_protected:
            return CRITICAL, "it changes a protected path"
        return ROUTINE, f"git {sub or ''} changes the worktree".replace("  ", " ")
    if prog in CHECKS and not outside and not writes and not flags & FIXES:
        need = CHECKS[prog]
        if need is None or sub in need or flags & need:
            return SAFE, "the project's own checks"
    if prog in LOOK and not outside and not writes:
        return SAFE, "reading only"
    if prog == "find" and not outside and not writes and not flags & {"-delete", "-exec", "-execdir", "-ok", "-fprint"}:
        return SAFE, "reading only"
    if touches_protected:
        return CRITICAL, "it changes a protected path"
    if outside:
        return CRITICAL, "it works outside the worktree"
    return ROUTINE, "it changes the worktree" if writes else f"{prog} is not a known read-only command"


def tier(tool: str, data: dict, protected: tuple[str, ...] = ()) -> tuple[str, str]:
    """How a permission request is answered: safe (the hub allows it, and says so), routine (the project's
    architect, or its people), critical (a person, every time). A line is as risky as its riskiest part."""
    command = command_of(data)
    if not command:
        path = next((str(data[k]) for k in ("file_path", "path", "notebook_path") if data.get(k)), "")
        if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
            return CRITICAL, ("it edits a protected path" if any(p and p in path for p in protected)
                              else "it edits outside the agent's worktree")
        if tool in ("Read", "Grep", "Glob", "LS"):
            if SECRETS.search(path):
                return CRITICAL, "it reads secrets"
            return ROUTINE, "it reads outside the worktree"
        if tool in ("WebFetch", "WebSearch"):
            return ROUTINE, "it looks something up on the web"
        return CRITICAL, f"{tool} is not a tool the hub knows to be harmless"
    worst, why = SAFE, ""
    rank = {SAFE: 0, ROUTINE: 1, CRITICAL: 2}
    reasons = []
    for part in split_parts(command):
        t, r = part_tier(part, protected)
        if rank[t] > rank[worst]:
            worst, why = t, r
        reasons.append(r)
    return worst, why or (reasons[0] if reasons else "nothing to run")


def scopes(data: dict, protected: tuple[str, ...] = ()) -> list[str]:
    """What "always" reaches for this request: each risky part's kind (its program and subcommand), so the next
    look-around that differs in one flag is covered too. Safe parts need no rule; a command that cannot be read
    stays itself."""
    command = command_of(data)
    if not command:
        return [scope(data)]
    out = []
    for part in split_parts(command):
        if part_tier(part, protected)[0] != SAFE:
            s = scope({"command": part})
            if s not in out:
                out.append(s)
    return out or [scope(data)]


def covered(patterns: list[str], command: str, protected: tuple[str, ...] = ()) -> bool:
    """Whether standing allows cover every risky part of a line (safe parts need none)."""
    parts = [p for p in split_parts(command) if part_tier(p, protected)[0] != SAFE]
    return bool(parts) and all(any(allows(pat, p) for pat in patterns) for p in parts)


def fragments(globs: list[str]) -> tuple[str, ...]:
    """A project's protected-path globs as the plain fragments a command line is searched for."""
    out = []
    for g in globs or []:
        f = g.replace("**/", "").strip("*").rstrip("/") + ("/" if g.rstrip("*").endswith("/") else "")
        if len(f) > 2 and f not in out:
            out.append(f)
    return tuple(out)
