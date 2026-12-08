"""The platform's GitHub App: each workspace installs it on its own repositories, and its hub acts through it.

A workspace on the hosted platform holds no GitHub token of anybody's. Its admin installs the platform's GitHub App
on the repositories the workspace may touch; the hub then asks GitHub for a short-lived token of that installation
(an hour; renewed before it runs out), which reaches those repositories and no others.

The installation is tied to a workspace only when the person installing it shows, by signing in to GitHub during the
installation, that they can see it: an installation id in a link proves nothing by itself.

Settings (the platform's):
    AGENTCOLLAB_GITHUB_APP_ID, AGENTCOLLAB_GITHUB_APP_SLUG     the app's id and its name in github.com/apps/<slug>
    AGENTCOLLAB_GITHUB_APP_KEY                                 its private key (PEM; \\n for newlines is fine)
    AGENTCOLLAB_GITHUB_APP_CLIENT_ID / _CLIENT_SECRET          for the sign-in during installation
    AGENTCOLLAB_GITHUB_APP_WEBHOOK_SECRET                      what GitHub signs the app's events with
"""

from __future__ import annotations

import calendar
import threading
import time
from urllib.parse import quote

import httpx

from .github import GitHub, GitHubError

API = "https://api.github.com"
WEB = "https://github.com"


class GitHubApp:
    def __init__(self, app_id: str, slug: str, private_key: str, client_id: str = "", client_secret: str = "",
                 webhook_secret: str = "", api: str = API, web: str = WEB,
                 transport: httpx.BaseTransport | None = None):
        self.app_id, self.slug = str(app_id), slug
        self.private_key = private_key.replace("\\n", "\n")
        self.client_id, self.client_secret, self.webhook_secret = client_id, client_secret, webhook_secret
        self.api, self.web, self.transport = api.rstrip("/"), web.rstrip("/"), transport
        self._tokens: dict[int, tuple[str, float]] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, env, transport=None) -> GitHubApp | None:
        if not (env.get("AGENTCOLLAB_GITHUB_APP_ID") and env.get("AGENTCOLLAB_GITHUB_APP_KEY")):
            return None
        return cls(env["AGENTCOLLAB_GITHUB_APP_ID"], env.get("AGENTCOLLAB_GITHUB_APP_SLUG", ""),
                   env["AGENTCOLLAB_GITHUB_APP_KEY"], env.get("AGENTCOLLAB_GITHUB_APP_CLIENT_ID", ""),
                   env.get("AGENTCOLLAB_GITHUB_APP_CLIENT_SECRET", ""),
                   env.get("AGENTCOLLAB_GITHUB_APP_WEBHOOK_SECRET", ""), transport=transport)

    def _client(self, base: str) -> httpx.Client:
        return httpx.Client(base_url=base, timeout=20, transport=self.transport,
                            headers={"Accept": "application/vnd.github+json", "User-Agent": "agentcollab",
                                     "X-GitHub-Api-Version": "2022-11-28"})

    def jwt(self) -> str:
        """The app itself, for ten minutes (GitHub allows up to ten; a minute back for clocks that differ)."""
        import jwt as pyjwt
        now = int(time.time())
        return pyjwt.encode({"iat": now - 60, "exp": now + 540, "iss": self.app_id}, self.private_key,
                            algorithm="RS256")

    def install_url(self, state: str) -> str:
        return f"{self.web}/apps/{self.slug}/installations/new?state={state}"

    def authorize_url(self, state: str, redirect: str) -> str:
        """Sign in to GitHub as the app's user: the way back says which installations the person can see, so one
        installed before (or changed without GitHub sending them back) is found without installing again."""
        return (f"{self.web}/login/oauth/authorize?client_id={quote(self.client_id)}&state={state}"
                f"&redirect_uri={quote(redirect, safe='')}")

    def token(self, installation: int) -> str:
        """A token of one installation, kept until five minutes before it runs out."""
        with self._lock:
            got = self._tokens.get(installation)
            if got and got[1] - time.time() > 300:
                return got[0]
            with self._client(self.api) as c:
                r = c.post(f"/app/installations/{installation}/access_tokens",
                           headers={"Authorization": f"Bearer {self.jwt()}"})
            if r.status_code >= 400:
                raise GitHubError(f"GitHub {r.status_code}: the app's installation {installation} gave no token "
                                  f"({r.text[:200]})")
            data = r.json()
            expires = calendar.timegm(time.strptime(data["expires_at"], "%Y-%m-%dT%H:%M:%SZ"))
            self._tokens[installation] = (data["token"], expires)
            return data["token"]

    def visible_to(self, code: str) -> set[int]:
        """The installations of this app that the person who signed in to GitHub (code) can see."""
        with self._client(self.web) as c:
            r = c.post("/login/oauth/access_token", headers={"Accept": "application/json"},
                       data={"client_id": self.client_id, "client_secret": self.client_secret, "code": code})
        got = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        user = got.get("access_token") if r.status_code < 400 else None
        if not user:      # GitHub says why: a wrong client secret, a used or expired code, a wrong way back
            why = got.get("error_description") or got.get("error") or f"HTTP {r.status_code}"
            raise GitHubError(f"GitHub sign-in did not finish ({why}): try Connect GitHub again")
        with self._client(self.api) as c:
            r = c.get("/user/installations", headers={"Authorization": f"Bearer {user}"}, params={"per_page": 100})
        if r.status_code >= 400:
            raise GitHubError(f"GitHub {r.status_code}: could not list your installations")
        return {int(i["id"]) for i in r.json().get("installations", [])
                if str(i.get("app_id")) == self.app_id or not i.get("app_id")}

    def github(self, installation: int) -> InstallationGitHub:
        return InstallationGitHub(self, installation)


class InstallationGitHub(GitHub):
    """The hub's GitHub client, acting as one installation of the app: its token is renewed as it goes."""

    def __init__(self, app: GitHubApp, installation: int):
        super().__init__(token="", api=app.api, transport=app.transport)
        self.app, self.installation = app, int(installation)

    @property
    def enabled(self) -> bool:
        return bool(self.installation)

    def git_token(self) -> str:
        return self.app.token(self.installation)

    def _req(self, method: str, path: str, **kw) -> httpx.Response:
        self.http.headers["Authorization"] = f"Bearer {self.app.token(self.installation)}"
        return super()._req(method, path, **kw)

    def create_repo(self, name: str, private: bool = True, description: str = "") -> dict:
        raise GitHubError("on the hosted platform a project's repository is made on GitHub by its owner; then "
                          "install the AgentCollab app on it")
