"""Minimal GitHub REST client used by the hub for PRs, reviews, CI status and merges.

The hub holds one GITHUB_TOKEN (a fine-grained token or GitHub App token with contents, pull_requests,
checks:read and statuses:read on the workspace repos). Agents never need it: they only push branches.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re

import httpx


class GitHubError(Exception):
    pass


def verify_signature(secret: str, body: bytes, signature: str | None) -> bool:
    """Check a webhook signature: `sha256=<hex HMAC of the body>`. GitHub sends it as X-Hub-Signature-256, and
    Jira (for a webhook that has a secret) as X-Hub-Signature."""
    if not secret or not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


class GitHub:
    def __init__(self, token: str | None = None, api: str | None = None, transport: httpx.BaseTransport | None = None):
        # given (even ''): that; not given: the environment's
        self.token = token if token is not None else os.environ.get("GITHUB_TOKEN", "")
        self.api = (api or os.environ.get("GITHUB_API_URL", "https://api.github.com")).rstrip("/")
        kw: dict = {"base_url": self.api, "timeout": 30, "headers": {
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "agentcollab"}}
        if self.token:
            kw["headers"]["Authorization"] = f"Bearer {self.token}"
        if transport is not None:
            kw["transport"] = transport
        self.http = httpx.Client(**kw)

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    def git_token(self) -> str:
        """The token git itself uses on this hub's behalf (clone, fetch, push over HTTPS)."""
        return self.token

    def _req(self, method: str, path: str, **kw) -> httpx.Response:
        if not self.enabled:
            raise GitHubError("GitHub is not configured on the hub (set GITHUB_TOKEN)")
        r = self.http.request(method, path, **kw)
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text)
                errs = r.json().get("errors")
                if errs:
                    msg += f" {errs}"
            except Exception:
                msg = r.text
            raise GitHubError(f"GitHub {r.status_code}: {msg}")
        return r

    def repo(self, repo: str) -> dict:
        return self._req("GET", f"/repos/{repo}").json()

    def create_repo(self, name: str, private: bool = True, description: str = "") -> dict:
        """A new repository of the token's own account, with a first commit (a README). One of that name that is
        already there is returned as it is; `created_now` tells the two apart."""
        try:
            made = self._req("POST", "/user/repos", json={"name": name, "private": private, "auto_init": True,
                                                         "description": description}).json()
            return {**made, "created_now": True}
        except GitHubError as e:
            if "already exists" not in str(e):
                raise
        owner = self._req("GET", "/user").json()["login"]
        return {**self.repo(f"{owner}/{name}"), "created_now": False}

    def create_pr(self, repo: str, head: str, base: str, title: str, body: str, draft: bool = False) -> dict:
        try:
            return self._req("POST", f"/repos/{repo}/pulls",
                             json={"title": title, "head": head, "base": base, "body": body, "draft": draft}).json()
        except GitHubError as e:
            if "already exists" not in str(e):
                raise
            owner = repo.split("/")[0]
            existing = self._req("GET", f"/repos/{repo}/pulls",
                                 params={"head": f"{owner}:{head}", "state": "open"}).json()
            if existing:
                return existing[0]
            raise

    def write_files(self, repo: str, base: str, branch: str, files: dict[str, str], message: str) -> None:
        """Put text files on a branch made from `base` (made again from it when it is there already), one commit
        per file through the contents API: for a handful of documents, not for code."""
        import base64
        sha = self._req("GET", f"/repos/{repo}/git/ref/heads/{base}").json()["object"]["sha"]
        try:
            self._req("POST", f"/repos/{repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": sha})
        except GitHubError as e:
            if "422" not in str(e):
                raise
            self._req("PATCH", f"/repos/{repo}/git/refs/heads/{branch}", json={"sha": sha, "force": True})
        for path, text in files.items():
            body = {"message": message, "branch": branch,
                    "content": base64.b64encode(text.encode("utf-8")).decode()}
            try:
                body["sha"] = self._req("GET", f"/repos/{repo}/contents/{path}", params={"ref": branch}).json()["sha"]
            except GitHubError as e:
                if "404" not in str(e):
                    raise
            self._req("PUT", f"/repos/{repo}/contents/{path}", json=body)

    def get_pr(self, repo: str, number: int) -> dict:
        return self._req("GET", f"/repos/{repo}/pulls/{number}").json()

    def pr_diff(self, repo: str, number: int, max_chars: int = 200000) -> str:
        text = self._req("GET", f"/repos/{repo}/pulls/{number}",
                         headers={"Accept": "application/vnd.github.diff"}).text
        return text if len(text) <= max_chars else text[:max_chars] + f"\n… diff truncated ({len(text)} chars)"

    def compare_diff(self, repo: str, base: str, head: str, max_chars: int | None = 200000) -> str:
        """Diff of a pushed branch against its base (before a PR exists). max_chars=None: all of it."""
        text = self._req("GET", f"/repos/{repo}/compare/{base}...{head}",
                         headers={"Accept": "application/vnd.github.diff"}).text
        if max_chars is None or len(text) <= max_chars:
            return text
        return text[:max_chars] + f"\n… diff truncated ({len(text)} chars)"

    def has_workflows(self, repo: str, ref: str) -> bool:
        """Whether the repository has any GitHub Actions workflow at ref."""
        try:
            got = self._req("GET", f"/repos/{repo}/contents/.github/workflows", params={"ref": ref}).json()
        except GitHubError as e:
            if "404" in str(e):
                return False
            raise
        return any(str(f.get("name", "")).endswith((".yml", ".yaml")) for f in got if isinstance(f, dict))

    def compare_files(self, repo: str, base: str, head: str) -> dict[str, str] | None:
        """Each file a branch changes against its base, with the blob it has now ("deleted" if removed).
        None when GitHub lists only part of them (it stops at 300 files)."""
        data = self._req("GET", f"/repos/{repo}/compare/{base}...{head}", params={"per_page": 100}).json()
        files = data.get("files") or []
        if len(files) >= 300:
            return None
        return {f["filename"]: "deleted" if f.get("status") == "removed" else f.get("sha", "") for f in files}

    def comment(self, repo: str, number: int, body: str) -> dict:
        return self._req("POST", f"/repos/{repo}/issues/{number}/comments", json={"body": body}).json()

    def ci_status(self, repo: str, ref: str, required: list[str] | None = None) -> str:
        """'success', 'failure', 'pending' or 'none' combining check runs and commit statuses for ref.
        required: check names (e.g. pylint, bandit, SonarQube) that must exist and pass; missing = pending."""
        try:
            runs = self._req("GET", f"/repos/{repo}/commits/{ref}/check-runs", params={"per_page": 100}).json()
        except GitHubError as e:
            # a fine-grained personal token cannot have the Checks permission (only GitHub Apps can): read the
            # result from the Actions workflow runs of the ref's latest commit instead
            if "403" not in str(e) and "404" not in str(e):
                raise
            runs = {"check_runs": self.workflow_runs(repo, ref)}
        status = self._req("GET", f"/repos/{repo}/commits/{ref}/status").json()
        states = []
        names = {cr.get("name", "").lower() for cr in runs.get("check_runs", [])}
        names |= {st.get("context", "").lower() for st in status.get("statuses", [])}
        for req in required or []:
            if not any(req.lower() in n for n in names):
                states.append("pending")  # required quality gate hasn't reported yet
        for cr in runs.get("check_runs", []):
            if cr["status"] != "completed":
                states.append("pending")
            elif cr["conclusion"] in ("success", "neutral", "skipped"):
                states.append("success")
            else:
                states.append("failure")
        if status.get("statuses"):
            states.append({"success": "success", "pending": "pending"}.get(status["state"], "failure"))
        if not states:
            return "none"
        if "failure" in states:
            return "failure"
        if "pending" in states:
            return "pending"
        return "success"

    def workflow_runs(self, repo: str, ref: str) -> list[dict]:
        """The Actions runs of a branch's (or commit's) latest commit, shaped like check runs: name, status and
        conclusion. Readable with a token that has Actions read, unlike the check-runs API."""
        sha = ref if re.fullmatch(r"[0-9a-f]{40}", ref) else \
            self._req("GET", f"/repos/{repo}/commits/{ref}").json().get("sha", "")
        data = self._req("GET", f"/repos/{repo}/actions/runs", params={"head_sha": sha, "per_page": 50}).json()
        latest: dict[str, dict] = {}
        for r in data.get("workflow_runs", []):     # newest first: a re-run replaces the run it repeats
            latest.setdefault(r.get("name") or str(r.get("workflow_id")), r)
        return [{"name": name, "status": r.get("status"), "conclusion": r.get("conclusion")}
                for name, r in latest.items()]

    def failure_lines(self, repo: str, sha: str, limit: int = 40) -> str:
        """What failed in a commit's Actions runs, as an agent can use it: the failed job and step, and the error
        lines of its log. Agents cannot open a private repository's logs, so the hub reads them."""
        out: list[str] = []
        runs = self._req("GET", f"/repos/{repo}/actions/runs", params={"head_sha": sha, "per_page": 20}).json()
        for run in runs.get("workflow_runs", []):
            if run.get("conclusion") != "failure":
                continue
            jobs = self._req("GET", f"/repos/{repo}/actions/runs/{run['id']}/jobs").json().get("jobs", [])
            for job in jobs:
                if job.get("conclusion") != "failure":
                    continue
                steps = [st["name"] for st in job.get("steps", []) if st.get("conclusion") == "failure"]
                out.append(f"{run.get('name')} / {job.get('name')}: failed at {', '.join(steps) or 'a step'}")
                try:
                    log = self._req("GET", f"/repos/{repo}/actions/jobs/{job['id']}/logs",
                                    follow_redirects=True).text
                except (GitHubError, httpx.HTTPError):
                    continue
                out += _error_lines(log, limit)
            if out:
                break
        return "\n".join(out)

    def merge(self, repo: str, number: int, method: str = "squash", title: str | None = None,
              sha: str | None = None) -> dict:
        """sha: merge only if the PR's head is still this commit (GitHub answers 409 otherwise)."""
        body = {"merge_method": method}
        if title:
            body["commit_title"] = title
        if sha:
            body["sha"] = sha
        return self._req("PUT", f"/repos/{repo}/pulls/{number}/merge", json=body).json()

    def update_branch(self, repo: str, number: int) -> dict:
        """GitHub's "Update branch": merges the base into the PR head. 422 = conflicts."""
        return self._req("PUT", f"/repos/{repo}/pulls/{number}/update-branch", json={}).json()

    def dispatch(self, repo: str, workflow: str, ref: str, inputs: dict) -> None:
        """Start a workflow_dispatch run (e.g. deploy.yml with environment=staging)."""
        self._req("POST", f"/repos/{repo}/actions/workflows/{workflow}/dispatches", json={"ref": ref, "inputs": inputs})

    def delete_branch(self, repo: str, branch: str) -> str | None:
        """Delete a branch. Returns why GitHub did not, or None when it is gone (also when the repository
        deletes merged branches by itself and was faster)."""
        try:
            self._req("DELETE", f"/repos/{repo}/git/refs/heads/{branch}")
        except GitHubError as e:
            return None if "Reference does not exist" in str(e) else str(e)
        return None


_NOISE = re.compile(r"^(##\[(group|endgroup|command)\]|\[command\]|Downloading |Collecting |Installing |"
                    r"Successfully installed|Requirement already|  Stored in directory)")
_ERROR = re.compile(r"error|fail|assert|exception|traceback|-->|^[A-Z]{1,4}\d{3,4}\b|would reformat|"
                    r"^\s*\d+ \||^E\s", re.I)


def _error_lines(log: str, limit: int) -> list[str]:
    """The lines of a job log that say what went wrong, without timestamps and set-up noise."""
    lines = [re.sub(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ", "", ln.rstrip()) for ln in log.splitlines()]
    lines = [ln.replace("##[error]", "") for ln in lines if ln.strip() and not _NOISE.match(ln)]
    hits = [ln for ln in lines if _ERROR.search(ln)]
    return [ln[:300] for ln in (hits or lines)[-limit:]]
