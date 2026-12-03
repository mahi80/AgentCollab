"""Permission requests: an agent asks before a tool call it may not make on its own (a shell command, an edit
outside its mode); a person allows or denies it, once or from now on.

What is here is the judgement that has to be the same everywhere: the one line a person reads, and how far
"always" reaches. An allow reaches a command that is the pattern or continues it, never one that chains
another command behind it; a deny reaches every part of a chained command."""

from __future__ import annotations

import functools
import hashlib
import json
import re
import shlex
from pathlib import Path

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


@functools.lru_cache(maxsize=1)
def fingerprint() -> str:
    """Which rules these are: the same on a hub and a laptop only when this file is the same on both. A laptop
    answers its agent's safe requests by itself only then; with other rules than the hub's it asks the hub.
    Empty when the file cannot be read: nothing is the same as that."""
    try:
        text = Path(__file__).read_bytes().replace(b"\r\n", b"\n")      # however a checkout ended its lines
    except OSError:
        return ""
    return hashlib.sha256(text).hexdigest()[:16]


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
# sed prints a range of lines (`sed -n '55,75p' file`) more often than it changes anything; only that form is
# reading. Its script can also write a file (w), run a command (e) and change files in place (-i).
SED_PRINTS = re.compile(r"\d+(,(\d+|\$))?p")
GIT_LOOK = {"status", "log", "diff", "show", "ls-files", "rev-parse", "blame", "grep", "describe", "shortlog",
            "ls-tree", "cat-file", "rev-list", "name-rev", "whatchanged", "reflog", "merge-base", "count-objects"}
GH_READ_GROUPS = {"pr", "run", "issue", "repo", "release", "workflow", "search", "label", "cache"}
GH_READ = {("auth", "status"), ("status", "")}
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


HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_][\w.-]*)\2[^\n]*\n")
HERESTRING = re.compile(r"@(['\"])\n.*?\n\1@", re.S)


def strip_heredocs(command: str) -> str:
    """A here-document (`<<'EOF' … EOF`) or a PowerShell here-string (`@' … '@`) is the text a command is given,
    not commands: it is replaced by a marker that says how long it was, so its lines are never judged as commands."""
    out, pos = [], 0
    for m in HEREDOC.finditer(command):
        if m.start() < pos:
            continue
        indent = r"[ \t]*" if m.group(1) else ""        # <<- lets the closing word be indented
        end_re = re.compile("^" + indent + re.escape(m.group(3)) + r"[ \t]*$", re.M)
        end = end_re.search(command, m.end())
        stop = end.end() if end else len(command)
        lines = command[m.end():end.start() if end else len(command)].count("\n") + (0 if end else 1)
        out.append(command[pos:m.start()] + f"<<TEXT[{lines}-lines]")
        pos = stop
    command = "".join(out) + command[pos:]
    return HERESTRING.sub(lambda m: f"@TEXT[{m.group(0).count(chr(10)) - 1}-lines]", command)


def split_parts(command: str) -> list[str]:
    """The commands a shell line runs: split at ; && || | and new lines, but not inside quotes or { } blocks, and
    never inside the text a here-document gives a command."""
    command = strip_heredocs(command)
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
        while len(words) > 1 and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=\S*", words[0]):     # PYTHONPATH=src …
            words, changed = words[1:], True
        for w in WRAPPERS:
            if [x.lower() for x in words[:len(w)]] == list(w) and len(words) > len(w):
                words, changed = words[len(w):], True
    return words


def _outside(arg: str, inside: tuple[str, ...] = ()) -> bool:
    """A path that leaves the worktree: absolute, the home folder, or up past it. A full path into the agent's own
    worktree (`…/.cardflow-worktrees/agent__cardflow-frontend__…`) is inside."""
    a = arg.strip("'\"")
    if a.lower() in ("/dev/null", "nul", "$null") or a.startswith("-"):
        return False
    norm = a.replace("\\", "/").lower()
    if any(f and f.lower() in norm for f in inside) and ".." not in norm.split("/"):
        return False
    return (a.startswith(("/", "~")) or bool(re.match(r"^\\\\[A-Za-z0-9][\w.-]*\\", a))
            or bool(re.match(r"^[A-Za-z]:[\\/]", a))
            or any(seg == ".." for seg in re.split(r"[\\/]", a)))


def _sed_prints(args: list[str]) -> bool:
    """`-n`, one range to print, then files only: sed as a reader."""
    return (len(args) >= 2 and args[0] == "-n" and bool(SED_PRINTS.fullmatch(args[1]))
            and not any(a.startswith("-") for a in args[2:]))


def part_tier(part: str, protected: tuple[str, ...] = (), inside: tuple[str, ...] = ()) -> tuple[str, str]:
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
    targets = [re.sub(r"^\d?>>?", "", w) for w in redirects if not REDIRECT_OK.match(w)]
    scratch = re.compile(r"^(/tmp/|/var/tmp/|\$env:TEMP|\$TMPDIR|%TEMP%)", re.I)   # a scratch file is no harm
    if any(t and _outside(t, inside) and not scratch.match(t) for t in targets):
        return CRITICAL, "it writes a file outside the worktree"
    prog = words[0].lower().removesuffix(".exe")
    args = [w for w in words[1:] if not re.match(r"^\d?>", w)]
    sub = next((a.lower() for a in args if not a.startswith("-")), "")
    flags = {a.lower() for a in args if a.startswith("-")}
    touches_protected = any(p and p in part.replace("\\", "/") for p in protected)
    filters = {"where-object", "where", "?", "select-object", "select", "sort-object", "sort", "format-table", "ft",
               "format-list", "fl", "measure-object", "measure", "group-object", "out-string", "head", "tail", "wc"}
    outside = prog not in filters and any(_outside(a, inside) for a in args)   # a filter's words are patterns
    if [a.lower() for a in args] in (["--version"], ["-v"], ["version"], ["-version"]):
        return SAFE, "it prints a version"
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
    if prog == "gh":                     # GitHub's CLI: reading the project's PRs, runs and issues is routine
        words2 = [a.lower() for a in args if not a.startswith("-")]
        group, verb = (words2 + ["", ""])[:2]
        if group == "api":
            method = next((args[i + 1].upper() for i, a in enumerate(args[:-1]) if a in ("-X", "--method")), "GET")
            if method != "GET" or flags & {"-f", "-F", "--field", "--raw-field", "--input"}:
                return CRITICAL, "gh api writes to GitHub"
            return ROUTINE, "gh api reads from GitHub"
        if (group, verb) in GH_READ or (group in GH_READ_GROUPS and verb in ("view", "list", "status", "checks",
                                                                             "diff", "watch", "ls")):
            return ROUTINE, f"gh {group} {verb} reads from GitHub"
        return CRITICAL, f"gh {group} {verb} changes something on GitHub".replace("  ", " ")
    if prog == "git":
        foreign = any(re.match(r"^(https?|ssh|git|file)://|^[\w.-]+@[\w.-]+:", a) for a in args)
        if sub in ("fetch", "pull") and foreign:
            return CRITICAL, f"git {sub} from a repository that is not the project's"
        if sub == "fetch":
            return ROUTINE, "git fetch reads the project's own remote"
        if sub in GIT_CRITICAL or (sub == "remote" and len(args) > 1 and args[1].lower() not in ("-v", "show")):
            return CRITICAL, f"git {sub} reaches past the worktree"
        if sub == "config" and not flags & {"--get", "--list", "-l", "--get-all"}:
            return CRITICAL, "git config changes how git works"
        if sub in GIT_LOOK and not outside and not writes:
            return SAFE, "git, reading only"
        if sub in GIT_LOOK and not writes:
            return ROUTINE, "git reads outside the worktree"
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
    looks = prog in LOOK or (prog == "sed" and _sed_prints(args))
    if looks and not outside and not writes:
        return SAFE, "reading only"
    if prog == "find" and not outside and not writes and not flags & {"-delete", "-exec", "-execdir", "-ok", "-fprint"}:
        return SAFE, "reading only"
    if touches_protected:
        return CRITICAL, "it changes a protected path"
    reads = not writes and (looks or prog in CHECKS and not flags & FIXES
                            or prog == "find" and not flags & {"-delete", "-exec", "-execdir", "-ok", "-fprint"})
    moves = prog in ("cd", "pushd", "chdir", "set-location", "sl")   # what follows would run out there
    if outside and reads and not moves:     # looking at the main clone or another folder: the architect judges
        return ROUTINE, "it reads outside the worktree"
    if outside:
        return CRITICAL, "it works outside the worktree"
    return ROUTINE, "it changes the worktree" if writes else f"{prog} is not a known read-only command"


def tier(tool: str, data: dict, protected: tuple[str, ...] = (), inside: tuple[str, ...] = ()) -> tuple[str, str]:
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
        t, r = part_tier(part, protected, inside)
        if rank[t] > rank[worst]:
            worst, why = t, r
        reasons.append(r)
    return worst, why or (reasons[0] if reasons else "nothing to run")


def scopes(data: dict, protected: tuple[str, ...] = (), inside: tuple[str, ...] = ()) -> list[str]:
    """What "always" reaches for this request: each risky part's kind (its program and subcommand), so the next
    look-around that differs in one flag is covered too. Safe parts need no rule; a command that cannot be read
    stays itself."""
    command = command_of(data)
    if not command:
        return [scope(data)]
    out = []
    for part in split_parts(command):
        if part_tier(part, protected, inside)[0] != SAFE:
            s = scope({"command": part})
            if s not in out:
                out.append(s)
    return out or [scope(data)]


def covered(patterns: list[str], command: str, protected: tuple[str, ...] = (), inside: tuple[str, ...] = ()) -> bool:
    """Whether standing allows cover every risky part of a line (safe parts need none)."""
    parts = [p for p in split_parts(command) if part_tier(p, protected, inside)[0] != SAFE]
    return bool(parts) and all(any(allows(pat, p) for pat in patterns) for p in parts)


def fragments(globs: list[str]) -> tuple[str, ...]:
    """A project's protected-path globs as the plain fragments a command line is searched for."""
    out = []
    for g in globs or []:
        f = g.replace("**/", "").strip("*").rstrip("/") + ("/" if g.rstrip("*").endswith("/") else "")
        if len(f) > 2 and f not in out:
            out.append(f)
    return tuple(out)


# ---- what a request does, in words a person reads at a glance ----
def _files(words: list[str]) -> list[str]:
    return [w for w in words if not w.startswith(("-", "<<", "@TEXT"))]


def _short(path: str) -> str:
    p = path.strip("'\"").replace("\\", "/")
    m = re.search(r"-worktrees/agent__[^/]+/?(.*)$", p)
    p = m.group(1) or "." if m else p
    return p if len(p) <= 48 else "…" + p[-46:]


def _phrase(part: str, inside: tuple[str, ...]) -> tuple[str, str]:
    """One command as (kind, words). Kinds that repeat (look, write) are told together."""
    text = re.search(r"TEXT\[(\d+)-lines\]", part)
    words = [w for w in _unwrap(_words(part)) if not re.match(r"^(<<|@)TEXT\[", w)]
    if not words:
        return "", ""
    prog, args = words[0].lower().removesuffix(".exe"), words[1:]
    if prog in ("cd", "set-location", "push-location", "pop-location"):
        dest = _short(args[0]) if args else "home"
        return ("", "") if dest == "." or prog == "pop-location" else ("go", f"go to {dest}")
    if prog in ("tail", "head", "wc", "sort", "uniq", "cut", "more", "less", "select", "select-object", "?",
                "where-object", "where", "measure-object", "measure", "format-table", "ft", "format-list", "fl",
                "out-string", "out-null", "sort-object") and part_tier(part, (), inside)[0] == SAFE:
        return "", ""           # a filter behind a pipe: part of the command before it
    sub = next((a.lower() for a in args if not a.startswith("-")), "")
    target = next((w[1:] or "" for w in words if re.match(r"^\d?>>?[^&]", w) and not REDIRECT_OK.match(w)), "")
    if not target:
        target = next((words[i + 1] for i, w in enumerate(words[:-1]) if re.fullmatch(r"\d?>>?", w)), "")
    if part_tier(part, (), inside)[0] == SAFE:
        if prog in CHECKS or (prog == "python" and sub == "-m"):
            return "check", {"pytest": "run the tests", "ruff": "run the linter", "mypy": "check the types"}.get(
                prog, f"run {prog}")
        return "look", ""
    if target or prog in ("set-content", "out-file", "add-content", "tee"):
        f = _short(target or (_files(args) or ["a file"])[-1])
        return "write", f"{f}" + (f" ({text.group(1)} lines)" if text else "")
    if prog in ("mkdir", "md", "new-item") and _files(args):
        return "mkdir", ", ".join(_short(a) for a in _files(args)[:3])
    if prog == "git" and sub in ("rm", "mv", "add", "commit", "checkout", "restore", "reset", "stash", "switch"):
        rest = [_short(a) for a in _files(args[1:])[:3]]
        verbs = {"rm": "remove {} from the project", "mv": "rename {}", "add": "stage {}", "commit": "commit",
                 "checkout": "check out {}", "restore": "restore {}", "reset": "reset {}", "stash": "stash changes",
                 "switch": "switch to {}"}
        return "git", verbs[sub].format(" → ".join(rest) if sub == "mv" else ", ".join(rest) or "changes").strip()
    if prog in ("rm", "del", "rmdir", "rd", "remove-item", "ri", "erase", "unlink"):
        return "delete", "delete " + ", ".join(_short(a) for a in _files(args)[:3])
    if prog in INSTALLERS and sub in ("install", "i", "add", "sync", "ci"):
        names = _files(args[[a.lower() for a in args].index(sub) + 1:])
        own = not names or all(re.fullmatch(r"\.|\.\[[\w,-]+\]", n) or n.startswith(("requirements", "./"))
                                for n in names)
        return "install", "install the project's dependencies" if own else "install " + ", ".join(names[:4])
    lang = {"python": "Python", "python3": "Python", "py": "Python", "node": "JavaScript", "bash": "shell",
            "sh": "shell", "pwsh": "PowerShell", "powershell": "PowerShell"}.get(prog)
    if lang and (text or not args or args[0] in ("-", "-c", "-e", "--eval", "-command", "-c:")):
        size = f"a {text.group(1)}-line " if text else ""    # code written into the command, not a file
        return "run", f"run {size or ''}{lang} {'script' if size else 'code'}"
    if prog in ("python", "python3", "py", "node", "bash", "sh", "pwsh", "powershell") and _files(args):
        return "run", f"run {_short(_files(args)[0])}" + (" " + " ".join(a for a in args[1:4]) if args[1:] else "")
    if prog == "git" and sub == "push":
        where = _files(args[1:])
        return "net", f"push {where[1] if len(where) > 1 else 'the branch'} to {where[0] if where else 'GitHub'}"
    if prog in NETWORK:
        url = next((a for a in args if "://" in a), "")
        return "net", f"reach the network ({prog} {url[:60]})".strip()
    return "other", part if len(part) <= 90 else part[:88] + "…"


def describe(tool: str, data: dict, inside: tuple[str, ...] = ()) -> str:
    """The request in plain words: "create folder src/cardflow/policy, then write 2 files: __init__.py (11
    lines), rules.py (180 lines)". The exact command stays with it for whoever wants it."""
    command = command_of(data)
    if not command:
        path = next((str(data[k]) for k in ("file_path", "path", "notebook_path", "url") if data.get(k)), "")
        verb = {"Edit": "edit", "MultiEdit": "edit", "Write": "write", "NotebookEdit": "edit", "Read": "read",
                "WebFetch": "open", "WebSearch": "search the web for", "Grep": "search", "Glob": "list"}.get(tool, tool)
        return f"{verb} {_short(path) if path and '://' not in path else path or str(data.get('query', ''))}".strip()
    steps: list[tuple[str, list[str]]] = []
    for part in split_parts(command):
        kind, words = _phrase(part, inside)
        if not kind:
            continue
        if steps and steps[-1][0] == kind and kind in ("look", "write", "mkdir", "check"):
            steps[-1][1].append(words)
        else:
            steps.append((kind, [words]))
    said = []
    for kind, items in steps:
        items = [i for i in items if i]
        if kind == "look":
            said.append("look at the code")
        elif kind == "write":
            said.append(f"write {items[0]}" if len(items) == 1 else f"write {len(items)} files: {', '.join(items)}")
        elif kind == "mkdir":
            said.append(f"create folder{'s' if len(items) > 1 or ',' in items[0] else ''} {', '.join(items)}")
        elif kind == "check":
            said.append(" and ".join(dict.fromkeys(items)))
        else:
            said.extend(items)
    text = ", then ".join(dict.fromkeys(s for s in said if s)) or command[:120]
    return text if len(text) <= 260 else text[:258] + "…"
