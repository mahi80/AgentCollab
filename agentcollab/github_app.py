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

    def _user_token(self, data: dict) -> dict:
        with self._client(self.web) as c:
            r = c.post("/login/oauth/access_token", headers={"Accept": "application/json"},
                       data={"client_id": self.client_id, "client_secret": self.client_secret, **data})
        got = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code >= 400 or not got.get("access_token"):
            why = got.get("error_description") or got.get("error") or f"HTTP {r.status_code}"
            raise GitHubError(f"GitHub sign-in did not finish ({why}): try Connect GitHub again")
        now = time.time()
        return {"access_token": got["access_token"], "refresh_token": got.get("refresh_token", ""),
                # a token that does not run out (the app's "expire user tokens" off) is kept as it is
                "expires_at": now + int(got["expires_in"]) if got.get("expires_in") else 0,
                "refresh_expires_at": now + int(got["refresh_token_expires_in"])
                if got.get("refresh_token_expires_in") else 0}

    def sign_in(self, code: str) -> dict:
        """The person who signed in to GitHub (code), as a token of theirs for this app: it can do on GitHub only
        what both they and the app may (here: make a repository of theirs, and let the app's installation in)."""
        return self._user_token({"code": code})

    def refresh(self, refresh_token: str) -> dict:
        """A new token for the person, from the refresh token of the last (a user token lasts eight hours)."""
        return self._user_token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def installations_of(self, user_token: str) -> set[int]:
        """The installations of this app that the person (user_token) can see."""
        with self._client(self.api) as c:
            r = c.get("/user/installations", headers={"Authorization": f"Bearer {user_token}"},
                      params={"per_page": 100})
        if r.status_code >= 400:
            raise GitHubError(f"GitHub {r.status_code}: could not list your installations")
        return {int(i["id"]) for i in r.json().get("installations", [])
                if str(i.get("app_id")) == self.app_id or not i.get("app_id")}

    def visible_to(self, code: str) -> set[int]:
        """The installations of this app that the person who signed in to GitHub (code) can see."""
        return self.installations_of(self.sign_in(code)["access_token"])

    def installation(self, installation: int) -> dict:
        """Where an installation is (account: login and type, User or Organization) and what it reaches."""
        with self._client(self.api) as c:
            r = c.get(f"/app/installations/{installation}", headers={"Authorization": f"Bearer {self.jwt()}"})
        if r.status_code >= 400:
            raise GitHubError(f"GitHub {r.status_code}: the app's installation {installation} was not found")
        return r.json()

    def github(self, installation: int, user=None) -> InstallationGitHub:
        return InstallationGitHub(self, installation, user)


class InstallationGitHub(GitHub):
    """The hub's GitHub client, acting as one installation of the app: its token is renewed as it goes."""

    def __init__(self, app: GitHubApp, installation: int, user=None):
        super().__init__(token="", api=app.api, transport=app.transport)
        self.app, self.installation = app, int(installation)
        self.user = user        # () -> the owner's own token for the app, or "" when they have not signed in

    @property
    def enabled(self) -> bool:
        return bool(self.installation)

    def git_token(self) -> str:
        return self.app.token(self.installation)

    def _req(self, method: str, path: str, **kw) -> httpx.Response:
        self.http.headers["Authorization"] = f"Bearer {self.app.token(self.installation)}"
        return super()._req(method, path, **kw)

    def _as(self, token: str, method: str, path: str, **kw) -> httpx.Response:
        r = self.http.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kw)
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text)
                errs = r.json().get("errors")
                if errs:
                    msg += f" {errs}"
            except ValueError:
                msg = r.text
            raise GitHubError(f"GitHub {r.status_code}: {msg}")
        return r

    def create_repo(self, name: str, private: bool = True, description: str = "") -> dict:
        """A new repository where the app is installed, with a first commit (a README), that the app reaches at
        once. On an organisation the app makes it itself (it needs Administration: write there); on a person's
        own account GitHub lets only that person make one, so it is made with their sign-in, as theirs. One of
        that name that is already there is returned as it is; `created_now` tells the two apart."""
        where = self.app.installation(self.installation)
        account = where.get("account") or {}
        owner, org = account.get("login", ""), account.get("type") == "Organization"
        body = {"name": name, "private": private, "auto_init": True, "description": description}
        if org:
            token, path = self.app.token(self.installation), f"/orgs/{owner}/repos"
        else:
            token, path = (self.user() if self.user else ""), "/user/repos"
            if not token:
                raise GitHubError("to make a repository on your own GitHub account, sign in to GitHub once more: "
                                  "Connect GitHub on your workspace list")
        try:
            made, now = self._as(token, "POST", path, json=body).json(), True
        except GitHubError as e:
            if "already exists" not in str(e):
                if "403" in str(e) or "Resource not accessible" in str(e):
                    raise GitHubError("GitHub did not let the app make a repository: approve its new permission "
                                      f"(Administration) on GitHub, under Settings, Applications ({e})") from e
                raise
            made, now = self._as(token, "GET", f"/repos/{owner}/{name}").json(), False
        needs = ""
        if not org and where.get("repository_selection") == "selected":    # let the app in on it
            try:
                self._as(token, "PUT", f"/user/installations/{self.installation}/repositories/{made['id']}")
            except GitHubError:
                # GitHub lets only the person do this on their own account: the repository stays, and they add it
                needs = (f"{made.get('full_name', name)} is made, but the app reaches only the repositories you "
                         f"picked. Add it on GitHub: https://github.com/settings/installations/{self.installation} "
                         "(or choose All repositories there), then come back.")
        return {**made, "created_now": now, "needs_access": needs}
