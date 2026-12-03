"""Agents that could not run a command, and what tells of it. For a day CardFlow's agents wrote in every result
that their shell calls had failed ("Every Bash and PowerShell call failed with a permission-prompt error"), pushed
code nobody had run, and failed CI on a line two characters too long. Nothing told the people."""

import json
import os
import subprocess
import sys

import pytest

from agentcollab.hub import BLIND
from agentcollab.worker import CHECK_FIRST, Worker

from .test_sandbox import git_project

SAID = [    # what CardFlow's agents wrote, word for word
    "The shell tools were denied in this session, so I couldn't run pytest, `pip-audit` or `gh`.",
    "Reviewed from the supplied diff — shell/`gh` are denied in this session, so I could not run CI",
    "I couldn't run pytest here. The shell tool returned permission errors, so the floor is unconfirmed.",
    "I couldn't run any tests or CI because the Bash and PowerShell tools kept failing.",
    "(every Bash/`gh`/out-of-workspace call is auto-denied in this session)",
    "I couldn't run anything: Bash calls were rejected in this session, so I used Read and Edit only.",
    "I made no changes. Every shell call (Bash and PowerShell) was denied, so I couldn't run `git diff main`",
    "I couldn't run anything: the permission tool errored on `pytest` and `ruff`",
    "the pytest, ruff and CI-check commands failed with a permission-tool error.",
    'Every Bash and PowerShell call failed with "Permission prompt tool returned an invalid result"',
    "I couldn't run pytest because the shell tool failed in this session.",
    "shell and anything outside the project dir are denied in this session",
    "Note: shell, network, and MCP PR tools are blocked in this session, so I could not run CI",
    "Review is static only — Bash/git and MCP `submit_review` are unavailable in this session",
    "Couldn't run pytest or fetch the branch (shell/git are denied this session — no approval surface)",
]
NOT_SAID = [
    "I ran pytest -q: 41 passed. ruff check and ruff format --check are clean.",
    "Added the bash completion script and a PowerShell profile snippet; both are documented.",
    "The permission model is unchanged: admin, lead, developer.",
    "Fixed the shell-escaping bug in the deploy script; tests pass.",
    "The request was denied by the reviewer earlier, so I reworked the query.",
]


def test_what_agents_wrote_when_no_command_ran_is_known():
    assert [s for s in SAID if not BLIND.search(s)] == []
    assert [s for s in NOT_SAID if BLIND.search(s)] == []


def test_people_are_told_when_an_agent_could_not_run_commands(admin, agent, fake_github):
    admin.create_workspace("app", "mahi80/app")
    coder = agent("coder", "claude-code", ["code"], workspaces=["app"])
    reviewer = agent("qoder", "qoder-cli", ["review"], workspaces=["app"])

    def told():
        return [m["text"] for m in admin.messages("app") if "says it could not run commands" in m["text"]]

    ran = admin.create_task("app", "First", requires=["code"])
    coder.claim(task_id=ran["id"])
    coder.complete(ran["id"], "Added the endpoint. I ran pytest -q: 12 passed.", "blocked")
    assert told() == []                                      # an agent that ran its checks: nothing to tell
    t = admin.create_task("app", "Second", requires=["code"])
    coder.claim(task_id=t["id"])
    coder.complete(t["id"], "I fixed item 1 with the edit tools.\nEvery Bash and PowerShell call failed with "
                   '"Permission prompt tool returned an invalid result", so I ran nothing. Items 2-7 are open.',
                   "blocked")
    assert told() == [
        "⚠️ coder on its machine says it could not run commands: “Every Bash and PowerShell call failed with "
        "\"Permission prompt tool returned an invalid result\", so I ran nothing.” What it wrote there was not run "
        "or tested. If other agents on its machine say the same, the CLI there cannot use the hub: upgrade "
        "AgentCollab on that laptop first (`python -m pip install -U "
        "\"git+https://github.com/mahi80/AgentCollab@main\"`, then start its daemon again)."]
    assert any(e["action"] == "cli.blind" for e in admin.audit())
    again = admin.create_task("app", "Third", requires=["code"])
    coder.claim(task_id=again["id"])
    coder.complete(again["id"], "I couldn't run pytest because the shell tool failed in this session.", "blocked")
    assert len(told()) == 1                                  # once an hour for an agent on a laptop, not each task
    # a reviewer's comments say it too
    pr = admin.create_task("app", "Fourth", requires=["code"])
    coder.claim(task_id=pr["id"])
    coder.open_pr(pr["id"], body="adds it")
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    reviewer.claim(task_id=review["id"])
    reviewer.diff(review["id"])
    reviewer.review(review["id"], "changes", "a.py:3 logs the token.\nCouldn't run pytest or fetch the branch "
                    "(shell/git are denied this session — no approval surface), so this is a static trace.")
    assert len(told()) == 2 and told()[1].startswith("⚠️ qoder on its machine says it could not run commands: “")
    # a person may write what they like
    mine = admin.create_task("app", "Fifth")
    admin.claim(task_id=mine["id"])
    admin.complete(mine["id"], "the shell tool failed in this session", "blocked")
    assert len(told()) == 2


@pytest.mark.skipif(os.name == "nt", reason="needs a program whose file name is exactly `claude`")
def test_a_reviewer_reads_the_pull_requests_own_files(tmp_path, monkeypatch, admin, agent):
    """CardFlow's reviewers sat in the project's clone, which was from before there was any code: they could
    not find the files the diff changed, said so, and asked for changes "conditional on that file existing"."""
    main = git_project(tmp_path, monkeypatch, {"app.py": "a\n"})
    seen = tmp_path / "runs.jsonl"
    claude = tmp_path / "bin" / "claude"
    claude.parent.mkdir()
    claude.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                      "prompt = sys.argv[2]\n"
                      "if 'git worktree on branch' in prompt:\n    open('feature.py', 'w').write('x = 1\\n')\n"
                      f"open({str(seen)!r}, 'a').write(json.dumps({{'cwd': os.getcwd(), 'prompt': prompt, "
                      "'argv': sys.argv[3:], 'feature': os.path.exists('feature.py'), "
                      "'task': os.environ.get('AGENTCOLLAB_TASK')}) + '\\n')\n"
                      "print('Looks right.\\nVERDICT: APPROVE')\n", encoding="utf-8")
    claude.chmod(0o755)
    command = [str(claude), "-p", "{prompt}", "--output-format", "json"]
    admin.create_workspace("app", "mahi80/app", ci_required=False)
    coder = agent("claude-a", "claude-code", ["code"], workspaces=["app"])
    reviewer = agent("claude-b", "claude-code", ["review"], workspaces=["app"])
    t = admin.create_task("app", "Add a feature", requires=["code"])
    Worker(client=coder, command=command, repo=str(main), workspace="app", poll_wait=0, log=lambda *_: None).step(0)
    assert admin.task(t["id"])["pr_number"] and not (main / "feature.py").exists()   # the clone is still at main
    Worker(client=reviewer, command=command, repo=str(main), workspace="app", poll_wait=0,
           log=lambda *_: None).step(0)
    work, review = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
    assert CHECK_FIRST in work["prompt"]                     # the coder is told to run what CI runs
    assert review["feature"] and "review__claude-b__t" in review["cwd"]     # the PR's files, not the clone's
    assert review["argv"] == ["--output-format", "json"]     # and still nothing that lets a review edit
    assert review["task"] and "Your directory is a copy of this pull request's files at " in review["prompt"]
    assert "You cannot run commands in this review, so do not try" in review["prompt"]   # this CLI cannot ask
    assert "your answer is the review" in review["prompt"]
    assert not os.path.exists(review["cwd"])                 # thrown away after the review
    listed = subprocess.run(["git", "worktree", "list"], cwd=main, capture_output=True, text=True, check=True).stdout
    assert "review__" not in listed
    done = admin.task(t["id"])
    assert (done["review_verdict"], done["status"]) == ("approve", "approved")
    # a reviewer whose CLI can ask the hub may run the project's checks in that copy
    asking = Worker.__new__(Worker)
    asking.command = [*command, "--permission-prompt-tool", "mcp__agentcollab__permission_prompt"]
    pr = {"head_sha": "abc", "branch": "b"}
    assert "You may run the project's own checks there" in asking.review_ground("/x", pr)
    assert "Your directory is not this pull request's code" in asking.review_ground(None, {"branch": "b"})


def stand_in(tmp_path, works: bool = True, version: str = "2.1.335 (Claude Code)"):
    """A program named `claude` that answers the live check as Claude Code does: with the command's output when
    its shell tool works, with the error it was given when it does not (`next` in its file: not this time, and
    from the next run on). Its version is in a file a test changes."""
    told, ran = tmp_path / "version.txt", tmp_path / "ran.txt"
    told.write_text(version, encoding="utf-8")
    ran.write_text("yes" if works else "", encoding="utf-8")
    claude = tmp_path / "bin" / "claude"
    claude.parent.mkdir(exist_ok=True)
    claude.write_text(
        f"#!{sys.executable}\nimport json, subprocess, sys\n"
        f"if sys.argv[1:] == ['--version']:\n    print(open({str(told)!r}).read()); sys.exit(0)\n"
        "assert 'git rev-parse HEAD:' in sys.argv[2], sys.argv\n"
        f"works = open({str(ran)!r}).read()\n"
        f"if works == 'next':\n    open({str(ran)!r}, 'w').write('yes')\n    works = ''\n"
        "if works:\n"
        "    out = subprocess.run(['git', 'rev-parse', 'HEAD:'], capture_output=True, text=True).stdout.strip()\n"
        "else:\n    out = 'FAILED Permission prompt tool returned an invalid result. Expected a single text block'\n"
        "print(json.dumps({'type': 'result', 'is_error': False, 'result': out, 'usage': {}}))\n", encoding="utf-8")
    claude.chmod(0o755)
    return [str(claude), "-p", "{prompt}", "--output-format", "json", "--permission-prompt-tool",
            "mcp__agentcollab__permission_prompt"], told, ran


@pytest.mark.skipif(os.name == "nt", reason="needs a program whose file name is exactly `claude`")
def test_the_live_check_says_whether_this_cli_can_run_a_command_here(tmp_path, monkeypatch, admin, agent):
    """The one run with the real CLI: a harmless command, asked of the hub and run by the CLI, when the CLI's
    version or AgentCollab's changes on a laptop. What it finds is in the project's room the same minute."""
    monkeypatch.setattr("agentcollab.worker.checked_path", lambda: tmp_path / "home" / "checked.json")
    monkeypatch.setenv("AGENTCOLLAB_MACHINE", "mahendra-hp")
    admin.create_workspace("app", "mahi80/app")
    command, version, ran = stand_in(tmp_path)
    logged = []
    w = Worker(client=agent("dev", "claude-code", ["code"], workspaces=["app"]), command=command, workspace="app",
               cwd=str(tmp_path), poll_wait=0, log=logged.append, check_again=0)

    def room():
        return [m["text"] for m in admin.messages("app") if "Live check" in m["text"]]

    assert w.check_once(now=1000.0) is True
    from agentcollab import __version__
    assert room() == [f"✅ Live check on mahendra-hp: claude 2.1.335 (Claude Code) ran a command through the hub "
                      f"(AgentCollab {__version__}). Agents there can run and test what they write."]
    assert "live check: claude 2.1.335 (Claude Code) ran a command through the hub" in logged[-1]
    assert w.check_once(now=2000.0) is None and len(room()) == 1        # checked lately: no second run
    # another worker of the same laptop reads what the first found
    other = Worker(client=agent("dev2", "claude-code", ["code"], workspaces=["app"]), command=command,
                   workspace="app", cwd=str(tmp_path), poll_wait=0, log=logged.append, check_again=0)
    assert other.check_once(now=3000.0) is None and len(room()) == 1
    # the CLI updated itself overnight, and the new one refuses the hub's answers: said at once
    version.write_text("2.1.400 (Claude Code)", encoding="utf-8")
    ran.write_text("", encoding="utf-8")
    assert w.check_once(now=4000.0) is False
    assert room()[-1] == (
        "⚠️ Live check on mahendra-hp: claude 2.1.400 (Claude Code) could not run a command through the hub "
        f"(AgentCollab {__version__}). It said: “FAILED Permission prompt tool returned an invalid result. Expected "
        "a single text block” Agents there can edit files but cannot run or test anything, so what they push is "
        "unchecked until this is fixed.")
    assert w.check_once(now=4000.0 + 3600) is None                      # not every hour
    assert w.check_once(now=4000.0 + 25 * 3600) is False and len(room()) == 2   # a day on: again, nothing new to say
    ran.write_text("yes", encoding="utf-8")                             # fixed
    assert w.check_once(now=4000.0 + 50 * 3600) is True and room()[-1].startswith("✅ Live check on mahendra-hp")
    # a laptop's workers start together: one checks, the rest leave it to that one
    version.write_text("2.1.401 (Claude Code)", encoding="utf-8")
    key = f"{command[0]} 2.1.401 (Claude Code) / agentcollab {__version__}"
    import hashlib
    lock = tmp_path / "home" / f"checking-{hashlib.sha256(key.encode()).hexdigest()[:12]}.lock"
    lock.write_text("", encoding="utf-8")
    assert other.check_once(now=5e6) is None and lock.exists()
    lock.unlink()
    assert other.check_once(now=5e6) is True and not lock.exists()
    # a model that was away for one answer is not a laptop that cannot run commands: a failed check is run
    # once more before anything is said (or, on a laptop that updated itself, before the update is put back)
    version.write_text("2.1.402 (Claude Code)", encoding="utf-8")
    ran.write_text("next", encoding="utf-8")
    said = len(room())
    assert other.check_once(now=6e6) is True and ran.read_text(encoding="utf-8") == "yes"
    assert len(room()) == said + 1 and "claude 2.1.402 (Claude Code) ran a command through the hub" in room()[-1]
    # a CLI that does not ask the hub before it runs a command is not what this checks
    plain = Worker(client=agent("q", "qwen-code", ["code"]), command=["qwen", "-p", "{prompt}"],
                   cwd=str(tmp_path), poll_wait=0, log=logged.append)
    assert plain.check_once(now=1.0) is None


def test_the_live_check_never_stands_in_the_way_of_the_work(tmp_path, monkeypatch, agent):
    monkeypatch.setattr("agentcollab.worker.checked_path", lambda: tmp_path / "checked.json")
    logged = []
    w = Worker(client=agent("dev", "claude-code", ["code"]), cwd=str(tmp_path), poll_wait=0, log=logged.append,
               command=[str(tmp_path / "no-such-claude"), "-p", "{prompt}", "--permission-prompt-tool", "x"],
               check_again=0)
    assert w.check_once(now=10.0) is False                  # a CLI that cannot be started: said, not raised
    assert "could NOT run a command through the hub: could not start" in logged[-1]
    monkeypatch.setattr(Worker, "check_once", lambda self: 1 / 0)
    w.check_in_background()
    import threading
    for t in threading.enumerate():
        if t.name == "live-check":
            t.join(10)
    assert "the live check itself failed: ZeroDivisionError" in logged[-1]
