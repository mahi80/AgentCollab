"""A hub's connections to the tools a team already uses, set by its admin in the app.

GitHub, Jira, Confluence, Slack, Microsoft Teams, email and HubSpot, and named web addresses agents may call. What
an admin enters is kept in the hub's own database, encrypted with the hub's secret key, and laid over the settings
the hub was started with: a connection made here wins over the same setting in the server's environment. The hub
uses it at once (no restart). Secrets are never shown again: the page says only that one is set.

On the hosted platform each workspace's connections are its own; the platform's are never among them.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections import ChainMap

# kind -> label, what it is for, and its fields: (name, label, secret?, the setting it fills)
KINDS: dict[str, dict] = {
    "github": {"label": "GitHub", "for": "Repositories, pull requests, CI: where agents' code goes",
               "fields": [("token", "Access token (fine-grained, with contents, pull requests and checks)", True,
                           "GITHUB_TOKEN"),
                          ("webhook_secret", "Webhook secret (for GitHub's events)", True, "GITHUB_WEBHOOK_SECRET"),
                          ("api", "API address, for GitHub Enterprise only", False, "GITHUB_API_URL")]},
    "jira": {"label": "Jira", "for": "Requirements in and work mirrored out (Twin)",
             "fields": [("url", "Site, e.g. https://acme.atlassian.net", False, "JIRA_URL"),
                        ("email", "Account email", False, "JIRA_EMAIL"),
                        ("token", "API token", True, "JIRA_TOKEN"),
                        ("webhook_secret", "Webhook secret", True, "JIRA_WEBHOOK_SECRET")]},
    "confluence": {"label": "Confluence", "for": "Design documents and decisions as pages",
                   "fields": [("url", "Site, e.g. https://acme.atlassian.net/wiki (blank: Jira's)", False,
                               "CONFLUENCE_URL"),
                              ("email", "Account email (blank: Jira's)", False, "CONFLUENCE_EMAIL"),
                              ("token", "API token (blank: Jira's)", True, "CONFLUENCE_TOKEN")]},
    "linkedin": {"label": "LinkedIn", "for": "Posts on a LinkedIn page or profile, after a person approves each",
                 "fields": [("token", "Access token (w_member_social or w_organization_social)", True,
                             "AGENTCOLLAB_LINKEDIN_TOKEN"),
                            ("author", "Who posts: urn:li:organization:… or urn:li:person:…", False,
                             "AGENTCOLLAB_LINKEDIN_AUTHOR")]},
    "facebook": {"label": "Facebook Page", "for": "Posts on a Facebook Page, after a person approves each",
                 "fields": [("page", "Page ID", False, "AGENTCOLLAB_FACEBOOK_PAGE"),
                            ("token", "Page access token", True, "AGENTCOLLAB_FACEBOOK_TOKEN")]},
    "instagram": {"label": "Instagram Business", "for": "Posts on an Instagram business account, after approval",
                  "fields": [("account", "Instagram business account ID", False, "AGENTCOLLAB_INSTAGRAM_ACCOUNT"),
                             ("token", "Access token (of the Facebook Page it is linked to)", True,
                              "AGENTCOLLAB_INSTAGRAM_TOKEN")]},
    "slack": {"label": "Slack", "for": "Alerts, and posts agents ask to make after a person approves",
              "fields": [("alerts", "Incoming webhook for alerts", True, "AGENTCOLLAB_ALERT_SLACK"),
                         ("posts", "Incoming webhook for approved posts", True, "AGENTCOLLAB_CONNECT_SLACK")]},
    "teams": {"label": "Microsoft Teams", "for": "Alerts",
              "fields": [("alerts", "Incoming webhook for alerts", True, "AGENTCOLLAB_ALERT_TEAMS")]},
    "email": {"label": "Email (SMTP)", "for": "Alerts by email, and emails agents ask to send after approval",
              "fields": [("host", "SMTP server", False, "AGENTCOLLAB_SMTP_HOST"),
                         ("port", "Port (587)", False, "AGENTCOLLAB_SMTP_PORT"),
                         ("user", "User", False, "AGENTCOLLAB_SMTP_USER"),
                         ("password", "Password", True, "AGENTCOLLAB_SMTP_PASSWORD"),
                         ("sender", "From address", False, "AGENTCOLLAB_SMTP_FROM"),
                         ("alerts_to", "Send alerts to (addresses, or 'deciders')", False, "AGENTCOLLAB_ALERT_EMAIL")]},
    "hubspot": {"label": "HubSpot", "for": "Contacts agents ask to add after approval",
                "fields": [("token", "Private app token", True, "AGENTCOLLAB_HUBSPOT_TOKEN")]},
    "webhooks": {"label": "Web addresses", "for": "Named HTTPS addresses agents may ask to call after approval",
                 "fields": [("list", "name=https://..., comma-separated", False, "AGENTCOLLAB_CONNECT_WEBHOOKS")]},
}
SETTING = {setting for k in KINDS.values() for *_, setting in k["fields"]}


class Sealed:
    """Encrypts what is kept, with a key derived from the hub's secret."""

    def __init__(self, secret: str):
        from cryptography.fernet import Fernet
        self.box = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"agentcollab-connections:" +
                                                                  secret.encode()).digest()))

    def seal(self, values: dict) -> str:
        return self.box.encrypt(json.dumps(values).encode()).decode()

    def open(self, blob: str) -> dict:
        from cryptography.fernet import InvalidToken
        try:
            return json.loads(self.box.decrypt(blob.encode()))
        except (InvalidToken, ValueError):
            return {}           # kept with another key: as if not set, and said so on the page


def settings_of(saved: dict[str, dict]) -> dict[str, str]:
    """The settings a hub's connections fill: {GITHUB_TOKEN: ..., ...}."""
    out = {}
    for kind, values in saved.items():
        for name, _, _, setting in KINDS.get(kind, {}).get("fields", []):
            if values.get(name):
                out[setting] = str(values[name])
    return out


def layered(saved: dict[str, dict], base) -> ChainMap:
    """The hub's settings: its connections over what it was started with."""
    return ChainMap(settings_of(saved), base)


def view(kind: str, values: dict, base, meta: dict | None = None) -> dict:
    """What the page shows of a connection: field values that are not secret, and only whether secrets are set."""
    spec = KINDS[kind]
    fields = []
    for name, label, secret, setting in spec["fields"]:
        here, there = values.get(name), base.get(setting)
        fields.append({"name": name, "label": label, "secret": secret, "set": bool(here),
                       "value": "" if secret else str(here or ""),
                       "from_server": bool(there) and not here})
    return {"kind": kind, "label": spec["label"], "for": spec["for"], "fields": fields,
            "connected": any(f["set"] or f["from_server"] for f in fields),
            "updated_by": (meta or {}).get("updated_by", ""), "updated_at": (meta or {}).get("updated_at")}


def merged(old: dict, given: dict, kind: str) -> dict:
    """A save: a field left blank keeps what was set; `null` (None) clears it."""
    names = {n for n, *_ in KINDS[kind]["fields"]}
    out = dict(old)
    for name, value in given.items():
        if name not in names:
            raise ValueError(f"{kind} has no field {name!r}")
        if value is None:
            out.pop(name, None)
        elif str(value).strip():
            v = str(value).strip()
            if len(v) > 4000:
                raise ValueError(f"{name}: too long")
            out[name] = v
    return out
