"""The same behaviour on any machine: Linux, macOS, Windows, a console in an older code page, a program that
prints bytes that are not UTF-8, a prompt longer than the operating system lets a program be started with."""

import ast
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import agentcollab
from agentcollab import worker
from agentcollab.worker import Worker

from .conftest import ADMIN

PACKAGE = Path(agentcollab.__file__).parent
TEXT_FILES = ("NamedTemporaryFile", "TemporaryFile", "SpooledTemporaryFile")


def default_encoding(call: ast.Call) -> str | None:
    """What this call leaves to the machine's default text encoding (cp1252 on Windows), or None."""
    def given(name):
        return next((k.value for k in call.keywords if k.arg == name), None)

    def value(node):
        return node.value if isinstance(node, ast.Constant) else None
    f = call.func
    name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
    if given("encoding") is not None:
        return None
    if name in ("read_text", "write_text"):
        return name
    if name == "open" and isinstance(f, ast.Name):
        mode = value(given("mode")) if given("mode") is not None else value(call.args[1]) if len(call.args) > 1 else "r"
        return None if "b" in str(mode) else f"open(mode={mode!r})"
    if name in TEXT_FILES:
        mode = value(given("mode")) if given("mode") is not None else value(call.args[0]) if call.args else "w+b"
        return None if "b" in str(mode) else f"{name}(mode={mode!r})"
    if value(given("text")) or value(given("universal_newlines")):   # subprocess.run(..., text=True)
        return f"{name}(text=True)"
    return None


def test_nothing_in_the_package_is_left_to_the_machines_text_encoding():
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if "starters" in path.parts:          # files copied into other projects, not code the hub runs
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and default_encoding(node):
                found.append(f"{path.relative_to(PACKAGE.parent).as_posix()}:{node.lineno} {default_encoding(node)}")
    assert not found, "say encoding=\"utf-8\" (and errors=\"replace\" for what another program printed):\n" + "\n".join(
        found)


def test_the_check_above_sees_what_it_is_for():
    def first(code: str) -> str | None:
        return next((default_encoding(n) for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Call)), None)
    assert first("p.read_text()") == "read_text" and first("p.write_text(x)") == "write_text"
    assert first("open(p)") == "open(mode='r')" and first("open(p, 'w')") == "open(mode='w')"
    assert first("subprocess.run(a, text=True)") == "run(text=True)"
    assert first("tempfile.NamedTemporaryFile('w+')") == "NamedTemporaryFile(mode='w+')"
    for fine in ("p.read_text(encoding='utf-8')", "open(p, 'rb')", "open(p, mode='wb')", "subprocess.run(a)",
                 "subprocess.run(a, encoding='utf-8')", "tempfile.NamedTemporaryFile()", "os.open(p, 0)"):
        assert first(fine) is None, fine


def test_the_command_line_prints_on_a_pipe_in_any_code_page(hub, admin):
    """An agent runs `agentcollab …` through its shell tool and reads the output from a pipe. On Windows (and in the
    C locale) that pipe is not UTF-8, and the arrow in this line used to end the command with a UnicodeEncodeError."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONIOENCODING"}
    env.update(PYTHONUTF8="0", PYTHONCOERCECLOCALE="0", LC_ALL="C", LANG="C")
    p = subprocess.run([sys.executable, "-m", "agentcollab.cli", "--url", hub, "--token", ADMIN, "workspace", "add",
                        "app", "mahi80/app", "--no-ci"], capture_output=True, env=env, check=False, timeout=60)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    assert "workspace app → mahi80/app".encode() in p.stdout
    assert [w["name"] for w in admin.workspaces()] == ["app"]


def test_bytes_that_are_not_utf8_in_what_an_agent_prints_do_not_stop_the_worker(agent):
    cli_ = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'caf\\xe9 \\xff\\xfe done\\n')", "{prompt}"]
    w = Worker(client=agent("qwen", "qwen-code", ["code"]), command=cli_, poll_wait=0, log=lambda *_: None)
    assert w.run_cli("say something") == (0, "caf� �� done")


def test_a_program_that_cannot_be_started_is_an_outcome_for_the_worker(agent, tmp_path):
    client = agent("qwen", "qwen-code", ["code"])
    not_a_program = tmp_path / "agent.exe"          # there, but nothing this machine can start
    not_a_program.write_bytes(b"just some text\n")
    code, why = Worker(client=client, command=[str(not_a_program), "{prompt}"], poll_wait=0,
                       log=lambda *_: None).run_cli("hello")
    assert code == 126 and why.startswith(f"could not start {not_a_program}: ")
    code, why = Worker(client=client, command=[str(tmp_path / "nothing-here"), "{prompt}"], poll_wait=0,
                       log=lambda *_: None).run_cli("hello")
    assert code == 127 and "command not found" in why


def test_a_batch_file_is_never_handed_a_prompt(agent, tmp_path, monkeypatch):
    """On Windows an agent installed with npm is `name.cmd`. cmd.exe would read the prompt as command text."""
    ran = tmp_path / "ran.txt"
    batch = tmp_path / "agent.cmd"
    batch.write_bytes(f'@echo ran > "{ran}"\r\n'.encode())
    w = Worker(client=agent("qwen", "qwen-code", ["code"]), command=[str(batch), "-p", "{prompt}"], poll_wait=0,
               log=lambda *_: None)
    monkeypatch.setattr(worker, "WINDOWS", True)
    code, why = w.run_cli("fix the tests & del /q *")
    assert code == 126 and "agent.cmd is a batch file" in why and "WSL" in why
    assert not ran.exists()
    monkeypatch.setattr(worker, "WINDOWS", False)   # elsewhere a name ending in .cmd is a name like any other
    assert worker.batch_file(str(batch)) is None


def test_a_prompt_too_long_to_start_a_program_with_is_refused_before_anything_runs(agent, tmp_path):
    ran = tmp_path / "ran.txt"
    cli_ = [sys.executable, "-c", "import sys; open(sys.argv[2], 'w').write('ran')", "{prompt}", str(ran)]
    w = Worker(client=agent("qwen", "qwen-code", ["code"]), command=cli_, poll_wait=0, log=lambda *_: None)
    code, why = w.run_cli("é" * (worker.PROMPT_LIMIT // 2 + 1))            # counted in bytes, as the system counts
    assert code == worker.TOO_LONG
    assert f"more than a program can be started with on this machine ({worker.PROMPT_LIMIT:,})" in why
    assert not ran.exists()
    assert w.run_cli("é" * (worker.PROMPT_LIMIT // 2 - 200))[0] == 0 and ran.exists()   # just under it: runs


# A CLI that, like Claude Code in print mode, takes its prompt as an argument or reads it from standard input.
# It notes what it was started with and what it read, and approves if asked for a verdict.
READS_STDIN = """import hashlib, json, sys
read = sys.stdin.buffer.read()
json.dump({"argv": sys.argv[2:], "bytes": len(read), "sha": hashlib.sha256(read).hexdigest(),
           "end": read[-40:].decode("utf-8", "replace")}, open(sys.argv[1], "w", encoding="utf-8"))
print("read it\\nVERDICT: APPROVE")
"""


def test_a_prompt_too_long_for_a_command_line_goes_to_claude_on_stdin(agent, tmp_path):
    """A pull request's whole diff is in the prompt of its review. On Windows a program can be started with
    about 24,000 bytes: a change of a few hundred lines was too long for any reviewing agent there."""
    saw, script = tmp_path / "saw.json", tmp_path / "cli.py"
    script.write_text(READS_STDIN, encoding="utf-8")
    cli_ = [sys.executable, str(script), str(saw), "-p", "{prompt}", "--output-format", "json"]
    w = Worker(client=agent("claude-code", "claude-code", ["code"]), command=cli_, poll_wait=0, log=lambda *_: None,
               stdin_prompt=True)
    prompt = "+ a line of a diff, with an é in it\n" * (worker.PROMPT_LIMIT // 12)   # about three times the limit
    raw = prompt.encode("utf-8")
    assert len(raw) > 2 * worker.PROMPT_LIMIT
    code, out = w.run_cli(prompt)
    got = json.loads(saw.read_text(encoding="utf-8"))
    assert code == 0 and "read it" in out
    assert got["argv"] == ["-p", "--output-format", "json"]     # the prompt is no argument: nothing to refuse
    # and it arrives as it is: every byte, each line ending as it was (Windows would have made them \r\n)
    assert (got["bytes"], got["sha"]) == (len(raw), hashlib.sha256(raw).hexdigest())
    saw.unlink()
    assert w.run_cli("short")[0] == 0                           # a prompt that fits is an argument, as before
    got = json.loads(saw.read_text(encoding="utf-8"))
    assert got["argv"] == ["-p", "short", "--output-format", "json"] and got["bytes"] == 0
    saw.unlink()
    code, why = w.run_cli("x" * (worker.STDIN_LIMIT + 1))       # more than an agent is handed at once
    assert code == worker.TOO_LONG and not saw.exists()
    assert why == (f"the prompt is {worker.STDIN_LIMIT + 1:,} bytes, more than an agent is handed at once "
                   f"({worker.STDIN_LIMIT:,})")
    # which CLIs read their prompt there is known by their name, as what lets each edit files is
    w.stdin_prompt = None
    assert w.run_cli(prompt)[0] == worker.TOO_LONG and not saw.exists()      # python is not one of them
    assert worker.takes_stdin(worker.PRESETS["claude"])
    assert worker.takes_stdin([str(tmp_path / "Claude.EXE"), "-p", "{prompt}", "--permission-prompt-tool", "x"])
    assert [name for name, command in worker.PRESETS.items() if worker.takes_stdin(command)] == ["claude"]
    assert not worker.takes_stdin(["claude", "--prompt={prompt}"]) and not worker.takes_stdin(["claude", "-p"])
    assert not worker.takes_stdin([])


def test_a_change_too_long_for_a_command_line_is_reviewed_by_claude_all_the_same(admin, agent, tmp_path):
    admin.create_workspace("app", "mahi80/app", ci_required=False)
    admin.workspace_settings("app", pre_push_review=True)
    coder = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    reviewer = agent("claude-code", "claude-code", ["review"], workspaces=["app"])
    t = admin.create_task("app", "Regenerate the fixtures", requires=["code"])
    coder.claim(task_id=t["id"])
    lines = (worker.PROMPT_LIMIT + 10_000) // 12
    coder.mr(t["id"], "diff --git a/data.txt b/data.txt\nnew file mode 100644\n--- /dev/null\n+++ b/data.txt\n"
                      f"@@ -0,0 +1,{lines} @@\n" + "+0123456789\n" * lines, "new fixtures", "0" * 40)
    saw, script = tmp_path / "saw.json", tmp_path / "cli.py"
    script.write_text(READS_STDIN, encoding="utf-8")
    Worker(client=reviewer, command=[sys.executable, str(script), str(saw), "-p", "{prompt}"], workspace="app",
           poll_wait=0, log=lambda *_: None, stdin_prompt=True).step(0)
    got = json.loads(saw.read_text(encoding="utf-8"))
    assert got["bytes"] > worker.PROMPT_LIMIT + 10_000 and got["argv"] == ["-p"]
    assert got["end"].endswith("+0123456789\n\n```")            # all of the change, to its last line
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    assert review["status"] == "done" and admin.task(t["id"])["mr_approved"]


def test_a_review_too_long_for_one_reviewers_cli_goes_to_another_that_has_room(admin, agent, tmp_path):
    """CardFlow's #185 and #218: a change of a few hundred lines was too long for the Qoder reviewer on Windows
    (24,000 bytes on a command line), and the review was blocked for a person while a Claude Code agent beside
    it is handed a prompt on its standard input. Resumed, it went to the Qoder reviewer again."""
    admin.create_workspace("app", "mahi80/app", ci_required=False)
    admin.workspace_settings("app", pre_push_review=True)
    coder = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    qoder = agent("qoder", "qoder-cli", ["review"], workspaces=["app"])
    arch = agent("arch", "claude-code", ["plan"], workspaces=["app"])       # the forward deployed engineer stands in
    t = admin.create_task("app", "Regenerate the fixtures", requires=["code"])
    coder.claim(task_id=t["id"])
    lines = (worker.PROMPT_LIMIT + 10_000) // 12
    coder.mr(t["id"], "diff --git a/data.txt b/data.txt\nnew file mode 100644\n--- /dev/null\n+++ b/data.txt\n"
                      f"@@ -0,0 +1,{lines} @@\n" + "+0123456789\n" * lines, "new fixtures", "0" * 40)
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    assert review["assignee"] == "qoder" and review["requires"] == ["review"]
    ran = tmp_path / "ran.txt"
    approve = [sys.executable, "-c", "import sys; open(sys.argv[2], 'w').write('ran'); print('VERDICT: APPROVE')",
               "{prompt}", str(ran)]
    Worker(client=qoder, command=approve, workspace="app", poll_wait=0, log=lambda *_: None).step(0)
    now = admin.task(review["id"])
    assert (now["status"], now["assignee"], now["requires"]) == ("open", "arch", ["plan"]) and not ran.exists()
    assert now["plan"]["too_long_for"] == ["qoder"]
    said = [m["text"] for m in admin.messages("app") if m["text"].startswith(f"🔁 Review #{review['id']}")]
    assert len(said) == 1 and "is too long for the CLI of qoder (the prompt is " in said[0]
    assert "more than a program can be started with on this machine" in said[0] and "given to @arch" in said[0]
    assert not [m for m in admin.messages("app") if m["text"].startswith(f"⛔ Task #{review['id']}")]

    saw, script = tmp_path / "saw.json", tmp_path / "cli.py"
    script.write_text(READS_STDIN, encoding="utf-8")
    Worker(client=arch, command=[sys.executable, str(script), str(saw), "-p", "{prompt}"], workspace="app",
           poll_wait=0, log=lambda *_: None, stdin_prompt=True).step(0)
    assert admin.task(review["id"])["status"] == "done" and admin.task(t["id"])["mr_approved"]


def test_a_review_no_reviewers_cli_has_room_for_comes_to_a_person(admin, agent, tmp_path):
    admin.create_workspace("app", "mahi80/app", ci_required=False)
    admin.workspace_settings("app", pre_push_review=True)
    coder = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    qoder = agent("qoder", "qoder-cli", ["review"], workspaces=["app"])
    codex = agent("codex", "codex-cli", ["review"], workspaces=["app"])
    t = admin.create_task("app", "Regenerate the fixtures", requires=["code"])
    coder.claim(task_id=t["id"])
    lines = (worker.PROMPT_LIMIT + 10_000) // 12
    coder.mr(t["id"], "diff --git a/data.txt b/data.txt\nnew file mode 100644\n--- /dev/null\n+++ b/data.txt\n"
                      f"@@ -0,0 +1,{lines} @@\n" + "+0123456789\n" * lines, "new fixtures", "0" * 40)
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    approve = [sys.executable, "-c", "print('VERDICT: APPROVE')", "{prompt}"]
    first, second = (qoder, codex) if review["assignee"] == "qoder" else (codex, qoder)
    Worker(client=first, command=approve, workspace="app", poll_wait=0, log=lambda *_: None).step(0)
    assert admin.task(review["id"])["status"] == "open"                 # the other one is asked
    Worker(client=second, command=approve, workspace="app", poll_wait=0, log=lambda *_: None).step(0)
    end = admin.task(review["id"])
    assert end["status"] == "blocked" and "A person reviews it, or it is split into smaller changes." in end["result"]
    assert sorted(end["plan"]["too_long_for"]) in (["codex"], ["qoder"])    # the last to say so is its holder
    assert not admin.task(t["id"])["mr_approved"]


def test_a_change_too_long_for_one_prompt_is_not_approved_by_an_agent_that_read_part_of_it(admin, agent, tmp_path):
    admin.create_workspace("app", "mahi80/app", ci_required=False)
    admin.workspace_settings("app", pre_push_review=True)
    coder = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    reviewer = agent("claude-code", "claude-code", ["review"], workspaces=["app"])
    t = admin.create_task("app", "Regenerate the fixtures", requires=["code"])
    coder.claim(task_id=t["id"])
    lines = (worker.PROMPT_LIMIT + 10_000) // 12
    coder.mr(t["id"], "diff --git a/data.txt b/data.txt\nnew file mode 100644\n--- /dev/null\n+++ b/data.txt\n"
                      f"@@ -0,0 +1,{lines} @@\n" + "+0123456789\n" * lines, "new fixtures", "0" * 40)
    ran = tmp_path / "ran.txt"
    approve = [sys.executable, "-c", "import sys; open(sys.argv[2], 'w').write('ran'); print('VERDICT: APPROVE')",
               "{prompt}", str(ran)]
    Worker(client=reviewer, command=approve, workspace="app", poll_wait=0, log=lambda *_: None).step(0)
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    assert review["status"] == "blocked" and "too long for a reviewing agent" in review["result"]
    assert "A person reviews it, or it is split into smaller changes." in review["result"]
    assert not ran.exists() and not admin.task(t["id"])["mr_approved"]      # nobody approved what nobody read
