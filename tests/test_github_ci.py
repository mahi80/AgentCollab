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
