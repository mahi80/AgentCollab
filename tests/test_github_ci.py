"""The hub reads a pull request's CI. A fine-grained personal token cannot have the Checks permission, so GitHub
refuses it the check runs, and CardFlow's PR #1 stayed "CI pending" after its CI had passed. The Actions runs of
the branch's latest commit say the same, and that token may read them."""

import httpx
import pytest

from agentcollab.github import GitHub, GitHubError

SHA = "f29f7da" + "0" * 33


def hub_github(runs, checks_status=403):
    def handle(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path.endswith("/check-runs"):
            return httpx.Response(checks_status, json={"message": "Resource not accessible by personal access token"})
        if path.endswith("/status"):
            return httpx.Response(200, json={"state": "pending", "statuses": []})       # none reported
        if path == "/repos/mahi80/cardflow/commits/agent/be/t2":
            return httpx.Response(200, json={"sha": SHA})
        if path == "/repos/mahi80/cardflow/actions/runs":
            assert req.url.params["head_sha"] == SHA
            return httpx.Response(200, json={"workflow_runs": runs})
        return httpx.Response(404, json={"message": "Not Found"})
    return GitHub("github_pat_x", transport=httpx.MockTransport(handle))


def run(name, status, conclusion=None):
    return {"name": name, "status": status, "conclusion": conclusion}


def test_ci_from_actions_when_check_runs_are_refused():
    gh = hub_github([run("CI", "completed", "success")])
    assert gh.ci_status("mahi80/cardflow", "agent/be/t2") == "success"
    assert hub_github([run("CI", "in_progress")]).ci_status("mahi80/cardflow", "agent/be/t2") == "pending"
    assert hub_github([run("CI", "completed", "failure")]).ci_status("mahi80/cardflow", "agent/be/t2") == "failure"
    newer_first = [run("CI", "completed", "success"), run("CI", "completed", "failure")]     # a re-run that passed
    assert hub_github(newer_first).ci_status("mahi80/cardflow", "agent/be/t2") == "success"
    assert hub_github([]).ci_status("mahi80/cardflow", "agent/be/t2") == "none"
    assert hub_github([run("CI", "completed", "success")]).ci_status(
        "mahi80/cardflow", "agent/be/t2", ["sonarqube"]) == "pending"              # a required check not there yet


def test_other_errors_are_not_hidden():
    with pytest.raises(GitHubError):
        hub_github([], checks_status=500).ci_status("mahi80/cardflow", "agent/be/t2")


def test_what_failed_is_read_from_the_logs_for_the_agent():
    """CardFlow's fix #42 got only a link to a private repo's CI run; its agent could not open it, ran the checks in
    its own worktree and changed nothing. The hub reads the failed job's log and hands over the lines."""
    log = ("2026-12-02T10:00:00.1Z ##[group]Run ruff check .\n2026-12-02T10:00:00.2Z Collecting ruff>=0.6\n"
           "2026-12-02T10:00:01.0Z E501 Line too long (103 > 100)\n"
           "2026-12-02T10:00:01.0Z   --> scripts/train_scorecard.py:63:101\n2026-12-02T10:00:01.0Z Found 3 errors.\n"
           "2026-12-02T10:00:01.1Z ##[error]Process completed with exit code 1.\n")

    def handle(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/repos/mahi80/cardflow/actions/runs":
            return httpx.Response(200, json={"workflow_runs": [{"id": 7, "name": "CI", "conclusion": "failure"}]})
        if path == "/repos/mahi80/cardflow/actions/runs/7/jobs":
            return httpx.Response(200, json={"jobs": [
                {"id": 9, "name": "test", "conclusion": "failure",
                 "steps": [{"name": "Install", "conclusion": "success"}, {"name": "Run ruff check .",
                                                                         "conclusion": "failure"}]},
                {"id": 10, "name": "docs", "conclusion": "success", "steps": []}]})
        if path == "/repos/mahi80/cardflow/actions/jobs/9/logs":
            return httpx.Response(302, headers={"location": "https://blob.example/log9"})
        if req.url.host == "blob.example":
            return httpx.Response(200, text=log)
        return httpx.Response(404, json={"message": "Not Found"})
    gh = GitHub("github_pat_x", transport=httpx.MockTransport(handle))
    assert gh.failure_lines("mahi80/cardflow", SHA) == (
        "CI / test: failed at Run ruff check .\nE501 Line too long (103 > 100)\n"
        "  --> scripts/train_scorecard.py:63:101\nFound 3 errors.")
