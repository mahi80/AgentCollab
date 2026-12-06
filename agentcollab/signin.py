"""Signing a person in with their Google account (OpenID Connect: authorization code, with PKCE).

The hub never sees a Google password. Google sends the browser back with a one-time code; the hub exchanges it,
over TLS and with its client secret, for an ID token that says which account signed in. Only the addresses
the operator listed come in.

    AGENTCOLLAB_GOOGLE_CLIENT_ID      from Google Cloud: an OAuth client of type "Web application",
    AGENTCOLLAB_GOOGLE_CLIENT_SECRET  with <this hub's address>/ui/login/google/callback as a redirect URI
    AGENTCOLLAB_GOOGLE_ALLOWED        "ann@example.com=ann, bob@example.com, @example.org"
        an address, optionally with the name of the person it is here; `@domain` lets in a whole Google
        Workspace domain. Empty: only the people an admin invited sign in with Google.
    AGENTCOLLAB_GOOGLE_OPEN           any Google account with a verified address may sign in:
        "1" (or "*" in the list above)  ... and waits there until an admin lets it in (People): it sees nothing
        "developer"                     ... and is a developer at once, who reads every project: for a hub of one
                                        company's people, not for one on the open internet

An admin also lets people in from the web UI (People), with the access each gets: developer, lead or admin. Who
is listed here and is new becomes a developer; the operator named in AGENTCOLLAB_HUMAN is an admin.

Your company's own sign-in (Okta, Microsoft Entra ID, Auth0, Keycloak, Ping, JumpCloud, OneLogin: any OpenID
Connect provider) works beside Google, the same way, with its own settings:

    AGENTCOLLAB_OIDC_ISSUER           the provider's issuer, e.g. https://acme.okta.com,
                                      https://login.microsoftonline.com/<tenant id>/v2.0, https://acme.eu.auth0.com/
    AGENTCOLLAB_OIDC_CLIENT_ID, AGENTCOLLAB_OIDC_CLIENT_SECRET   a "web" app there, with
                                      <this hub's address>/ui/login/sso/callback as its redirect URI
    AGENTCOLLAB_OIDC_NAME             what its button says: "Continue with Okta" (default: your company)
    AGENTCOLLAB_OIDC_ALLOWED, AGENTCOLLAB_OIDC_OPEN   as for Google; @acme.com lets in the whole company
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import urlencode

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 # nosec B105 — an address, not a secret
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
CALLBACK = "/ui/login/google/callback"
SSO_CALLBACK = "/ui/login/sso/callback"


class SignInError(Exception):
    """The sign-in did not go through. The message is safe to show to the person who tried."""


def allowed_list(spec: str | None) -> tuple[dict[str, str | None], set[str]]:
    """'ann@example.com=ann, bob@example.com, @example.org' -> ({address: name or None}, {domains})."""
    people: dict[str, str | None] = {}
    domains: set[str] = set()
    for entry in (spec or "").replace(";", ",").split(","):
        entry = entry.strip()
        if not entry:
            continue
        address, _, name = entry.partition("=")
        address = address.strip().lower()
        if address.startswith("@") and len(address) > 1:
            domains.add(address[1:])
        elif "@" in address:
            people[address] = name.strip() or None
    return people, domains


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def claims_of(id_token: str) -> dict:
    """What an ID token says. Its signature is not checked here: the token came straight from Google's token
    endpoint, over TLS, in answer to this hub's own client secret (OpenID Connect Core 3.1.3.7 allows that).
    Never use this on a token that arrived any other way."""
    try:
        payload = id_token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as e:
        raise SignInError("Google's answer could not be read.") from e


class Google:
    key, label, env, prompt = "google", "Google", "GOOGLE", "select_account"
    auth_url, token_url, issuers = AUTH_URL, TOKEN_URL, ISSUERS

    def __init__(self, client_id: str | None = None, client_secret: str | None = None, allowed: str | None = None,
                 transport: httpx.BaseTransport | None = None):
        env = f"AGENTCOLLAB_{self.env}_"
        self.client_id = client_id if client_id is not None else os.environ.get(env + "CLIENT_ID", "")
        self.client_secret = (client_secret if client_secret is not None
                              else os.environ.get(env + "CLIENT_SECRET", ""))
        self.people, self.domains = allowed_list(
            allowed if allowed is not None else os.environ.get(env + "ALLOWED", ""))
        self.transport = transport
        how = (os.environ.get(env + "OPEN") or "").strip().lower()
        star = "*" in (allowed if allowed is not None else os.environ.get(env + "ALLOWED", ""))
        self.open = ("developer" if how in ("developer", "join") else
                     "wait" if how in ("1", "yes", "true", "wait") or star else "")

    def endpoints(self) -> None:
        """Where to send the browser and where to change a code for a token: fixed for Google."""

    def verified(self, claims: dict) -> bool:
        return claims.get("email_verified") in (True, "true")

    def domain_of(self, claims: dict, email: str) -> str:
        return str(claims.get("hd") or "").lower()      # set by Google for an account of a Workspace domain

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def begin(self, redirect_uri: str) -> tuple[str, dict]:
        """Where to send the browser, and what to remember (in its cookie) until Google sends it back."""
        self.endpoints()
        kept = {"state": secrets.token_urlsafe(24), "nonce": secrets.token_urlsafe(24),
                "verifier": secrets.token_urlsafe(48), "redirect": redirect_uri}
        challenge = _b64(hashlib.sha256(kept["verifier"].encode()).digest())
        return self.auth_url + "?" + urlencode({
            "client_id": self.client_id, "redirect_uri": redirect_uri, "response_type": "code",
            "scope": "openid email profile", "state": kept["state"], "nonce": kept["nonce"],
            "code_challenge": challenge, "code_challenge_method": "S256",
            **({"prompt": self.prompt} if self.prompt else {})}), kept

    def finish(self, code: str, state: str, kept: dict, strict: bool = True) -> dict:
        """Exchange the code Google sent back. Returns {'subject', 'email', 'name', 'wanted', 'listed', 'domain'}
        for an account that may come in; raises SignInError for every other outcome. `listed`: the operator's
        list lets it in. With strict=False an account that is not listed is returned too (listed False), for
        the caller to look it up among the people an admin invited, and to refuse it if it is not there."""
        if not kept or not state or not hmac.compare_digest(str(kept.get("state", "")), state):
            raise SignInError("This sign-in was not started from this browser. Start again.")
        self.endpoints()
        who = self.label
        try:
            with httpx.Client(timeout=15, transport=self.transport) as c:
                r = c.post(self.token_url, data={
                    "code": code, "client_id": self.client_id, "client_secret": self.client_secret,
                    "redirect_uri": kept["redirect"], "grant_type": "authorization_code",
                    "code_verifier": kept["verifier"]})
        except httpx.HTTPError as e:
            raise SignInError(f"{who} could not be reached. Try again.") from e
        if r.status_code != 200:
            raise SignInError(f"{who} did not accept the sign-in. Start again.")
        try:
            claims = claims_of(r.json().get("id_token") or "")
        except ValueError as e:
            raise SignInError(f"{who}'s answer could not be read.") from e
        audience = claims.get("aud")
        if (claims.get("iss") not in self.issuers
                or self.client_id not in (audience if isinstance(audience, list) else [audience])
                or float(claims.get("exp") or 0) < time.time() - 60
                or not hmac.compare_digest(str(claims.get("nonce", "")), str(kept.get("nonce", "")))):
            raise SignInError(f"{who}'s answer was not meant for this sign-in. Start again.")
        email = str(claims.get("email") or claims.get("preferred_username") or claims.get("upn") or "").lower()
        if not email or "@" not in email or not self.verified(claims) or not claims.get("sub"):
            raise SignInError(f"That {who} account has no verified email address.")
        domain = self.domain_of(claims, email)
        wanted, listed = None, True
        if email in self.people:
            wanted = self.people[email]
        elif not (domain and domain in self.domains and email.endswith("@" + domain)):
            if strict:
                raise NotListed(email)
            listed = False
        return {"subject": str(claims["sub"]), "email": email, "name": str(claims.get("name") or ""),
                "wanted": wanted, "listed": listed, "domain": domain}


class OIDC(Google):
    """Any OpenID Connect provider: a company's own sign-in. Its endpoints come from its discovery document."""
    key, env, prompt = "sso", "OIDC", ""

    def __init__(self, issuer: str | None = None, label: str | None = None, **kw):
        super().__init__(**kw)
        self.issuer = (issuer if issuer is not None else os.environ.get("AGENTCOLLAB_OIDC_ISSUER", "")).rstrip("/")
        self.label = label or os.environ.get("AGENTCOLLAB_OIDC_NAME", "") or "your company"
        self.auth_url = self.token_url = ""
        self.issuers = ()

    @property
    def enabled(self) -> bool:
        return bool(self.issuer and self.client_id and self.client_secret)

    def endpoints(self) -> None:
        if self.auth_url:
            return
        try:
            with httpx.Client(timeout=15, transport=self.transport) as c:
                d = c.get(self.issuer + "/.well-known/openid-configuration").json()
        except (httpx.HTTPError, ValueError) as e:
            raise SignInError(f"{self.label} could not be reached. Try again.") from e
        if not (d.get("authorization_endpoint", "").startswith("https://") and
                d.get("token_endpoint", "").startswith("https://")):
            raise SignInError(f"{self.label}'s sign-in is not set up for this hub. Tell its admin.")
        self.auth_url, self.token_url = d["authorization_endpoint"], d["token_endpoint"]
        self.issuers = (str(d.get("issuer") or self.issuer), self.issuer, self.issuer + "/")

    def verified(self, claims: dict) -> bool:
        # a company's own directory vouches for its people's addresses; some (Entra ID) never say so in a claim
        return claims.get("email_verified") not in (False, "false")

    def domain_of(self, claims: dict, email: str) -> str:
        return email.rsplit("@", 1)[-1]          # the company's own directory: its addresses are its own


class NotListed(SignInError):
    """A real Google account, but not one the operator let in."""

    def __init__(self, email: str, why: str = ""):
        super().__init__(why or f"{email} is not on this hub's list. Ask an admin of it to invite the address.")
        self.email = email
