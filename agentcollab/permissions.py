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
from dataclasses import dataclass, replace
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


# ---- what a command does, so most requests need nobody: safe ones are allowed at once, critical ones go to a
# person, routine ones to whoever answers routine requests for the project (its architect, or its people) ----
SAFE, ROUTINE, CRITICAL = "safe", "routine", "critical"
RANK = {SAFE: 0, ROUTINE: 1, CRITICAL: 2}


@dataclass(frozen=True)
class Ground:
    """What a request is judged against. `inside`: path fragments that mark the agent's own folders (its task's
    worktree, the checkouts its worker makes it for a review). `here`: the folder its command line starts in, as
    its laptop spells it. `own`: whether that folder is the agent's to change (None: nobody said, and a change
    there is judged as before anybody could say: somebody looks at it). `resets`: its CLI returns to `here` after
    a line that ends elsewhere, so a `cd` holds for that line only. `runs`: the project lets its agents run
    programs these rules cannot read, in their own folder. `repo`: the project's repository, owner/name."""
    protected: tuple[str, ...] = ()
    inside: tuple[str, ...] = ()
    here: str = ""
    own: bool | None = None
    resets: bool = False
    runs: bool = False
    repo: str = ""


LOOK = {   # programs that only read (each part of a command is judged alone; their own options cannot write)
    "ls", "dir", "cat", "head", "tail", "wc", "tree", "pwd", "echo", "type", "printf", "true", "stat", "file", "du",
    "grep", "egrep", "fgrep", "rg", "ag", "findstr", "read", "less", "more", "sort", "uniq", "cut", "nl", "diff",
    "get-childitem", "gci", "get-content", "gc", "select-string", "sls", "select-object", "select", "where-object",
    "where", "?", "sort-object", "measure-object", "measure", "format-table", "ft", "format-list", "fl", "out-string",
    "write-output", "write-host", "get-location", "test-path", "resolve-path", "get-item", "gi", "get-filehash",
    "compare-object", "group-object", "convertfrom-json", "convertto-json", "out-host", "cd", "set-location",
    "push-location", "pop-location", "which", "where.exe", "get-command", "gcm", "[", "test", "out-null", "basename",
    "dirname", "realpath", "tr", "date", "sleep", "seq", "tac", "cmp", "sha256sum", "md5sum", "false", ":", "[[",
    "import-csv", "split-path", "join-path", "get-date",
}
SEARCHES = {"grep", "egrep", "fgrep", "rg", "ag", "findstr", "select-string", "sls"}   # their first word is a pattern
PS_FILTERS = {"where-object", "where", "?", "select-object", "select", "sort-object", "format-table", "ft",
              "format-list", "fl", "measure-object", "measure", "group-object", "out-string", "out-null"}
MOVES = {"cd", "chdir", "set-location", "sl", "pushd", "push-location", "popd", "pop-location"}
# sed prints a range of lines (`sed -n '55,75p' file`) more often than it changes anything; only that form is
# reading. Its script can also write a file (w), run a command (e) and change files in place (-i).
SED_PRINTS = re.compile(r"\d+(,(\d+|\$))?p")
GIT_LOOK = {"status", "log", "diff", "show", "ls-files", "rev-parse", "blame", "grep", "describe", "shortlog",
            "ls-tree", "cat-file", "rev-list", "name-rev", "whatchanged", "reflog", "merge-base", "count-objects",
            "check-ignore", "check-attr", "for-each-ref", "show-ref", "show-branch", "cherry", "range-diff",
            "diff-tree", "verify-commit"}
GIT_OWN = {"add", "commit", "restore", "mv", "rm", "stash", "reset", "revert", "cherry-pick", "merge", "rebase",
           "apply", "clean", "pull"}      # they change the checkout they run in and its branch, nothing else
GIT_RUNS = ("-c", "--config-env", "--exec-path", "--ext-diff", "--textconv", "-O", "--open-files-in-pager",
            "--upload-pack", "--receive-pack", "--exec", "-x")    # options that make git run something else
GH_READ_GROUPS = {"pr", "run", "issue", "repo", "release", "workflow", "search", "label", "cache"}
GH_READ = {("auth", "status"), ("status", "")}
GH_OWN = {"pr", "run", "issue", "release", "workflow", "label", "cache"}     # they read the repository they stand in
GIT_CRITICAL = {"push", "credential", "filter-branch", "filter-repo", "gc", "prune", "update-ref", "replace"}
CHECKS = {   # the project's own checks: they read the code and report
    "pytest": None, "py.test": None, "mypy": None, "pyright": None, "flake8": None, "pylint": None, "bandit": None,
    "pyflakes": None, "pycodestyle": None, "pydocstyle": None, "vulture": None, "radon": None,
    "coverage": {"report", "run", "xml", "html", "json", "erase", "combine"},
    "ruff": {"check", "--check", "--diff"}, "black": {"--check", "--diff"},
    "isort": {"--check", "--check-only", "-c", "--diff"}, "eslint": None,
    "tsc": {"--noEmit"}, "go": {"test", "vet"}, "cargo": {"test", "check", "clippy"}, "npm": {"test"},
    "yarn": {"test"}, "pnpm": {"test"}, "dotnet": {"test"}, "mvn": {"test"}, "gradle": {"test"}, "pip-audit": None,
    "diff-cover": None,
}
FIXES = {"--fix", "--write", "-w", "--unsafe-fixes", "--in-place", "-i"}    # a check that writes is no longer one
FORMATS = {   # programs that rewrite the files they are given, and do nothing else
    "ruff": {"format"}, "black": None, "isort": None, "autopep8": None, "autoflake": None, "yapf": None,
    "pyupgrade": None, "prettier": None, "gofmt": None, "rustfmt": None, "clang-format": None, "shfmt": None,
    "stylua": None, "go": {"fmt"}, "cargo": {"fmt"}, "dotnet": {"format"}, "terraform": {"fmt"},
}
FILE_TOOLS = {   # programs that make, copy, move or remove the files they are given
    "mkdir", "md", "touch", "cp", "mv", "rm", "rmdir", "rd", "del", "erase", "unlink", "tee", "chmod", "ln",
    "new-item", "ni", "copy-item", "cpi", "copy", "move-item", "mi", "move", "rename-item", "rni", "ren",
    "remove-item", "ri", "set-content", "add-content", "ac", "out-file", "clear-content", "tee-object",
}
DELETES = ("rm", "del", "rmdir", "rd", "remove-item", "ri", "erase", "unlink")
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
PS_ENV_SET = re.compile(r"^\s*\$env:([A-Za-z_]\w*)\s*=(?!=)\s*", re.I)     # setting a variable is not reading one
INSTALLERS = {"pip", "pip3", "uv", "npm", "pnpm", "yarn", "poetry", "pipenv", "conda", "gem", "cargo", "go",
              "apt", "apt-get", "brew", "choco", "winget", "scoop", "pipx"}
# asking a package manager what is installed
LISTS = {"pip": {"list", "show", "freeze", "check"}, "pip3": {"list", "show", "freeze", "check"},
         "npm": {"ls", "list", "outdated"}, "pnpm": {"ls", "list", "outdated"}, "yarn": {"list", "outdated"},
         "poetry": {"show"}, "cargo": {"tree"}, "gem": {"list"}, "conda": {"list"}, "pipx": {"list"}}
# `python -c "import x; print(x.__version__)"`: is a package there, and which version. It imports and prints.
IMPORTS = re.compile(r"\s*import\s+[\w.]+(\s+as\s+\w+)?(\s*,\s*[\w.]+(\s+as\s+\w+)?)*\s*"
                     r"(;\s*print\(\s*([\w.]+\.__(?:version|file)__|'[^']*'|\"[^\"]*\")\s*\))?\s*;?\s*")
# a line's own variables: names no program reads from its environment
SCRIPT_NAMES = {"branch", "base", "sha", "ref", "rev", "dir", "file", "files", "out", "src", "dst", "dest", "name",
                "version", "tag", "msg", "repo", "tree", "venv", "log", "args", "result", "count", "total", "start",
                "end", "now"}
REDIRECT = re.compile(r"^(?:&|\*|\d)?>{1,2}[|&]?(.*)$")
REDIRECT_OK = re.compile(r"^(?:&|\*|\d)?>{1,2}&?\s*(\d|-|/dev/null|\$null|nul)$", re.I)
WRAPPERS = (("rtk", "proxy"), ("rtk",), ("uv", "run"), ("poetry", "run"), ("pipenv", "run"), ("npx",),
            ("python", "-m"), ("python3", "-m"), ("py", "-m"), ("python.exe", "-m"), ("&",), ("nohup",), ("time",),
            ("command",), ("builtin",))
SHELLS = {"bash": ("-c", "-lc"), "sh": ("-c",), "zsh": ("-c",), "dash": ("-c",), "pwsh": ("-c", "-command"),
          "powershell": ("-c", "-command"), "cmd": ("/c",), "eval": ()}
# variables a command may be given without becoming another command: they change what it prints or which of the
# project's own code it finds. Any other one (PATH, LD_PRELOAD, GIT_PAGER, …) can make a reader run something.
PLAIN_ENV = {"pythonpath", "pythondontwritebytecode", "pythonunbuffered", "pythonioencoding", "pythonutf8",
             "pythonwarnings", "no_color", "force_color", "ci", "term", "lc_all", "lang", "tz", "columns", "lines",
             "node_env", "debug", "log_level", "django_settings_module", "flask_env", "app_env", "coverage_file",
             "cargo_term_color", "rust_backtrace", "hypothesis_profile", "tokenizers_parallelism", "mplbackend",
             "uv_no_progress", "pip_disable_pip_version_check", "pip_no_input", "pytest_addopts"}
REMOTE = {   # they act on a cloud account, a cluster, a database or a registry, as whoever the laptop is signed in
    "aws", "az", "gcloud", "gsutil", "bq", "kubectl", "helm", "terraform", "tofu", "pulumi", "ansible",
    "ansible-playbook", "docker", "docker-compose", "podman", "nerdctl", "heroku", "vercel", "netlify", "flyctl",
    "fly", "wrangler", "firebase", "supabase", "railway", "doctl", "psql", "mysql", "mongosh", "mongo", "redis-cli",
    "sqlcmd", "sqlplus", "twine", "rclone", "s3cmd", "azcopy", "glab", "sendmail", "mail", "mailx", "osascript",
    "open", "xdg-open", "start", "explorer", "code", "cmd", "wsl", "powershell", "pwsh",
}
KEYWORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "esac", "!", "time"}
# words of the shell itself that can hold other commands, or move or replace the shell: never run unasked as
# "a program the rules cannot read"
SHELL_WORDS = {".", "source", "eval", "exec", "trap", "alias", "unalias", "function", "case", "select", "{", "((",
               "enable", "hash", "complete", "set", "shopt", "unset", "export", "declare", "typeset", "local"}
HOME_VARS = re.compile(r"\$\{?(HOME|USERPROFILE|OLDPWD|APPDATA|LOCALAPPDATA|HOMEPATH|HOMEDRIVE|XDG_\w+|PROGRAMFILES|"
                       r"WINDIR|SYSTEMROOT)\b\}?|%(USERPROFILE|APPDATA|LOCALAPPDATA|HOMEPATH|HOMEDRIVE|PROGRAMFILES|"
                       r"WINDIR|SYSTEMROOT)%", re.I)
TEMP_VARS = re.compile(r"^(\$\{?(TMPDIR|TMP|TEMP)\}?|%(TEMP|TMP)%)(?=[\\/]|$)", re.I)
BLIND = re.compile(r"\$|`|%[A-Za-z_]\w*%")
# what code written into a command line shows of reaching past the folder it runs in: the network, another
# program, the environment, a place by its full path. A script in a file shows nothing: that is what review is for.
REACHES = re.compile(
    r"\b(?:https?|ftp|ssh|wss?)://|\b(?:urllib|requests|httpx|aiohttp|socket|ftplib|smtplib|paramiko|urlopen|"
    r"XMLHttpRequest|WebClient|Invoke-WebRequest|Invoke-RestMethod|curl|wget|subprocess|child_process|execSync|"
    r"Start-Process|expanduser|getenv|environ|homedir|__import__|importlib|ctypes)\b|http\.client|"
    r"os\.(?:system|popen|exec\w*|spawn\w*)|\.system\(|\.popen\(|\b(?:exec|eval)\(|"
    r"pty\.spawn|fetch\(|process\.env|Path\.home\(|\$\{?HOME\b|%USERPROFILE%|~[\\/]|\.\.[\\/]|"
    r"(?<![\w.<])/(?:home|Users|etc|root|var|usr|opt|mnt|[a-z])/|(?<![A-Za-z])[A-Za-z]:[\\/]", re.I)


ASSIGNS = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.S)        # NAME=value, as one word of a command
HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_][\w.-]*)\2[^\n]*\n")
HERESTRING = re.compile(r"@(['\"])\n.*?\n\1@", re.S)


def strip_heredocs(command: str) -> str:
    """A here-document (`<<'EOF' … EOF`) or a PowerShell here-string (`@' … '@`) is the text a command is given,
    not commands: it is replaced by a marker that says how long it was, so its lines are never judged as commands.
    A here-document whose word is not quoted lets the shell run `$(…)` inside it: its marker says so (CODE)."""
    out, pos = [], 0
    for m in HEREDOC.finditer(command):
        if m.start() < pos:
            continue
        indent = r"[ \t]*" if m.group(1) else ""        # <<- lets the closing word be indented
        end_re = re.compile("^" + indent + re.escape(m.group(3)) + r"[ \t]*$", re.M)
        end = end_re.search(command, m.end())
        stop = end.end() if end else len(command)
        body = command[m.end():end.start() if end else len(command)]
        lines = body.count("\n") + (0 if end else 1)
        runs = not m.group(2) and ("$(" in body or "`" in body)
        out.append(command[pos:m.start()] + f"<<{'CODE' if runs else 'TEXT'}[{lines}-lines]")
        pos = stop
    command = "".join(out) + command[pos:]
    return HERESTRING.sub(lambda m: f"@TEXT[{m.group(0).count(chr(10)) - 1}-lines]", command)


def split_sequence(command: str) -> list[tuple[str, str]]:
    """The commands a shell line runs, each with what joins it to the one before (`&&`, `||`, `;`, `|`, `&`; a new
    line counts as `;`). Split outside quotes and outside { } and ( ) only, and never inside the text a
    here-document gives a command."""
    command = strip_heredocs(command).replace("\\\n", " ")
    out: list[tuple[str, str]] = []
    cur: list[str] = []
    quote, depth, i, sep = "", 0, 0, ""

    def cut(joins: str) -> None:
        nonlocal cur, sep
        text, cur = "".join(cur).strip(), []
        if text:
            out.append((sep, text))
            sep = joins
        elif out and not (joins == ";" and sep in ("&&", "||", "|")):      # `a &&` over a line break still joins
            sep = joins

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
            cut(command[i:i + 2])
            i += 2
            continue
        elif depth == 0 and ch in ";|\n":
            cut("|" if ch == "|" else ";")
        elif (depth == 0 and ch == "&" and "".join(cur).strip() and cur[-1] not in ">&"
              and not command.startswith(">", i + 1)):
            cut("&")            # `a & b` starts a and goes on with b; `2>&1` and `&> file` are not that
        else:
            cur.append(ch)
        i += 1
    cut("")
    return out


def split_parts(command: str) -> list[str]:
    """The commands a shell line runs: split at ; && || | & and new lines, but not inside quotes or { } blocks, and
    never inside the text a here-document gives a command."""
    return [part for _, part in split_sequence(command)]


def _words(part: str) -> list[str] | None:
    """The words of one command. A Windows path keeps its backslashes, and `> file` is one word, as `>file` is.
    None when the line cannot be read as words (a quote that never closes)."""
    try:
        words = shlex.split(part, posix="\\" not in part)
    except ValueError:
        return None
    words = [w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "'\"" else w for w in words]
    out: list[str] = []
    for w in words:
        if out and re.fullmatch(r"(?:&|\*|\d)?>{1,2}[|&]?", out[-1]):
            out[-1] += w
        else:
            out.append(w)
    return out


def _unwrap(words: list[str], sets: list[tuple[str, str]] | None = None) -> list[str]:
    """The command behind what it is started through (`rtk`, `uv run`, `env NAME=value`, `timeout 60`). The
    variables it is given on the way go into `sets`."""
    changed = True
    while changed and words:
        changed = False
        while len(words) > 1 and ASSIGNS.fullmatch(words[0]):     # PYTHONPATH=src …
            if sets is not None:
                sets.append(tuple(words[0].split("=", 1)))
            words, changed = words[1:], True
        low = [x.lower() for x in words[:2]]
        if low[:1] == ["env"] and len(words) > 1:
            rest = words[1:]
            while rest and rest[0] in ("-i", "--ignore-environment", "--"):
                rest = rest[1:]
            if rest and (ASSIGNS.fullmatch(rest[0]) or not rest[0].startswith("-")):
                bare = all(ASSIGNS.fullmatch(w) for w in rest)
                if not bare:        # `env A=b` alone prints the whole environment: it stays `env`
                    words, changed = rest, True
                    continue
        if low == ["uv", "pip"] and len(words) > 2:         # uv pip install x is pip install x
            words, changed = ["pip"] + words[2:], True
            continue
        if low[:1] == ["timeout"] and len(words) > 2 and re.fullmatch(r"\d+(\.\d+)?[smhd]?", words[1]):
            words, changed = words[2:], True
            continue
        for w in WRAPPERS:
            if [x.lower() for x in words[:len(w)]] == list(w) and len(words) > len(w):
                rest = words[len(w):]
                if w == ("uv", "run"):
                    rest = _uv_run(rest)
                if rest:
                    words, changed = rest, True
                break
    return words


# what `uv run` may be told about the project's own environment before the command it runs. The extras and groups
# are the ones the project declares, as plain `uv run` already uses its default ones. `--with` (any package) and
# `--isolated` (a new environment) are not here: a line with them still asks.
UV_RUN_FLAGS = {"--all-extras", "--all-groups", "--dev", "--no-dev", "--frozen", "--locked", "--no-sync", "--quiet",
                "-q", "--offline", "--no-progress"}
UV_RUN_VALUES = {"--extra", "--group", "--only-group", "--no-group"}


def _uv_run(rest: list[str]) -> list[str]:
    """What `uv run` runs, past its own options about the project's declared extras and groups. Empty when an
    option it does not know comes first: the line is then judged as written."""
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        if rest[i] in UV_RUN_FLAGS or rest[i].split("=", 1)[0] in UV_RUN_VALUES and "=" in rest[i]:
            i += 1
        elif rest[i] in UV_RUN_VALUES and i + 1 < len(rest) and re.fullmatch(r"[\w.-]+", rest[i + 1]):
            i += 2
        elif rest[i] == "--":
            i += 1
            break
        else:
            return rest if i == 0 else []
    return rest[i:]


NO_EDITOR = {"git_editor", "git_sequence_editor", "editor", "visual"}    # set to `true` or `:`, nothing is opened


def _from_here(value: str) -> str:
    """`$PWD/src` is `./src`: the folder the line runs in, which the rules know."""
    bare = value.strip("'\"")
    found = re.fullmatch(r"\$(?:PWD|\{PWD\}|\(pwd\))(/.*)?", bare)
    return "." + (found.group(1) or "") if found else value


def _harmless(name: str, value: str, kind: str) -> bool:
    """A variable a command may be given without becoming another command: one that only changes what it prints
    or which of the project's own code it finds, pointing nowhere outside; or an editor set to nothing, which is
    how `git rebase --continue` is run where nobody can type (CardFlow's #248)."""
    low = name.lower()
    if low in NO_EDITOR:
        return value.strip("'\"") in ("true", ":", "/bin/true", "/usr/bin/true")
    if low == "pythonpath":     # code is loaded from there: the agent's own folder, and no way up out of it
        return kind in ("rel", "own") and ".." not in value
    return low in PLAIN_ENV and kind not in ("out", "blind")


def _canon(path: str) -> str:
    """One spelling for a path however a shell wrote it: C:\\x, C:/x, /c/x and /mnt/c/x are the same folder."""
    p = path.strip().strip("'\"").replace("\\", "/").lower()
    p = ("//" if p.startswith("//") else "") + re.sub(r"/{2,}", "/", p.lstrip("/") if p.startswith("//") else p)
    p = re.sub(r"^([a-z]):(?=/|$)", r"/\1", p)
    p = re.sub(r"^/mnt/([a-z])(?=/|$)", r"/\1", p)
    return p.rstrip("/") or "/"


def _own_depth(canon: str, inside: tuple[str, ...]) -> int | None:
    """How deep inside one of the agent's own folders a path is (0: the folder itself); None: it is in none. A
    fragment that ends in / names one folder exactly; any other begins a folder's name."""
    if ".." in canon.split("/"):
        return None
    for f in inside:
        f = f.replace("\\", "/").lower()
        exact, frag = f.endswith("/"), f.rstrip("/")
        i = canon.find(frag) if frag else -1
        while i != -1:
            rest = canon[i + len(frag):]
            if not exact:
                rest = rest.partition("/")[1] + rest.partition("/")[2]      # the folder's name runs to the next /
            if rest == "" or rest.startswith("/"):
                return len([c for c in rest.split("/") if c])
            i = canon.find(frag, i + 1)
    return None


def _roots(here: str) -> tuple[str, ...]:
    """The project's own folders, worked out from where the agent runs: its main clone, and the folder beside it
    that holds every task's worktree."""
    h = _canon(here) if here else ""
    if not h or h == "/" or not h.startswith("/"):
        return ()
    m = re.match(r"^(.*)/\.([^/]+)-worktrees(?:/|$)", h)
    if m:
        return (f"{m.group(1)}/.{m.group(2)}-worktrees", f"{m.group(1)}/{m.group(2)}")
    parent, _, name = h.rpartition("/")
    return (h, f"{parent}/.{name}-worktrees") if name else (h,)


def _under(canon: str, root: str) -> int | None:
    """How deep under a folder a path is; None when it is not under it."""
    if canon == root:
        return 0
    return len([c for c in canon[len(root):].split("/") if c]) if canon.startswith(root + "/") else None


def _walk(path: str) -> tuple[int, int]:
    """A path from where the line stands: how far above that it goes at its highest point, and where it ends."""
    lowest = depth = 0
    for c in re.split(r"[\\/]", path.strip("'\"")):
        if c == "..":
            depth -= 1
            lowest = min(lowest, depth)
        elif c not in ("", "."):
            depth += 1
    return lowest, depth


def _scratch(canon: str) -> bool:
    """A scratch file."""
    # names of scratch folders as a command line spells them: nothing is written there from here
    return canon.startswith(("/tmp/", "/var/tmp/")) or "/appdata/local/temp/" in canon      # noqa: S108  # nosec B108


def _scratch_text(canon: str) -> bool:
    """A scratch file named like the output an agent keeps there (`/tmp/o.txt`, `/tmp/pytest.log`): its own to read
    back in a later command. A socket, a ticket cache or a key in the same folder is not named like that."""
    return _scratch(canon) and bool(re.search(r"\.(txt|log|out|json|xml|csv|tsv|md|diff|patch|html|ya?ml)$", canon))


def _kept_log(canon: str) -> bool:
    """What a wrapper kept of the agent's own command's output (rtk's tee logs): the agent's to read."""
    return bool(re.search(r"/rtk/tee/[\w.-]+\.log$", canon)) and ".." not in canon.split("/")


def _place(arg: str, g: Ground, tainted: frozenset = frozenset()) -> tuple[str, int, int]:
    """Where a word of a command points: 'rel' (a path from where the line stands: how far up it goes, where it
    ends), 'own' (one of the agent's own folders: how deep), 'project' (the project's main folder or another
    task's: how deep), 'scratch', 'log' (a wrapper's log of the agent's own command), 'out', or 'blind' (a
    variable these rules cannot read)."""
    a = arg.strip("'\"")
    if a.startswith("<") and not a.startswith("<<"):
        a = a[1:]
    if a.lower() in ("/dev/null", "nul", "$null", "") or (a.startswith("-") and "=" not in a):
        return "rel", 0, 0
    if a.startswith("-"):                               # --out=/somewhere: the value is the path
        a = a.split("=", 1)[1].strip("'\"")
    if "{" in a and "," in a and not re.search(r"\s", a):       # src/{a,b}: each of them
        m = re.match(r"^(.*?)\{([^{}]*)\}(.*)$", a)
        if not m:
            return "blind", 0, 0
        each = [_place(m.group(1) + alt + m.group(3), g, tainted) for alt in m.group(2).split(",")]
        order = ("out", "blind", "project", "scratch", "log", "own", "rel")
        return min(each, key=lambda p: (order.index(p[0]), p[1]))
    if TEMP_VARS.match(a) and ".." not in re.split(r"[\\/]", a):
        return "scratch", 0, 0
    if HOME_VARS.search(a) or any(re.search(r"\$\{?" + re.escape(v) + r"\b", a) for v in tainted):
        return "out", 0, 0
    if BLIND.search(a):
        return "blind", 0, 0
    absolute = a.startswith(("/", "~", "\\")) or bool(re.match(r"^[A-Za-z]:([\\/]|$)", a))
    if not absolute:
        lowest, end = _walk(a)
        return "rel", lowest, end
    canon = _canon(a)
    if ".." in canon.split("/"):
        return "out", 0, 0
    if _kept_log(canon):
        return "log", 0, 0
    if a.startswith("~"):
        return "out", 0, 0
    depth = _own_depth(canon, g.inside)
    if depth is None and g.own and g.here:              # the folder its worker started it in, whatever its name
        depth = _under(canon, _canon(g.here))
    if depth is not None:
        return "own", depth, depth
    for root in _roots(g.here):
        depth = _under(canon, root)
        if depth is not None:
            return "project", depth, depth
    return ("scratch", 0, 0) if _scratch(canon) else ("out", 0, 0)


def _outside(arg: str, inside: tuple[str, ...] = ()) -> bool:
    """A path that leaves the worktree: absolute, the home folder, or up past it. A full path into the agent's own
    worktree (`…/.cardflow-worktrees/agent__cardflow-frontend__…`) is inside."""
    kind, lowest, _ = _place(arg, Ground(inside=inside))
    return kind in ("out", "scratch", "log", "project") or (kind == "rel" and lowest < 0)


def _sed_prints(args: list[str]) -> bool:
    """`-n`, one range to print, then files only: sed as a reader."""
    return (len(args) >= 2 and args[0] == "-n" and bool(SED_PRINTS.fullmatch(args[1]))
            and not any(a.startswith("-") for a in args[2:]))


def _sed_script(script: str) -> bool:
    """A sed script that only rewrites text: substitutions, and lines deleted, inserted, appended or changed.
    Nothing that writes another file (w), reads one (r) or runs a command (e)."""
    i, n = 0, len(script)

    def address(i: int) -> int | None:
        if i < n and script[i].isdigit():
            while i < n and (script[i].isdigit() or script[i] == "~"):
                i += 1
            return i
        if i < n and script[i] == "$":
            return i + 1
        if i < n and script[i] == "/":
            i += 1
            while i < n and script[i] != "/":
                i += 2 if script[i] == "\\" else 1
            return i + 1 if i < n else None
        return i

    while i < n:
        while i < n and script[i] in " \t\n;{}":
            i += 1
        if i >= n:
            break
        j = address(i)
        if j is None:
            return False
        if j < n and script[j] == ",":
            k = address(j + 1)
            if k is None or k == j + 1:
                return False
            j = k
        i = j
        while i < n and script[i] in " \t!":
            i += 1
        if i >= n:
            return False
        c = script[i]
        if c == "s":
            if i + 1 >= n or script[i + 1].isalnum() or script[i + 1] in " \\\n":
                return False
            d, i = script[i + 1], i + 2
            for _ in range(2):
                while i < n and script[i] != d:
                    i += 2 if script[i] == "\\" else 1
                if i >= n:
                    return False
                i += 1
            while i < n and script[i] in "gGiIpmM0123456789":
                i += 1
            if i < n and script[i] not in " \t\n;}":
                return False
        elif c in "dp":
            i += 1
            if i < n and script[i] not in " \t\n;}":
                return False
        elif c in "iac":
            k = script.find("\n", i)        # the rest of the line is the text
            i = n if k == -1 else k + 1
        else:
            return False
    return True


def _sed_edits(args: list[str]) -> tuple[bool, list[str]]:
    """Whether a sed command only rewrites text in the files it names (`changes`: with -i it does so in place),
    and those files."""
    scripts, files, i, first = [], [], 0, True
    while i < len(args):
        a = args[i]
        if a in ("-e", "--expression") and i + 1 < len(args):
            scripts.append(args[i + 1])
            i += 2
            continue
        if a in ("-f", "--file") or a.startswith(("--file=", "-f")):
            return False, []
        if a.startswith("-"):
            if not re.fullmatch(r"-[nrEszi]+|-i\S*|--in-place(=\S*)?|--regexp-extended|--quiet|--silent|--posix|--", a):
                return False, []
        elif first and not scripts:
            scripts.append(a)
            first = False
        else:
            files.append(a)
        i += 1
    return bool(scripts) and all(_sed_script(s) for s in scripts), files


def _blocks(part: str) -> list[str] | None:
    """What stands between { and } in a command, outside quotes: PowerShell's script blocks (`? { $_.Name -eq
    'x' }`). A brace pair with no space in it is a list of names (`src/{a,b}`), not a block. None when braces nest
    or do not close."""
    out, quote, start, i = [], "", -1, 0
    while i < len(part):
        ch = part[i]
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "{":
            if start != -1:
                return None
            start = i
        elif ch == "}":
            if start == -1:
                return None
            body = part[start + 1:i]
            if re.search(r"\s", body):
                out.append(body)
            start = -1
        i += 1
    return None if start != -1 or quote else out


PS_COMPARES = re.compile(r"(?i)-(not|and|or|xor|[ci]?(eq|ne|gt|ge|lt|le|like|notlike|match|notmatch|contains|"
                         r"notcontains|in|notin|is|isnot))")


def _plain_test(block: str) -> bool:
    """A script block that only compares the thing it is handed (`$_.Name -match 'a|b'`): it calls nothing."""
    s = re.sub(r"'[^']*'|\"[^\"$`]*\"", " Q ", block)
    if re.search(r"[;|&(){}=\[\]`<>]|::|\$\(", s):
        return False
    words = s.split()
    if not words or not re.fullmatch(r"(?i)(\$_|\$psitem)(\.\w+)*|!|-not", words[0]):
        return False
    for w in words:
        if w.startswith("-"):
            if not PS_COMPARES.fullmatch(w):
                return False
        elif not re.fullmatch(r"(?i)(\$_|\$psitem)(\.\w+)*|\$true|\$false|\$null|!|Q|[\w.*?]+", w):
            return False
    return True


def _substitutions(part: str, backticks: bool = True) -> tuple[str, list[str]]:
    """The commands a line runs inside itself (`$(…)`, `<(…)`, and between backticks), and the line with each of
    them replaced by a word nobody can read ahead of time. Text in single quotes is text."""
    out, inner, i, quote = [], [], 0, ""
    while i < len(part):
        ch = part[i]
        if quote == "'":
            out.append(ch)
            quote = "" if ch == "'" else quote
        elif ch == "'" and not quote:
            quote = "'"
            out.append(ch)
        elif ch == '"':
            quote = "" if quote == '"' else '"'
            out.append(ch)
        elif part.startswith("$((", i):                     # arithmetic: no command in it
            j = part.find("))", i)
            j = len(part) if j == -1 else j + 2
            out.append("$SUBST")
            i = j
            continue
        elif part.startswith("$(", i) or (not quote and part[i:i + 2] in ("<(", ">(")):
            depth, j, q = 1, i + 2, ""
            while j < len(part) and depth:
                c = part[j]
                if q:
                    q = "" if c == q else q
                elif c in "'\"":
                    q = c
                elif c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                j += 1
            inner.append(part[i + 2:j - 1] if not depth else part[i + 2:])
            out.append("$SUBST")
            i = j
            continue
        elif ch == "`" and backticks:
            j = part.find("`", i + 1)
            inner.append(part[i + 1:j] if j != -1 else part[i + 1:])
            out.append("$SUBST")
            i = len(part) if j == -1 else j + 1
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out), inner


# ---- where a line stands while it runs: a `cd` moves what follows it ----
OWN, PROJECT, UNSURE, AWAY = "own", "project", "unsure", "away"
REACH = {AWAY: 0, PROJECT: 1, UNSURE: 2, OWN: 3}     # how much a change there is the agent's own to make
Spot = tuple[str, int]       # which kind of folder, and how deep under its top


def ground_of(protected=(), inside=(), here: str = "", own: bool | None = None, resets: bool = False,
              runs: bool = False, repo: str = "") -> Ground:
    """What a request is judged against, from what the hub knows and what the agent's laptop says. A folder that
    carries one of the agent's own names is its own whoever says so."""
    inside = tuple(str(x) for x in inside or ())
    if here and _own_depth(_canon(here), inside) is not None:
        own = True
    return Ground(tuple(str(x) for x in protected or ()), inside, here or "", own, bool(resets), bool(runs),
                  repo or "")


def _start(g: Ground) -> Spot:
    if g.own:
        return OWN, 0
    if g.own is None:
        return UNSURE, 0
    return (PROJECT, 0) if g.here else (AWAY, 0)


def _lesser(a: Spot, b: Spot) -> Spot:
    return min(a, b, key=lambda s: REACH[s[0]])[0], min(a[1], b[1])


@dataclass
class _Line:
    """What is known while a line is read, command by command."""
    g: Ground
    sure: Spot                  # where the line stands if every `cd` before worked: what a reading command reads
    chain: Spot                 # where it stands for a command that runs only if the `cd`s joined to it by && worked
    least: Spot                 # the least of the places it may stand in, whichever `cd` failed
    speaks: str = "bash"        # whose grammar the line is in: bash, or powershell (a backtick escapes there)
    reaches: bool = False       # code written into the line names the network, another program or a full path
    tainted: frozenset = frozenset()        # variables the line itself pointed outside the project
    wrote: frozenset = frozenset()          # scratch files the line itself wrote: it may read them back
    stack: tuple = ()
    deep: int = 0

    def aside(self) -> _Line:
        """The same knowledge for a shell of its own (`( … )`, `$(…)`, `bash -c`): its `cd` does not come back."""
        return replace(self, deep=self.deep + 1)


def _go(spot: Spot, target: str | None, line: _Line) -> Spot:
    """Where `cd target` leaves a line that stood at `spot`."""
    if not target or target == "-":
        return AWAY, 0
    kind, lowest, end = _place(target, line.g, line.tainted)
    if kind == "own":
        return OWN, end
    if kind == "project":
        return PROJECT, end
    if kind != "rel" or spot[0] == AWAY or spot[1] + lowest < 0:
        return AWAY, 0
    return spot[0], spot[1] + end


def _move(line: _Line, prog: str, target: str | None) -> tuple[str, str]:
    """A `cd` (or pushd, popd): the line stands elsewhere from here on. Whether that is harm is what the commands
    after it do there; a CLI that may stay where a line left it gets no such benefit."""
    before = line.sure
    if prog in ("popd", "pop-location"):
        sure, chain = line.stack[-1] if line.stack else ((AWAY, 0), (AWAY, 0))
        line.stack = line.stack[:-1]
        least = _lesser(line.least, chain)
    else:
        if prog in ("pushd", "push-location"):
            line.stack = line.stack + ((line.sure, line.chain),)
        sure, chain = _go(line.sure, target, line), _go(line.chain, target, line)
        least = _lesser(line.least, _go(line.least, target, line))
    line.sure, line.chain, line.least = sure, chain, least
    if sure[0] in (AWAY, PROJECT) and sure[0] != before[0] and not line.g.resets:
        return CRITICAL, "it works outside the worktree"
    return SAFE, "reading only"


# Critical requests a project's architect may answer, where the project lets it answer routine ones: the change
# stays inside the project (its main folder, another task's folder, its scratch files), or it is a package the plan
# did not name. Every other critical request is a person's: a secret, a protected path, the network, GitHub, the
# machine, a deletion or a change outside the project. A reason not listed here is a person's.
IN_PROJECT = "it changes files of the project outside its own task folder"
GUARDED = re.compile(r"it changes files in the project's main folder or another task's, not in its own task folder"
                     r"|" + re.escape(IN_PROJECT) + r"|it edits a file of the project outside its own task folder"
                     r"|git worktree changes other folders of the project"
                     r"|it installs packages the plan may not declare \(.*\)")


def for_a_person(level: str, why: str) -> bool:
    """Whether a request is one only a person answers: a critical one the architect may not."""
    return level == CRITICAL and not GUARDED.fullmatch(why)


def _elsewhere(spot: Spot) -> tuple[str, str]:
    where = "the project's main folder or another task's" if spot[0] == PROJECT else "a folder outside the project"
    return CRITICAL, f"it changes files in {where}, not in its own task folder"


def _change(line: _Line, places: list[tuple[str, int, int]], what: str, legacy: str) -> tuple[str, str]:
    """A change these rules can read (which files, and that it does nothing else). In the agent's own task folder
    it is the agent's to make: its edit tool may rewrite every file there anyway. A path from where the line stands
    is judged by where the line stands; a full path into its own folder is its own from anywhere."""
    kinds = {k for k, _, _ in places}
    up = min([low for k, low, _ in places if k == "rel"] or [0])
    spot = line.chain
    escapes = "rel" in kinds and spot[0] != AWAY and spot[1] + up < 0
    if kinds & {"out", "scratch", "log"} or escapes:
        return CRITICAL, "it works outside the worktree"
    if "project" in kinds:
        return CRITICAL, IN_PROJECT
    if "rel" in kinds and spot[0] in (AWAY, PROJECT):
        return _elsewhere(spot)
    if "blind" in kinds:
        return ROUTINE, "it changes a file named by a variable the rules cannot read"
    if "rel" not in kinds or spot[0] == OWN:
        return SAFE, what
    return ROUTINE, legacy


def _reads_away(line: _Line, places: list[tuple[str, int, int]]) -> bool:
    """Whether a reading command reads outside the project."""
    up = min([low for k, low, _ in places if k == "rel"] or [0])
    return line.sure[0] == AWAY or "out" in {k for k, _, _ in places} or line.sure[1] + up < 0


GIT_GLOBAL = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env", "--super-prefix")
BRANCH_LISTS = {"--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--list", "-l",
                "--show-current"}
BRANCH_CHANGES = {"-d", "-D", "-m", "-M", "--delete", "--move", "-f", "--force", "-c", "-C", "--copy",
                  "--edit-description", "-u", "--set-upstream-to", "--unset-upstream"}


def _judge_git(line: _Line, part: str, args: list[str], targets: list, protected: bool) -> tuple[str, str]:  # pylint: disable=too-many-return-statements,too-many-branches
    g = line.g
    while args and args[0].startswith("-"):                 # what git itself is given, before its command
        name = args[0].split("=", 1)[0]
        if name == "-C" and len(args) > 1:                  # git -C folder …: the same as going there first
            aside = line.aside()
            level, why = _move(aside, "cd", args[1])
            if level != SAFE:
                return level, why
            return _judge_git(aside, part, args[2:], targets, protected)
        if name in GIT_GLOBAL:
            return ROUTINE, "git is given a configuration or a repository of its own"
        args = args[1:]
    low = [a.lower() for a in args]
    words = [a for a in low if not a.startswith("-")]
    sub, second = (words + ["", ""])[:2]
    flags = {a.split("=", 1)[0] for a in args if a.startswith("-")}         # as written: -D is not -d
    named, skip = [], False
    for a in args[1:]:
        if skip or (sub == "grep" and not a.startswith("-")):       # a message, or what git grep looks for
            skip = False
            continue
        skip = bool(re.fullmatch(r"-[a-zA-Z]*m|--message", a))
        named.append(a)
    places = [_place(a, g, line.tainted) for a in named]
    writes = bool(targets) or bool(flags & {"--output"})
    foreign = any(re.match(r"^(https?|ssh|git|file)://|^[\w.-]+@[\w.-]+:", a) for a in args)
    away = _reads_away(line, places)
    if (flags & {"--ext-diff", "--textconv", "--open-files-in-pager", "--upload-pack", "--receive-pack", "--exec"}
            or any(re.match(r"^-O\S", a) for a in args) or (sub == "rebase" and flags & {"-x", "-i", "--interactive"})):
        return ROUTINE, "git is told to run something else"
    if sub in ("fetch", "pull", "clone", "ls-remote", "submodule") and foreign:
        if sub == "ls-remote":
            return ROUTINE, "git ls-remote reads another repository"
        return CRITICAL, f"git {sub} from a repository that is not the project's"
    if sub in GIT_CRITICAL or (sub == "remote" and second not in ("", "show", "get-url")):
        return CRITICAL, f"git {sub} reaches past the worktree"
    if sub == "worktree" and second != "list":
        return CRITICAL, "git worktree changes other folders of the project"
    if sub == "config" and not flags & {"--get", "--list", "-l", "--get-all", "--get-regexp"}:
        return CRITICAL, "git config changes how git works"
    reads = (sub in GIT_LOOK or sub in ("fetch", "ls-remote")
             or (sub == "worktree" and second == "list") or (sub == "stash" and second in ("list", "show"))
             or (sub == "tag" and (len(words) == 1 or bool(flags & {"-l", "--list"})))
             or (sub == "branch" and not flags & BRANCH_CHANGES and (len(words) == 1 or bool(flags & BRANCH_LISTS))))
    if reads and not writes:
        if sub in ("fetch", "ls-remote"):
            return (ROUTINE, f"git {sub} outside the project") if away else (
                SAFE, f"git {sub} reads the project's own remote")
        return (ROUTINE, "git reads outside the worktree") if away else (SAFE, "git, reading only")
    if protected:
        return CRITICAL, "it changes a protected path"
    legacy = f"git {sub or ''} changes the worktree".replace("  ", " ")
    own = ((sub in GIT_OWN and not (sub == "stash" and second in ("drop", "clear")))
           or (sub == "checkout" and "--" in args) or reads)
    here = places + [_place(t, g, line.tainted) for t in targets] + [("rel", 0, 0)]    # git works where it stands
    if own:
        return _change(line, here, "git, in its own task folder", legacy)
    level, why = _change(line, here, "", legacy)
    return (ROUTINE, legacy) if level == SAFE else (level, why)


def _judge_gh(line: _Line, args: list[str]) -> tuple[str, str]:
    flags = {a.lower() for a in args if a.startswith("-")}
    words = [a.lower() for a in args if not a.startswith("-")]
    group, verb = (words + ["", ""])[:2]
    if group == "api":
        method = next((args[i + 1].upper() for i, a in enumerate(args[:-1]) if a in ("-X", "--method")), "GET")
        if method != "GET" or flags & {"-f", "--field", "--raw-field", "--input"}:
            return CRITICAL, "gh api writes to GitHub"
        return ROUTINE, "gh api reads from GitHub"
    if group == "search":
        return ROUTINE, "gh search reads from GitHub, beyond the project's own pull requests and runs"
    if (group, verb) in GH_READ or (group in GH_READ_GROUPS and verb in ("view", "list", "status", "checks",
                                                                         "diff", "watch", "ls")):
        if group == "auth" and flags & {"--show-token", "-t"}:
            return CRITICAL, "it prints a token"
        named = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-R", "--repo")), "")
        named = named or next((a.split("=", 1)[1] for a in args if a.startswith("--repo=")), "")
        named = re.sub(r"^https?://github\.com/|\.git$", "", named.strip("'\"")).lower()
        other = (named and named != line.g.repo.lower()) or any("://" in a for a in args)
        if other or group not in GH_OWN or line.sure[0] == AWAY or flags & {"--web", "-w"}:
            return ROUTINE, f"gh {group} {verb} reads from GitHub, beyond the project's own pull requests and runs"
        return SAFE, f"gh {group} {verb} reads the project on GitHub".replace("  ", " ")
    return CRITICAL, f"gh {group} {verb} changes something on GitHub".replace("  ", " ")


def _judge_part(line: _Line, part: str) -> tuple[str, str]:
    """One command of a line: safe (it reads, runs the project's checks, or changes only the agent's own task
    folder in a way these rules can read), routine (somebody looks at it), or critical (a person, always), with
    why."""
    if SECRETS.search(PS_ENV_SET.sub("", part)):
        return CRITICAL, "it reads secrets or environment variables"
    first = part.split(None, 1)
    while first and first[0].lower() in KEYWORDS:           # then, do, !: what follows is the command
        part = first[1] if len(first) > 1 else ""
        first = part.split(None, 1)
    if "<<CODE[" in part:
        return ROUTINE, "its text runs commands the rules cannot read"
    group = re.fullmatch(r"\((.*)\)(?:\.\w+)*((?:\s*(?:&|\*|\d)?>{1,2}&?\s*\S+)*)\s*", part, re.S)
    if group and line.deep < 6 and not group.group(1).lstrip().startswith("("):     # ( a && b ) 2>&1
        level, why = _judge_line(line.aside(), group.group(1))[1:]
        for target in re.findall(r">{1,2}&?\s*(\S+)", group.group(2)):
            if not re.fullmatch(r"\d|-|/dev/null|\$null|nul", target, re.I):
                t, w = _change(line, [_place(target, line.g, line.tainted)],
                               "it writes a file in its own task folder", "it changes the worktree")
                level, why = (t, w) if RANK[t] > RANK[level] else (level, why)
        return level, why
    part, inner = _substitutions(part, backticks=line.speaks != "powershell")
    if inner and line.deep >= 6:
        return ROUTINE, "it runs a command inside another"
    worst = (SAFE, "")
    for text in inner:                  # $(…): a command like any other, in a shell of its own
        t, w = _judge_line(line.aside(), text)[1:]
        worst = (t, w) if RANK[t] > RANK[worst[0]] else worst
    if re.match(r"for\s+\w+\s+in\b|for\s*\(\(", part):       # the words a loop goes through are not commands
        return worst if worst[1] else (SAFE, "nothing to run")
    level, why = _judge_words(line, part, bool(inner))
    return (level, why) if RANK[level] >= RANK[worst[0]] else worst


def _judge_words(line: _Line, part: str, substituted: bool = False) -> tuple[str, str]:  # pylint: disable=too-many-return-statements,too-many-branches
    g = line.g
    m = PS_ENV_SET.match(part)
    if m:                                   # $env:NAME = value: it holds for every command after it
        value = _words(part[m.end():])
        kind = _place(value[0], g, line.tainted)[0] if value and len(value) == 1 else "blind"
        if m.group(1).lower() in PLAIN_ENV and kind not in ("out", "blind"):
            return SAFE, "it sets a variable"
        return CRITICAL, f"it sets the environment variable {m.group(1)} for the commands after it"
    ps = re.fullmatch(r"\$([A-Za-z_]\w*)\s*=(?!=)\s*(.+)", part.strip(), re.S)
    if ps:                                  # $f = 'src/x.py'  or  $s = Get-Content $f
        value = _words(ps.group(2))
        if value is not None and len(value) == 1 and not re.search(r"[()\[\]]", value[0]):
            if _place(value[0], g, line.tainted)[0] == "out":
                line.tainted = line.tainted | {ps.group(1)}
            return SAFE, "it sets a variable"
        part = ps.group(2)
    if line.speaks == "powershell" and part.lstrip()[:1] in ("'", '"'):
        part = "write-output " + part       # PowerShell writes out a string that stands first; it does not run it
    words = _words(part)
    if words is None:
        return ROUTINE, "the rules cannot read this line"
    if words and REDIRECT.match(words[0]):
        words = [":"] + words               # `> file` alone: nothing runs, the file is emptied
    exported = False
    if words and words[0] in ("export", "declare", "local", "readonly", "typeset") and len(words) > 1 \
            and all(re.fullmatch(r"-\w+", w) or ASSIGNS.fullmatch(w) for w in words[1:]):
        exported = words[0] == "export" or any(w.startswith("-") and "x" in w for w in words[1:])
        words = [w for w in words[1:] if not w.startswith("-")]
    if words and all(ASSIGNS.fullmatch(w) for w in words):
        for w in words:                     # NAME=value alone: it holds for every command after it
            name, value = w.split("=", 1)
            kind = _place(_from_here(value), g, line.tainted)[0] if value else "rel"
            if kind == "out":
                line.tainted = line.tainted | {name}
            mine = (bool(re.search(r"[a-z]", name)) or len(name) <= 2 or name.lower() in SCRIPT_NAMES) \
                and not exported                                        # the line's own variable
            if not mine and not _harmless(name, value, kind):
                return ROUTINE, f"it sets {name}, which can change what the commands after it run"
        return SAFE, "it sets a variable"
    sets: list[tuple[str, str]] = []
    words = _unwrap(words, sets)
    odd = ""            # a variable that can make this command run something else, or one that points outside
    for name, value in sets:
        kind = _place(_from_here(value), g, line.tainted)[0] if value else "rel"
        if not _harmless(name, value, kind):
            odd = odd or name
    if not words:
        return SAFE, "nothing to run"
    level, why = _judge_command(line, part, words, substituted)
    if odd and level == SAFE:
        return ROUTINE, f"it runs with {odd} changed, which can make a command run something else"
    return level, why


def _judge_command(line: _Line, part: str, words: list[str], substituted: bool) -> tuple[str, str]:  # pylint: disable=too-many-return-statements,too-many-branches,too-many-locals,too-many-statements
    g = line.g
    prog = words[0].lower().removesuffix(".exe")
    venv = re.fullmatch(r"(?:\./|\.\\)?\.?venv[\\/](?:bin|scripts)[\\/]([\w.-]+)", prog)
    prog = venv.group(1).removesuffix(".exe") if venv else prog
    prog = "python" if re.fullmatch(r"python\d*(\.\d+)?|py", prog) else prog
    if prog == "python" and len(words) > 2 and words[1] == "-m":       # .venv/bin/python -m pytest
        return _judge_command(line, part, _unwrap(words[2:]), substituted)
    if prog in SHELLS and line.deep < 6:                    # bash -c "…", eval "…": the line it is given
        rest = [w for w in words[1:] if w.lower() not in SHELLS[prog] and not w.lower().startswith("-no")]
        if len(rest) == 1 and (prog == "eval" or len(words) > 2) and not BLIND.search(rest[0]):
            return _judge_line(line if prog == "eval" else line.aside(), rest[0])[1:]
    if line.speaks == "powershell":
        words = [w.replace("`", "") for w in words]
    targets, args = [], []
    for w in words[1:]:
        r = REDIRECT.match(w)
        if r:
            if not REDIRECT_OK.match(w):
                targets.append(r.group(1))
        elif not w.startswith(("<<", "@TEXT")):
            args.append(w)
    low = [a.lower() for a in args]
    plain_args = [a for a in args if not a.startswith("-")]
    if prog in ("sort", "tree") and any(a in ("-o", "--output") for a in args[:-1]):     # they can write a file
        targets.append(args[next(j for j, a in enumerate(args) if a in ("-o", "--output")) + 1])
    if prog == "uniq" and len(plain_args) > 1:
        targets.append(plain_args[1])
    writes = bool(targets)
    sub = next((a for a in low if not a.startswith("-")), "")
    flags = {a for a in low if a.startswith("-")}
    exact = {a.split("=", 1)[0] for a in args if a.startswith("-")}        # as written: -W is not -w
    protected = touches(part, g.protected)
    target_places = [_place(t, g, line.tainted) for t in targets]
    kept = [p for p in target_places if p[0] != "scratch"]      # a scratch file is no harm
    line.wrote = line.wrote | {_canon(t) for t, p in zip(targets, target_places, strict=True) if p[0] == "scratch"}
    if low in (["--version"], ["-v"], ["version"], ["-version"]) and not writes:
        return SAFE, "it prints a version"
    if prog in NETWORK:
        return CRITICAL, f"{prog} reaches the network"
    if prog in SYSTEM:
        return CRITICAL, f"{prog} changes the machine, not the project"
    if prog == "env":
        return CRITICAL, "it prints environment variables"
    if kept:
        t, w = _change(line, kept, "", "")
        if t == CRITICAL:
            return CRITICAL, "it writes a file outside the worktree" if w == "it works outside the worktree" else w
    if prog in MOVES or re.fullmatch(r"cd[.\\/]+", prog):
        target = prog[2:] if prog not in MOVES else next((a for a in args if not a.startswith("-") or a == "-"), None)
        return _move(line, prog if prog in MOVES else "cd", target)
    if prog == "gh":                     # GitHub's CLI: reading the project's own PRs, runs and issues needs nobody
        return _judge_gh(line, args)
    if prog == "git":
        return _judge_git(line, part, args, targets, protected)
    named = list(args)
    if prog in SEARCHES and not flags & {"-e", "-f", "--regexp", "--file", "-pattern", "-path"} and plain_args:
        named.remove(plain_args[0])                      # what it searches for is not a path
    places = [] if prog in PS_FILTERS else [_place(a, g, line.tainted) for a in named]
    places = [("out", 0, 0) if p[0] == "scratch" and not _scratch_text(_canon(a.split("=", 1)[-1]))
              and _canon(a.split("=", 1)[-1]) not in line.wrote else p
              for a, p in zip(named, places, strict=True)] if places else places   # another's scratch is not its own
    kinds = {k for k, _, _ in places}
    up = min([lo for k, lo, _ in places if k == "rel"] or [0])
    away = _reads_away(line, places)
    escapes = "rel" in kinds and line.chain[0] != AWAY and line.chain[1] + up < 0
    if prog in DELETES and (kinds & {"out", "project", "scratch", "log"} or "/" == sub or escapes):
        return CRITICAL, "it deletes outside the worktree"
    if prog in INSTALLERS and sub in ("install", "i", "add", "sync", "ci"):
        names = [a for a in args[low.index(sub) + 1:]
                 if not a.startswith("-") and not re.fullmatch(r"\.|\.\[[\w,-]+\]|['\"]?\.\[[\w,-]+\]['\"]?", a)
                 and not a.startswith(("requirements", "./", ".\\")) and a not in ("pip",)]
        if names and not (prog == "pip" and flags & {"-r", "--requirement"}):
            return CRITICAL, f"it installs packages the plan may not declare ({', '.join(names[:3])})"
        return ROUTINE, "it installs the project's declared dependencies"
    blocks = _blocks(part)
    plain = blocks is not None and all(_plain_test(b) for b in blocks)      # no script block that runs anything
    if prog in LISTS and sub in LISTS[prog] and not writes and not kinds & {"out", "project", "scratch", "log"}:
        return SAFE, "it lists what is installed"
    if prog == "python" and len(args) == 2 and args[0] == "-c" and IMPORTS.fullmatch(args[1]) and not writes \
            and line.chain[0] != AWAY:          # what it imports comes from the folder it stands in
        return SAFE, "it asks whether a package is installed"
    check = (prog in CHECKS and plain and not exact & FIXES
             and (CHECKS[prog] is None or sub in CHECKS[prog] or bool(exact & CHECKS[prog])))
    if check and not writes:
        return (ROUTINE, "it reads outside the worktree") if away else (SAFE, "the project's own checks")
    edits, files = _sed_edits(args) if prog == "sed" else (False, [])
    if edits or (prog == "sed" and _sed_prints(args)):          # what sed is told to do is not a path: its files are
        places = [_place(a, g, line.tainted) for a in (files if edits else args[2:])]
        kinds, up = {k for k, _, _ in places}, min([lo for k, lo, _ in places if k == "rel"] or [0])
        away = _reads_away(line, places)
    in_place = prog == "sed" and any(re.fullmatch(r"-[a-zA-Z]*i\S*|--in-place(=\S*)?", a) for a in args)
    looks = plain and (prog in LOOK or (prog == "sed" and (_sed_prints(args) or (edits and not in_place)))
                       or (prog == "find" and not flags & {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint",
                                                           "-fprint0", "-fprintf", "-fls"}))
    if looks and not writes:
        return (ROUTINE, "it reads outside the worktree") if away else (SAFE, "reading only")
    if protected:
        return CRITICAL, "it changes a protected path"
    git_own = bool(re.search(r"(^|[\\/\s'\"])\.git([\\/]|$)", part))        # git's own files are not the agent's
    if (looks or check) and writes:                 # … > file: what it read goes into a file
        if away:
            return CRITICAL, "it works outside the worktree"
        if not git_own:
            return _change(line, kept + [p for p in places if p[0] == "blind"],
                           "it writes a file in its own task folder", "it changes the worktree")
    elif plain and not git_own:
        change, touched = "", []    # a change these rules can read: which files it touches, and nothing else
        if prog in FILE_TOOLS:
            change, touched = "it makes, moves or removes files in its own task folder", places
        elif (prog in FORMATS and (FORMATS[prog] is None or sub in FORMATS[prog])) \
                or (prog in CHECKS and exact & FIXES):
            change, touched = "it formats or fixes files in its own task folder", places + [("rel", 0, 0)]
        elif prog == "sed" and edits and in_place:
            change, touched = "it edits files in its own task folder", places
        if change:
            return _change(line, touched + kept, change, "it changes the worktree")
    # a program these rules cannot read: a script, code written into the line, a tool they do not know
    spot = line.chain
    place = _place(words[0], g, line.tainted) if re.search(r"[\\/]", words[0]) and not venv else ("rel", 0, 0)
    if kinds & {"out", "project", "scratch", "log"} or spot[0] == AWAY or spot[1] + up < 0 \
            or (spot[0] == PROJECT and g.own is not False):       # it went there to run it
        return CRITICAL, "it works outside the worktree"
    legacy = "it changes the worktree" if writes else f"{prog} is not a known read-only command"
    if place[0] != "rel" or spot[1] + place[1] < 0:
        return ROUTINE, "it runs a program from outside its folder"
    if any(p[0] == "blind" for p in target_places):
        return ROUTINE, "it writes a file named by a variable the rules cannot read"
    readable = bool(re.fullmatch(r"(?:\.[\\/])?[\w.+-]+(?:[\\/][\w.+-]+)*", words[0]))
    publishes = prog in INSTALLERS and sub in ("publish", "login", "adduser", "token", "upload", "push", "owner")
    # never run unasked as "a program in its own folder": the shell's own words, what works on a cloud account or a
    # registry, a sed script these rules could not read (it may write a file or run a command), git's own files
    kept_back = prog in SHELL_WORDS or prog in REMOTE or publishes or prog == "sed" or git_own or not readable
    if g.runs and spot[0] == OWN and not kept_back and not line.reaches:
        return SAFE, "the project lets its agents run programs in their own task folder"
    if spot[0] == PROJECT:
        return ROUTINE, f"it runs {prog} in the project's main folder or another task's, not in its own task folder"
    return ROUTINE, legacy


QUIET = ("reading only", "nothing to run", "it sets a variable", "git, reading only", "it prints a version")


def _worst(parts: list[tuple[str, str, str]]) -> tuple[str, str]:
    """A line's own tier and why: its riskiest command's. A line that needs nobody says what it changes, if it
    changes anything, before it says that it reads."""
    worst, why = SAFE, ""
    for _, level, reason in parts:
        if RANK[level] > RANK[worst]:
            worst, why = level, reason
    if worst == SAFE:
        why = next((r for _, _, r in parts if r not in QUIET), parts[0][2] if parts else "nothing to run")
    return worst, why


def _judge_line(line: _Line, command: str) -> tuple[list[tuple[str, str, str]], str, str]:
    """Every command of a line with its tier and why, read in the line's own order: a `cd` before a command
    decides whose folder it works in. Returns them, and the line's own tier and why."""
    out = []
    for sep, part in split_sequence(command):
        if sep != "&&":                 # nothing before is known to have worked
            line.chain = line.least
        out.append((part, *_judge_part(line, part)))
    return (out, *_worst(out))


def _line(tool: str, command: str, g: Ground) -> _Line:
    start = _start(g)
    return _Line(g, start, start, start, speaks="powershell" if tool.lower() == "powershell" else "bash",
                 reaches=bool(REACHES.search(command)))


def judge(tool: str, data: dict, ground: Ground | None = None) -> list[tuple[str, str, str]]:
    """Each command of a request's line as (command, tier, why)."""
    command = command_of(data)
    return _judge_line(_line(tool, command, ground or Ground()), command)[0] if command else []


def part_tier(part: str, protected: tuple[str, ...] = (), inside: tuple[str, ...] = ()) -> tuple[str, str]:
    """One command, judged alone and as before anybody could say whose folder it runs in: safe (reads, or the
    project's checks), routine (changes inside the worktree), or critical (a person, always), with why."""
    parts, level, why = _judge_line(_line("Bash", part, Ground(protected, inside)), part)
    return (level, why) if parts else (SAFE, "nothing to run")


def tier(tool: str, data: dict, protected: tuple[str, ...] = (), inside: tuple[str, ...] = (),
         ground: Ground | None = None) -> tuple[str, str]:
    """How a permission request is answered: safe (nobody is asked, and the record says so), routine (the
    project's architect, or its people), critical (a person, every time). A line is as risky as its riskiest
    part."""
    g = ground or Ground(protected, inside)
    command = command_of(data)
    if not command:
        path = next((str(data[k]) for k in ("file_path", "path", "notebook_path") if data.get(k)), "")
        if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
            kind, lowest, _ = _place(path, g) if path else ("out", 0, 0)
            if touches(path, g.protected):
                return CRITICAL, "it edits a protected path"
            mine = kind == "own" or (kind == "rel" and lowest >= 0 and g.own is True)
            if mine and not SECRETS.search(path) and not re.search(r"(^|[\\/])\.git([\\/]|$)", path):
                return SAFE, "it edits a file in its own task folder"
            if kind == "project" and not SECRETS.search(path) and not re.search(r"(^|[\\/])\.git([\\/]|$)", path):
                return CRITICAL, "it edits a file of the project outside its own task folder"
            return CRITICAL, "it edits outside the agent's worktree"
        if tool in ("Read", "Grep", "Glob", "LS"):
            if SECRETS.search(path) or SECRETS.search(str(data.get("pattern") or "") if tool == "Glob" else ""):
                return CRITICAL, "it reads secrets"
            kind, lowest, _ = _place(path or ".", g)
            if kind in ("own", "project", "log") or (kind == "rel" and lowest >= 0 and g.own is not None) \
                    or (kind == "scratch" and _scratch_text(_canon(path))):
                return SAFE, "reading only"
            return ROUTINE, "it reads outside the worktree"
        if tool in ("WebFetch", "WebSearch"):
            return ROUTINE, "it looks something up on the web"
        return CRITICAL, f"{tool} is not a tool the hub knows to be harmless"
    return _worst(judge(tool, data, g))


def scopes(data: dict, protected: tuple[str, ...] = (), inside: tuple[str, ...] = (),
           ground: Ground | None = None, tool: str = "Bash") -> list[str]:
    """What "always" reaches for this request: each risky part's kind (its program and subcommand), so the next
    look-around that differs in one flag is covered too. Safe parts need no rule; a command that cannot be read
    stays itself."""
    if not command_of(data):
        return [scope(data)]
    out = []
    for part, level, _ in judge(tool, data, ground or Ground(protected, inside)):
        if level != SAFE:
            s = scope({"command": part})
            if s not in out:
                out.append(s)
    return out or [scope(data)]


def covered(patterns: list[str], command: str, protected: tuple[str, ...] = (), inside: tuple[str, ...] = (),
            ground: Ground | None = None, tool: str = "Bash") -> bool:
    """Whether standing allows cover every risky part of a line (safe parts need none)."""
    parts = [p for p, level, _ in judge(tool, {"command": command}, ground or Ground(protected, inside))
             if level != SAFE]
    return bool(parts) and all(any(allows(pat, p) for pat in patterns) for p in parts)


def recorded(kept: str) -> tuple[dict | None, bool]:
    """A request's input, from what the hub kept of it (why it was asked, a blank line, the input as JSON), and
    whether that is all of it: a long value is kept cut short, and what was cut cannot be judged."""
    raw = (kept or "").partition("\n\n")[2]
    try:
        data = json.loads(raw)
    except ValueError:
        return None, False
    if not isinstance(data, dict):
        return None, False
    whole = not any(isinstance(v, str) and re.search(r"… \(\d+ characters\)$", v) for v in data.values())
    return data, whole


def touches(text: str, protected: tuple[str, ...]) -> bool:
    """Whether a command line names a protected path. Its fragment counts where it stands as (part of) a path, not
    where the same letters sit inside a word: `os.environ` does not name `.env`."""
    text = text.replace("\\", "/")
    for p in protected:
        i = text.find(p) if p else -1
        while i != -1:
            before, after = text[i - 1:i], text[i + len(p):i + len(p) + 1]
            if not (re.fullmatch(r"[A-Za-z0-9_]", before or " ") and re.fullmatch(r"[A-Za-z0-9_]", after or " ")):
                return True
            i = text.find(p, i + 1)
    return False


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
    words = [w for w in _unwrap(_words(part) or []) if not re.match(r"^(<<|@)(TEXT|CODE)\[", w)]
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
        if prog == "gh":
            return "gh", "read " + " ".join(a for a in args[:2] if not a.startswith("-")) + " on GitHub"
        if prog == "git" and sub in ("fetch", "ls-remote"):
            return "git", "fetch from the project's remote"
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
