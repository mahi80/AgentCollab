"""Requests, standing answers and the record in plain words (CardFlow: 150 requests read as raw commands)."""
import pytest

from agentcollab import plainly

from .test_new_front_end import _seeded
from .test_ui_home import signed_in


@pytest.mark.parametrize("action, says", [
    ("Bash: look at the code, then git check-ignore -v src/scoring/c.json",
     "Wants to look at the code, then look at the repository"),
    ("Bash: look at the code, then ls /home/mahi/code/cardflow -a", "Wants to look at the code, then read files"),
    ("Bash: reach the network (curl https://example.com/x)", "Wants to reach the network"),
    ("Bash: cd /x && uv run pytest -q | tail -5; ruff check .",
     "Wants to run the tests, then read files, then run the code checks"),
    ("Bash: git push origin main", "Wants to push to GitHub"),
    ("Bash: push main to origin", "Wants to push main to origin"),
    ("Bash: look at the code, then run scripts/train.py", "Wants to look at the code, then run scripts/train.py"),
    ("Bash: sed -i 's/a/b/' x.py", "Wants to edit a file in place"),
    ("Bash: frobnicate --all", "Wants to run frobnicate"),
    ("Bash: look at the code, then for f in a b; do grep -c x $f; done; M=1 python t.py && ls && pytest && ruff check",
     "Wants to look at the code, then run a loop of commands, then read files and more"),
    ("PowerShell: Get-ChildItem src", "Wants to run Get-ChildItem"),
    ("Edit: src/a.py", "Wants to change the file src/a.py"),
    ("mcp__github__create_issue: x", "Wants to use github: create_issue"),
])
def test_a_permission_request_says_what_it_does(action, says):
    assert plainly.request(action) == says


def test_what_is_not_a_command_is_left_as_it_was_written():
    assert plainly.request("Should cancelled orders be exported?", "question") == "Should cancelled orders be exported?"
    assert plainly.rule("allow", "Bash", "pip wheel") == "May always install packages"
    assert plainly.rule("deny", "Edit", ".env") == "May never change the file .env"
    assert plainly.rule("allow", "Bash", "") == "May always run commands"
    assert plainly.rule("allow", "Read", "") == "May always read files"
    assert plainly.rule("deny", "Edit", "") == "May never change files"
    assert plainly.rule("allow", "Bash", "cd") == "May always move between folders"
    assert plainly.rule("allow", "Bash", "rtk") == "May always run commands through rtk"
    assert plainly.record("permission.architect_allow").startswith("the forward deployed engineer or tech lead")
    assert plainly.record("something.never_seen") == "something: never seen"


def test_the_page_gets_the_plain_line_and_keeps_the_exact_one(admin, agent, hub):
    be, first, _ = _seeded(admin, agent)
    a = be.request_permission("Bash", {"command": "curl https://example.com/x"}, task_id=first["id"])
    c = signed_in(hub)
    need = next(n for n in c.get("/app/data/project", params={"room": "shop"}).json()["needs"] if n["id"] == a["id"])
    assert need["says"] == "Wants to reach the network" and "curl https://example.com/x" in need["what"]
    admin.decide_permission(a["id"], "allow_always")
    seen = c.get("/app/data/activity", params={"room": "shop"}).json()
    assert seen["asked"][0]["says"] == "Wants to reach the network"
    assert [r["says"] for r in seen["rules"]] == ["May always reach the network"]
    assert all(r["says"] and "." not in r["says"].split()[0] for r in seen["record"])
